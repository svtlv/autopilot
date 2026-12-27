"""Story 8, task 7: the plugin installs and updates from a Git marketplace in both hosts.

The tests start the real host CLIs (`claude` and `codex`) in a temporary machine and install the
plugin from two kinds of marketplace. No test needs a login: the host commands work with a new home.

- Fixture A: one Git repository with a copy of `plugin/` and the two marketplace files of this
  repository. Claude Code adds the folder. Codex adds the repository as a Git marketplace.
- Fixture B: a second repository with only a marketplace file for each host. Its plugin source is
  `git-subdir`, `path: plugin`, with no `ref` and no `version`, and it points to repository A.

Codex accepts a Git marketplace only as `owner/repo` or a Git URL. So the Git config of the
temporary home maps `https://git.test/` to the fixture folder (`url.<...>.insteadOf`). Then
`codex plugin marketplace add https://git.test/a` is a real Git marketplace with no network.

Each test makes its own folder with `tempfile.mkdtemp`: the home, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`,
`GIT_CONFIG_GLOBAL`, the repositories and the fake `autopilot`. The real home is never read. A host
CLI that is not on `PATH` skips its tests, unless the variable `AUTOPILOT_REQUIRE_HOSTS` is `1` (CI
sets it): then the missing host fails the test. Each test prints one line: `HOST claude: ran` or
`HOST claude: skipped (<reason>)`. The run script shows these lines of a good file.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (a temporary home; the mirror and the watchdog are off)

ROOT = TESTS.parent
from test_plugin_calls_cli import BASH, EVENTS, FINDER_STEP  # noqa: E402
from test_plugin_find_cli import NAME, base_folders, fake_cli  # noqa: E402

PLUGIN = ROOT / 'plugin'
REGISTRIES = ('.claude-plugin/marketplace.json', '.agents/plugins/marketplace.json')
MANIFESTS = ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json')
MARKET_A = json.loads((ROOT / REGISTRIES[0]).read_text(encoding='utf-8'))['name']
MARKET_B = 'fixture-b'  # the name differs from the marketplace of this repository
GIT_HOST = 'https://git.test/'  # an address that the Git config of the machine maps to a folder
STEP_RE = re.compile(r'python3 <skill-dir>/\.\./\.\./scripts/find_cli\.py where')
SHA = re.compile(r'[0-9a-f]{40}')
# the old ways to name the driver: its file, its folder, its placeholder and its description
DRIVER_RES = (re.compile(r'(?<![\w-])autopilot\.py\b'),
              re.compile(r'\bcli/autopilot(?![\w])'),  # the launchers and the entry file
              re.compile(r'\.\./cli\b'),
              re.compile(r'<driver>|driver path', re.I))
# an interpreter and the word after it; only a word that looks like a path counts
INTERPRETER_RE = re.compile(r'\b(?:python3?|py(?: -3)?)\s+"?([^\s`"]+)')
PATH_LIKE_RE = re.compile(r'[/\\<$]|\.py$')
SUFFIXES = ('.md', '.sh', '.py', '.json', '.cmd')
HOST_TIMEOUT_S = 240
# the variables that give a host CLI its account, its settings or the place of an earlier run
HOST_PREFIXES = ('CLAUDE', 'ANTHROPIC', 'CODEX', 'OPENAI', 'AUTOPILOT_', 'ORCA_', 'GIT_')


def driver_forms(text):
    """The old forms in text: a driver name, and a `python3 <path>` that is no finder step."""
    found = [m.group(0) for pattern in DRIVER_RES for m in pattern.finditer(text)]
    for m in INTERPRETER_RE.finditer(text):
        word = m.group(1)
        if not PATH_LIKE_RE.search(word):
            continue
        if word == FINDER_STEP and text[m.end():].startswith(' where'):
            continue
        found.append(m.group(0))
    return found


def git(repo, *args):
    """Run Git in a fixture with its own identity. `core.autocrlf=false` keeps the bytes: Git for
    Windows changes the line ends in a commit, so an installed copy differs from the fixture."""
    done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.autocrlf=false',
                           '-C', str(repo), *args],
                          capture_output=True, text=True, encoding='utf-8', errors='replace',
                          timeout=60)
    if done.returncode != 0:
        raise AssertionError(f'git {" ".join(args)}: {done.stdout}{done.stderr}')
    return done.stdout


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Machine(unittest.TestCase):
    """A temporary machine: a home, the config folders of both hosts, a Git config that maps a fake
    address to the fixture folder, two repositories and a fake `autopilot`."""

    HOST = ''  # 'claude' or 'codex': the host CLI of this class; none: a test with no host CLI

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='ap-market-')).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        if self.HOST:
            self.host_path = self.find_host()
            self.addCleanup(print, f'HOST {self.HOST}: ran')
        self.home = self.folder('home')
        self.claude_dir = self.folder('claude')
        self.codex_dir = self.folder('codex')  # codex warns when this folder does not exist
        self.work = self.folder('work')  # the folder of the host commands: no repository
        self.fixtures = self.folder('fx')
        self.bin = self.folder('system/bin')
        self.gitconfig = self.base / 'gitconfig'
        self.gitconfig.write_text(
            f'[url "{self.fixtures.as_uri()}/"]\n\tinsteadOf = {GIT_HOST}\n'
            '[user]\n\tname = Fixture\n\temail = fixture@example.com\n'
            '[init]\n\tdefaultBranch = master\n[core]\n\tautocrlf = false\n'
            '[safe]\n\tdirectory = *\n', encoding='utf-8')
        self.env = self.host_env()

    def find_host(self):
        """The path of the host CLI. A missing host skips the test; with AUTOPILOT_REQUIRE_HOSTS=1
        it fails the test. The line `HOST <name>: skipped (...)` goes to the log either way."""
        found = shutil.which(self.HOST)
        if found:
            return found
        reason = f'{self.HOST} is not on PATH'
        if os.environ.get('AUTOPILOT_REQUIRE_HOSTS') == '1':
            self.fail(f'HOST {self.HOST}: missing, and AUTOPILOT_REQUIRE_HOSTS=1 ({reason})')
        print(f'HOST {self.HOST}: skipped ({reason})')
        self.skipTest(reason)

    def folder(self, name):
        path = self.base / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def host_env(self):
        """The environment of a host command: all of its places are folders of this machine."""
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(HOST_PREFIXES)}
        env.update(
            HOME=str(self.home), USERPROFILE=str(self.home), APPDATA=str(self.folder('appdata')),
            LOCALAPPDATA=str(self.folder('local')), XDG_CONFIG_HOME=str(self.folder('xdg/config')),
            XDG_DATA_HOME=str(self.folder('xdg/data')), XDG_CACHE_HOME=str(self.folder('xdg/cache')),
            XDG_STATE_HOME=str(self.folder('xdg/state')), CLAUDE_CONFIG_DIR=str(self.claude_dir),
            CODEX_HOME=str(self.codex_dir), GIT_CONFIG_GLOBAL=str(self.gitconfig),
            GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0', DISABLE_AUTOUPDATER='1')
        return env

    # --- the host commands

    def run_host(self, *args):
        """Run the host CLI with the arguments; the command must succeed. Return its output."""
        done = subprocess.run([self.host_path, *args], env=self.env, cwd=str(self.work),
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=HOST_TIMEOUT_S)
        text = f'{done.stdout}{done.stderr}'
        self.assertEqual(done.returncode, 0, f'{self.HOST} {" ".join(args)} failed:\n{text}')
        return text

    # --- the fixtures

    def make_repo(self, name):
        repo = self.fixtures / name
        repo.mkdir()
        git(repo, 'init', '-q')
        return repo

    def commit(self, repo, message):
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', message)

    def make_plugin_repo(self):
        """Fixture A: a copy of `plugin/` and the two marketplace files of this repository."""
        repo = self.make_repo('a')
        shutil.copytree(PLUGIN, repo / 'plugin', ignore=shutil.ignore_patterns(
            '__pycache__', '*.pyc', '.DS_Store'))
        for name in REGISTRIES:
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, repo / name)
        self.commit(repo, 'plugin')
        return repo

    def make_marketplace_repo(self):
        """Fixture B: a marketplace file for each host. The plugin source is `git-subdir` of repository
        A, with `path: plugin`, no `ref` and no `version`."""
        repo = self.make_repo('b')
        source = {'source': 'git-subdir', 'url': f'{GIT_HOST}a', 'path': 'plugin'}
        files = {
            REGISTRIES[0]: {'name': MARKET_B, 'owner': {'name': 'fixture'}, 'plugins': [
                {'name': 'autopilot', 'source': source, 'description': 'fixture'}]},
            REGISTRIES[1]: {'name': MARKET_B, 'interface': {'displayName': MARKET_B}, 'plugins': [
                {'name': 'autopilot', 'source': source,
                 'policy': {'installation': 'AVAILABLE', 'authentication': 'ON_INSTALL'},
                 'category': 'Productivity'}]},
        }
        for name, data in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        self.commit(repo, 'marketplace')
        return repo

    def version_of(self, repo):
        data = json.loads((repo / 'plugin' / MANIFESTS[0]).read_text(encoding='utf-8'))
        return data['version']

    def bump(self, repo):
        """Raise the plugin version in the fixture only, commit it and return the new version."""
        old = self.version_of(repo)
        major, minor, patch = old.split('.')
        new = f'{major}.{minor}.{int(patch) + 1}'
        for name in MANIFESTS:
            path = repo / 'plugin' / name
            text = path.read_text(encoding='utf-8')
            self.assertIn(f'"version": "{old}"', text)
            path.write_text(text.replace(f'"version": "{old}"', f'"version": "{new}"', 1),
                            encoding='utf-8')
        self.commit(repo, f'plugin {new}')
        return new

    def snapshot(self, repo):
        """What a host command must not change in a marketplace repository: its files, its history
        and its references."""
        return {'status': git(repo, 'status', '--porcelain', '--ignored'),
                'commits': git(repo, 'rev-list', '--all', '--count'),
                'head': git(repo, 'rev-parse', 'HEAD'), 'refs': git(repo, 'for-each-ref')}

    def assert_untouched(self, repo, before):
        after = self.snapshot(repo)
        self.assertEqual(after, before, f'a host command changed the repository {repo.name}')
        self.assertEqual(after['status'], '', f'the repository {repo.name} is not clean')

    # --- the checks of an installed copy

    def tree(self, root):
        """{relative path: sha256} of each file below root."""
        return {path.relative_to(root).as_posix(): digest(path)
                for path in sorted(Path(root).rglob('*')) if path.is_file()}

    def tracked(self, repo):
        """{relative path below plugin/: sha256} of each file of `plugin/` in the repository."""
        names = git(repo, 'ls-files', '-z', 'plugin').split('\0')
        return {name[len('plugin/'):]: digest(repo / name) for name in names if name}

    def fake_autopilot(self):
        """The fake `autopilot` command, with a file that records its calls. Return the file."""
        record = self.base / 'record'
        fake_cli(self.bin, record=str(record))
        return record

    def run_env(self):
        """The environment of the installed plugin: PATH holds the fake command and the system."""
        env = dict(self.env)
        env.pop('GIT_CONFIG_GLOBAL', None)
        env['PATH'] = os.pathsep.join(
            [str(self.bin), os.path.dirname(sys.executable), *base_folders()])
        return env

    def assert_installed(self, installed, repo, version):
        """The installed copy holds exactly the files of `plugin/` of the repository. Its hooks and
        skills call the fake `autopilot` through the finder and name no driver path."""
        installed = Path(installed)
        self.assertTrue(installed.is_dir(), f'{installed} is not a folder')
        self.assertEqual(self.tree(installed), self.tracked(repo))
        data = json.loads((installed / MANIFESTS[0]).read_text(encoding='utf-8'))
        self.assertEqual(data['version'], version)
        for path in installed.rglob('*'):
            if path.is_file() and path.suffix in SUFFIXES:
                self.assertEqual(driver_forms(path.read_text(encoding='utf-8')), [], str(path))
        skills = sorted((installed / 'skills').glob('*/SKILL.md'))
        self.assertEqual(len(skills), 5)
        record = self.fake_autopilot()
        for skill in skills:
            text = skill.read_text(encoding='utf-8')
            self.assertEqual(len(STEP_RE.findall(text)), 1, f'{skill}: no finder step')
            done = subprocess.run(
                [sys.executable, str(skill.parent / '../../scripts/find_cli.py'), 'where'],
                env=self.run_env(), cwd=str(self.work), capture_output=True, text=True,
                encoding='utf-8', timeout=60)
            self.assertEqual((done.returncode, done.stderr), (0, ''), skill.parent.name)
            self.assertEqual(Path(done.stdout.strip()).resolve(), (self.bin / NAME).resolve())
        if BASH is None:
            print('NOTE: no working bash: hook.sh of the installed copy did not run')
            return
        env = self.run_env()
        for name in ('PLUGIN_ROOT', 'CLAUDE_PLUGIN_ROOT'):
            env.pop(name, None)  # hook.sh finds its own folder: the installed copy
        for event in EVENTS:
            done = subprocess.run(
                [BASH, (installed / 'hooks/hook.sh').as_posix(), event], env=env, input='{}',
                cwd=str(self.work), capture_output=True, text=True, encoding='utf-8', timeout=60)
            self.assertEqual((done.returncode, done.stderr), (0, ''), event)
            args = Path(f'{record}.args').read_text(encoding='utf-8').split()
            self.assertEqual(args, ['hook', event])
            Path(f'{record}.args').unlink()


class ClaudeCode(Machine):
    HOST = 'claude'

    def installed(self, plugin):
        """(the install folder, the version) of a plugin in the registry of the Claude config."""
        data = json.loads((self.claude_dir / 'plugins/installed_plugins.json')
                          .read_text(encoding='utf-8'))
        [entry] = data['plugins'][plugin]
        return entry['installPath'], entry['version']

    def test_a_folder_marketplace_installs_and_updates(self):
        """Fixture A: add the folder, install, bump in the fixture, update the marketplace and the plugin."""
        repo = self.make_plugin_repo()
        plugin = f'autopilot@{MARKET_A}'
        before = self.snapshot(repo)
        self.run_host('plugin', 'marketplace', 'add', str(repo))
        self.run_host('plugin', 'install', plugin)
        path, version = self.installed(plugin)
        self.assertEqual(version, self.version_of(repo))
        self.assert_installed(path, repo, version)
        self.assert_untouched(repo, before)

        new = self.bump(repo)
        before = self.snapshot(repo)
        self.run_host('plugin', 'marketplace', 'update', MARKET_A)
        self.run_host('plugin', 'update', plugin)
        path, version = self.installed(plugin)
        self.assertEqual(version, new)
        self.assert_installed(path, repo, new)
        self.assert_untouched(repo, before)

    def test_a_git_subdir_marketplace_installs_and_updates(self):
        """Fixture B: the marketplace repository lists repository A as a `git-subdir` source."""
        plugin_repo, market = self.make_plugin_repo(), self.make_marketplace_repo()
        plugin = f'autopilot@{MARKET_B}'
        before = self.snapshot(plugin_repo), self.snapshot(market)
        self.run_host('plugin', 'marketplace', 'add', str(market))
        self.run_host('plugin', 'install', plugin)
        path, version = self.installed(plugin)
        self.assert_installed(path, plugin_repo, version)
        self.assertEqual(version, self.version_of(plugin_repo))
        self.assert_untouched(plugin_repo, before[0])
        self.assert_untouched(market, before[1])

        new = self.bump(plugin_repo)  # in repository A only
        before = self.snapshot(plugin_repo), self.snapshot(market)
        self.run_host('plugin', 'marketplace', 'update', MARKET_B)
        self.run_host('plugin', 'update', plugin)
        path, version = self.installed(plugin)
        self.assertEqual(version, new)
        self.assert_installed(path, plugin_repo, new)
        self.assert_untouched(plugin_repo, before[0])
        self.assert_untouched(market, before[1])


class Codex(Machine):
    HOST = 'codex'

    def cached(self, market):
        """The versions of the plugin in the plugin cache of the Codex home."""
        folder = self.codex_dir / 'plugins/cache' / market / 'autopilot'
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []

    def test_a_git_marketplace_installs_and_the_upgrade_updates_the_plugin(self):
        """Fixture A: add the repository as a Git marketplace, install, bump, upgrade. The installed
        copy has the new version with no second `plugin add`."""
        repo = self.make_plugin_repo()
        plugin = f'autopilot@{MARKET_A}'
        before = self.snapshot(repo)
        self.run_host('plugin', 'marketplace', 'add', f'{GIT_HOST}a')
        self.run_host('plugin', 'add', plugin)
        version = self.version_of(repo)
        self.assertEqual(self.cached(MARKET_A), [version])
        self.assert_installed(self.codex_dir / 'plugins/cache' / MARKET_A / 'autopilot' / version,
                              repo, version)
        self.assert_untouched(repo, before)

        new = self.bump(repo)
        before = self.snapshot(repo)
        self.run_host('plugin', 'marketplace', 'upgrade', MARKET_A)
        self.assertIn(new, self.cached(MARKET_A))
        self.assert_installed(self.codex_dir / 'plugins/cache' / MARKET_A / 'autopilot' / new,
                              repo, new)
        self.assertIn(new, self.run_host('plugin', 'list'))
        self.assert_untouched(repo, before)

    def test_a_git_subdir_marketplace_needs_plugin_add_again_after_a_bump(self):
        """Fixture B: the marketplace repository does not change when the plugin does. The test
        asserts that `plugin add` again gives the new version. It only prints what `upgrade` did: the
        host (0.177.4) may change that without a fault of the plugin."""
        plugin_repo, market = self.make_plugin_repo(), self.make_marketplace_repo()
        plugin = f'autopilot@{MARKET_B}'
        before = self.snapshot(plugin_repo), self.snapshot(market)
        self.run_host('plugin', 'marketplace', 'add', f'{GIT_HOST}b')
        self.run_host('plugin', 'add', plugin)
        version = self.version_of(plugin_repo)
        self.assertEqual(self.cached(MARKET_B), [version])
        self.assert_installed(self.codex_dir / 'plugins/cache' / MARKET_B / 'autopilot' / version,
                              plugin_repo, version)
        self.assert_untouched(plugin_repo, before[0])
        self.assert_untouched(market, before[1])

        new = self.bump(plugin_repo)  # in repository A only
        before = self.snapshot(plugin_repo), self.snapshot(market)
        self.run_host('plugin', 'marketplace', 'upgrade', MARKET_B)
        print(f'OBSERVATION: codex plugin marketplace upgrade {MARKET_B}: cached versions '
              f'{self.cached(MARKET_B)}, expected after a second plugin add: {new}')
        self.run_host('plugin', 'add', plugin)
        self.assertIn(new, self.cached(MARKET_B))
        self.assert_installed(self.codex_dir / 'plugins/cache' / MARKET_B / 'autopilot' / new,
                              plugin_repo, new)
        self.assertIn(new, self.run_host('plugin', 'list'))
        self.assert_untouched(plugin_repo, before[0])
        self.assert_untouched(market, before[1])


class Fixtures(Machine):
    """The fixtures need no host CLI: the checks of the files that the host tests rely on."""

    def test_the_marketplace_of_this_repository_has_its_own_name(self):
        self.assertNotEqual(MARKET_A, MARKET_B)
        codex = json.loads((ROOT / REGISTRIES[1]).read_text(encoding='utf-8'))
        self.assertEqual(MARKET_A, codex['name'])

    def test_fixture_a_holds_the_files_of_the_plugin_and_both_marketplace_files(self):
        repo = self.make_plugin_repo()
        self.assertEqual(self.snapshot(repo)['status'], '')
        self.assertRegex(self.snapshot(repo)['head'].strip(), SHA)
        expected = {path.relative_to(PLUGIN).as_posix() for path in PLUGIN.rglob('*')
                    if path.is_file() and '__pycache__' not in path.parts}
        self.assertEqual(set(self.tracked(repo)), expected)
        for name in REGISTRIES:
            self.assertEqual((repo / name).read_bytes(), (ROOT / name).read_bytes())

    def test_fixture_b_points_to_repository_a_with_no_ref_version_or_sha(self):
        repo = self.make_marketplace_repo()
        for name in REGISTRIES:
            data = json.loads((repo / name).read_text(encoding='utf-8'))
            self.assertEqual(data['name'], MARKET_B)
            [entry] = data['plugins']
            self.assertEqual(entry['source'], {'source': 'git-subdir', 'url': f'{GIT_HOST}a',
                                               'path': 'plugin'})
            self.assertNotIn('version', entry)

    def test_a_bump_changes_only_the_two_manifests(self):
        repo = self.make_plugin_repo()
        old = self.version_of(repo)
        new = self.bump(repo)
        self.assertNotEqual(old, new)
        self.assertEqual(self.version_of(repo), new)
        changed = git(repo, 'diff', '--name-only', 'HEAD~1', 'HEAD').split()
        self.assertEqual(sorted(changed), sorted(f'plugin/{name}' for name in MANIFESTS))
        self.assertEqual(self.snapshot(repo)['status'], '')

    def test_the_git_config_maps_the_fake_address_to_the_fixture_folder(self):
        repo = self.make_plugin_repo()
        env = dict(os.environ, GIT_CONFIG_GLOBAL=str(self.gitconfig), GIT_CONFIG_NOSYSTEM='1')
        target = self.base / 'clone'
        done = subprocess.run(['git', 'clone', '-q', f'{GIT_HOST}a', str(target)], env=env,
                              capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(git(target, 'rev-parse', 'HEAD'), git(repo, 'rev-parse', 'HEAD'))

    def run_missing_host(self, required):
        """The result of a test of a host CLI that is not on PATH."""
        class Missing(Machine):
            HOST = 'no-such-host-cli'

            def runTest(self):
                self.fail('the setup must stop the test before its body')

        with mock.patch.dict(os.environ):
            os.environ.pop('AUTOPILOT_REQUIRE_HOSTS', None)
            if required:
                os.environ['AUTOPILOT_REQUIRE_HOSTS'] = '1'
            result = unittest.TestResult()
            with mock.patch('builtins.print'):
                Missing().run(result)
        return result

    def test_a_missing_host_skips_the_test_when_it_is_not_required(self):
        result = self.run_missing_host(required=False)
        self.assertEqual((len(result.failures), len(result.errors), len(result.skipped)), (0, 0, 1))
        self.assertIn('not on PATH', result.skipped[0][1])

    def test_a_missing_host_fails_the_test_when_it_is_required(self):
        result = self.run_missing_host(required=True)
        self.assertEqual((len(result.failures), len(result.skipped)), (1, 0))
        self.assertIn('AUTOPILOT_REQUIRE_HOSTS=1', result.failures[0][1])


if __name__ == '__main__':
    unittest.main()

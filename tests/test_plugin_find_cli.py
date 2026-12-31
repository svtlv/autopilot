"""Story 8, task 3: the finder `plugin/scripts/find_cli.py` and the version range file.

The finder keeps the safety rules of `toolcheck.lookup`: it never starts a file of the checkout. The
first class runs one table of cases through both lookups. The second class runs the finder as a
process with a fake `autopilot` in a temporary folder. The classes `OlderCli`, `OlderCliStatus` and
`OlderCliReport` read the documents of `plugin/skills/`: the finder accepts a CLI older than 1.3.0 or
1.4.0, so each instruction for a command or an option of one of these versions checks the version first.

Each folder comes from `tempfile.mkdtemp`. The fake CLI is a script with a `#!` line, or an
`autopilot.cmd` on Windows. No test starts a real CLI of the user: the process of the finder has a
temporary `HOME` and a `PATH` of folders that a test names.
"""
import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (a temporary home; the mirror and the watchdog are off)

ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import toolcheck, updates  # noqa: E402

FINDER = ROOT / 'plugin/scripts/find_cli.py'
RANGE_FILE = ROOT / 'plugin/scripts/cli-versions.json'
SPEC = importlib.util.spec_from_file_location('find_cli', FINDER)
find_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(find_cli)

POSIX = os.name != 'nt'
NAME = 'autopilot' if POSIX else 'autopilot.cmd'
REPO_URL = 'https://github.com/svtlv/autopilot'
RANGE = '>=1.1.0,<2.0.0'
WINDOWS_HOST = {'system': 'win32', 'pathext': ('.exe', '.cmd')}


def same_case(path):
    """The path to compare. Windows ignores the case: the finder adds `.CMD` from PATHEXT."""
    return os.path.normcase(str(path))


def fake_cli(folder, version='autopilot 1.2.3', version_exit=0, hang=False, exit_code=0,
             record=None, name=None):
    """Write a fake `autopilot` into folder. `--version` prints the version line. Any other call
    writes its arguments and its input into the files `record` + `.args` and `.stdin`, prints a
    line to each stream and exits with exit_code. hang: `--version` waits, with a child process."""
    path = Path(folder) / (name or NAME)
    path.parent.mkdir(parents=True, exist_ok=True)
    args_file, stdin_file = f'{record}.args', f'{record}.stdin'
    if POSIX:
        text = ('#!/bin/sh\nif [ "$1" = "--version" ]; then\n'
                + ('  sleep 60 &\n  wait\n' if hang else '')
                + f"  echo '{version}'\n  exit {version_exit}\nfi\n"
                + (f"printf '%s\\n' \"$@\" > '{args_file}'\ncat > '{stdin_file}'\n"
                   if record else '')
                + f'echo "out line"\necho "err line" >&2\nexit {exit_code}\n')
        path.write_bytes(text.encode('utf-8'))
        path.chmod(0o755)
    else:
        text = ('@echo off\r\nif "%1"=="--version" (\r\n'
                + ('  ping -n 30 127.0.0.1 >nul\r\n' if hang else '')
                + f'  echo {version}\r\n  exit /b {version_exit}\r\n)\r\n'
                + (f'echo %* > "{args_file}"\r\nmore > "{stdin_file}"\r\n' if record else '')
                + f'echo out line\r\necho err line 1>&2\r\nexit /b {exit_code}\r\n')
        path.write_bytes(text.encode('utf-8'))
    return path


def marker_cli(path, marker):
    """A file that the finder must never start: it writes `marker` when it runs."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if POSIX:
        path.write_bytes(f"#!/bin/sh\necho ran > '{marker}'\necho 'autopilot 1.2.3'\n".encode())
        path.chmod(0o755)
    else:
        path.write_bytes(f'@echo off\r\necho ran > "{marker}"\r\necho autopilot 1.2.3\r\n'.encode())
    return path


def base_folders():
    """The folders that every finder process may search: the shell, `git` and system commands."""
    if POSIX:
        found = [os.path.dirname(shutil.which(name) or '') for name in ('git', 'sh')]
        return [f for f in dict.fromkeys(found + ['/usr/bin', '/bin']) if f]
    system = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')
    return [f for f in dict.fromkeys([os.path.dirname(shutil.which('git') or ''), system]) if f]


class TreeCase(unittest.TestCase):
    """A temporary machine: a home folder, a repository with a work folder, and a system folder."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-find-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.folder('users/me')
        self.repo = self.folder('repo')
        self.work = self.folder('repo/work')
        self.bin = self.folder('system/bin')
        self.other = self.folder('system/other')

    def folder(self, name):
        path = self.tmp / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def link(self, link, target):
        try:
            os.symlink(target, link, target_is_directory=Path(target).is_dir())
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'no links here: {exc}')
        return link


class Parity(TreeCase):
    """`find_cli.lookup` and `toolcheck.lookup` give the same answer for the same machine."""

    def values(self, **changes):
        values = {'system': 'linux', 'folders': [self.bin], 'env': {}, 'home': self.home,
                  'cwd': self.work, 'repo': self.repo, 'manager': None}
        values.update(changes)
        values['folders'] = [str(f) for f in values['folders']]
        for name in ('home', 'cwd', 'repo'):
            values[name] = values[name] and str(values[name])
        return values

    def assert_agree(self, expected, **changes):
        """expected: (the path or None, only in the repository or the current folder)."""
        path, only = expected
        want = (str(path) if path else None, only)
        values = self.values(**changes)
        self.assertEqual(toolcheck.lookup('autopilot', toolcheck.Host(**values)), want)
        self.assertEqual(find_cli.lookup('autopilot', find_cli.Host(**values)), want)

    def test_one_table_of_cases_gives_the_same_path_in_both_lookups(self):
        safe = fake_cli(self.bin, name='autopilot')
        marker_cli(self.repo / 'tools/autopilot', self.tmp / 'm1')
        marker_cli(self.work / 'bin/autopilot', self.tmp / 'm2')
        marker_cli(self.work / 'autopilot', self.tmp / 'm3')
        only_here = self.folder('lonely')
        marker_cli(self.repo / 'only/autopilot', self.tmp / 'm4')
        windows = {**WINDOWS_HOST, 'folders': [self.other]}
        cwd_file = self.work / 'autopilot.cmd'
        cwd_file.write_bytes(b'@echo off\r\n')
        table = [
            ('an absolute PATH folder', {'folders': [self.other, self.bin]}, (safe, False)),
            ('no program', {'folders': [self.other, only_here]}, (None, False)),
            ('a relative entry', {'folders': ['bin', self.other]}, (None, True)),
            ('a relative entry with a safe folder after it',
             {'folders': ['bin', self.bin]}, (safe, False)),
            ('the dot entry', {'folders': ['.', self.other]}, (None, True)),
            ('an empty entry', {'folders': ['', self.other]}, (None, False)),
            ('a PATH folder in the repository', {'folders': [self.repo / 'tools']}, (None, True)),
            ('a repository folder first, a safe folder second',
             {'folders': [self.repo / 'tools', self.bin]}, (safe, False)),
            ('the current folder on Windows', windows, (None, True)),
            ('a command only in the repository, not on PATH',
             {'folders': [self.other]}, (None, False)),
            ('no repository: the current folder is off limits',
             {'folders': ['bin', self.other], 'repo': None}, (None, True)),
        ]
        for name, changes, expected in table:
            with self.subTest(case=name):
                self.assert_agree(expected, **changes)

    def test_a_file_that_links_into_the_repository_never_starts(self):
        target = marker_cli(self.repo / 'real/autopilot', self.tmp / 'marker')
        self.link(self.other / 'autopilot', target)
        self.assert_agree((None, True), folders=[self.other, self.bin])

    def test_a_folder_that_links_into_the_repository_never_starts(self):
        marker_cli(self.repo / 'tools/autopilot', self.tmp / 'marker')
        linked = self.link(self.tmp / 'system/linked', self.repo / 'tools')
        self.assert_agree((None, True), folders=[linked])


class InstallFolders(TreeCase):
    """The folders that the install scripts use come after the PATH folders."""

    def host(self, **changes):
        values = {'system': 'linux', 'folders': [str(self.other)], 'env': {},
                  'home': str(self.home), 'cwd': str(self.work), 'repo': str(self.repo)}
        values.update(changes)
        return find_cli.Host(**values)

    def test_the_script_folder_of_posix_is_searched_after_path(self):
        script = fake_cli(self.home / '.local/bin', name='autopilot')
        self.assertEqual(find_cli.lookup('autopilot', self.host()), (str(script), False))
        first = fake_cli(self.bin, name='autopilot')
        self.assertEqual(find_cli.lookup('autopilot', self.host(folders=[str(self.bin)])),
                         (str(first), False))

    def test_the_script_folder_of_windows_is_searched(self):
        local = self.folder('users/me/AppData/Local')
        program = local / 'Programs/autopilot/autopilot.cmd'
        program.parent.mkdir(parents=True)
        program.write_bytes(b'@echo off\r\n')
        host = self.host(system='win32', pathext=('.cmd',), env={'LOCALAPPDATA': str(local)})
        self.assertEqual(find_cli.lookup('autopilot', host), (str(program), False))
        self.assertEqual(find_cli.lookup('autopilot', self.host(system='win32', pathext=('.cmd',))),
                         (None, False))

    def test_an_install_folder_in_the_repository_never_starts(self):
        home = self.folder('repo/me')
        marker_cli(home / '.local/bin/autopilot', self.tmp / 'marker')
        self.assertEqual(find_cli.lookup('autopilot', self.host(home=str(home))), (None, True))


class VersionRange(unittest.TestCase):
    def test_a_version_is_below_inside_or_above_the_range(self):
        clauses = find_cli.parse_range(RANGE)
        for version, state in (((0, 9, 9), 'below'), ((1, 0, 0), 'below'), ((1, 0, 9), 'below'),
                               ((1, 1, 0), 'inside'), ((1, 99, 3), 'inside'),
                               ((2, 0, 0), 'above'), ((10, 0, 0), 'above')):
            with self.subTest(version=version):
                self.assertEqual(find_cli.state_of(version, clauses), state)

    def test_a_range_that_does_not_parse_is_refused(self):
        for text in ('', '1.0.0', '>=x', '>=1.0.0,', '~=1.0', '>=1.0.0 <2'):
            with self.subTest(text=text):
                self.assertIsNone(find_cli.parse_range(text))

    def test_a_bad_range_file_is_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix='ap-find-'))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        for name, text in (('none.json', None), ('bad.json', '{'), ('list.json', '[]'),
                           ('type.json', '{"cli": 1}'), ('text.json', '{"cli": "x"}')):
            with self.subTest(name=name):
                path = tmp / name
                if text is not None:
                    path.write_text(text, encoding='utf-8')
                with self.assertRaises(ValueError):
                    find_cli.read_range(str(path))

    def test_the_version_line_is_read(self):
        self.assertEqual(find_cli.parse_version('autopilot 1.2.3\n'), (1, 2, 3))
        self.assertEqual(find_cli.parse_version('warning\nautopilot 10.0.1\r\n'), (10, 0, 1))
        for text in ('', 'autopilot unknown\n', 'autopilot\n', 'tool 1.2.3\n', 'autopilot 1.2\n'):
            with self.subTest(text=text):
                self.assertIsNone(find_cli.parse_version(text))


class Commands(TreeCase):
    """The finder as a process, and `check` with a fake CLI."""

    def setUp(self):
        super().setUp()
        for folder in base_folders():
            if any(os.path.isfile(os.path.join(folder, n)) for n in ('autopilot', 'autopilot.cmd',
                                                                      'autopilot.exe')):
                self.skipTest(f'a real autopilot is in {folder}')
        self.record = str(self.tmp / 'record')

    def env(self, folders):
        env = {k: v for k, v in os.environ.items() if k.upper() != 'PATH'}
        env['PATH'] = os.pathsep.join([str(f) for f in folders] + base_folders())
        env['LOCALAPPDATA'] = str(self.tmp / 'local')
        env['HOME'] = env['USERPROFILE'] = str(self.home)
        return env

    def finder(self, *args, folders=(), cwd=None, stdin=''):
        return subprocess.run(
            [sys.executable, str(FINDER), *args], cwd=str(cwd or self.work), env=self.env(folders),
            input=stdin, capture_output=True, text=True, timeout=60)

    def assert_silent(self, done, code=0):
        self.assertEqual((done.returncode, done.stdout, done.stderr), (code, '', ''))

    def test_where_prints_the_path_of_a_cli_inside_the_range(self):
        cli = fake_cli(self.bin)
        done = self.finder('where', folders=[self.bin])
        self.assertEqual((done.returncode, same_case(done.stdout.strip()), done.stderr),
                         (0, same_case(cli), ''))

    def test_where_without_a_cli_gives_the_install_message(self):
        done = self.finder('where', folders=[self.other])
        self.assertEqual((done.returncode, done.stdout), (3, ''))
        for text in (REPO_URL, RANGE, 'install'):
            self.assertIn(text, done.stderr)
        self.assertIn('brew install --cask autopilot' if sys.platform == 'darwin'
                      else 'scripts/install', done.stderr)

    def test_the_install_message_names_the_commands_of_each_system(self):
        brew = find_cli.install_message('darwin', RANGE)
        script = find_cli.install_message('linux', RANGE)
        windows = find_cli.install_message('win32', RANGE)
        self.assertIn('brew tap svtlv/autopilot https://github.com/svtlv/autopilot.git', brew)
        self.assertIn('brew install --cask autopilot', brew)
        self.assertIn('curl -fsSL https://raw.githubusercontent.com/svtlv/autopilot/master/'
                      'scripts/install.sh | sh', script)
        self.assertNotIn('brew', script)
        self.assertIn('irm https://raw.githubusercontent.com/svtlv/autopilot/master/scripts/'
                      'install-windows.ps1 | iex', windows)
        for text in (brew, script, windows):
            self.assertIn(REPO_URL, text)

    def test_where_with_a_cli_below_the_range_gives_the_upgrade_message(self):
        fake_cli(self.bin, version='autopilot 0.9.2')
        done = self.finder('where', folders=[self.bin])
        self.assertEqual((done.returncode, done.stdout), (4, ''))
        for text in ('0.9.2', RANGE, 'Upgrade the CLI'):
            self.assertIn(text, done.stderr)

    def test_where_with_cli_1_0_0_gives_the_upgrade_message_like_0_9_2(self):
        fake_cli(self.bin, version='autopilot 1.0.0')
        old = self.finder('where', folders=[self.bin])
        self.assertEqual((old.returncode, old.stdout), (4, ''))
        for text in ('1.0.0', RANGE, 'Upgrade the CLI'):
            self.assertIn(text, old.stderr)

    def test_where_with_a_cli_inside_the_range_prints_its_path(self):
        for version in (*OLDER, '1.2.3'):
            with self.subTest(version=version):
                fake = fake_cli(self.bin, version=f'autopilot {version}')
                done = self.finder('where', folders=[self.bin])
                self.assertEqual(done.returncode, 0)
                self.assertEqual(same_case(Path(done.stdout.strip()).name),
                                 same_case(Path(fake).name))

    def test_where_with_a_cli_above_the_range_says_to_update_the_plugin(self):
        fake_cli(self.bin, version='autopilot 2.0.0')
        done = self.finder('where', folders=[self.bin])
        self.assertEqual((done.returncode, done.stdout), (5, ''))
        for text in ('2.0.0', RANGE, 'the plugin needs a newer version: update the plugin'):
            self.assertIn(text, done.stderr)

    def test_where_with_a_version_line_that_does_not_parse(self):
        for line in ('autopilot unknown', 'hello'):
            with self.subTest(line=line):
                fake_cli(self.bin, version=line)
                done = self.finder('where', folders=[self.bin])
                self.assertEqual((done.returncode, done.stdout), (6, ''))
                self.assertIn('the CLI does not answer `--version`', done.stderr)

    def test_where_with_a_cli_that_exits_with_an_error(self):
        fake_cli(self.bin, version_exit=1)
        done = self.finder('where', folders=[self.bin])
        self.assertEqual((done.returncode, done.stdout), (6, ''))
        self.assertIn('the CLI does not answer `--version`', done.stderr)

    def test_a_cli_that_hangs_ends_with_the_whole_process_tree(self):
        fake_cli(self.bin, hang=True)
        host = find_cli.Host(system=sys.platform, folders=[str(self.bin)] + base_folders(),
                             env=dict(os.environ), home=str(self.home), cwd=str(self.work))
        start = time.monotonic()
        with mock.patch.object(find_cli, 'VERSION_TIMEOUT_S', 1):
            code, path, message = find_cli.check(host)
        self.assertEqual((code, path), (6, None))
        self.assertIn('the CLI does not answer `--version`', message)
        self.assertLess(time.monotonic() - start, 10)

    def test_run_gives_the_exit_code_the_streams_and_the_input_of_the_cli(self):
        fake_cli(self.bin, exit_code=7, record=self.record)
        done = self.finder('run', 'hook', 'stop', folders=[self.bin], stdin='{"hook": 1}\n')
        self.assertEqual(done.returncode, 7)
        self.assertIn('out line', done.stdout)
        self.assertIn('err line', done.stderr)
        self.assertEqual(Path(self.record + '.args').read_text().split(), ['hook', 'stop'])
        self.assertIn('{"hook": 1}', Path(self.record + '.stdin').read_text())

    def test_run_fails_open_without_a_cli_outside_the_range_or_when_the_check_fails(self):
        self.assert_silent(self.finder('run', 'hook', 'stop', folders=[self.other]))
        for name, version in (('below', 'autopilot 0.1.0'), ('above', 'autopilot 3.0.0'),
                              ('no parse', 'hello')):
            with self.subTest(name=name):
                fake_cli(self.bin, version=version, record=self.record)
                self.assert_silent(self.finder('run', 'hook', 'stop', folders=[self.bin]))
                self.assertFalse(Path(self.record + '.args').exists())
        fake_cli(self.bin, version_exit=3, record=self.record)
        self.assert_silent(self.finder('run', 'hook', 'stop', folders=[self.bin]))
        self.assertFalse(Path(self.record + '.args').exists())

    @unittest.skipUnless(POSIX, 'Windows does not remove the current folder of a process')
    def test_where_runs_from_a_deleted_current_folder(self):
        cli = fake_cli(self.bin)
        gone = self.folder('gone')
        env = self.env([self.bin])
        code = ('import os, subprocess, sys; os.chdir(sys.argv[1]); os.rmdir(sys.argv[1]); '
                'sys.exit(subprocess.call([sys.executable, sys.argv[2], "where"]))')
        done = subprocess.run([sys.executable, '-c', code, str(gone), str(FINDER)], env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, same_case(done.stdout.strip()), done.stderr),
                         (0, same_case(cli), ''))

    def test_the_run_of_version_has_no_path_folder_that_the_lookup_skips(self):
        host = find_cli.Host(system='linux', folders=[str(self.bin), str(self.repo / 'tools'), 'rel'],
                             env={'PATH': 'x', 'KEEP': '1'}, home=str(self.home),
                             cwd=str(self.work), repo=str(self.repo))
        env = find_cli.child_env(host)
        self.assertEqual(env['PATH'], str(self.bin))
        self.assertEqual(env['KEEP'], '1')

    def test_a_usage_error_gives_exit_2(self):
        for args in ((), ('wrong',), ('where', 'extra')):
            with self.subTest(args=args):
                done = self.finder(*args, folders=[self.bin])
                self.assertEqual((done.returncode, done.stdout), (2, ''))
                self.assertIn('usage', done.stderr)

    def test_a_file_of_the_checkout_never_runs(self):
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True, capture_output=True)
        sub = self.folder('repo/sub')
        markers = []
        for where in ('tools', 'sub/tools', 'sub', 'other-tools'):
            marker = self.tmp / f'marker-{len(markers)}'
            markers.append(marker)
            marker_cli(self.repo / where / NAME, marker)
        folders = [self.repo / 'tools', 'tools', '', '.', '../other-tools', self.repo / 'sub']
        for command in (('where',), ('run', 'hook', 'stop')):
            with self.subTest(command=command):
                done = self.finder(*command, folders=folders, cwd=sub)
                self.assertEqual(done.returncode, 3 if command[0] == 'where' else 0)
                self.assertEqual(done.stdout, '')
                for marker in markers:
                    self.assertFalse(marker.exists(), marker)
                if command[0] == 'where':
                    self.assertIn('install', done.stderr)
                    self.assertNotIn(str(self.repo), done.stderr)
                    self.assertNotIn(str(ROOT), done.stderr)
                else:
                    self.assertEqual(done.stderr, '')

    def test_no_message_holds_a_path_of_the_checkout(self):
        for version in ('autopilot 0.9.0', 'autopilot 2.0.0', 'hello'):
            fake_cli(self.bin, version=version)
            done = self.finder('where', folders=[self.bin])
            self.assertNotEqual(done.returncode, 0)
            self.assertNotIn(str(ROOT), done.stderr)
            self.assertNotIn(str(self.repo), done.stderr)
        for system in ('darwin', 'linux', 'win32'):
            for text in (find_cli.install_message(system, RANGE),
                         find_cli.upgrade_message(system, '0.9.0', RANGE),
                         find_cli.plugin_message('2.0.0', RANGE)):
                self.assertNotIn(str(ROOT), text)

    @unittest.skipUnless(POSIX, 'a folder that the PATH of Windows ignores')
    def test_a_cli_in_the_install_folder_is_found_when_path_has_none(self):
        cli = fake_cli(self.home / '.local/bin', name='autopilot')
        done = self.finder('where', folders=[self.other])
        self.assertEqual((done.returncode, same_case(done.stdout.strip())),
                         (0, same_case(cli)))

    def test_the_cli_of_the_checkout_is_inside_the_range_of_the_file(self):
        done = subprocess.run([sys.executable, str(ROOT / 'cli/autopilot.py'), '--version'],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        version = find_cli.parse_version(done.stdout)
        self.assertIsNotNone(version, done.stdout)
        _, clauses = find_cli.read_range(str(RANGE_FILE))
        self.assertEqual(find_cli.state_of(version, clauses), 'inside')

class PluginIdentity(TreeCase):
    """`find_cli.py plugin`: the version and the marketplace of the folder that loaded the finder."""

    def plugin(self, folder, version='2.3.4', manifest='.claude-plugin', text=None):
        """A copy of the finder in the plugin folder `folder`, with a manifest."""
        root = self.folder(folder)
        (root / 'scripts').mkdir(exist_ok=True)
        (root / 'skills/autopilot').mkdir(parents=True, exist_ok=True)
        for source in (FINDER, RANGE_FILE):
            shutil.copyfile(source, root / 'scripts' / source.name)
        (root / manifest).mkdir(exist_ok=True)
        (root / manifest / 'plugin.json').write_text(
            text or f'{{"version": "{version}"}}', encoding='utf-8')
        return root

    def finder(self, root, *args, path=None):
        """Run the finder of root as a skill does: from the skill folder, with `../..`."""
        script = os.path.join(str(root), 'skills', 'autopilot', '..', '..', 'scripts', 'find_cli.py')
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                   PATH=path or str(self.other), LOCALAPPDATA=str(self.tmp / 'local'))
        return subprocess.run([sys.executable, script, *args], cwd=str(self.work), env=env,
                              capture_output=True, text=True, timeout=60)

    def assert_options(self, done, options):
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, f'{options}\n', ''))

    def test_a_cache_path_gives_the_version_and_the_marketplace(self):
        for manifest in ('.claude-plugin', '.codex-plugin'):
            with self.subTest(manifest=manifest):
                root = self.plugin(f'{manifest[1:]}/plugins/cache/svtlv-cc-stuff/autopilot/2.3.4',
                                   manifest=manifest)
                self.assert_options(
                    self.finder(root, 'plugin'),
                    '--plugin-version 2.3.4 --plugin-marketplace svtlv-cc-stuff')

    def test_a_checkout_path_gives_the_version_only(self):
        for folder in ('src/plugin', 'plugins/cache/autopilot/2.3.4',
                       'plugins/cache/-x/autopilot/2.3.4', 'plugins/cache/m/other/2.3.4'):
            with self.subTest(folder=folder):
                self.assert_options(self.finder(self.plugin(folder), 'plugin'),
                                    '--plugin-version 2.3.4')

    def test_the_loaded_path_names_the_marketplace_and_not_the_real_path(self):
        root = self.plugin('src/plugin')
        link = self.folder('plugins/cache/m/autopilot') / '2.3.4'
        self.link(link, root)
        self.assert_options(self.finder(link, 'plugin'),
                            '--plugin-version 2.3.4 --plugin-marketplace m')

    def test_a_bad_manifest_gives_no_option(self):
        for text in ('{', '[]', '{}', '{"version": 2}', '{"version": "2.3"}',
                     '{"version": "2.3.4 --x"}'):
            with self.subTest(text=text):
                root = self.plugin('plugins/cache/m/autopilot/1', text=text)
                done = self.finder(root, 'plugin')
                self.assertEqual((done.returncode, done.stdout), (7, ''))
                self.assertIn('cannot read the version', done.stderr)

    def test_an_argument_after_plugin_is_a_usage_error(self):
        done = self.finder(self.plugin('src/plugin'), 'plugin', 'extra')
        self.assertEqual((done.returncode, done.stdout), (2, ''))
        self.assertIn('usage', done.stderr)

    def test_the_commands_equal_those_of_the_driver(self):
        self.assertEqual(find_cli.PLUGIN_COMMANDS, updates.PLUGIN_COMMANDS)
        self.assertEqual(find_cli.MARKETPLACE_RE.pattern, updates.MARKETPLACE_RE.pattern)
        for host in updates.PLUGIN_COMMANDS:
            for market in find_cli.MARKETPLACES:
                self.assertEqual(find_cli.plugin_commands(host, market),
                                 updates.plugin_commands(host, market))

    def test_the_message_names_the_commands_of_the_known_marketplace_only(self):
        message = find_cli.plugin_message('2.0.0', RANGE, 'svtlv-cc-stuff')
        for host in updates.PLUGIN_COMMANDS:
            for command in updates.plugin_commands(host, 'svtlv-cc-stuff'):
                self.assertIn(f'  {command}\n', message)
        self.assertIn('codex plugin add autopilot@svtlv-cc-stuff', message)
        self.assertNotIn('svtlv-autopilot', message)

    def test_the_message_with_no_marketplace_names_both_marketplaces(self):
        message = find_cli.plugin_message('2.0.0', RANGE)
        for market in ('svtlv-autopilot', 'svtlv-cc-stuff'):
            for host in updates.PLUGIN_COMMANDS:
                for command in updates.plugin_commands(host, market):
                    self.assertIn(f'  {command}\n', message)

    @unittest.skipUnless(POSIX, 'the fake CLI of a narrow PATH is a shell script')
    def test_where_of_an_installed_copy_names_its_marketplace(self):
        root = self.plugin('plugins/cache/my-market/autopilot/2.3.4')
        fake_cli(self.bin, version='autopilot 99.0.0')
        done = self.finder(root, 'where', path=os.pathsep.join([str(self.bin), *base_folders()]))
        self.assertEqual((done.returncode, done.stdout), (5, ''))
        self.assertIn('codex plugin add autopilot@my-market', done.stderr)
        self.assertNotIn('svtlv-cc-stuff', done.stderr)


SKILLS = ROOT / 'plugin/skills'
# The accepted versions that have no command of 1.3.0.
OLDER = ('1.1.0', '1.2.0')
INSTRUCTION = re.compile(r'\bflow\s+(?:pause|resume|cleanup|rebuild)\b|--take-over\b')
CHECK = (re.compile(r'\bAP\s+--version\b'), re.compile(r'\b1\.3\.0\b'))
# The version that a rule names: "1.3.0 or newer", "older than 1.3.0", "CLI 1.3.0".
GATE = re.compile(r'(\d+\.\d+\.\d+)\s+or\s+newer|older\s+than\s+(\d+\.\d+\.\d+)'
                  r'|CLI\s+(?:of\s+)?(\d+\.\d+\.\d+)')
OLDER_BRANCH = re.compile(r'\bolder\b|\bElse\b')

REFERENCE = 'driver.md is the command reference: it says what the commands of this release do'
DRIVER_SECTIONS = {
    'Commands': ('flow pause', 'flow resume', 'flow cleanup', 'flow rebuild', '--take-over'),
    'The Retry Limits': ('flow resume',),
    'Children That Outlive a Kill': ('flow pause', 'flow cleanup'),
    'The Watchdog': ('flow cleanup',),
    'The Conductor': ('flow rebuild', 'flow cleanup'),
    'The Story Stages': ('flow pause', 'flow resume'),
    'The SIMPLE Stages': ('flow cleanup',),
    'Pause and Resume a Flow': ('flow pause', 'flow resume'),
    'The Pause': ('flow resume',),
    'The Resume': ('flow resume',),
    'The Final Pull Request': ('flow pause', 'flow resume'),
    'Take Over an Epic': ('flow rebuild', '--take-over', 'flow resume', 'flow cleanup'),
    'The Done State': ('flow cleanup',),
    'How an ended flow opens again': ('flow resume',),
    'Clean-up of Merged Work': ('flow cleanup',),
    'The Clean-up of a Whole Flow': ('flow pause', 'flow cleanup'),
    'The Clean-up in the Report': ('flow resume', 'flow cleanup'),
    'The Later Merge': ('flow resume', 'flow cleanup'),
    'The Creation Records': ('flow resume', 'flow rebuild'),
    'The Decision Model': ('flow resume',),
    'The Report Model': ('flow pause', 'flow resume'),
    'Change Requests': ('flow pause', 'flow resume'),
    'The Clean-up of a Side Worktree': ('flow cleanup',),
    'Code Layout': ('flow pause', 'flow resume', 'flow cleanup', 'flow rebuild'),
}
# Text that is no instruction: (file, section) to each command and its reason.
EXCEPTIONS = {
    **{('autopilot/references/driver.md', section): dict.fromkeys(commands, REFERENCE)
       for section, commands in DRIVER_SECTIONS.items()},
    ('autopilot/references/control.md', 'The Watchdog'): {
        'flow cleanup': 'a diagram of what the watchdog does itself'},
    ('autopilot/references/recovery.md', 'A CLI Older Than 1.3.0'): {
        'flow rebuild': 'says what the command of an older CLI does not do'},
    ('autopilot/references/report.md', 'The JSON Form'): {
        'flow resume': 'quotes the action that a driver of 1.3.0 writes'},
    ('autopilot/references/response-times.md', 'Response Times'): {
        'flow resume': 'says what the driver does with the times of a question'},
    ('autopilot-run/SKILL.md', 'Where the Run Works'): {
        'flow cleanup': 'the run of one plan: each accepted CLI cleans a SIMPLE flow'},
}


def sections(text):
    """[(title, body)] of a Markdown text. A `#` line inside a code block is no heading."""
    found, fence = [('', [])], None
    for line in text.split('\n'):
        mark = re.match(r'\s*(`{3,}|~{3,})', line)
        heading = re.match(r'#{1,6}\s+(.*)', line)
        if mark and fence is None:
            fence = mark.group(1)
        elif mark and mark.group(1).startswith(fence):
            fence = None
        elif heading and fence is None:
            found.append((heading.group(1).strip(), []))
        found[-1][1].append(line)
    return [(title, '\n'.join(lines)) for title, lines in found]


def instructions(body):
    """[(command, offset)] for each command of 1.3.0, in order, also over a line break."""
    return [(' '.join(m.group().split()), m.start()) for m in INSTRUCTION.finditer(body)]


def is_checked(body, offset):
    """True when `AP --version` and `1.3.0` both stand before the offset."""
    return all(pattern.search(body, 0, offset) for pattern in CHECK)


def documents():
    return [(path.relative_to(SKILLS).as_posix(), path.read_text(encoding='utf-8'))
            for path in sorted(SKILLS.rglob('*.md'))]


def instruction_sections():
    """[(file, title, body, [(command, offset)])] without the text of the exception table."""
    found = []
    for name, text in documents():
        for title, body in sections(text):
            excepted = EXCEPTIONS.get((name, title), {})
            left = [(c, o) for c, o in instructions(body) if c not in excepted]
            if left:
                found.append((name, title, body, left))
    return found


def check_version_rule(test, place, body, older):
    """Each version gate of the section is above each older version, and it has a way to upgrade."""
    gates = [next(filter(None, m.groups())) for m in GATE.finditer(body)]
    for version in older:
        with test.subTest(file=place[0], section=place[1], version=version):
            test.assertTrue(gates)
            parsed = find_cli.parse_version(f'autopilot {version}')
            for gate in gates:
                clauses = find_cli.parse_range(f'>={gate}')
                test.assertEqual(find_cli.state_of(parsed, clauses), 'below', gate)
            test.assertRegex(body, OLDER_BRANCH, 'no words for an older CLI')
            test.assertIn('install.md', body, 'no upgrade step')


class OlderCli(unittest.TestCase):
    """The documents with a CLI that the finder accepts and that is older than 1.3.0."""

    def test_each_instruction_has_its_version_check_before_it(self):
        found = instruction_sections()
        self.assertTrue(found)
        late = [f'{name} | {title} | {command}' for name, title, body, commands in found
                for command, offset in commands if not is_checked(body, offset)]
        self.assertEqual(late, [], 'put `AP --version` and 1.3.0 before the command')

    def test_each_version_rule_covers_the_older_accepted_versions(self):
        for name, title, body, _ in instruction_sections():
            check_version_rule(self, (name, title), body, OLDER)

    def test_each_exception_entry_is_used(self):
        used = {(name, title, command) for name, text in documents()
                for title, body in sections(text) for command, _ in instructions(body)}
        entries = {(*place, command) for place, commands in EXCEPTIONS.items()
                   for command in commands}
        self.assertEqual(sorted(entries - used), [])

    def test_recovery_keeps_the_manual_rebuild_of_an_older_cli(self):
        text = (SKILLS / 'autopilot/references/recovery.md').read_text(encoding='utf-8')
        body = ' '.join(dict(sections(text))['A CLI Older Than 1.3.0'].split())
        for step in ('install.md', 'design merge', 'AP run --plan <plan> --flow <flow> --step <id>',
                     'design step <id> --state failed', '--state queued', 'design worktree <id>'):
            self.assertIn(step, body)

    def test_no_text_gives_an_epic_clean_up_command_to_an_older_cli(self):
        checked = older = 0
        for name, title, body, commands in instruction_sections():
            if 'flow cleanup' not in dict(commands):
                continue
            # One paragraph, one list or one table row.
            blocks = [part for block in body.split('\n\n') for part in
                      (block.split('\n') if block.lstrip().startswith('|') else [block])]
            for block in blocks:
                if not re.search(r'\bolder\b', block):
                    continue
                for sentence in re.split(r'(?<=\.)\s+', ' '.join(block.split())):
                    if not re.search(r'\bflow cleanup\b', sentence):
                        continue
                    with self.subTest(file=name, section=title, sentence=sentence):
                        checked += 1
                        self.assertRegex(sentence, r'SIMPLE|1\.3\.0 or newer')
                        if re.search(r'\bolder\b', sentence):
                            older += 1
                            self.assertNotRegex(sentence, r'(?i)\bepic\b')
        self.assertTrue(checked and older, 'the test found no sentence to check')

    def test_the_reader_finds_a_late_check_a_wrapped_command_and_a_bare_one(self):
        def late(body):
            return [c for c, o in instructions(body) if not is_checked(body, o)]

        check = 'Run `AP --version`. With CLI 1.3.0 or newer, '
        self.assertEqual(late(check + 'run `AP flow resume`.'), [])
        self.assertEqual(late('Run `AP flow resume`. Then ' + check), ['flow resume'])
        self.assertEqual(late('Run `AP flow\n  cleanup --flow F`.'), ['flow cleanup'])
        self.assertEqual(late('Use `flow resume` first.'), ['flow resume'])
        self.assertEqual(late('Add `--take-over`.'), ['--take-over'])
        # A check in the section before does not count. A `#` line in a code block is no heading.
        text = f'## One\n{check}go.\n## Two\n```\n# flow pause\n```\n'
        self.assertEqual([(title, late(body)) for title, body in sections(text) if late(body)],
                         [('Two', ['flow pause'])])


# What came with 1.4.0: the command `AP status`, the plugin options of `doctor`, the options `--text`
# and `--group` of `AP report`, and the option `--group` of `AP mark-reported`. The second form of each
# command is a row of a command table.
STATUS = re.compile(r'\bAP\s+status\b|(?<!flow )`status\s+\[?--flow\b'
                    r'|--plugin-(?:version|host|marketplace)\b')
REPORT = re.compile(r'(?:\bAP\s+|`)(?:report\b(?:(?!\bAP\b)[^`])*?--(?:text|group)'
                    r'|mark-reported\b(?:(?!\bAP\b)[^`])*?--group)\b')
CHECK_14 = (CHECK[0], re.compile(r'\b1\.4\.0\b'))
OLDER_14 = (*OLDER, '1.3.0')
STATUS_EXCEPTIONS = {('autopilot/references/driver.md', 'Commands'): REFERENCE}
REPORT_EXCEPTIONS = {('autopilot/references/driver.md', 'Commands'): REFERENCE}


def late_uses(use, body):
    """The offsets of the instructions that match `use` with no version check before them."""
    return [m.start() for m in use.finditer(body)
            if not all(pattern.search(body, 0, m.start()) for pattern in CHECK_14)]


def use_sections(use):
    """{(file, title): body} of each section with an instruction that matches `use`."""
    return {(name, title): body for name, text in documents()
            for title, body in sections(text) if use.search(body)}


class OlderThan14:
    """What came with 1.4.0, with a CLI that the finder accepts and that is older.

    use: the pattern of an instruction; exceptions: its sections with no instruction; places: sections
    that must have one; good and bad: texts for the test of the reader, after a version check and
    without one."""

    def instructions(self):
        found = {place: body for place, body in use_sections(self.use).items()
                 if place not in self.exceptions}
        for place in self.places:
            self.assertIn(place, found)
        return found.items()

    def test_each_instruction_has_its_version_check_before_it(self):
        late = [' | '.join(place) for place, body in self.instructions() if late_uses(self.use, body)]
        self.assertEqual(late, [], 'put `AP --version` and 1.4.0 before the command')

    def test_each_version_rule_covers_the_older_accepted_versions(self):
        for place, body in self.instructions():
            check_version_rule(self, place, body, OLDER_14)

    def test_each_exception_entry_is_used(self):
        self.assertEqual(sorted(set(self.exceptions) - set(use_sections(self.use))), [])

    def test_the_reader_finds_a_late_check(self):
        check = 'Run `AP --version`. With CLI 1.4.0 or newer, '
        for text in self.bad:
            with self.subTest(text=text):
                self.assertEqual(late_uses(self.use, check + text), [])
                self.assertTrue(late_uses(self.use, f'{text} Then {check}'))
        for text in self.good:
            with self.subTest(text=text):
                self.assertFalse(late_uses(self.use, text))


class OlderCliStatus(OlderThan14, unittest.TestCase):
    """The command `status` and the plugin options of `doctor`."""
    use, exceptions = STATUS, STATUS_EXCEPTIONS
    places = (('autopilot/references/monitoring.md', 'The Status of All Stories'),
              ('autopilot/references/preflight.md', 'Run the Check'),
              ('autopilot/references/preflight.md', 'The Skip Command'),
              ('autopilot-setup/SKILL.md', 'Stage 1 — Check'))
    bad = ('run `AP status`.', 'run `AP\n  status --flow F`.', '| `status [--flow ID]` | the status |',
           'run `AP doctor --plugin-version x`.', 'run `AP doctor --plugin-host x`.',
           'run `AP doctor --plugin-marketplace x`.')
    good = ('Run `AP flow status --flow F`.', 'Run `claude --plugin-dir ./plugin`.')


class OlderCliReport(OlderThan14, unittest.TestCase):
    """The options `--text` and `--group` of the command `report`, and `--group` of `mark-reported`.
    The JSON form of the report and the mark of one flow are older."""
    use, exceptions = REPORT, REPORT_EXCEPTIONS
    places = (('autopilot/references/report.md', 'The Final Report'),)
    bad = ('run `AP report --flow F --text`.', 'run `AP report --flow F\n  --group`.',
           '| `report [SESSION] [--flow ID] [--text \\| --group]` | the report |',
           'run `AP mark-reported --flow F --group`.', 'run `AP mark-reported --flow F\n  --group`.')
    good = ('Run `AP report --flow F`.', 'Run `AP report --flow F`, then `AP log S --text T`.',
            '```\nAP report --flow F\nAP log S --text T\n```', 'Run `AP mark-reported --flow F`.',
            'Run `AP mark-reported --flow F`. The option `--group` is for more flows.')

    def test_one_section_gives_the_command(self):
        """The other documents link to it, so the check of the version is in one place."""
        self.assertEqual([place for place, _ in self.instructions()], list(self.places))

    def test_a_report_and_its_mark_have_the_same_flows(self):
        """A group report with the mark of one flow would give each other report a second time."""
        body = section_of(*self.places[0])
        for report, mark in (('--text', ''), ('--group', ' --group')):
            self.assertIn(f'| `AP report --flow <flow> {report}` | '
                          f'`AP mark-reported --flow <flow>{mark}` |', body)


def section_of(name, title):
    """The body of one section of a document, with each run of spaces and line breaks as one."""
    body = dict(sections((SKILLS / name).read_text(encoding='utf-8')))[title]
    return ' '.join(body.split())


PREFLIGHT = 'autopilot/references/preflight.md'
INSTALL_DOC = 'autopilot-setup/references/install.md'
PLUGIN_FLAGS = ('--plugin-version', '--plugin-host', '--plugin-marketplace')


class UpdateOffer(unittest.TestCase):
    """The text that tells a skill how to offer and run an update of the CLI and of the plugin."""

    def assert_all(self, body, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertIn(text, body)

    def test_each_skill_permits_the_plugin_command_of_the_finder(self):
        for path in sorted(SKILLS.glob('*/SKILL.md')):
            with self.subTest(skill=path.parent.name):
                body = ' '.join(path.read_text(encoding='utf-8').split())
                self.assert_all(body, '<skill-dir>/../../scripts/find_cli.py plugin',
                                '`where` stays the only CLI lookup')

    def test_the_update_section_has_the_cli_step_of_each_via(self):
        for place in ((PREFLIGHT, 'The Upgrade Steps'),
                      (INSTALL_DOC, 'Updates of Autopilot and Its Plugin')):
            with self.subTest(file=place[0]):
                self.assert_all(section_of(*place), '| `brew` | Check the version of the cask',
                                '| `script` | Run the installer of the system again',
                                '| null')

    def test_an_install_script_gets_the_accepted_version(self):
        body = section_of(INSTALL_DOC, 'Updates of Autopilot and Its Plugin')
        self.assert_all(body, 'install.sh | AUTOPILOT_VERSION=<latest> sh',
                        "$env:AUTOPILOT_VERSION='<latest>'; irm")
        # the pin must not stay in the session: a later installer run would read it
        self.assert_all(body, '$oldPin = $env:AUTOPILOT_VERSION',
                        'finally { $env:AUTOPILOT_VERSION = $oldPin }')
        self.assert_all(section_of(PREFLIGHT, 'The Upgrade Steps'),
                        'the accepted `latest` as `AUTOPILOT_VERSION`')

    def test_brew_checks_the_version_of_the_cask_before_the_upgrade(self):
        body = section_of(INSTALL_DOC, 'Updates of Autopilot and Its Plugin')
        check = body.index('brew update && brew info --cask autopilot')
        upgrade = body.index('HOMEBREW_NO_AUTO_UPDATE=1 brew upgrade --cask autopilot')
        self.assertLess(check, upgrade)
        self.assert_all(body[upgrade:], 'When the major number differs, do not upgrade yet',
                        '"A New Major Version"')

    def test_a_skip_that_is_not_saved_is_told(self):
        self.assert_all(section_of(PREFLIGHT, 'The Skip Command'), '`updates_skip_error`',
                        'the skip is not saved')

    def test_the_update_section_has_the_plugin_commands_of_each_host(self):
        body = section_of(PREFLIGHT, 'The Upgrade Steps')
        for host in updates.PLUGIN_COMMANDS:
            self.assert_all(body, *(f'`{c.format("<M>")}`' for c in updates.PLUGIN_COMMANDS[host]))

    def test_the_install_document_has_the_commands_of_both_marketplaces(self):
        body = section_of(INSTALL_DOC, 'Updates of Autopilot and Its Plugin')
        for market in find_cli.MARKETPLACES:
            for host in updates.PLUGIN_COMMANDS:
                self.assert_all(body, *(f'`{c}`' for c in updates.plugin_commands(host, market)))

    def test_a_running_session_makes_continue_the_recommendation(self):
        self.assert_all(section_of(PREFLIGHT, 'An Update'),
                        'Recommend **Continue** instead when `active_sessions_all` is not empty',
                        'with an older CLI: `active_sessions`')

    def test_a_new_major_version_of_the_cli_needs_the_plugin_and_a_new_session(self):
        self.assert_all(section_of(PREFLIGHT, 'A New Major Version'), '`new_major`',
                        'upgrade both or', 'do not offer it',
                        'user to start a new session')

    def test_a_plugin_update_needs_a_new_session_and_is_offered_one_time(self):
        self.assert_all(section_of(PREFLIGHT, 'The Upgrade Steps'), 'a new session loads it',
                        'do not offer the plugin again in this conversation')

    def test_the_skip_command_has_the_plugin_options_of_the_check(self):
        body = dict(sections((SKILLS / PREFLIGHT).read_text(encoding='utf-8')))['The Skip Command']
        command = next(line for line in body.splitlines() if line.startswith('AP doctor'))
        self.assert_all(command, '--skip-updates <tool>=<latest>', *PLUGIN_FLAGS)

    def test_the_first_check_of_setup_has_the_plugin_options(self):
        body = section_of('autopilot-setup/SKILL.md', 'Stage 1 — Check')
        command = re.search(r'`(AP doctor [^`]*)`', body).group(1)
        self.assert_all(command, '--latest', *PLUGIN_FLAGS)

    def test_setup_keeps_the_accepted_updates_and_the_present_model_choice(self):
        self.assert_all(section_of('autopilot-setup/SKILL.md', 'Stage 1 — Check'),
                        'keep the accepted `updates` entries for Stage 3',
                        'does not replace them and adds none')
        self.assert_all(section_of('autopilot-setup/SKILL.md', 'Stage 3 — Tools'),
                        'use `models` of the Stage 1 check',
                        'run `AP setup check --json` without `--models`',
                        'the CLI before the plugin', 'did not change')


if __name__ == '__main__':
    unittest.main()

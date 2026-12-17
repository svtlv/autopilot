"""The imported Autopilot snapshot: the files outside `cli/`, `plugin/` and `tests/` that the tests
read exist, no imported file names the old repository (five files name its marketplace and no path
below it), and one version covers the plugin (the two
manifests and the five skills agree with each other; the number is no constant here)."""
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'

# The files and folders outside `cli/`, `plugin/` and `tests/` that a test needs, each with the reason.
# The pull request of the story lists this table. The audit of the story (an audit hook on `open`,
# `os.listdir`, `os.scandir` and `glob.glob` over the whole run, plus a search of `ROOT` for the
# checks of `stat`) found each entry. A test that checks that a file is absent (for example
# `no-plugin/plugin.json`) is not a dependency and has no entry.
OUTSIDE_READS = {
    'AGENTS.md': 'test_autopilot_layout, test_helper_script_layout and test_run_tests read its rules',
    'CLAUDE.md': 'test_agents_md reads it',
    '.ralphex/config': 'test_agents_md reads the --doc arguments of claude_args',
    '.ralphex/scripts/codex-agrouter.sh': 'test_agents_md reads the docs array of the wrapper',
    'README.md': 'test_autopilot_release reads the plugin row and section; test_build_release '
                 'checks that each archive holds it',
    'LICENSE': 'test_build_release checks that each archive holds it',
    '.claude-plugin/marketplace.json': 'test_autopilot_release reads the Claude registry',
    '.agents/plugins/marketplace.json': 'test_autopilot_release reads the Codex registry',
    '.github/workflows/tests.yml': 'test_run_tests reads the CI command; this module reads the systems',
    '.github/workflows/release.yml': 'test_release_workflow reads the permissions and the jobs',
    'docs/backlog/README.md': 'test_autopilot_release reads the index of the backlog',
    'docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md':
        'test_backlog_items reads each item of `docs/backlog/*.md`; two items link to this epic',
    '.autopilot/config': 'in-process tests read the repository config of the folder they run in '
                         '(`timing.autopilot_config` through the git root)',
    'scripts/run_tests.py': 'the runner of the sets; test_run_tests imports it',
    'scripts/validate_plugins.py': 'test_validate_plugins imports it; the old-name scan reads it',
    'scripts/build_release.py': 'test_build_release imports it and runs it as a file',
}

# The files that the old name must not appear in. `docs/` is not here: the epic and the plans
# name the old repository on purpose.
OLD_NAME = 'cc' + '-stuff'
# These files are not imported. They name the old repository as the source of the 2.2.1 fixture, so
# that a reader can build the fixture again. Name single files here, never a folder.
NAMES_THE_SOURCE = {
    'scripts/make_legacy_fixture.py': 'reads the 2.2.1 driver from a checkout of the old repository',
    'tests/fixtures/legacy_221/README.md': 'has the source commit and the rebuild command',
    'tests/fixtures/legacy_221/check_221.py': 'its header names the commit of the copied functions',
}
# These files name the marketplace repository of the old name and its marketplace (story 14): the
# install guide, the update commands, the release steps of the owner and the tests of these texts.
# The marketplace is the way a user installs the plugin, so the name is no leftover of the import.
# They name no path below the old repository: `OLD_PATH` finds such a path. Name single files here,
# never a folder.
NAMES_THE_MARKETPLACE = {
    'README.md': 'the install guide: the marketplace entries and the update commands',
    'plugin/README.md': 'the install status and the update commands of the plugin',
    'AGENTS.md': 'the release steps of the owner: the pull request of the marketplace repository',
    'tests/test_agents_md.py': 'checks the install guide and the release steps of the owner',
    'tests/test_release_notes.py': 'checks the entries for the marketplace pull request',
}
OLD_PATH = re.compile(re.escape(OLD_NAME) + r'/')
SCANNED = ('cli', 'plugin', 'tests', 'scripts', '.github', '.claude-plugin/marketplace.json',
           '.agents/plugins/marketplace.json', 'README.md', 'AGENTS.md', 'CLAUDE.md')
VERSION_RE = re.compile(r'^metadata:\n(?:  .*\n)*?  version: "([^"]+)"$', re.M)


def scanned_files():
    for name in SCANNED:
        path = ROOT / name
        found = sorted(path.rglob('*')) if path.is_dir() else [path]
        for item in found:
            if item.is_file() and '__pycache__' not in item.parts:
                yield item


class OutsideReads(unittest.TestCase):
    def test_each_file_that_the_tests_need_exists(self):
        for name in OUTSIDE_READS:
            with self.subTest(path=name):
                self.assertTrue((ROOT / name).is_file(), name)

    def test_the_backlog_folder_has_its_index(self):
        self.assertTrue((ROOT / 'docs/backlog').is_dir())


class NoOldName(unittest.TestCase):
    def test_the_scan_covers_the_four_folders_and_the_files(self):
        found = {p.relative_to(ROOT).as_posix() for p in scanned_files()}
        for name in ('cli/autopilot.py', 'plugin/README.md', 'tests/test_autopilot_import.py',
                     'scripts/run_tests.py', '.github/workflows/tests.yml',
                     '.claude-plugin/marketplace.json', '.agents/plugins/marketplace.json',
                     'README.md', 'AGENTS.md', 'CLAUDE.md'):
            with self.subTest(path=name):
                self.assertIn(name, found)

    def test_no_imported_file_names_the_old_repository(self):
        for path in scanned_files():
            name = path.relative_to(ROOT).as_posix()
            if name in NAMES_THE_SOURCE:
                continue
            try:
                text = path.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                continue  # a binary file
            with self.subTest(path=name):
                if name in NAMES_THE_MARKETPLACE:
                    self.assertIsNone(OLD_PATH.search(text), 'a path below the old repository')
                else:
                    self.assertNotIn(OLD_NAME, text)

    def test_each_exception_still_names_the_source(self):
        for name in NAMES_THE_SOURCE:
            with self.subTest(path=name):
                self.assertIn(OLD_NAME, (ROOT / name).read_text(encoding='utf-8'))

    def test_each_marketplace_file_still_names_the_marketplace(self):
        for name in NAMES_THE_MARKETPLACE:
            with self.subTest(path=name):
                self.assertIn(OLD_NAME, (ROOT / name).read_text(encoding='utf-8'))

    def test_the_path_check_finds_a_path_below_the_old_repository(self):
        self.assertIsNotNone(OLD_PATH.search('see ' + OLD_NAME + '/autopilot/autopilot.py'))
        self.assertIsNone(OLD_PATH.search('claude plugin marketplace add svtlv/' + OLD_NAME))
        self.assertIsNone(OLD_PATH.search('autopilot@svtlv-' + OLD_NAME))


class Workflow(unittest.TestCase):
    """CI runs the checks on three systems. The file is read as text: the standard library has no
    YAML parser."""

    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / '.github/workflows/tests.yml').read_text(encoding='utf-8')

    def test_the_matrix_has_the_three_systems(self):
        found = re.search(r'^\s+os: \[([^\]]*)\]$', self.text, re.M)
        self.assertIsNotNone(found, 'no os matrix')
        self.assertEqual({name.strip() for name in found.group(1).split(',')},
                         {'ubuntu-latest', 'windows-latest', 'macos-latest'})
        self.assertIn('runs-on: ${{ matrix.os }}', self.text)

    def test_each_system_runs_the_two_commands(self):
        # One job runs on each system, so the two steps are in it once each, in this order.
        validate = 'run: python scripts/validate_plugins.py\n'
        run_all = 'run: python scripts/run_tests.py --all --retries 2\n'
        self.assertEqual(self.text.count(validate), 1)
        self.assertEqual(self.text.count(run_all), 1)
        self.assertLess(self.text.index(validate), self.text.index(run_all))

    def test_each_npm_install_pins_a_version_and_both_hosts_are_installed(self):
        """The tests of the marketplace fixtures use the real host CLIs: a new host can change its
        commands, so CI installs the checked versions only."""
        installs = re.findall(r'(?m)^\s*run: (npm install\b.*)$', self.text)
        self.assertEqual(len(installs), 1, 'one step installs the host CLIs')
        packages = [word for word in installs[0].split()[2:] if not word.startswith('-')]
        for package in packages:
            with self.subTest(package=package):
                self.assertRegex(package, r'^@?[\w.-]+(?:/[\w.-]+)?@\d+\.\d+\.\d+$')
        self.assertEqual(sorted(re.sub(r'@\d+\.\d+\.\d+$', '', name) for name in packages),
                         ['@anthropic-ai/claude-code', '@openai/codex'])
        self.assertNotRegex(self.text, r'(?m)^\s*run: .*\bnpm (?:i|install|add)\b(?!.*@\d+\.\d+\.\d+)')

    def test_a_missing_host_is_required_on_ubuntu_and_macos_only(self):
        validate = self.text.index('run: python scripts/validate_plugins.py')
        install = self.text.index('- name: Install the host CLIs')
        check = self.text.index('- name: Check the host CLIs')
        run_all = self.text.index('run: python scripts/run_tests.py --all')
        self.assertLess(validate, install)
        self.assertLess(install, check)
        self.assertLess(check, run_all)
        # an npm fault on one system must not hide the results of the others
        step = self.text[install:check]
        self.assertIn('continue-on-error: true', step)
        step = self.text[check:run_all]
        self.assertIn('claude --version || echo "claude missing"', step)
        self.assertIn('codex --version || echo "codex missing"', step)
        required = step.index('AUTOPILOT_REQUIRE_HOSTS=1')
        self.assertIn('"$RUNNER_OS" = "Windows"', step[:required])
        self.assertIn('>> "$GITHUB_ENV"', step[required:])
        self.assertIn('else', step[:required])

    def test_the_permissions_are_read_only(self):
        found = re.search(r'^permissions:\n((?:[ ]+.*\n)+)', self.text, re.M)
        self.assertIsNotNone(found, 'no top-level permissions')
        self.assertEqual([line.strip() for line in found.group(1).splitlines()],
                         ['contents: read'])
        self.assertNotRegex(self.text, r'(?m)^\s+\w[\w-]*: write$')

    def test_the_python_version_comes_from_the_version_file(self):
        self.assertIn('python-version-file: .python-version', self.text)
        self.assertTrue((ROOT / '.python-version').is_file())

    def test_the_temporary_files_of_windows_move_to_the_fast_disk(self):
        self.assertIn("if: runner.os == 'Windows'", self.text)
        self.assertIn('TEMP=D:', self.text)

    def test_the_workflow_runs_on_push_to_master_and_on_each_pull_request(self):
        self.assertRegex(self.text, r'(?m)^on:\n  push:\n    branches: \[master\]\n  pull_request:\n')


class OneVersion(unittest.TestCase):
    """The plugin has one version: the two manifests and the `metadata.version` of the five skills
    hold the same number. The number is no constant here, so a plugin bump needs no edit in this
    test. The CLI has its own version line (`data/VERSION`, `tests/test_autopilot_version.py`): no
    test compares the two."""

    def manifest_versions(self):
        return {host: json.loads((PLUGIN / f'.{host}-plugin/plugin.json')
                                 .read_text(encoding='utf-8'))['version']
                for host in ('claude', 'codex')}

    def test_both_manifests_have_the_version(self):
        versions = self.manifest_versions()
        self.assertEqual(versions['claude'], versions['codex'])
        self.assertRegex(versions['claude'], r'^\d+\.\d+\.\d+$')

    def test_every_skill_has_the_version(self):
        expected = self.manifest_versions()['claude']
        skills = sorted((PLUGIN / 'skills').glob('*/SKILL.md'))
        self.assertEqual(len(skills), 5)
        for skill in skills:
            with self.subTest(skill=skill.parent.name):
                head = skill.read_text(encoding='utf-8').split('---', 2)[1]
                found = VERSION_RE.search(head)
                self.assertIsNotNone(found, 'no metadata.version')
                self.assertEqual(found.group(1), expected)


if __name__ == '__main__':
    unittest.main()

"""The version of the CLI (Story 7): the file `data/VERSION`, the flag `--version`, and the check that
a Git tag `vN.N.N` agrees with the file.

The CLI has its own version line. The plugin has another one (its manifests and skills: see
`tests/test_autopilot_import.py`). No test compares the two.

Every folder comes from `tempfile.mkdtemp`. No test here writes the state folder of a user, a flow
file or another worktree.
"""
import ast
import contextlib
import io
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import cli, resources  # noqa: E402

DATA = ROOT / 'cli/autopilot_driver/data'
RANGE_FILE = ROOT / 'plugin/scripts/cli-versions.json'  # the CLI versions that the plugin accepts
TAG_RE = re.compile(r'v(\d+\.\d+\.\d+)')
GIT_ID = ('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false',
          '-c', 'tag.gpgsign=false')
# the names of a plugin manifest: the CLI version reads none of them
MANIFEST_NAMES = ('plugin.json', 'SKILL.md', '.claude-plugin', '.codex-plugin')


def tag_problem(tag, version):
    """None when `tag` is `v` plus `version`; else the reason (a malformed tag, or another number)."""
    found = TAG_RE.fullmatch(tag)
    if not found:
        return f'the tag {tag!r} is not of the form vN.N.N'
    if found[1] != version:
        return f'the tag {tag} differs from the CLI version {version}'
    return None


def tags_at_head(repo):
    """The tags `v*` that point at HEAD of `repo` (none outside a Git repository)."""
    done = subprocess.run(['git', 'tag', '--points-at', 'HEAD', '--list', 'v*'], cwd=repo,
                          capture_output=True, text=True)
    return done.stdout.split() if done.returncode == 0 else []


def release_tags(repo, env):
    """The tags `v*` of HEAD, and the name that a tag push gives CI (`GITHUB_REF_NAME` when it starts
    with `v`). A CI run of a branch has the type `branch`: a branch named `v...` is no tag."""
    tags = tags_at_head(repo)
    ref = env.get('GITHUB_REF_NAME', '')
    if ref.startswith('v') and env.get('GITHUB_REF_TYPE') != 'branch' and ref not in tags:
        tags.append(ref)
    return tags


def tag_problems(repo, version, env):
    """The reason of each tag of `release_tags` that disagrees with `version`; [] with no tag."""
    return [problem for problem in (tag_problem(tag, version) for tag in release_tags(repo, env))
            if problem]


def git(cwd, *args):
    subprocess.run(['git', *GIT_ID, *args], cwd=cwd, check=True, capture_output=True)


class TempCase(unittest.TestCase):
    """A test with temporary folders; they go at its end, and the current folder comes back first
    (Windows cannot remove the current folder)."""

    def setUp(self):
        self.folders, self.start = [], os.getcwd()
        self.addCleanup(self.clean)

    def clean(self):
        os.chdir(self.start)
        for folder in self.folders:
            shutil.rmtree(folder, True)

    def temp(self):
        path = Path(tempfile.mkdtemp(prefix='ap-version-')).resolve()
        self.folders.append(path)
        return path

    def repo(self):
        """A repository with one commit."""
        path = self.temp() / 'repo'
        git(path.parent, 'init', '-q', '-b', 'master', str(path))
        git(path, 'commit', '-q', '--allow-empty', '-m', 'one')
        return path


class VersionFile(TempCase):
    def run_flag(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as caught:
                cli.main(['--version'])
        return caught.exception.code, out.getvalue(), err.getvalue()

    def test_the_file_holds_one_line_of_three_numbers(self):
        text = (DATA / 'VERSION').read_bytes().decode('utf-8')
        self.assertRegex(text, r'^\d+\.\d+\.\d+\r?\n?$')
        self.assertEqual(resources.cli_version(), text.strip())

    def test_the_flag_prints_the_version_and_exits_0(self):
        code, out, err = self.run_flag()
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(out, f'autopilot {resources.cli_version()}\n')

    def test_the_entry_file_prints_the_same_line(self):
        work = self.temp()
        env = dict(os.environ, AUTOPILOT_STATE_DIR=str(work / 'state'))
        done = subprocess.run([sys.executable, str(ROOT / 'cli/autopilot.py'), '--version'],
                              cwd=work, env=env, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertEqual(done.stdout, f'autopilot {resources.cli_version()}\n')
        self.assertFalse((work / 'state').exists())  # a version flag writes no state

    def test_a_copy_with_no_version_file_says_unknown(self):
        with mock.patch.object(resources, 'DATA', self.temp()):
            code, out, _ = self.run_flag()
        self.assertEqual((code, out), (0, 'autopilot unknown\n'))

    def test_the_version_comes_from_the_version_file_only(self):
        copy = self.temp() / 'data'
        shutil.copytree(DATA, copy)
        (copy / 'VERSION').write_text('7.8.9\n', encoding='utf-8')
        with mock.patch.object(resources, 'DATA', copy):
            self.assertEqual(resources.cli_version(), '7.8.9')
            self.assertEqual(self.run_flag()[1], 'autopilot 7.8.9\n')
        self.assertNotEqual(resources.cli_version(), '7.8.9')
        # no string of the module names a plugin manifest or a skill file
        tree = ast.parse((ROOT / 'cli/autopilot_driver/resources.py').read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                for name in MANIFEST_NAMES:
                    self.assertNotIn(name, node.value)


class PluginRange(unittest.TestCase):
    """The plugin accepts a range of CLI versions (Story 8). The finder reads the file; its own tests
    (`tests/test_plugin_find_cli.py`) run the checks. Here only the file and the CLI of this tree."""

    def bounds(self):
        data = json.loads(RANGE_FILE.read_text(encoding='utf-8'))
        self.assertEqual(list(data), ['cli'])
        self.assertRegex(data['cli'], r'^>=\d+\.\d+\.\d+,<\d+\.\d+\.\d+$')
        low, high = (tuple(int(part) for part in found.split('.'))
                     for found in re.findall(r'\d+\.\d+\.\d+', data['cli']))
        return low, high

    def test_the_file_holds_one_range_with_a_lower_bound_below_the_upper_bound(self):
        low, high = self.bounds()
        self.assertLess(low, high)

    def test_the_cli_of_this_tree_is_inside_the_range(self):
        low, high = self.bounds()
        version = tuple(int(part) for part in resources.cli_version().split('.'))
        self.assertTrue(low <= version < high, f'{version} is outside {low} to {high}')


class TagAgreement(TempCase):
    def test_the_check_of_one_tag(self):
        self.assertIsNone(tag_problem('v1.0.0', '1.0.0'))
        for tag in ('v1.0.1', 'v2.0.0'):
            with self.subTest(tag=tag):
                self.assertIn('differs', tag_problem(tag, '1.0.0'))
        for tag in ('1.0.0', 'v1.0', 'V1.0.0', 'v1.0.0-rc1', 'vnext', 'v1.0.0.0', 'v'):
            with self.subTest(tag=tag):
                self.assertIn('not of the form', tag_problem(tag, '1.0.0'))

    def test_a_matching_tag_passes(self):
        repo = self.repo()
        git(repo, 'tag', 'v1.0.0')
        self.assertEqual(tags_at_head(repo), ['v1.0.0'])
        self.assertEqual(tag_problems(repo, '1.0.0', {}), [])

    def test_an_annotated_tag_counts_too(self):
        repo = self.repo()
        git(repo, 'tag', '-a', 'v1.0.1', '-m', 'release')
        self.assertEqual(len(tag_problems(repo, '1.0.0', {})), 1)

    def test_a_different_tag_fails(self):
        repo = self.repo()
        git(repo, 'tag', 'v1.2.0')
        problems = tag_problems(repo, '1.0.0', {})
        self.assertEqual(len(problems), 1)
        self.assertIn('v1.2.0', problems[0])

    def test_a_malformed_tag_fails(self):
        repo = self.repo()
        git(repo, 'tag', 'v1.0')
        self.assertIn('not of the form', tag_problems(repo, '1.0.0', {})[0])

    def test_a_tag_that_is_not_at_head_is_no_release_tag(self):
        repo = self.repo()
        git(repo, 'tag', 'v9.9.9')
        git(repo, 'commit', '-q', '--allow-empty', '-m', 'two')
        self.assertEqual(tags_at_head(repo), [])
        self.assertEqual(tag_problems(repo, '1.0.0', {}), [])

    def test_a_tag_that_does_not_start_with_v_is_no_release_tag(self):
        repo = self.repo()
        git(repo, 'tag', 'plugin-2.3.0')
        self.assertEqual(tag_problems(repo, '1.0.0', {}), [])

    def test_no_tag_and_no_repository_pass(self):
        self.assertEqual(tag_problems(self.repo(), '1.0.0', {}), [])
        self.assertEqual(tag_problems(self.temp(), '1.0.0', {}), [])

    def test_the_name_of_a_tag_push_is_read_from_the_environment(self):
        repo = self.repo()
        self.assertEqual(tag_problems(repo, '1.0.0', {'GITHUB_REF_NAME': 'v1.0.0'}), [])
        self.assertEqual(len(tag_problems(repo, '1.0.0', {'GITHUB_REF_NAME': 'v9.9.9'})), 1)
        self.assertEqual(len(tag_problems(
            repo, '1.0.0', {'GITHUB_REF_NAME': 'vnext', 'GITHUB_REF_TYPE': 'tag'})), 1)
        for env in ({'GITHUB_REF_NAME': 'master'}, {'GITHUB_REF_NAME': '7/merge'},
                    {'GITHUB_REF_NAME': 'vnext', 'GITHUB_REF_TYPE': 'branch'}):
            with self.subTest(env=env):
                self.assertEqual(tag_problems(repo, '1.0.0', env), [])

    def test_the_tag_of_head_and_the_tag_push_are_checked_once_each(self):
        repo = self.repo()
        git(repo, 'tag', 'v1.0.0')
        self.assertEqual(release_tags(repo, {'GITHUB_REF_NAME': 'v1.0.0'}), ['v1.0.0'])

    def test_a_release_tag_agrees_with_the_cli_version(self):
        """The real check: a tag `v*` on HEAD of this checkout (or the tag of a tag push in CI)
        must be `v` plus the CLI version. With no such tag it passes."""
        version = resources.cli_version()
        self.assertIsNotNone(version)
        self.assertEqual(tag_problems(ROOT, version, os.environ), [])


if __name__ == '__main__':
    unittest.main()

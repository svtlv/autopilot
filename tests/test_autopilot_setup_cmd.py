"""The commands of `autopilot setup` (story 9): `setup check` and its Ralphex capability check.

Every test uses its own temporary home, config and state folders, and a PATH of fake programs
that only print a version. No test starts a real tool or reads a real config. No output holds a
key.
"""
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import (capabilities, cli, common, gate, gitpath, ini,  # noqa: E402
                              resources, setupcmd, setupdeps, setupmodels, setupwrite, templates, timing, toolcheck,
                              tools, updates)

TOOLS = ('ralphex.windows', 'agrouter', 'git', 'gh', 'claude', 'codex')
GOOD = 'ralphex v1.7.0-windows.8'
KEY = 'sk-classifier-secret-1234'
HEADS = {'.ralphex/config': '# ralphex configuration\n',
         '.agrouter/config': '# agrouter embedded defaults\n',
         '.autopilot/config': '# autopilot repository config\n'}
EXE = '.cmd' if os.name == 'nt' else ''


class SetupCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-setupcmd-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.repo, self.bin = (self.tmp / 'home', self.tmp / 'repo', self.tmp / 'bin')
        for folder in (self.home, self.repo, self.bin):
            folder.mkdir()
        patched = mock.patch.dict(os.environ, {
            'HOME': str(self.home), 'USERPROFILE': str(self.home), 'PATH': str(self.bin),
            'PATHEXT': '.cmd;.exe',
            'AGROUTER_CONFIG_DIR': str(self.tmp / 'agrouter'),
            'RALPHEX_CONFIG_DIR': str(self.tmp / 'ralphex'),
            'AUTOPILOT_CONFIG': str(self.tmp / 'autopilot.config'),
            'AUTOPILOT_STATE_DIR': str(self.tmp / 'state')})
        patched.start()
        self.addCleanup(patched.stop)
        for name in ('AGROUTER_CLASSIFIER_API_KEY', 'AUTOPILOT_CLI', 'AUTOPILOT_PLAN_REVIEW'):
            os.environ.pop(name, None)  # patch.dict restores them
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.home)
        for name in TOOLS:
            self.program(name, GOOD if name == 'ralphex.windows' else f'{name} 1.0.0')

    def program(self, name, version):
        path = self.bin / f'{name}{EXE}'
        if os.name == 'nt':
            path.write_text(f'@echo {version}\n', encoding='utf-8')
        else:
            path.write_text(f'#!/bin/sh\necho "{version}"\n', encoding='utf-8')
        path.chmod(0o755)

    def remove(self, *names):
        for name in names:
            (self.bin / f'{name}{EXE}').unlink()

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def repo_config(self, name, text=''):
        return self.write(self.repo / name, HEADS[name] + text)

    def fixed_repo(self):
        self.repo_config('.ralphex/config', 'claude_command = claude\n')
        self.repo_config('.autopilot/config')

    def routed_repo(self):
        self.repo_config('.ralphex/config', 'claude_command = agrouter\nclaude_args = exec claude\n')
        self.repo_config('.autopilot/config')
        self.repo_config('.agrouter/config')
        self.set_key()

    def set_key(self):
        path = self.write(self.tmp / 'agrouter/config',
                          f'[classifier.typesafe]\napi_key = {KEY}\n')
        path.chmod(0o600)

    def check(self, **kwargs):
        result = setupdeps.check(str(self.repo), **kwargs)
        self.assertNotIn(KEY, json.dumps(result))
        return result

    def names(self, result):
        return [entry['item'] for entry in result['items']]

    def row(self, result, name):
        return next(row for row in result['tools'] if row['name'] == name)

    def fix_of(self, key):
        return tools.install_hint(key, tools.machine(str(self.repo), os.environ))[0]

    def run_command(self, *argv):
        """(exit code, stdout) of `autopilot <argv>` in this process."""
        args = cli.build_parser().parse_args(list(argv))
        out = io.StringIO()
        with mock.patch.object(common, 'git_root', return_value=str(self.repo)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                args.fn(args)
                code = 0
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue()


class RalphexCapability(SetupCase):
    def ralphex(self, version, **kwargs):
        self.program('ralphex.windows', version)
        return self.check(**kwargs)['ralphex']

    def test_a_runner_below_the_plan_review_minimum_gets_the_upgrade_command(self):
        state = self.ralphex('ralphex v1.7.0-windows.3')
        self.assertFalse(state['ok'])
        self.assertIs(state['plan_review'], False)
        self.assertEqual(state['fix'], self.fix_of('ralphex.windows'))
        self.assertTrue(state['fix'])

    def test_a_runner_below_the_session_resume_minimum_is_not_ok(self):
        state = self.ralphex('ralphex v1.7.0-windows.5')
        self.assertIs(state['plan_review'], True)
        self.assertEqual(state['session_resume'], 'no')
        self.assertFalse(state['ok'])
        self.assertTrue(state['fix'])

    def test_a_runner_inside_the_range_and_above_it_needs_no_fix(self):
        for version in ('ralphex v1.7.0-windows.6', 'ralphex v1.8.0-windows.1'):
            with self.subTest(version=version):
                os.environ['AUTOPILOT_STATE_DIR'] = tempfile.mkdtemp(dir=self.tmp)
                state = self.ralphex(version)
                self.assertTrue(state['ok'])
                self.assertIsNone(state['fix'])
                self.assertEqual(state['session_resume'], 'yes')

    def test_a_version_that_cannot_be_read_is_not_ok(self):
        state = self.ralphex('ralphex dev-build')
        self.assertIsNone(state['plan_review'])
        self.assertEqual(state['session_resume'], 'unknown')
        self.assertFalse(state['ok'])
        self.assertTrue(state['fix'])

    def test_the_design_command_is_advice_only(self):
        with mock.patch.dict(os.environ, {'AUTOPILOT_DESIGN': '0'}):
            state = self.ralphex('ralphex v1.7.0-windows.6')
        self.assertIs(state['design'], False)
        self.assertTrue(state['ok'])
        self.assertEqual(setupdeps.RALPHEX_ADVICE, ('design',))

    def test_a_missing_runner_is_not_ok_and_has_its_install_command(self):
        self.remove('ralphex.windows')
        result = self.check()
        self.assertFalse(result['ralphex']['ok'])
        self.assertEqual(result['ralphex']['fix'], self.fix_of('ralphex.windows'))
        self.assertIn('ralphex', self.names(result))
        self.assertFalse(result['ok'])


class RepoOnlyTool(SetupCase):
    def test_a_tool_that_is_only_in_the_repository_never_counts_or_starts(self):
        row = {'found': True, 'path': None, 'starts': None, 'fits': None, 'install': 'fix'}
        self.assertFalse(setupdeps.tool_ok(row))
        with mock.patch.object(updates, 'tool_info') as info:
            state = setupdeps.ralphex_state(str(self.repo), {}, 'claude', row)
        info.assert_not_called()
        self.assertFalse(state['ok'])

    def test_a_runner_in_a_folder_of_the_repository_is_not_found(self):
        self.remove('ralphex.windows')
        marker = self.repo / 'ran'
        script = self.repo / f'ralphex.windows{EXE}'
        script.write_text(f'#!/bin/sh\ntouch {marker}\necho "{GOOD}"\n', encoding='utf-8')
        script.chmod(0o755)
        os.environ['PATH'] = os.pathsep.join([str(self.repo), str(self.bin)])
        state = self.check()['ralphex']
        self.assertFalse(state['ok'])
        self.assertIsNone(state['path'])
        self.assertFalse(marker.exists())


@unittest.skipIf(os.name == 'nt', 'the fake programs are scripts with a shebang')
class SafeTemplates(SetupCase):
    """A template run starts the program of the safe lookup, never a file of the repository."""

    def planted(self):
        """A router in a folder of the repository, in front of the safe one on PATH."""
        folder = self.repo / 'tools'
        folder.mkdir()
        self.marker = self.repo / 'ran'
        script = folder / 'agrouter'
        script.write_text(f'#!/bin/sh\ntouch {self.marker}\n', encoding='utf-8')
        script.chmod(0o755)
        os.environ['PATH'] = os.pathsep.join([str(folder), str(self.bin)])
        patch = mock.patch.object(common, 'git_root', return_value=str(self.repo))
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_router_template_skips_a_router_in_the_repository(self):
        self.planted()
        safe = self.bin / 'agrouter'
        safe.write_text(
            f'#!{sys.executable}\nimport os\nd = os.environ["AGROUTER_CONFIG_DIR"]\n'
            'os.makedirs(d)\nopen(d + "/config", "w").write("# safe template\\n")\n',
            encoding='utf-8')
        safe.chmod(0o755)
        self.assertEqual(templates.router_template(), '# safe template\n')
        self.assertFalse(self.marker.exists())

    def test_a_router_only_in_the_repository_is_not_installed(self):
        self.planted()
        self.remove('agrouter')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit):
            templates.router_template()
        self.assertFalse(self.marker.exists())

    def test_the_runner_template_skips_a_runner_in_the_repository(self):
        self.planted()
        runner = self.repo / 'tools/ralphex.windows'
        runner.write_text(f'#!/bin/sh\ntouch {self.marker}\n', encoding='utf-8')
        runner.chmod(0o755)
        self.remove('ralphex.windows')
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit):
            templates.runner_template()
        self.assertFalse(self.marker.exists())


class GitLookup(SetupCase):
    """The repository discovery starts no `git` of the checkout and none of a relative PATH folder."""

    def fake_git(self, folder, marker):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'git{EXE}'
        path.write_text(f'#!/bin/sh\necho started > {marker}\necho {folder}\n', encoding='utf-8')
        path.chmod(0o755)

    @unittest.skipIf(os.name == 'nt', 'POSIX launcher text')
    def test_a_git_in_the_checkout_or_in_a_relative_folder_never_starts(self):
        marker = self.tmp / 'started'
        (self.repo / '.git').mkdir()
        self.fake_git(self.repo / 'bin', marker)
        self.fake_git(self.repo / 'rel', marker)
        os.chdir(self.repo)
        for entry in (str(self.repo / 'bin'), 'rel', '', '.'):
            with self.subTest(entry=entry), mock.patch.dict(os.environ, {'PATH': entry}):
                self.assertIsNone(common.git_root())
                self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == 'nt', 'POSIX launcher text')
    def test_a_git_outside_the_checkout_starts(self):
        marker = self.tmp / 'started'
        (self.repo / '.git').mkdir()
        self.fake_git(self.tmp / 'tools', marker)
        os.chdir(self.repo)
        with mock.patch.dict(os.environ, {'PATH': os.pathsep.join(
                [str(self.repo / 'bin'), str(self.tmp / 'tools')])}):
            self.assertEqual(common.git_root(), str(self.tmp / 'tools'))
        self.assertTrue(marker.exists())


    @unittest.skipIf(os.name == 'nt', 'POSIX link and launcher text')
    def test_a_link_in_the_checkout_to_a_git_outside_never_starts(self):
        marker = self.tmp / 'started'
        (self.repo / '.git').mkdir()
        self.fake_git(self.tmp / 'tools', marker)
        (self.repo / 'bin').mkdir()
        (self.repo / 'bin/git').symlink_to(self.tmp / 'tools/git')
        os.chdir(self.repo)
        with mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
            self.assertIsNone(common.git_root())
        self.assertFalse(marker.exists())

    @unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'no folder permissions to take away')
    def test_a_git_of_a_checkout_with_an_unreadable_git_link_never_starts(self):
        marker = self.tmp / 'started'
        locked = self.tmp / 'locked'
        (locked / 'git-dir').mkdir(parents=True)
        (self.repo / '.git').symlink_to(locked / 'git-dir')
        self.fake_git(self.repo / 'bin', marker)
        os.chdir(self.repo)
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        with mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
            self.assertIsNone(common.git_root())
        self.assertFalse(marker.exists())

    def test_a_look_for_the_checkout_that_fails_trusts_no_git(self):
        (self.repo / '.git').mkdir()
        sub = self.repo / 'sub'
        sub.mkdir()
        self.fake_git(self.repo / 'bin', self.tmp / 'started')
        lstat, entry = os.lstat, os.path.realpath(sub / '.git')

        def failing(path, *args, **kwargs):
            if os.fspath(path) == entry:
                raise OSError(errno.EIO, 'input/output error')
            return lstat(path, *args, **kwargs)

        with mock.patch.object(gitpath.os, 'lstat', failing), \
                mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
            self.assertIsNone(gitpath.trusted_git(str(sub)))
            # the secret filter goes on with its own search
            self.assertEqual(gitpath.checkout_tops(str(sub)), [Path(os.path.realpath(self.repo))])

    @unittest.skipIf(os.name == 'nt', 'needs a symbolic link')
    def test_a_git_of_the_checkout_around_a_broken_git_link_never_starts(self):
        (self.repo / '.git').mkdir()
        (self.repo / '.git' / 'HEAD').write_text('ref: refs/heads/main\n')
        sub = self.repo / 'sub'
        sub.mkdir()
        (sub / '.git').symlink_to(self.tmp / 'gone')
        self.fake_git(self.repo / 'bin', self.tmp / 'started')
        with mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
            self.assertIsNone(gitpath.trusted_git(str(sub)))
        # the secret filter reads the configs of both folders
        top = Path(os.path.realpath(self.repo))
        self.assertEqual(gitpath.checkout_tops(str(sub)), [top / 'sub', top])

    def test_only_a_whole_nested_repository_ends_the_search_for_the_checkout(self):
        (self.repo / '.git').mkdir()
        sub = self.repo / 'sub'
        head = sub / '.git' / 'HEAD'
        head.parent.mkdir(parents=True)
        self.fake_git(self.repo / 'bin', self.tmp / 'started')
        top = Path(os.path.realpath(self.repo))
        ref = 'ref: refs/heads/main\n'
        for text, folders, whole in ((ref, (), False), (ref, ('objects',), False),
                                     (ref, ('refs',), False), ('no ref\n', ('objects', 'refs'), False),
                                     # Git does not read these two as white space
                                     ('ref:\vrefs/heads/main\n', ('objects', 'refs'), False),
                                     ('ref:\frefs/heads/main\n', ('objects', 'refs'), False),
                                     (ref, ('objects', 'refs'), True),
                                     ('0' * 40 + '\n', ('objects', 'refs'), True)):
            with self.subTest(head=text, folders=folders), \
                    mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
                head.write_text(text)
                for name in ('objects', 'refs'):
                    shutil.rmtree(sub / '.git' / name, ignore_errors=True)
                for name in folders:
                    (sub / '.git' / name).mkdir()
                # Git goes on to the parent when the nested folder is no repository
                self.assertEqual(gitpath.checkout_tops(str(sub)),
                                 [top / 'sub'] if whole else [top / 'sub', top])
                self.assertEqual(gitpath.trusted_git(str(sub)) is not None, whole)

    def test_a_nested_repository_with_a_common_folder_does_not_end_the_search(self):
        (self.repo / '.git').mkdir()
        sub = self.repo / 'sub'
        for name in ('objects', 'refs'):
            (sub / '.git' / name).mkdir(parents=True)
        (sub / '.git' / 'HEAD').write_text('ref: refs/heads/main\n')
        # Git looks for `objects` and `refs` there, finds none and goes on to the parent
        (self.tmp / 'common').mkdir()
        (sub / '.git' / 'commondir').write_text(f"{self.tmp / 'common'}\n")
        self.fake_git(self.repo / 'bin', self.tmp / 'started')
        top = Path(os.path.realpath(self.repo))
        with mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
            self.assertEqual(gitpath.checkout_tops(str(sub)), [top / 'sub', top])
            self.assertIsNone(gitpath.trusted_git(str(sub)))

    @unittest.skipIf(os.name == 'nt' or os.geteuid() == 0, 'no folder permissions to take away')
    def test_a_nested_repository_with_a_locked_folder_does_not_end_the_search(self):
        (self.repo / '.git').mkdir()
        sub = self.repo / 'sub'
        for name in ('objects', 'refs'):
            (sub / '.git' / name).mkdir(parents=True)
        (sub / '.git' / 'HEAD').write_text('ref: refs/heads/main\n')
        self.fake_git(self.repo / 'bin', self.tmp / 'started')
        top = Path(os.path.realpath(self.repo))
        for name in ('objects', 'refs'):
            locked = sub / '.git' / name
            with self.subTest(folder=name), \
                    mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin')}):
                locked.chmod(0o600)  # no search permission: Git goes on to the parent
                self.addCleanup(locked.chmod, 0o755)
                self.assertEqual(gitpath.checkout_tops(str(sub)), [top / 'sub', top])
                self.assertIsNone(gitpath.trusted_git(str(sub)))
                locked.chmod(0o755)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'this system has no FIFO')
    def test_a_pipe_that_replaces_the_head_after_the_look_does_not_block(self):
        regular, pipe = self.tmp / 'regular', self.tmp / 'HEAD'
        regular.write_text('ref: refs/heads/main\n')
        os.mkfifo(pipe)
        found = os.lstat(regular)
        with mock.patch.object(gitpath.os, 'lstat', return_value=found):
            self.assertFalse(gitpath._valid_head(pipe))

    def test_a_git_in_the_checkout_with_another_letter_case_never_starts(self):
        if not Path(str(self.repo).swapcase()).exists():
            self.skipTest('the file system tells letter cases apart')
        marker = self.tmp / 'started'
        (self.repo / '.git').mkdir()
        self.fake_git(self.repo / 'bin', marker)
        os.chdir(self.repo)
        with mock.patch.dict(os.environ, {'PATH': str(self.repo / 'bin').swapcase()}):
            self.assertIsNone(common.git_root())
        self.assertFalse(marker.exists())


class Tools(SetupCase):
    def test_each_missing_tool_is_not_ok_and_has_its_fix(self):
        for name, wanted in (('git', 'git'), ('gh', 'gh'), ('claude', 'claude')):
            with self.subTest(tool=name):
                self.remove(name)
                row = self.row(self.check(executor='claude'), name)
                self.assertFalse(row['found'])
                self.assertFalse(row['ok'])
                self.assertEqual(row['fix'], self.fix_of(wanted))
                self.program(name, f'{name} 1.0.0')

    def test_the_executor_decides_which_agent_is_required(self):
        claude = self.check(executor='claude')['tools']
        codex = self.check(executor='codex')['tools']
        required = lambda rows: {row['name'] for row in rows if row['required']}  # noqa: E731
        self.assertEqual(required(claude), {'ralphex', 'git', 'claude'})
        self.assertEqual(required(codex), {'ralphex', 'git', 'codex'})

    def test_agrouter_is_in_the_list_only_for_choice_one(self):
        names = lambda **kw: [row['name'] for row in self.check(**kw)['tools']]  # noqa: E731
        self.assertNotIn('agrouter', names(models='fixed'))
        self.assertNotIn('agrouter', names())
        self.assertIn('agrouter', names(models='agrouter'))

    def test_a_missing_agent_is_an_open_item(self):
        self.remove('claude', 'codex')
        self.assertIn('agent', self.names(self.check(models='fixed')))

    def test_a_codex_below_its_minimum_makes_the_check_not_ready(self):
        self.fixed_repo()
        self.program('codex', 'codex-cli 0.100.0')
        result = self.check(executor='codex', models='fixed')
        self.assertFalse(result['ok'])
        self.assertIn('agent', self.names(result))
        self.assertNotEqual(result['case'], 'ready')

    def test_a_tool_that_gives_no_answer_makes_the_check_not_ready(self):
        self.fixed_repo()
        with mock.patch.object(toolcheck, 'run_version', return_value=(None, '', '')):
            result = self.check(executor='claude', models='fixed')
        self.assertFalse(self.row(result, 'git')['ok'])
        self.assertIn('git', self.names(result))
        self.assertFalse(result['ok'])

    def test_a_broken_claude_is_no_item_when_codex_can_take_over(self):
        self.fixed_repo()
        self.program('claude', 'claude 1.0.0')
        self.program('codex', 'codex-cli 0.200.0')
        self.assertNotIn('agent', self.names(self.check(executor='claude', models='fixed')))


    def test_an_agrouter_only_in_the_repository_is_an_open_item(self):
        self.remove('agrouter')
        self.program('agrouter', 'agrouter 1.0.0')
        self.fixed_repo()
        shutil.move(str(self.bin / f'agrouter{EXE}'), str(self.repo / f'agrouter{EXE}'))
        os.environ['PATH'] = os.pathsep.join([str(self.repo), str(self.bin)])
        result = self.check(executor='claude', models='agrouter')
        self.assertIn('agrouter', self.names(result))
        self.assertFalse(result['ok'])

    def test_a_codex_that_cannot_write_is_no_fallback_for_a_broken_claude(self):
        self.repo_config('.ralphex/config', 'claude_command = claude\ncodex_sandbox = read-only\n')
        self.repo_config('.autopilot/config')
        self.program('codex', 'codex-cli 0.200.0')
        broken = self.bin / f'claude{EXE}'
        broken.write_text('@exit /b 1\n' if os.name == 'nt' else '#!/bin/sh\nexit 1\n',
                          encoding='utf-8')
        result = self.check(executor='claude', models='fixed')
        self.assertIn('agent', self.names(result))
        self.assertFalse(result['ok'])


class Choices(SetupCase):
    def test_a_new_repository_with_fixed_models_needs_no_router_and_no_key(self):
        self.remove('agrouter')
        result = self.check(models='fixed')
        self.assertEqual(result['models'], 'fixed')
        names = self.names(result)
        self.assertNotIn('agrouter', names)
        self.assertNotIn('classifier_key', names)
        self.assertEqual(result['case'], 'new')

    def test_the_same_repository_with_agrouter_lists_both_with_their_fixes(self):
        self.remove('agrouter')
        result = self.check(models='agrouter')
        found = {entry['item']: entry for entry in result['items']}
        self.assertIn('agrouter', found)
        self.assertIn('classifier_key', found)
        self.assertTrue(found['agrouter']['fix'] and found['classifier_key']['fix'])
        self.assertEqual(result['case'], 'new')
        agrouter = next(c for c in result['choices'] if c['name'] == 'agrouter')
        self.assertFalse(agrouter['ready'])
        missing = {row['item']: row['fix'] for row in agrouter['missing']}
        self.assertEqual(sorted(missing), ['agrouter', 'classifier_key'])
        self.assertIn('autopilot classifier --provider typesafe', missing['classifier_key'])

    def test_without_models_a_new_repository_has_none_and_shows_both_choices(self):
        self.remove('agrouter')
        result = self.check()
        self.assertIsNone(result['models'])
        self.assertEqual([c['name'] for c in result['choices']], list(setupmodels.CHOICES))
        self.assertEqual([c['label'] for c in result['choices']],
                         [setupmodels.LABELS[name] for name in setupmodels.CHOICES])
        ready = {c['name']: c['ready'] for c in result['choices']}
        self.assertEqual(ready, {'agrouter': False, 'fixed': True})
        self.assertNotIn('agrouter', self.names(result))
        self.assertNotIn('classifier_key', self.names(result))

    def test_a_routed_repository_shows_agrouter_and_a_fixed_one_shows_fixed(self):
        self.routed_repo()
        routed = self.check()
        self.assertEqual(routed['models'], 'agrouter')
        self.assertEqual(self.names(routed), [])
        self.assertTrue(routed['ok'])
        self.assertEqual(routed['case'], 'ready')
        self.assertTrue(all(c['ready'] for c in routed['choices']))
        shutil.rmtree(self.repo / '.agrouter')
        (self.repo / '.ralphex/config').unlink()
        self.fixed_repo()
        fixed = self.check()
        self.assertEqual(fixed['models'], 'fixed')
        self.assertEqual(self.names(fixed), [])
        self.assertEqual(fixed['case'], 'ready')

    def test_an_option_wins_over_the_present_choice(self):
        self.fixed_repo()
        result = self.check(models='agrouter')
        self.assertEqual(result['models'], 'agrouter')
        self.assertIn('repo_config:.agrouter/config', self.names(result))

    def test_a_partial_config_makes_the_case_problems(self):
        self.fixed_repo()
        self.write(self.repo / '.autopilot/config', '[timeouts]\n')
        result = self.check()
        self.assertEqual(result['case'], 'problems')
        states = {row['path']: row['state'] for row in result['configs']
                  if row['scope'] == 'repository'}
        self.assertEqual(states['.autopilot/config'], 'partial')
        self.assertTrue(result['ok'])

    def test_a_model_of_the_wrong_executor_is_a_model_problem(self):
        self.fixed_repo()
        self.write(self.repo / '.ralphex/config', HEADS['.ralphex/config']
                   + 'claude_command = claude\nplan_model = gpt-6.2-sol:high\n')
        result = self.check(executor='claude')
        self.assertTrue(any('plan_model' in text for text in result['model_problems']))
        self.assertEqual(result['case'], 'problems')

    def test_an_agrouter_that_does_not_start_is_an_open_item_of_choice_one(self):
        self.routed_repo()
        self.assertTrue(self.check(models='agrouter')['ok'])
        path = self.bin / f'agrouter{EXE}'
        path.write_text('@exit /b 1\n' if os.name == 'nt' else '#!/bin/sh\nexit 1\n',
                        encoding='utf-8')
        result = self.check(models='agrouter')
        self.assertFalse(result['ok'])
        self.assertIn('agrouter', self.names(result))
        self.assertNotEqual(result['case'], 'ready')
        self.assertTrue(self.check(models='fixed')['ok'])

    def test_an_unknown_provider_of_the_repository_never_goes_into_the_fix_command(self):
        self.routed_repo()
        (self.tmp / 'agrouter/config').unlink()
        evil = 'x`; touch pwned #'
        self.write(self.repo / '.agrouter/config', HEADS['.agrouter/config']
                   + f'[agrouter]\nclassifier_provider = {evil}\n')
        result = self.check(models='agrouter')
        agrouter = next(c for c in result['choices'] if c['name'] == 'agrouter')
        rows = [row for row in result['items'] + agrouter['missing']
                if row['item'] == 'classifier_key']
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertNotIn('pwned', json.dumps(row))
        self.assertNotIn('--provider', agrouter['missing'][0]['fix'])
        self.assertIn('autopilot classifier`', agrouter['missing'][0]['fix'])

    def test_a_config_with_only_model_pins_is_a_fixed_choice(self):
        self.write(self.repo / '.ralphex/config', HEADS['.ralphex/config']
                   + 'plan_model = opus:high\n')
        self.assertEqual(setupdeps.present_choice(str(self.repo)), 'fixed')
        self.write(self.repo / '.ralphex/config', HEADS['.ralphex/config'] + 'plan_model =\n')
        self.assertIsNone(setupdeps.present_choice(str(self.repo)))

    @unittest.skipIf(os.name == 'nt', 'a named pipe')
    def test_a_config_that_links_to_a_pipe_never_blocks_the_choice(self):
        pipe = self.tmp / 'pipe'
        os.mkfifo(pipe)
        (self.repo / '.ralphex').mkdir()
        (self.repo / '.ralphex/config').symlink_to(pipe)
        self.assertIsNone(setupdeps.present_choice(str(self.repo)))

    def test_a_custom_executor_command_needs_no_standard_cli(self):
        self.write(self.repo / '.ralphex/config', HEADS['.ralphex/config']
                   + f'claude_command = {self.bin / "mine"}\n')
        self.program('mine', 'mine 1.0.0')
        self.remove('claude', 'codex')
        result = self.check(executor='claude', models='fixed')
        self.assertNotIn('agent', self.names(result))

    def test_a_custom_codex_command_is_a_valid_fallback_for_a_missing_claude(self):
        self.write(self.repo / '.ralphex/config', HEADS['.ralphex/config']
                   + f'codex_command = {self.bin / "mine"}\n')
        self.program('mine', 'mine 1.0.0')
        self.remove('claude', 'codex')
        result = self.check(executor='claude', models='fixed')
        self.assertNotIn('agent', self.names(result))

    @unittest.skipIf(os.name == 'nt', 'a named pipe')
    def test_an_agrouter_config_that_is_a_pipe_never_stops_the_check_of_both_choices(self):
        pipe = self.tmp / 'agrouter/config'
        pipe.parent.mkdir()
        os.mkfifo(pipe)
        self.fixed_repo()
        result = self.check(models='fixed')
        rows = {row['name']: row for row in result['choices']}
        self.assertTrue(rows['fixed']['ready'])
        self.assertFalse(rows['agrouter']['ready'])
        self.assertIn('classifier_key', [m['item'] for m in rows['agrouter']['missing']])

    @unittest.skipIf(os.name == 'nt', 'a named pipe')
    def test_an_agrouter_config_that_is_a_pipe_never_stops_the_check_for_codex_or_routed(self):
        pipe = self.tmp / 'agrouter/config'
        pipe.parent.mkdir()
        os.mkfifo(pipe)
        self.fixed_repo()
        codex = self.check(executor='codex', models='fixed')
        self.assertTrue(codex['choices'])
        routed = self.check(executor='claude', models='agrouter')
        self.assertIn('classifier_key', self.names(routed))
        code, text = self.run_command('setup', 'check', '--models', 'agrouter', '--json')
        self.assertEqual(code, 0)
        json.loads(text)

    def test_a_custom_codex_command_outside_a_repository_never_stops_the_check(self):
        cfg = {'codex_command': str(self.bin / 'mine')}
        self.assertIsNone(capabilities.parse_wrapper(None, cfg['codex_command']))
        self.assertTrue(capabilities.custom_command(None, cfg, 'codex'))
        self.program('mine', 'mine 1.0.0')
        self.remove('claude', 'codex')
        with mock.patch.object(gate, 'effective_config', return_value=dict(cfg)):
            result = setupdeps.check(None, executor='claude', models='fixed')
        self.assertNotIn('agent', self.names(result))

    def test_the_key_never_appears_in_an_output(self):
        self.routed_repo()
        with mock.patch.dict(os.environ, {'AGROUTER_CLASSIFIER_API_KEY': KEY}):
            result = self.check(models='agrouter')
            code, text = self.run_command('setup', 'check', '--models', 'agrouter', '--json')
        self.assertNotIn(KEY, text)
        self.assertEqual(code, 0)
        agrouter = next(c for c in result['choices'] if c['name'] == 'agrouter')
        self.assertTrue(agrouter['ready'])


class Command(SetupCase):
    def test_json_prints_one_object_with_the_listed_fields(self):
        code, text = self.run_command('setup', 'check', '--json', '--executor', 'codex',
                                      '--models', 'fixed')
        self.assertEqual(code, 0)
        result = json.loads(text)
        self.assertEqual(sorted(result), sorted(
            ['ok', 'case', 'executor', 'models', 'choices', 'tools', 'ralphex', 'configs',
             'items', 'model_problems']))
        self.assertEqual((result['executor'], result['models']), ('codex', 'fixed'))
        self.assertEqual(sorted(result['ralphex']), sorted(
            ['path', 'version', 'plan_review', 'design', 'session_resume', 'review_resume', 'ok',
             'fix']))
        for row in result['tools']:
            self.assertEqual(sorted(row), ['fix', 'found', 'name', 'ok', 'required', 'version'])

    def test_the_text_output_is_short_and_has_the_case(self):
        code, text = self.run_command('setup', 'check', '--models', 'fixed')
        self.assertEqual(code, 0)
        self.assertIn('case: new', text)
        self.assertIn('models: fixed', text)
        self.assertNotIn('{', text)

    def test_an_unknown_choice_is_refused_by_the_parser(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            cli.build_parser().parse_args(['setup', 'check', '--models', 'router'])
        self.assertEqual(raised.exception.code, 2)


ROUTER_TEMPLATE = (ROOT / 'tests/fixtures/agrouter-template.config').read_text(encoding='utf-8')
RUNNER_TEMPLATE = ('# ralphex configuration\n# claude_command = claude\n# plan_model = opus\n'
                   '# task_model = sonnet\n')


class RepoCase(SetupCase):
    """A case that runs `setup repo` in its temporary repository with fake templates."""
    RUNNER = RUNNER_TEMPLATE

    def setUp(self):
        super().setUp()
        for name, text in (('runner_template', self.RUNNER), ('router_template', ROUTER_TEMPLATE)):
            patch = mock.patch.object(templates, name, return_value=text)
            patch.start()
            self.addCleanup(patch.stop)
        self.backups = self.tmp / 'state/config-backups'

    def repo_command(self, *argv):
        code, text = self.run_command('setup', 'repo', '--json', *argv)
        self.assertNotIn(KEY, text)
        return code, json.loads(text)

    def active(self, name):
        path = self.repo / name
        return {(sec or '', key): value
                for sec, key, value in ini.ini_active(path.read_text(encoding='utf-8'))}


class WriteRepo(RepoCase):
    """`setup repo` for choice 2 (fixed models), `setup models` and `setup user`."""

    def test_each_executor_gets_the_table_values_and_no_router_file(self):
        for executor in setupmodels.EXECUTORS:
            with self.subTest(executor=executor):
                shutil.rmtree(self.repo)
                self.repo.mkdir()
                code, result = self.repo_command('--executor', executor, '--models', 'fixed')
                self.assertEqual(code, 0)
                self.assertEqual((result['ok'], result['models'], result['changed']),
                                 (True, 'fixed', True))
                self.assertEqual([row['state'] for row in result['files']], ['created'] * 2)
                row = setupmodels.for_executor(executor)
                ralphex = self.active('.ralphex/config')
                for key, value in {**row['phases'], **row['review']}.items():
                    self.assertEqual(ralphex[('', key)], value)
                self.assertEqual(self.active('.autopilot/config')[('decision', f'{executor}_model')],
                                 row['decision'])
                self.assertFalse((self.repo / '.agrouter').exists())
                self.assertFalse((self.repo / '.ralphex/scripts').exists())
                cfg = gate.effective_config(str(self.repo))
                self.assertEqual(capabilities.spec_problems(executor, cfg), [])
                self.assertEqual(set(result['values']), {
                    *setupmodels.PHASE_KEYS, *setupmodels.REVIEW_KEYS,
                    f'[decision] {executor}_model'})
        self.assertEqual(ralphex[('', 'executor')], 'codex')
        self.assertEqual(ralphex[('', 'codex_sandbox')], 'danger-full-access')

    def test_a_second_run_changes_nothing(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        before = (self.repo / '.ralphex/config').read_text()
        code, result = self.repo_command('--executor', 'claude')
        self.assertEqual((code, result['changed'], result['models']), (0, False, 'fixed'))
        self.assertEqual([row['state'] for row in result['files']], ['kept', 'kept'])
        self.assertEqual((self.repo / '.ralphex/config').read_text(), before)

    def test_replace_rewrites_only_the_model_command_and_executor_keys(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        path = self.repo / '.ralphex/config'
        text = ini.ini_set(path.read_text(), 'plan_model', 'mine:low')
        text = ini.ini_set(text, 'wait_on_limit', '30m')
        path.write_text(ini.ini_set(text, 'my_own_key', 'keep'))
        self.repo_command('--executor', 'claude')
        self.assertEqual(self.active('.ralphex/config')[('', 'plan_model')], 'mine:low')
        code, result = self.repo_command('--executor', 'claude', '--replace')
        active = self.active('.ralphex/config')
        self.assertEqual(code, 0)
        self.assertEqual(active[('', 'plan_model')],
                         setupmodels.for_executor('claude')['phases']['plan_model'])
        self.assertEqual((active[('', 'wait_on_limit')], active[('', 'my_own_key')]),
                         ('30m', 'keep'))

    def test_a_partial_file_is_merged_and_keeps_its_values_with_a_backup(self):
        self.write(self.repo / '.ralphex/config', 'task_model = mine\nclaude_command = claude\n')
        code, result = self.repo_command('--executor', 'claude')
        self.assertEqual(code, 0)
        active = self.active('.ralphex/config')
        self.assertEqual(active[('', 'task_model')], 'mine')
        self.assertEqual(active[('', 'plan_model')], 'opus:high')
        self.assertEqual(len(list(self.backups.iterdir())), 1)
        self.assertEqual(result['files'][0]['state'], 'updated')

    def test_a_new_repository_needs_models_and_nothing_is_written(self):
        code, result = self.repo_command('--executor', 'claude')
        self.assertEqual((code, result['ok'], result['error']), (2, False, 'models_needed'))
        self.assertIn('--models agrouter', result['text'])
        self.assertIn('--models fixed', result['text'])
        # the fake `git` of this case names a bogus common folder, so only the lock may be there
        for name in ('.ralphex', '.autopilot', '.agrouter'):
            self.assertFalse((self.repo / name / 'config').exists())
            self.assertFalse((self.repo / name / 'scripts').exists())

    def test_the_other_choice_needs_replace(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        before = (self.repo / '.ralphex/config').read_text()
        code, result = self.repo_command('--executor', 'claude', '--models', 'agrouter')
        self.assertEqual((code, result['error']), (2, 'choice_exists'))
        self.assertIn('"fixed"', result['text'])
        self.assertEqual((self.repo / '.ralphex/config').read_text(), before)

    def test_a_global_phase_model_of_the_other_executor_does_not_leak(self):
        self.write(self.tmp / 'ralphex/config', 'plan_model = opus:high\n')
        code, result = self.repo_command('--executor', 'codex', '--models', 'fixed')
        self.assertEqual((code, result['ok']), (0, True))
        self.assertEqual(self.active('.ralphex/config')[('', 'plan_model')], 'gpt-6.2-sol:high')

    def test_a_local_model_of_the_wrong_family_is_an_error(self):
        self.write(self.repo / '.ralphex/config',
                   HEADS['.ralphex/config'] + 'plan_model = opus:high\n')
        code, result = self.repo_command('--executor', 'codex', '--models', 'fixed')
        self.assertEqual((code, result['ok']), (1, False))
        self.assertTrue(any('plan_model' in text for text in result['model_problems']))

    def test_a_merge_of_a_repository_file_with_a_secret_is_refused(self):
        path = self.write(self.repo / '.ralphex/config', f'api_key = {KEY}\n')
        with mock.patch.object(templates, 'in_repository', return_value=True):
            code, text = self.run_command('setup', 'repo', '--executor', 'claude',
                                          '--models', 'fixed', '--json')
        self.assertEqual(code, 1)
        self.assertNotIn(KEY, text)
        self.assertEqual(path.read_text(), f'api_key = {KEY}\n')
        self.assertFalse((self.repo / '.autopilot/config').exists())

    def test_a_refused_merge_of_a_later_file_leaves_every_file_unchanged(self):
        ralphex = self.write(self.repo / '.ralphex/config', 'claude_command = claude\n')
        autopilot = self.write(self.repo / '.autopilot/config', f'api_key = {KEY}\n')
        with mock.patch.object(templates, 'in_repository', return_value=True):
            code, text = self.run_command('setup', 'repo', '--executor', 'claude',
                                          '--models', 'fixed', '--json')
        self.assertEqual(code, 1)
        self.assertNotIn(KEY, text)
        self.assertEqual(ralphex.read_text(), 'claude_command = claude\n')
        self.assertEqual(autopilot.read_text(), f'api_key = {KEY}\n')

    def test_replace_rewrites_a_quoted_decision_model_of_the_autopilot_config(self):
        self.write(self.repo / '.ralphex/config', HEADS['.ralphex/config'] + 'claude_command = claude\n')
        self.write(self.repo / '.autopilot/config',
                   HEADS['.autopilot/config'] + '[decision]\nclaude_model = "old:low"\n')
        want = setupmodels.for_executor('claude')['decision']
        self.repo_command('--executor', 'claude', '--models', 'fixed', '--replace')
        self.assertEqual(self.active('.autopilot/config')[('decision', 'claude_model')], want)
        # the same text, quoted, is not the requested value for a reader that keeps quotes
        self.write(self.repo / '.autopilot/config',
                   HEADS['.autopilot/config'] + f'[decision]\nclaude_model = "{want}"\n')
        self.repo_command('--executor', 'claude', '--models', 'fixed', '--replace')
        self.assertEqual(self.active('.autopilot/config')[('decision', 'claude_model')], want)

    def test_a_folder_that_is_not_a_repository_is_refused(self):
        with mock.patch.object(common, 'git_root', return_value=None), \
                contextlib.redirect_stdout(io.StringIO()):
            args = cli.build_parser().parse_args(['setup', 'repo', '--executor', 'claude',
                                                  '--models', 'fixed'])
            with self.assertRaises(SystemExit) as raised:
                args.fn(args)
        self.assertEqual(raised.exception.code, 1)

    def test_a_merge_keeps_the_value_and_saves_one_backup(self):
        self.write(self.repo / '.autopilot/config', '[timeouts]\ndecide = 5m\n')
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertEqual(len(list(self.backups.iterdir())), 1)
        self.assertEqual(self.active('.autopilot/config')[('timeouts', 'decide')], '5m')

    def test_replace_switches_the_executor_from_codex_to_claude(self):
        self.repo_command('--executor', 'codex', '--models', 'fixed')
        self.assertEqual(self.active('.ralphex/config')['', 'executor'], 'codex')
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed', '--replace')
        active = self.active('.ralphex/config')
        self.assertEqual((code, result['ok']), (0, True))
        self.assertEqual((active['', 'executor'], active['', 'pass_claude_md']),
                         ('claude', 'false'))
        self.assertEqual(gate.effective_config(self.repo)['executor'], 'claude')

    def test_another_executor_needs_replace_and_nothing_is_written(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        before = [(self.repo / name).read_text() for name in ('.ralphex/config', '.autopilot/config')]
        code, result = self.repo_command('--executor', 'codex', '--models', 'fixed')
        self.assertEqual((code, result['error']), (2, 'executor_exists'))
        self.assertIn('"claude"', result['text'])
        after = [(self.repo / name).read_text() for name in ('.ralphex/config', '.autopilot/config')]
        self.assertEqual(after, before)

    def test_the_executor_refusal_never_shows_an_unknown_value(self):
        self.write(self.repo / '.ralphex/config', f'executor = {KEY}\n')
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertEqual((code, result['error']), (2, 'executor_exists'))
        self.assertNotIn(KEY, result['text'])

    @unittest.skipIf(os.name == 'nt', 'a named pipe')
    def test_a_config_link_to_a_pipe_in_the_repository_is_refused_and_never_blocks(self):
        import signal
        pipe = self.repo / 'pipe'
        os.mkfifo(pipe)
        (self.repo / '.autopilot').mkdir()
        (self.repo / '.autopilot/config').symlink_to(pipe)
        signal.alarm(20)  # a blocked read fails the test instead of hanging the run
        self.addCleanup(signal.alarm, 0)
        code, _ = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertNotEqual(code, 0)
        self.assertFalse((self.repo / '.ralphex/config').exists())

    def test_replace_rewrites_the_decision_model_of_the_claude_executor(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        path = self.repo / '.autopilot/config'
        path.write_text(ini.ini_set(path.read_text(), 'claude_model', 'mine', 'decision'))
        self.repo_command('--executor', 'claude')
        self.assertEqual(self.active('.autopilot/config')[('decision', 'claude_model')], 'mine')
        self.repo_command('--executor', 'claude', '--replace')
        self.assertEqual(self.active('.autopilot/config')[('decision', 'claude_model')],
                         setupmodels.for_executor('claude')['decision'])

    def test_a_quoted_executor_counts_as_the_executor(self):
        self.write(self.repo / '.ralphex/config', 'claude_command = claude\nexecutor = "codex"\n')
        code, result = self.repo_command('--executor', 'codex', '--models', 'fixed')
        self.assertEqual((code, result['ok']), (0, True))

    def test_a_default_section_and_a_colon_key_are_replaced_in_place(self):
        self.write(self.repo / '.ralphex/config',
                   'claude_command: claude\n[DEFAULT]\nexecutor: claude\n')
        self.assertEqual(setupdeps.present_choice(str(self.repo)), 'fixed')
        code, result = self.repo_command('--executor', 'codex', '--models', 'fixed', '--replace')
        self.assertEqual((code, result['ok']), (0, True))
        self.assertEqual(gate.effective_config(self.repo)['executor'], 'codex')
        text = (self.repo / '.ralphex/config').read_text(encoding='utf-8')
        self.assertNotIn('executor: claude', text)
        self.assertEqual(text.count('claude_command'), 1)

    def test_a_link_out_of_the_repository_is_never_written(self):
        target = self.write(self.tmp / 'global-config', '# global\n')
        (self.repo / '.autopilot').mkdir()
        try:
            (self.repo / '.autopilot/config').symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest('no symbolic links here')
        code, _ = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertNotEqual(code, 0)
        self.assertEqual(target.read_text(encoding='utf-8'), '# global\n')
        # the link is found before the first write: no file of the other configs is left behind
        self.assertFalse((self.repo / '.ralphex/config').exists())

    def test_a_repeated_decision_section_is_replaced_where_it_is_read(self):
        self.write(self.repo / '.ralphex/config', 'claude_command = claude\n')
        self.write(self.repo / '.autopilot/config', '[decision]\nclaude_model = old:low\n'
                   '[timeouts]\n[decision]\nclaude_model = later:low\n')
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed', '--replace')
        self.assertEqual((code, result['ok']), (0, True))
        wanted = setupmodels.for_executor('claude')['decision']
        self.assertEqual(timing.autopilot_config('decision', str(self.repo))['claude_model'], wanted)
        self.assertEqual(result['values']['[decision] claude_model'], wanted)

    def test_a_merge_keeps_a_colon_key_and_a_default_section_key(self):
        self.write(self.repo / '.ralphex/config',
                   'claude_command: claude\n[DEFAULT]\nwait_on_limit: 37m\nplan_model = "opus"\n')
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertEqual((code, result['ok']), (0, True))
        cfg = gate.effective_config(self.repo)
        self.assertEqual(cfg['wait_on_limit'], '37m')
        self.assertEqual(ini.unquote(cfg['plan_model']), 'opus')
        text = (self.repo / '.ralphex/config').read_text(encoding='utf-8')
        self.assertNotIn('[DEFAULT]', text)

    def test_the_checks_and_the_write_run_under_one_lock(self):
        calls = []

        @contextlib.contextmanager
        def lock(repo):
            calls.append('lock')
            yield
            calls.append('unlock')

        def watch(name, real):
            def run(*args, **kwargs):
                calls.append(name)
                return real(*args, **kwargs)
            return run
        with mock.patch.object(setupwrite, 'config_lock', lock), \
                mock.patch.object(setupwrite, 'choice_for', watch('choice', setupwrite.choice_for)), \
                mock.patch.object(setupwrite, 'check_executor',
                                  watch('executor', setupwrite.check_executor)), \
                mock.patch.object(setupwrite, 'written_values',
                                  watch('values', setupwrite.written_values)):
            code, _ = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertEqual((code, calls), (0, ['lock', 'choice', 'executor', 'values', 'unlock']))

    def test_a_template_only_config_has_made_no_choice(self):
        self.write(self.repo / '.ralphex/config', '# claude_command = claude\n')
        self.assertIsNone(setupdeps.present_choice(str(self.repo)))
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertEqual((code, result['models']), (0, 'fixed'))

    def test_models_prints_both_choices_and_the_values(self):
        code, text = self.run_command('setup', 'models', '--json')
        result = json.loads(text)
        self.assertEqual(code, 0)
        self.assertEqual([row['name'] for row in result['choices']], list(setupmodels.CHOICES))
        self.assertEqual(sorted(result['executors']), ['claude', 'codex'])
        self.assertEqual(result['executors']['claude']['agrouter']['phases']['plan_model'], ':')
        self.assertEqual(result['executors']['codex']['fixed']['decision'],
                         setupmodels.for_executor('codex')['decision'])
        code, text = self.run_command('setup', 'models', '--executor', 'claude', '--models',
                                      'fixed', '--json')
        self.assertEqual(list(json.loads(text)['executors']), ['claude'])
        self.assertEqual(list(json.loads(text)['executors']['claude']), ['fixed'])

    def test_user_init_creates_the_file_once_and_never_overwrites_it(self):
        path = timing.global_autopilot_config()
        code, text = self.run_command('setup', 'user', '--json')
        result = json.loads(text)
        self.assertEqual((result['exists'], result['created']), (False, False))
        self.assertFalse(path.exists())
        code, text = self.run_command('setup', 'user', '--init', '--json')
        result = json.loads(text)
        self.assertEqual((code, result['exists'], result['created']), (0, True, True))
        self.assertIn('[decision]', path.read_text())
        path.write_text('# mine\n')
        code, text = self.run_command('setup', 'user', '--init', '--json')
        self.assertEqual((json.loads(text)['created'], path.read_text()), (False, '# mine\n'))
        self.assertEqual([row['scope'] for row in json.loads(text)['layers']],
                         ['user', 'repository'])


class RoutedRepo(RepoCase):
    """`setup repo --models agrouter` (choice 1)."""
    RUNNER = (ROOT / 'tests/fixtures/ralphex-template.config').read_text(encoding='utf-8')

    def setUp(self):
        super().setUp()
        self.write(self.repo / 'AGENTS.md', 'agents\n')
        self.write(self.repo / 'README.md', 'readme\n')
        self.write(self.repo / 'CLAUDE.md', 'claude\n')

    def routed(self, executor='claude', *extra):
        return self.repo_command('--executor', executor, '--models', 'agrouter', *extra)

    def test_an_unknown_provider_in_the_repository_file_is_never_printed(self):
        self.set_key()
        self.repo_config('.agrouter/config', f'[agrouter]\nclassifier_provider = {KEY}\n')
        code, result = self.routed('claude')
        self.assertNotIn(KEY, json.dumps(result))
        self.assertEqual(result['classifier'], setupwrite.DEFAULT_PROVIDER)

    def test_replace_switches_the_routed_executor_from_codex_to_claude(self):
        self.routed('codex')
        self.assertEqual(self.active('.ralphex/config')['', 'executor'], 'codex')
        code, result = self.routed('claude', '--replace')
        active = self.active('.ralphex/config')
        self.assertEqual((code, result['ok']), (0, True))
        self.assertEqual((active['', 'executor'], active['', 'pass_claude_md']),
                         ('claude', 'false'))

    def test_replace_keeps_the_routing_docs_of_claude_args(self):
        self.routed('codex')
        path = self.repo / '.ralphex/config'
        text = path.read_text(encoding='utf-8')
        old = self.active('.ralphex/config')['', 'claude_args']
        path.write_text(text.replace(old, old.replace('--doc=README.md',
                                                      '--doc=README.md --doc=docs/a.md')),
                        encoding='utf-8')
        code, result = self.routed('claude', '--replace')
        self.assertEqual((code, result['ok']), (0, True))
        args = self.active('.ralphex/config')['', 'claude_args']
        self.assertIn('--doc=docs/a.md', args)
        self.assertEqual(self.active('.ralphex/config')['', 'executor'], 'claude')

    def test_each_executor_gets_the_routed_files(self):
        for executor in setupmodels.EXECUTORS:
            with self.subTest(executor=executor):
                shutil.rmtree(self.repo / '.ralphex', ignore_errors=True)
                shutil.rmtree(self.repo / '.autopilot', ignore_errors=True)
                shutil.rmtree(self.repo / '.agrouter', ignore_errors=True)
                self.set_key()
                code, result = self.routed(executor)
                self.assertEqual((code, result['ok'], result['models']), (0, True, 'agrouter'))
                states = {row['path']: row['state'] for row in result['files']}
                self.assertEqual(set(states.values()), {'created'})
                self.assertEqual(set(states) - {'.ralphex/config', '.autopilot/config',
                                                '.agrouter/config'},
                                 {f'.ralphex/scripts/{name}' for name in templates.wrapper_names(False)})
                ralphex = self.active('.ralphex/config')
                self.assertEqual(ralphex[('', 'claude_command')], 'agrouter')
                self.assertEqual(ralphex[('', 'claude_args')],
                                 'exec claude --doc=AGENTS.md --doc=README.md -- '
                                 '--dangerously-skip-permissions --output-format stream-json '
                                 '--verbose')
                for key in setupmodels.PHASE_KEYS:
                    self.assertEqual(ralphex[('', key)], ':')
                for key in setupmodels.REVIEW_KEYS:
                    self.assertEqual(ralphex[('', key)], '')
                self.assertEqual(ralphex[('', 'wait_on_limit')], '15m')
                self.assertEqual(ralphex[('', 'codex_command')],
                                 f'.ralphex/scripts/{templates.wrapper_names(False)[0]}')
                self.assertIn('hit your usage limit', ralphex[('', 'codex_limit_patterns')])
                self.assertNotIn("You've hit your usage limit", ralphex[('', 'codex_limit_patterns')])
                if executor == 'claude':
                    self.assertEqual((ralphex[('', 'codex_sandbox')],
                                      ralphex[('', 'external_review_tool')]), ('read-only', 'codex'))
                else:
                    self.assertEqual((ralphex[('', 'executor')], ralphex[('', 'pass_claude_md')],
                                      ralphex[('', 'codex_sandbox')],
                                      ralphex[('', 'codex_timeout_ms')]),
                                     ('codex', 'true', 'danger-full-access', '3600000'))
                router = self.active('.agrouter/config')
                self.assertEqual(router[('agrouter', 'classifier_provider')], 'typesafe')
                self.assertEqual(router[('cli.codex.availability.limits', 'error_prefix')],
                                 '"ERROR: agrouter: "')
                self.assertEqual(router[('classifier.typesafe', 'request_tokens')], '128000')
                self.assertEqual(self.active('.autopilot/config').get(('decision', f'{executor}_model')),
                                 None)
                self.assertEqual(gate.required_items(str(self.repo), executor), [])
                self.assertEqual(capabilities.spec_problems(executor, gate.effective_config(
                    str(self.repo))), [])

    def test_the_wrapper_lists_the_docs_and_lands_in_the_repository(self):
        elsewhere = self.tmp / 'elsewhere'
        elsewhere.mkdir()
        os.chdir(elsewhere)
        self.routed()
        # the last file holds the docs: the .py file of the Windows pair, else the .sh file
        wrapper = self.repo / '.ralphex/scripts' / templates.wrapper_names(False)[-1]
        self.assertIn("'AGENTS.md'", wrapper.read_text(encoding='utf-8'))
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_doc_list_holds_only_the_files_that_exist(self):
        (self.repo / 'AGENTS.md').unlink()
        (self.repo / 'README.md').unlink()
        self.routed()
        self.assertEqual(self.active('.ralphex/config')[('', 'claude_args')].split(' -- ')[0],
                         'exec claude --doc=CLAUDE.md')
        (self.repo / 'CLAUDE.md').unlink()
        shutil.rmtree(self.repo / '.ralphex')
        self.routed()
        self.assertEqual(self.active('.ralphex/config')[('', 'claude_args')].split(' -- ')[0],
                         'exec claude')

    def test_the_openai_classifier_is_written_without_the_typesafe_long_context(self):
        code, result = self.routed('claude', '--classifier', 'openai')
        self.assertEqual((code, result['classifier']), (0, 'openai'))
        router = self.active('.agrouter/config')
        self.assertEqual(router[('agrouter', 'classifier_provider')], 'openai')
        self.assertNotIn(('classifier.typesafe', 'long_context'), router)

    def test_a_second_run_keeps_every_value(self):
        self.routed()
        before = {name: (self.repo / name).read_text()
                  for name in ('.ralphex/config', '.agrouter/config', '.autopilot/config')}
        code, result = self.repo_command('--executor', 'claude')
        self.assertEqual((code, result['changed'], result['models']), (0, False, 'agrouter'))
        self.assertEqual({row['state'] for row in result['files']}, {'kept'})
        for name, text in before.items():
            self.assertEqual((self.repo / name).read_text(), text)

    def test_a_missing_agrouter_leaves_its_file_pending_and_the_run_after_the_install_makes_it(self):
        self.remove('agrouter')
        code, result = self.routed()
        self.assertEqual((code, result['ok']), (0, True))
        states = {row['path']: row['state'] for row in result['files']}
        self.assertEqual(states['.agrouter/config'], 'pending')
        self.assertEqual(states['.ralphex/config'], 'created')
        self.assertFalse((self.repo / '.agrouter').exists())
        self.assertEqual([row['item'] for row in result['missing']], ['agrouter', 'classifier_key'])
        self.assertTrue(result['missing'][0]['fix'])
        self.assertIn('autopilot classifier --provider typesafe', result['missing'][1]['fix'])
        self.assertEqual(result['alternative'],
                         'autopilot setup repo --executor claude --models fixed --replace')
        self.assertEqual(self.active('.ralphex/config')[('', 'claude_command')], 'agrouter')
        self.program('agrouter', 'agrouter 1.0.0')
        self.set_key()
        code, result = self.repo_command('--executor', 'claude')
        states = {row['path']: row['state'] for row in result['files']}
        self.assertEqual((code, states['.agrouter/config'], states['.ralphex/config']),
                         (0, 'created', 'kept'))
        self.assertEqual((result['missing'], result['alternative']), ([], None))

    def test_an_unset_key_adds_the_key_row_only(self):
        code, result = self.routed()
        self.assertEqual([row['item'] for row in result['missing']], ['classifier_key'])
        self.assertEqual(result['alternative'],
                         'autopilot setup repo --executor claude --models fixed --replace')
        self.assertEqual(self.active('.agrouter/config')[('agrouter', 'classifier_provider')],
                         'typesafe')

    def test_the_key_row_names_the_chosen_provider_when_the_file_is_pending(self):
        self.remove('agrouter')
        code, result = self.routed('claude', '--classifier', 'openai')
        self.assertIn('--provider openai', result['missing'][1]['fix'])

    def test_no_global_file_and_no_decision_key_is_written(self):
        self.routed()
        self.assertFalse((self.tmp / 'agrouter/config').exists())
        self.assertFalse(timing.global_autopilot_config().exists())
        self.assertNotIn(('decision', 'claude_model'), self.active('.autopilot/config'))

    def test_a_fake_key_in_the_environment_is_never_written_or_printed(self):
        with mock.patch.dict(os.environ, {'AGROUTER_CLASSIFIER_API_KEY': KEY}):
            code, result = self.routed()
        self.assertEqual((code, result['missing']), (0, []))
        for path in self.repo.rglob('*'):
            if path.is_file():
                self.assertNotIn(KEY, path.read_text(encoding='utf-8', errors='replace'))

    def test_the_other_choice_needs_replace_and_replace_keeps_the_router_files(self):
        self.set_key()
        self.routed()
        wrapper = self.repo / '.ralphex/scripts' / templates.wrapper_names(False)[0]
        before = ((self.repo / '.agrouter/config').read_text(), wrapper.read_text())
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed')
        self.assertEqual((code, result['error']), (2, 'choice_exists'))
        self.assertIn('"agrouter"', result['text'])
        code, result = self.repo_command('--executor', 'claude', '--models', 'fixed', '--replace')
        self.assertEqual((code, result['models']), (0, 'fixed'))
        ralphex = self.active('.ralphex/config')
        self.assertEqual(ralphex[('', 'claude_command')], 'claude')
        self.assertEqual(ralphex[('', 'plan_model')],
                         setupmodels.for_executor('claude')['phases']['plan_model'])
        self.assertEqual(((self.repo / '.agrouter/config').read_text(), wrapper.read_text()), before)

    def test_replace_changes_a_fixed_repository_to_routed(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        code, result = self.routed('claude', '--replace')
        self.assertEqual((code, result['models']), (0, 'agrouter'))
        ralphex = self.active('.ralphex/config')
        self.assertEqual((ralphex[('', 'claude_command')], ralphex[('', 'plan_model')]),
                         ('agrouter', ':'))
        self.assertIn('--doc=AGENTS.md', ralphex[('', 'claude_args')])

    def test_an_existing_wrapper_stays_as_it_is(self):
        wrapper = self.write(self.repo / '.ralphex/scripts' / templates.wrapper_names(False)[0],
                             '# mine\n')
        code, result = self.routed()
        self.assertEqual(wrapper.read_text(), '# mine\n')
        self.assertIn('kept', {row['state'] for row in result['files']
                               if row['path'].startswith('.ralphex/scripts/')})

    def test_a_partial_wrapper_pair_is_completed_by_the_next_run(self):
        pair = ['codex-agrouter.cmd', 'codex-agrouter.py']
        mine = self.write(self.repo / '.ralphex/scripts' / pair[0], '@rem mine\n')
        with mock.patch.object(templates, 'wrapper_names', return_value=pair):
            code, result = self.routed()
        self.assertEqual(code, 0)
        self.assertEqual(mine.read_text(), '@rem mine\n')
        states = {row['path']: row['state'] for row in result['files']}
        self.assertEqual((states['.ralphex/scripts/' + pair[0]],
                          states['.ralphex/scripts/' + pair[1]]), ('kept', 'created'))
        self.assertTrue((self.repo / '.ralphex/scripts' / pair[1]).is_file())

    def test_a_routed_repository_with_no_models_option_stays_routed(self):
        self.routed()
        code, result = self.repo_command('--executor', 'claude')
        self.assertEqual((code, result['models']), (0, 'agrouter'))


class Guide(RepoCase):
    """The bare `setup`: the guide for a terminal, driven by scripted stdin lines."""
    RUNNER = (ROOT / 'tests/fixtures/ralphex-template.config').read_text(encoding='utf-8')

    def setUp(self):
        super().setUp()
        self.write(self.repo / 'AGENTS.md', 'agents\n')
        self.set_key()

    def guide(self, *answers, terminal=True):
        """(exit code, stdout, stderr) of the guide with these answer lines."""
        out, err = io.StringIO(), io.StringIO()
        args = cli.build_parser().parse_args(['setup'])
        with mock.patch.object(common, 'git_root', return_value=str(self.repo)), \
                mock.patch.object(setupcmd, 'is_terminal', return_value=terminal), \
                mock.patch.object(sys, 'stdin', io.StringIO(''.join(f'{a}\n' for a in answers))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                args.fn(args)
                code = 0
            except SystemExit as exc:
                code = exc.code
        self.assertNotIn(KEY, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def snapshot(self):
        return {str(p.relative_to(self.repo)): p.read_text(encoding='utf-8')
                for folder in ('.ralphex', '.autopilot', '.agrouter')
                for p in sorted((self.repo / folder).rglob('*')) if p.is_file()}

    def clear(self):
        for folder in ('.ralphex', '.autopilot', '.agrouter'):
            shutil.rmtree(self.repo / folder, ignore_errors=True)

    def test_each_executor_and_choice_writes_what_setup_repo_writes(self):
        for executor in setupmodels.EXECUTORS:
            for number, models in enumerate(setupmodels.CHOICES, 1):
                with self.subTest(executor=executor, models=models):
                    self.clear()
                    code, out, _ = self.guide(executor, number, 'yes')
                    self.assertEqual(code, 0)
                    self.assertIn(setupmodels.LABELS['agrouter'], out)
                    self.assertIn(setupmodels.LABELS['fixed'], out)
                    self.assertIn('autopilot flow start', out)
                    guided = self.snapshot()
                    self.assertTrue(guided)
                    self.clear()
                    self.repo_command('--executor', executor, '--models', models)
                    self.assertEqual(self.snapshot(), guided)

    def test_the_labels_say_recommended_and_never_advanced_or_opt_in(self):
        _, out, _ = self.guide('claude', '1', 'no')
        self.assertIn('(recommended)', out)
        self.assertNotIn('advanced', out.lower())
        self.assertNotIn('opt-in', out.lower())

    def test_an_answer_of_no_writes_nothing(self):
        for answer in ('no', '', 'maybe'):
            with self.subTest(answer=answer):
                code, out, _ = self.guide('claude', '2', answer)
                self.assertEqual(code, 0)
                self.assertEqual(self.snapshot(), {})
                self.assertIn('Nothing is written', out)

    def test_a_gap_found_by_the_confirmed_write_does_not_end_with_the_next_step(self):
        missing = [{'item': 'classifier_key', 'fix': 'set the key'}]
        real = setupwrite.write_repo

        def with_gap(*args, **kwargs):
            return {**real(*args, **kwargs), 'missing': missing}
        with mock.patch.object(setupwrite, 'write_repo', side_effect=with_gap):
            code, out, err = self.guide('claude', '1', 'yes')
        self.assertIn('the choice is not ready', out + err)
        self.assertNotIn('Next: autopilot flow start', out + err)

    def test_a_chosen_executor_that_is_not_installed_does_not_end_with_the_next_step(self):
        self.remove('codex')
        code, out, err = self.guide('codex', '2', 'yes')
        self.assertEqual(code, 1)
        self.assertIn('not ready', out)
        self.assertNotIn('Next: autopilot flow start', out + err)

    def test_the_default_executor_is_claude(self):
        self.guide('', '2', 'yes')
        self.assertEqual(self.active('.ralphex/config')[('', 'claude_command')], 'claude')
        self.assertEqual(self.active('.ralphex/config')[('', 'executor')], 'claude')

    def test_choice_1_with_a_missing_agrouter_lists_it_and_a_no_leaves_no_file(self):
        self.remove('agrouter')
        code, out, _ = self.guide('claude', '1', 'no')
        self.assertEqual(code, 0)
        self.assertIn('missing agrouter', out)
        self.assertIn('--models fixed --replace', out)
        self.assertEqual(self.snapshot(), {})

    def test_choice_1_with_a_missing_agrouter_and_a_yes_writes_fixed_models(self):
        self.remove('agrouter')
        code, out, _ = self.guide('codex', '1', 'yes', 'yes')
        self.assertEqual(code, 0)
        ralphex = self.active('.ralphex/config')
        self.assertEqual(ralphex[('', 'plan_model')],
                         setupmodels.for_executor('codex')['phases']['plan_model'])
        self.assertEqual(ralphex[('', 'claude_command')], 'claude')
        self.assertFalse((self.repo / '.agrouter').exists())

    def test_the_missing_key_is_listed_with_the_key_step_and_never_asked_for(self):
        (self.tmp / 'agrouter/config').unlink()
        code, out, _ = self.guide('claude', '1', 'no')
        self.assertIn('missing classifier_key', out)
        self.assertIn('autopilot classifier --provider', out)
        self.assertNotIn('api_key', out)

    def test_a_terminal_is_needed(self):
        code, out, _ = self.guide(terminal=False)
        self.assertEqual(code, 2)
        for command, _ in setupcmd.COMMAND_LIST:
            self.assertIn(command, out)
        self.assertEqual(self.snapshot(), {})

    def test_the_end_of_the_input_ends_the_guide_with_no_write(self):
        code, out, err = self.guide('claude')
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), {})

    def test_an_unknown_answer_is_asked_again_and_then_refused(self):
        code, out, err = self.guide('claude', 'x', 'y?', 'z')
        self.assertEqual(code, 2)
        self.assertEqual(self.snapshot(), {})

    def test_a_routed_repository_is_not_changed_without_the_explicit_answer(self):
        self.repo_command('--executor', 'claude', '--models', 'agrouter')
        before = self.snapshot()
        code, out, _ = self.guide('claude', 'no', 'yes')
        self.assertEqual(code, 0)
        self.assertIn('already uses the choice "agrouter"', out)
        self.assertEqual(self.snapshot(), before)

    def test_an_explicit_yes_changes_the_choice_with_replace(self):
        self.repo_command('--executor', 'claude', '--models', 'agrouter')
        code, out, _ = self.guide('claude', 'yes', 'yes')
        self.assertEqual(code, 0)
        self.assertIn('--replace', out)
        self.assertEqual(self.active('.ralphex/config')[('', 'claude_command')], 'claude')

    def test_the_guide_needs_a_git_repository(self):
        with mock.patch.object(common, 'git_root', return_value=None):
            args = cli.build_parser().parse_args(['setup'])
            with mock.patch.object(setupcmd, 'is_terminal', return_value=True), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as raised:
                args.fn(args)
        self.assertEqual(raised.exception.code, 2)


class WindowsGitLookup(SetupCase):
    def test_on_windows_a_git_file_in_the_current_folder_never_starts(self):
        folder = self.tmp / 'here'
        folder.mkdir()
        for name in ('git', 'git.cmd'):
            (folder / name).write_text('x', encoding='utf-8')
            (folder / name).chmod(0o755)
        os.chdir(folder)
        with mock.patch.dict(os.environ, {'PATH': str(folder), 'PATHEXT': '.cmd'}), \
                mock.patch.object(gitpath, 'WINDOWS', True), \
                mock.patch.object(gitpath.os.path, 'splitdrive', lambda p: ('C:', p)):
            self.assertIsNone(gitpath.trusted_git(str(folder)))
            # another absolute folder with Git still passes
            other = self.tmp / 'other'
            other.mkdir()
            (other / 'git.cmd').write_text('x', encoding='utf-8')
            (other / 'git.cmd').chmod(0o755)
            os.environ['PATH'] = os.pathsep.join([str(folder), str(other)])
            self.assertEqual(gitpath.trusted_git(str(folder)), str(other / 'git.cmd'))


class LatestRelease(unittest.TestCase):
    """The release lookup names the CLI in its User-Agent and opens no real connection."""

    RELEASES = [{'tag_name': 'v9.0.0-windows.1', 'draft': True},
                {'tag_name': 'v8.0.0'},
                {'tag_name': 'v7.0.0-windows.2'}]

    def lookup(self, **kwargs):
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = json.dumps(self.RELEASES).encode()
        with mock.patch.object(updates.urllib.request, 'urlopen', return_value=reply) as opener:
            tag = updates.latest_release('owner/repo', **kwargs)
        return tag, opener.call_args[0][0]

    def test_the_header_names_the_cli_and_its_version(self):
        tag, req = self.lookup(contains='-windows')
        self.assertEqual(tag, 'v7.0.0-windows.2')   # the draft and the miss are skipped
        self.assertEqual(req.get_header('User-agent'),
                         f'autopilot-cli/{resources.cli_version()}')
        self.assertEqual(req.get_header('Accept'), 'application/vnd.github+json')

    def test_a_missing_cli_version_sends_the_name_only(self):
        with mock.patch.object(resources, 'cli_version', return_value=None):
            _, req = self.lookup()
        self.assertEqual(req.get_header('User-agent'), 'autopilot-cli')

    def test_a_network_error_gives_none(self):
        with mock.patch.object(updates.urllib.request, 'urlopen', side_effect=OSError('down')):
            self.assertIsNone(updates.latest_release('owner/repo'))


if __name__ == '__main__':
    unittest.main()

"""The commands of `autopilot setup` (story 9): `setup check` and its Ralphex capability check.

Every test uses its own temporary home, config and state folders, and a PATH of fake programs
that only print a version. No test starts a real tool or reads a real config. No output holds a
key.
"""
import contextlib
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
from autopilot_driver import cli, common, setupdeps, setupmodels, tools  # noqa: E402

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

    def test_the_bare_setup_is_a_stub_that_fails_clearly(self):
        # task 6 of the plan replaces this stub with the guide, and this test with its own
        code, _ = self.run_command('setup')
        self.assertEqual(code, 2)


if __name__ == '__main__':
    unittest.main()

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
from autopilot_driver import (capabilities, cli, common, gate, ini, setupcmd,  # noqa: E402
                              setupdeps, setupmodels, templates, timing, tools)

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
        self.assertEqual(list(self.repo.iterdir()), [])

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

    def test_replace_rewrites_the_decision_model_of_the_claude_executor(self):
        self.repo_command('--executor', 'claude', '--models', 'fixed')
        path = self.repo / '.autopilot/config'
        path.write_text(ini.ini_set(path.read_text(), 'claude_model', 'mine', 'decision'))
        self.repo_command('--executor', 'claude')
        self.assertEqual(self.active('.autopilot/config')[('decision', 'claude_model')], 'mine')
        self.repo_command('--executor', 'claude', '--replace')
        self.assertEqual(self.active('.autopilot/config')[('decision', 'claude_model')],
                         setupmodels.for_executor('claude')['decision'])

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

    def test_replace_switches_the_routed_executor_from_codex_to_claude(self):
        self.routed('codex')
        self.assertEqual(self.active('.ralphex/config')['', 'executor'], 'codex')
        code, result = self.routed('claude', '--replace')
        active = self.active('.ralphex/config')
        self.assertEqual((code, result['ok']), (0, True))
        self.assertEqual((active['', 'executor'], active['', 'pass_claude_md']),
                         ('claude', 'false'))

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
        wrapper = self.repo / '.ralphex/scripts' / templates.wrapper_names(False)[0]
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


if __name__ == '__main__':
    unittest.main()

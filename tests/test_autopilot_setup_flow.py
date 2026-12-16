"""Story 9, the done-when tests: a setup for each executor and each model choice.

Fixed models need no Agrouter and no key: `setup repo --models fixed` writes configs that pass the
setup gate, that a real `flow start` accepts, and that a decision start reads. The routed choice
(Agrouter) and a routed fixture repository keep working.

The first class runs real driver processes with fake `ralphex.windows`, `agrouter`, `claude`,
`codex` and `gh` programs on a temporary PATH. The other classes start the decision model in this
process, with a fake launch and a fake router. No test starts a real tool, reads a real config or
holds a real key. Every test has its own temporary home, config and state folders.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'cli/autopilot.py'
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import autopilot_ready  # noqa: E402
import autopilot_route  # noqa: E402
from autopilot_driver import (capabilities, cli, decide, gate, ini, routing,  # noqa: E402
                              setupmodels, templates)
import test_autopilot_decide_route as routes  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_decision as decisions  # noqa: E402

REAL_USES_ROUTER = routing.uses_router  # the check that the fixtures of the decision tests patch
FIXTURES = ROOT / 'tests/fixtures'
RUNNER_TEMPLATE = (FIXTURES / 'ralphex-template.config').read_text(encoding='utf-8')
ROUTER_TEMPLATE = (FIXTURES / 'agrouter-template.config').read_text(encoding='utf-8')
GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
          'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
HOST_VARS = ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'ORCA_TERMINAL_HANDLE', 'TMUX_PANE',
             'WEZTERM_PANE', 'KITTY_WINDOW_ID', 'ITERM_SESSION_ID', 'AGROUTER_CLASSIFIER_API_KEY')
EXECUTORS = setupmodels.EXECUTORS
RALPHEX_VERSION = 'ralphex v1.7.0-windows.8'

# One program for each fake tool: `python <this> <name> <args>`. It prints a version for
# `--version` and a logged-in answer otherwise. The fake ralphex dumps the runner template and the
# fake agrouter writes the router template, as the real tools do for `setup repo`.
FAKE = r'''
import json
import os
import shutil
import sys

name, args = sys.argv[1], sys.argv[2:]
fixtures = os.environ['AP_FIXTURES']
if name == 'ralphex.windows' and args[:1] == ['--dump-defaults']:
    os.makedirs(args[1], exist_ok=True)
    shutil.copy(os.path.join(fixtures, 'ralphex-template.config'), os.path.join(args[1], 'config'))
elif name == 'agrouter' and '-p' in args and 'template' in args:
    folder = os.environ['AGROUTER_CONFIG_DIR']
    os.makedirs(folder, exist_ok=True)
    shutil.copy(os.path.join(fixtures, 'agrouter-template.config'), os.path.join(folder, 'config'))
elif name == 'ralphex.windows':
    print(os.environ['AP_RALPHEX_VERSION'])
elif args[:1] == ['--version']:
    print(name + ' 1.0.0')
else:
    print(json.dumps({'loggedIn': True}))
'''


def write_fake_tools(folder, script, names):
    """A program for each name in `folder`, started through the fake script `script`."""
    for name in names:
        if os.name == 'nt':
            (folder / f'{name}.cmd').write_text(
                f'@"{sys.executable}" "{script}" {name} %*\n', encoding='utf-8')
        else:
            path = folder / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" {name} "$@"\n',
                            encoding='utf-8')
            path.chmod(0o755)


def run_setup(*argv):
    """`autopilot setup repo --json <argv>` in this process: (exit code, the JSON object)."""
    args = cli.build_parser().parse_args(['setup', 'repo', '--json', *argv])
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            args.fn(args)
            code = 0
        except SystemExit as exc:
            code = exc.code
    return code, json.loads(out.getvalue())


def active_keys(path):
    """{(section, key): value} of the active lines of a config file."""
    text = Path(path).read_text(encoding='utf-8')
    return {(section or '', key): value for section, key, value in ini.ini_active(text)}


class Base(unittest.TestCase):
    """A new Git repository, a PATH of fake tools with no router, and the driver in a process."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-setupflow-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo, self.bin = self.tmp / 'repo', self.tmp / 'bin'
        self.repo.mkdir()
        self.bin.mkdir()
        script = self.tmp / 'fake_tool.py'
        script.write_text(FAKE, encoding='utf-8')
        self.script = script
        write_fake_tools(self.bin, script, ('ralphex.windows', 'gh', 'claude', 'codex'))
        self.state = self.tmp / 'state'
        self.env = {
            **os.environ, **GIT_ID, **autopilot_ready.NO_SANDBOX_CHECK,
            'PATH': os.pathsep.join([str(self.bin),
                                     autopilot_route.path_without_router(os.environ['PATH'])]),
            'HOME': str(self.tmp / 'home'), 'USERPROFILE': str(self.tmp / 'home'),
            'CODEX_HOME': str(self.tmp / 'home/.codex'),
            'AGROUTER_CONFIG_DIR': str(self.tmp / 'no-router-config'),
            'RALPHEX_CONFIG_DIR': str(self.tmp / 'no-runner-config'),
            'AUTOPILOT_CONFIG': str(self.tmp / 'no-autopilot-config'),
            'AUTOPILOT_STATE_DIR': str(self.state), 'AUTOPILOT_WAKE': 'off',
            'AP_FIXTURES': str(FIXTURES), 'AP_RALPHEX_VERSION': RALPHEX_VERSION,
            'PYTHONUTF8': '1'}
        for name in HOST_VARS:
            self.env.pop(name, None)  # no key, no chat, no terminal tab of the person who tests
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git('init', '-q')
        (self.repo / 'README.md').write_text('readme\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'init')
        self.first = self.git('rev-parse', 'HEAD')

    def fresh(self):
        """The repository as it was at its first commit: no config of an earlier subtest."""
        self.git('reset', '-q', '--hard', self.first)
        self.git('clean', '-fdq')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True,
                              text=True, env=self.env).stdout.strip()

    def ap(self, *args, ok=True, env=None):
        """The driver in its own process: the last JSON line (ok), else (code, that line)."""
        done = subprocess.run([sys.executable, str(DRIVER), *args], cwd=self.repo,
                              env=env or self.env, capture_output=True, text=True,
                              encoding='utf-8', timeout=120)
        lines = done.stdout.strip().splitlines()
        out = json.loads(lines[-1]) if lines else None
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
            return out
        return done.returncode, out


class Processes(Base):
    """Real driver processes: setup, the gate and a flow start with fixed models."""

    def setup_fixed(self, executor):
        return self.ap('setup', 'repo', '--json', '--executor', executor, '--models', 'fixed')

    def test_fixed_models_pass_the_setup_gate_for_each_executor(self):
        for executor in EXECUTORS:
            with self.subTest(executor=executor):
                self.fresh()
                result = self.setup_fixed(executor)
                self.assertEqual((result['ok'], result['models']), (True, 'fixed'))
                ralphex = active_keys(self.repo / '.ralphex/config')
                autopilot = active_keys(self.repo / '.autopilot/config')
                row = setupmodels.for_executor(executor)
                specs = [ralphex[('', key)] for key in setupmodels.PHASE_KEYS]
                specs.append(autopilot[('decision', f'{executor}_model')])
                for spec in specs:
                    self.assertTrue(setupmodels.belongs(executor, spec), spec)
                self.assertEqual(specs[-1], row['decision'])
                cfg = gate.effective_config(str(self.repo))
                self.assertEqual(capabilities.spec_problems(executor, cfg), [])
                self.assertFalse(self.ap('doctor', '--json')['cli_config']['uses_router'])
                self.assertEqual(gate.required_items(str(self.repo), executor), [])
                check = self.ap('setup', 'check', '--json', '--executor', executor)
                self.assertEqual((check['models'], check['items']), ('fixed', []))
                self.assertNotIn('agrouter', [row['name'] for row in check['tools']])

    def test_a_flow_start_passes_the_gate_with_no_agrouter_and_no_key(self):
        for executor in EXECUTORS:
            with self.subTest(executor=executor):
                self.fresh()
                self.setup_fixed(executor)
                self.git('add', '.')
                self.git('commit', '-qm', f'setup {executor}')
                # no `--kind`: the driver starts no conductor, so the flow only passes the gate
                started = self.ap('flow', 'start', '--task', 'add caching')
                self.assertTrue(started['flow'])
                self.assertTrue((self.state / 'flows' / started['flow'] / 'flow.json').exists())
                self.assertFalse((self.repo / '.agrouter').exists())

    def test_a_new_repository_without_the_choice_refuses_and_writes_nothing(self):
        code, out = self.ap('setup', 'repo', '--json', '--executor', 'claude', ok=False)
        self.assertEqual((code, out['ok'], out['error']), (2, False, 'models_needed'))
        self.assertFalse((self.repo / '.ralphex').exists())


class Fixed(decisions.DecisionCase):
    """A decision start in a repository that `setup repo --models fixed` wrote."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(routing, 'uses_router', REAL_USES_ROUTER)
        patcher.start()  # the real check reads the config that setup wrote
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(templates, 'runner_template', return_value=RUNNER_TEMPLATE)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ('.ralphex', '.autopilot'):  # a new repository: setup makes the configs
            shutil.rmtree(self.repo / name, ignore_errors=True)

    def argv_of(self, rec):
        [begun] = decide.read_record(self.flow, rec['id'])['starts']
        return begun, self.launch.calls[-1]['extra']['command']['argv']

    def test_a_decision_start_gets_the_model_of_the_table_for_claude(self):
        self.assertEqual(run_setup('--executor', 'claude', '--models', 'fixed')[0], 0)
        begun, argv = self.argv_of(self.begin())
        model, effort = setupmodels.split_spec(setupmodels.for_executor('claude')['decision'])
        self.assertEqual((begun['source'], begun['model'], begun['effort']),
                         ('config', model, effort))
        self.assertEqual(argv[argv.index('--model') + 1], model)
        self.assertEqual(argv[argv.index('--effort') + 1], effort)

    def test_a_decision_start_gets_the_model_of_the_table_for_codex(self):
        self.assertEqual(run_setup('--executor', 'codex', '--models', 'fixed')[0], 0)
        begun, argv = self.argv_of(self.begin())
        model, effort = setupmodels.split_spec(setupmodels.for_executor('codex')['decision'])
        self.assertEqual((begun['host'], begun['source'], begun['model']),
                         ('codex', 'config', model))
        self.assertEqual(argv[argv.index('-m') + 1], model)
        self.assertIn(f'model_reasoning_effort="{effort}"', argv)


class Routed(routes.RouteCase):
    """Choice 1 (Agrouter) with a fake agrouter, a fake key and a fake router answer."""

    def setUp(self):
        super().setUp()
        for target, name, value in (
                (routing, 'uses_router', REAL_USES_ROUTER),  # the real check reads the config
                (templates, 'runner_template', mock.Mock(return_value=RUNNER_TEMPLATE)),
                (templates, 'router_template', mock.Mock(return_value=ROUTER_TEMPLATE))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.router_bin = Path(self.tmp.name) / 'router-bin'
        self.router_bin.mkdir()
        script = Path(self.tmp.name) / 'fake_tool.py'
        script.write_text(FAKE, encoding='utf-8')
        write_fake_tools(self.router_bin, script, ('agrouter',))
        patcher = mock.patch.dict(os.environ, {'AP_FIXTURES': str(FIXTURES)})
        patcher.start()
        self.addCleanup(patcher.stop)
        tools = Path(self.tmp.name) / 'tools-bin'
        tools.mkdir()
        write_fake_tools(tools, script, ('ralphex.windows', 'gh', 'claude', 'codex'))
        patcher = mock.patch.dict(os.environ, {
            # no real agrouter: the PATH of this computer may hold one
            'PATH': os.pathsep.join([str(tools),
                                     autopilot_route.path_without_router(os.environ['PATH'])]),
            'AP_RALPHEX_VERSION': RALPHEX_VERSION,
            'AGROUTER_CLASSIFIER_API_KEY': autopilot_ready.FAKE_KEY})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ('.ralphex', '.autopilot', '.agrouter'):
            shutil.rmtree(self.repo / name, ignore_errors=True)
        (self.repo / 'AGENTS.md').write_text('agents\n', encoding='utf-8')

    def with_router(self):
        """Put the fake agrouter on the PATH: choice 1 can then make `.agrouter/config`."""
        patcher = mock.patch.dict(os.environ, {
            'PATH': os.pathsep.join([str(self.router_bin), os.environ['PATH']])})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_each_executor_writes_the_routed_files_and_asks_the_router(self):
        self.with_router()
        for executor, answer in (('claude', routes.answer()),
                                 ('codex', routes.answer('gpt-6.2-sol', 'low', cli='codex'))):
            with self.subTest(executor=executor):
                for name in ('.ralphex', '.autopilot', '.agrouter'):
                    shutil.rmtree(self.repo / name, ignore_errors=True)
                code, result = run_setup('--executor', executor, '--models', 'agrouter')
                self.assertEqual((code, result['ok'], result['models']), (0, True, 'agrouter'))
                self.assertEqual(result['missing'], [])
                self.assertEqual(gate.required_items(str(self.repo), executor), [])
                own = self.repo / '.autopilot/config'
                self.assertNotIn(('decision', f'{executor}_model'), active_keys(own))
                with own.open('a', encoding='utf-8') as out:  # a [decision] key must not matter
                    out.write(f'\n[decision]\n{executor}_model = sonnet:low\n')
                self.answers.append(answer)
                before = len(self.runs)
                rec = self.begin(subject={'session': 'no-such-session', 'prompt': f'p-{executor}'})
                [*_, begun] = self.record(rec)['starts']
                self.assertEqual(len(self.runs), before + 1)
                self.assertEqual(begun['source'], 'agrouter')
                self.assertNotEqual(begun['model'], 'sonnet')

    def test_without_agrouter_the_router_file_stays_open_until_the_second_run(self):
        code, result = run_setup('--executor', 'claude', '--models', 'agrouter')
        self.assertEqual(code, 0)
        states = {row['path']: row['state'] for row in result['files']}
        self.assertEqual(states['.agrouter/config'], 'pending')
        self.assertTrue(any(row['item'] == 'agrouter' for row in result['missing']))
        self.assertIn('--models fixed', result['alternative'])
        open_items = [row['item'] for row in gate.required_items(str(self.repo), 'claude')]
        self.assertIn('agrouter', open_items)
        self.assertFalse((self.repo / '.agrouter/config').exists())
        self.with_router()
        code, result = run_setup('--executor', 'claude', '--models', 'agrouter')
        states = {row['path']: row['state'] for row in result['files']}
        self.assertEqual(states['.agrouter/config'], 'created')
        self.assertEqual(result['missing'], [])
        self.assertEqual(gate.required_items(str(self.repo), 'claude'), [])

    def test_without_a_key_the_key_step_is_listed_and_no_key_is_written(self):
        self.with_router()
        env = {name: value for name, value in os.environ.items()
               if name != 'AGROUTER_CLASSIFIER_API_KEY'}
        with mock.patch.dict(os.environ, env, clear=True):
            code, result = run_setup('--executor', 'claude', '--models', 'agrouter')
        self.assertEqual(code, 0)
        self.assertEqual([row['item'] for row in result['missing']], ['classifier_key'])
        self.assertNotIn(autopilot_ready.FAKE_KEY, json.dumps(result))
        for path in (self.repo / '.ralphex/config', self.repo / '.agrouter/config'):
            self.assertNotIn(autopilot_ready.FAKE_KEY, path.read_text(encoding='utf-8'))


class RoutedFixture(Base):
    """A routed repository that stands before setup existed: it keeps passing the gate."""

    def setUp(self):
        super().setUp()
        router = self.tmp / 'router-bin'
        router.mkdir()
        write_fake_tools(router, self.script, ('agrouter',))
        self.env['PATH'] = os.pathsep.join([str(router), self.env['PATH']])
        self.env['AGROUTER_CLASSIFIER_API_KEY'] = autopilot_ready.FAKE_KEY
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, text in (
                ('.ralphex/config', '# ralphex configuration\nclaude_command = agrouter\n'
                                    'claude_args = exec claude --doc=README.md -- '
                                    '--dangerously-skip-permissions --output-format stream-json '
                                    '--verbose\n'),
                ('.agrouter/config', '# agrouter embedded defaults\n'),
                ('.autopilot/config', '# autopilot repository config\n')):
            path = self.repo / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding='utf-8')

    def test_the_routed_fixture_passes_the_gate_and_keeps_its_choice(self):
        self.assertEqual(gate.required_items(str(self.repo), 'claude'), [])
        check = self.ap('setup', 'check', '--json', '--executor', 'claude')
        self.assertEqual((check['models'], check['items']), ('agrouter', []))
        self.assertIn('agrouter', [row['name'] for row in check['tools']])
        self.assertTrue(self.ap('doctor', '--json')['cli_config']['uses_router'])
        before = active_keys(self.repo / '.ralphex/config')
        result = self.ap('setup', 'repo', '--json', '--executor', 'claude')
        self.assertEqual((result['ok'], result['models']), (True, 'agrouter'))
        # the choice and each value that the fixture holds stay; setup only fills missing keys
        after = active_keys(self.repo / '.ralphex/config')
        for key, value in before.items():
            self.assertEqual(after[key], value)
        self.assertEqual(after[('', 'claude_command')], 'agrouter')
        self.assertNotIn(('decision', 'claude_model'), active_keys(self.repo / '.autopilot/config'))
        again = self.ap('setup', 'repo', '--json', '--executor', 'claude')
        self.assertEqual((again['models'], again['changed']), ('agrouter', False))
        self.assertEqual(gate.required_items(str(self.repo), 'claude'), [])


if __name__ == '__main__':
    unittest.main()

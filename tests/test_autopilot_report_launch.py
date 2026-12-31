"""The launch of a report model (`reportlaunch`): a session of kind `report` with no tools.

`Command` and `AdminSettings` ask `new_start` in this process, with the login answer patched. `Runs`
starts the session through `sessions.launch_reserved` in a child process, with a real supervisor and
a fake `claude`, which records its arguments, its folder, its input and its environment. No test
starts a real model, and none reads the administrator settings or the login of this computer:
AUTOPILOT_REPORT_ADMIN_ROOT names a folder of the test. Each test has its own temporary state folder.
CI runs this file (INTEGRATION in scripts/run_tests.py).
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (no state mirror, no watchdog and no report model in tests)
import autopilot_route  # noqa: E402
from autopilot_driver import (  # noqa: E402
    capabilities, common, decidelaunch, flowcmd, flowdone, flows, procinfo, reportlaunch, reportmodel,
    routing, sessions, supervisor, wake, watchdogjob)
import test_autopilot  # noqa: E402  (a module import: its tests do not run twice)
import test_autopilot_guard as guards  # noqa: E402
import test_autopilot_resume_kill as resume_kill  # noqa: E402

kill = resume_kill.kill
SECRET = 'sk-live-0123456789abcdef'
PROMPT = 'PROMPT-4711: explain the changes\nwith a second line: ü\n'
ANSWER = 'ANSWER-4712: the flow added a cache'
FLAGS = ['-p', '--safe-mode', '--strict-mcp-config', '--tools', '', '--no-session-persistence',
         '--session-id']


def personal(folder, **changed):
    """The login answer of a claude.ai login that gets no administrator settings."""
    return {'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty',
            'subscriptionType': 'max', 'configDirectory': str(folder), **changed}


class ReportCase(guards.GuardCase):
    """A repository with no router, a `claude` on the PATH, and a computer with no administrator
    settings."""

    def setUp(self):
        super().setUp()
        autopilot_route.no_router(self)
        self.tools, self.admin, self.config = (self.dir / name for name in ('bin', 'admin', 'claude'))
        for folder in (self.tools, self.config):
            folder.mkdir()
        self.program = test_autopilot.python_tool(self.tools / 'claude', '')
        self.answer = personal(self.config)
        self.home = self.dir / 'home'
        self.patch(mock.patch.dict(os.environ, {
            'PATH': str(self.tools), 'HOME': str(self.home), 'USERPROFILE': str(self.home),
            reportlaunch.ADMIN_ROOT: str(self.admin)}))
        del os.environ[reportlaunch.SWITCH]  # the patch puts it back
        self.login = self.patch(mock.patch.object(
            reportlaunch, 'login', side_effect=lambda program, env: self.answer))
        self.flow()

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def write(self, path, text='{}'):
        """A file of the test, which goes again: the repository belongs to the whole class."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        self.addCleanup(path.unlink, True)
        return path

    def start(self, **counts):
        return reportlaunch.new_start(guards.FLOW, str(self.repo), counts)

    def notes(self):
        return [e for e in common.read_jsonl(common.flow_dir(guards.FLOW) / 'decisions.jsonl')
                if e['kind'] == 'note']


class Command(ReportCase):
    def test_the_command_has_no_tools_and_a_new_identifier_for_each_start(self):
        first, second = self.start(), self.start()
        program, *rest = first['command']['argv']
        self.assertTrue(os.path.samefile(program, self.program))
        self.assertEqual(rest, [*FLAGS, first['target']])
        self.assertEqual(str(uuid.UUID(first['target'])), first['target'])
        self.assertNotEqual(first['target'], second['target'])
        self.assertEqual(first['route']['source'], 'rule')

    def test_no_command_for_the_switch_another_host_or_no_program(self):
        with mock.patch.dict(os.environ, {reportlaunch.SWITCH: 'off'}):
            self.assertEqual(self.start(), {'reason': 'off'})
            with mock.patch.object(watchdogjob, 'in_temp', return_value=False):
                self.assertTrue(reportlaunch.enabled())  # the variable of a user stops nothing
        self.write(self.repo / '.ralphex' / 'config', 'executor = codex\n')
        self.assertEqual(self.start(), {'reason': 'host'})
        (self.repo / '.ralphex' / 'config').unlink()
        with mock.patch.dict(os.environ, {'PATH': str(self.dir)}):
            self.assertEqual(self.start(), {'reason': 'no-cli'})
        theirs = test_autopilot.python_tool(self.repo / 'claude', '')
        self.addCleanup(theirs.unlink)
        with mock.patch.dict(os.environ, {'PATH': str(self.repo)}):
            self.assertEqual(self.start(), {'reason': 'no-cli'})
        self.login.assert_not_called()

    def test_the_environment_has_no_folder_of_the_repository_and_no_autopilot_variable(self):
        path = os.pathsep.join([str(self.repo / 'bin'), str(self.tools)])
        with mock.patch.dict(os.environ, {'PATH': path, 'CLAUDECODE': '1'}):
            env = reportlaunch.environment(routing.clean_machine(str(self.repo)))
        self.assertEqual(env['PATH'], str(self.tools))
        self.assertEqual([n for n in env if n.startswith('AUTOPILOT_') or n == 'CLAUDECODE'], [])

    def test_only_a_report_model_may_have_an_empty_argument(self):
        argv = ['claude', '--tools', '']
        found, _ = decidelaunch.command('report', {'command': {'argv': argv}}, [])
        self.assertEqual(found['argv'], argv)
        for kind, extra in (('decide', {'command': {'argv': argv}}),
                            ('report', {'command': {'argv': ['', '-p']}}),
                            ('report', {'restore_from': guards.OLD})):  # it has no resume
            with self.subTest(kind=kind, extra=extra), contextlib.redirect_stdout(io.StringIO()), \
                    self.assertRaises(SystemExit):
                decidelaunch.command(kind, extra, [])
        self.assertEqual(capabilities.tools_used({'kind': 'report', 'executor': 'claude'}), ['claude'])


class Route(ReportCase):
    def test_no_router_takes_the_decision_model_of_the_config(self):
        config = self.write(self.dir / 'ap.config', '[decision]\nclaude_model = claude-opus-5-5:high\n')
        with mock.patch.dict(os.environ, {'AUTOPILOT_CONFIG': str(config)}):
            found = self.start()
        self.assertEqual(found['command']['argv'][-4:],
                         ['--model', 'claude-opus-5-5', '--effort', 'high'])
        self.assertEqual(found['route']['source'], 'config')

    def routed(self, answer):
        """A start in a repository with a router that gives this answer; the briefs it read."""
        briefs = []

        def decide(kind, brief, host, repo):
            briefs.append((kind, host, Path(brief).read_text(encoding='utf-8')))
            return answer
        with mock.patch.object(routing, 'uses_router', return_value=True), \
                mock.patch.object(routing, 'route_decision', decide), \
                mock.patch.object(wake, 'deliver') as deliver, \
                mock.patch.dict(os.environ, {'AUTOPILOT_WAKE': 'type'}):
            found = self.start(stories=2, commits=9, characters=1200)
        deliver.assert_not_called()
        return found, briefs

    def test_the_router_reads_fixed_text_and_numbers_only(self):
        found, briefs = self.routed({'model': 'claude-sonnet-5-5', 'effort': 'low',
                                     'source': 'agrouter', 'reason': 'x', 'fail': None})
        self.assertEqual(found['command']['argv'][-4:],
                         ['--model', 'claude-sonnet-5-5', '--effort', 'low'])
        self.assertEqual(briefs, [('review', 'claude', reportlaunch.BRIEF
                                   + 'Merged stories: 2\nCommits: 9\nCharacters of the prompt: 1200\n')])
        self.assertEqual(self.notes(), [])

    def test_a_failed_route_takes_the_host_default_with_a_note_and_no_line(self):
        found, _ = self.routed({'model': None, 'effort': None, 'source': 'default',
                                'reason': 'agrouter timed out', 'fail': 'timeout'})
        self.assertEqual(found['command']['argv'][-2:], ['--session-id', found['target']])
        self.assertEqual([n['reason'] for n in self.notes()], ['timeout: agrouter timed out'])


class AdminSettings(ReportCase):
    """Each source of administrator settings, and each one that the driver cannot read."""

    def assert_managed(self):
        self.assertEqual(self.start(), {'reason': 'managed'})

    def test_each_source_starts_no_model(self):
        for path in (self.admin / 'system' / 'managed-settings.json',
                     self.admin / 'system' / 'managed-settings.d' / '10-hooks.json',
                     self.admin / 'system' / 'managed-mcp.json',
                     self.admin / 'preferences' / reportlaunch.PLIST,
                     self.admin / 'preferences' / 'user' / reportlaunch.PLIST,
                     self.admin / 'registry',
                     self.config / 'remote-settings.json',
                     self.home / '.claude' / 'remote-settings.json'):
            with self.subTest(source=path.relative_to(self.dir)):
                self.write(path)
                self.assert_managed()
                path.unlink()
        self.assertIn('command', self.start())  # the empty folders are no source

    def test_a_login_that_can_get_settings_from_the_server_starts_no_model(self):
        for changed in ({'subscriptionType': 'team'}, {'subscriptionType': 'enterprise'},
                        {'subscriptionType': None}, {'authMethod': 'api_key'}, {'loggedIn': False},
                        {'apiProvider': 'bedrock'}, {'configDirectory': None},
                        {'configDirectory': 'relative'}):
            with self.subTest(changed=changed):
                self.answer = personal(self.config, **changed)
                self.assert_managed()
        self.answer = {}  # the status cannot be read
        self.assert_managed()
        self.answer = personal(self.config, subscriptionType='pro')
        self.assertIn('command', self.start())

    def test_a_source_that_cannot_be_read_starts_no_model(self):
        for name in ('lstat', 'listdir'):
            real = getattr(os, name)

            def refuse(path, *args, **kwargs):
                if str(path).startswith(str(self.admin)):
                    raise PermissionError(13, 'denied', str(path))
                return real(path, *args, **kwargs)
            with self.subTest(call=name), mock.patch.object(os, name, refuse):
                self.assert_managed()

    @contextlib.contextmanager
    def system(self, name, wsl=False, registry=None):
        """This computer as the system `name`, with its system folder below the test folder.
        registry: what `winreg.OpenKey` raises (None: the key is there)."""
        folder = self.dir / 'real'
        winreg = types.SimpleNamespace(
            HKEY_LOCAL_MACHINE=1, HKEY_CURRENT_USER=2, CloseKey=mock.Mock(),
            OpenKey=mock.Mock(side_effect=registry))
        with mock.patch.object(watchdogjob, 'in_temp', return_value=False), \
                mock.patch.object(reportlaunch.sys, 'platform', name), \
                mock.patch.dict(reportlaunch.SYSTEM_FOLDERS, dict.fromkeys(
                    reportlaunch.SYSTEM_FOLDERS, str(folder))), \
                mock.patch.object(reportlaunch, 'PREFERENCES', str(self.dir / 'preferences')), \
                mock.patch.object(reportlaunch, 'in_wsl', return_value=wsl), \
                mock.patch.dict(sys.modules, winreg=winreg):
            yield folder

    def test_wsl_is_found_by_the_release_of_the_kernel(self):
        for release, wsl in (('4.4.0-19041-Microsoft', True),
                             ('5.15.90.1-microsoft-standard-WSL2', True), ('6.8.0-45-generic', False)):
            found = types.SimpleNamespace(release=release)
            with self.subTest(release=release), mock.patch.object(
                    reportlaunch.os, 'uname', lambda found=found: found, create=True):
                self.assertEqual(reportlaunch.in_wsl(), wsl)

    def test_each_system_reads_its_own_sources(self):
        gone, denied = FileNotFoundError(2, 'no key'), PermissionError(13, 'denied')
        self.write(self.admin / 'registry')  # the test folder counts in a test only
        for name, facts, managed in (
                ('linux', {}, False), ('linux', {'wsl': True}, True), ('darwin', {}, False),
                ('win32', {'registry': gone}, False), ('win32', {}, True), ('freebsd14', {}, True)):
            with self.subTest(system=name, **facts), self.system(name, **facts):
                self.assertEqual(reportlaunch.on_computer(), managed)
        with self.system('win32', registry=denied):
            self.assertTrue(reportlaunch.managed('claude', {}))
        with self.system('darwin') as folder:
            path = self.write(self.dir / 'preferences' / 'user' / reportlaunch.PLIST)
            self.assertTrue(reportlaunch.on_computer())
            path.unlink()
            self.write(folder / 'managed-settings.json')
            self.assertTrue(reportlaunch.on_computer())


class Checked(guards.GuardCase):
    def test_the_login_status_is_an_object_of_a_good_run_or_nothing(self):
        for result, found in (((0, '{"loggedIn": true}'), {'loggedIn': True}), ((1, '{}'), {}),
                              ((0, 'no JSON'), {}), ((0, '[]'), {}), ((None, common.TIMED_OUT), {})):
            with self.subTest(result=result), \
                    mock.patch.object(common, 'run_quiet', return_value=result) as run:
                self.assertEqual(reportlaunch.login('/x/claude', {'A': 'b'}), found)
                self.assertEqual(run.call_args.args[0], ['/x/claude', 'auth', 'status', '--json'])
                self.assertEqual(run.call_args.kwargs['env'], {'A': 'b'})
                self.assertFalse(os.path.exists(run.call_args.kwargs['cwd']))  # its own folder

    def test_the_supervisor_checks_the_administrator_settings_again(self):
        sdir = self.session(guards.OLD, st={'status': 'starting', 'seq': 0, 'events': []},
                            kind='report', target=str(uuid.uuid4()), flow=None, wake='off',
                            argv=[str(self.dir / 'claude'), *FLAGS], input='', policy={})
        sup = supervisor.Supervisor(sdir)
        self.addCleanup(sup.log.close)
        with mock.patch.object(reportlaunch, 'managed', return_value=True), \
                mock.patch.object(sup, 'start_decision') as start:
            sup.run()
        start.assert_not_called()
        self.assertEqual([(e['kind'], e['decision'], e['status'], e['error'])
                          for e in sup.state['events']], [('decision-end', 'report', 'failed', 'managed')])
        self.assertIsNone(sup.needs_chat())


# the fake Claude Code: the login answer, or one run of the model as its mode says
FAKE = """import json, os, sys, time
sys.path.insert(0, os.environ['FAKE_DRIVER_DIR'])
from autopilot_driver import common
if 'auth' in sys.argv:
    print(os.environ['FAKE_LOGIN'])
    sys.exit()
with open(os.environ['FAKE_STARTS'], 'a', encoding='utf-8') as fh:
    fh.write(json.dumps({'pid': os.getpid(), 'token': common.own_token(), 'argv': sys.argv[1:],
                         'cwd': os.getcwd(), 'files': os.listdir(), 'env': sorted(os.environ),
                         'input': sys.stdin.buffer.read().decode('utf-8')}) + '\\n')
print(os.environ['FAKE_ANSWER'], flush=True)
print(os.environ['FAKE_SECRET'], file=sys.stderr, flush=True)
if os.environ['FAKE_REPORT_MODE'] == 'slow':
    time.sleep(300)
sys.exit(3 if os.environ['FAKE_REPORT_MODE'] == 'fail' else 0)
"""
# a child that starts one report model, as the conductor will: argv flow, input file, time limit
START = """import json, os, sys
sys.path.insert(0, sys.argv[1])
from autopilot_driver import reportlaunch, sessions
flow, given, limit = sys.argv[2:]
found = reportlaunch.new_start(flow, os.getcwd(), {'stories': 1})
sid = sessions.new_session_id('report')
sessions.launch_reserved(sid, 'report', found['target'], [], 0, flow, {
    'command': found['command'], 'input': given, 'timeout_s': float(limit)})
print(json.dumps({'session': sid, 'target': found['target']}))
"""


# a child that makes one step of the report model, as the conductor does: argv flow, input, and a file in
# the place of the driver that the supervisor would run
STEP = """import sys
sys.path.insert(0, sys.argv[1])
from autopilot_driver import reportinput, reportmodel, sessionlaunch
sessionlaunch.SCRIPT = (sys.argv[4:] or [sessionlaunch.SCRIPT])[0]
reportinput.build = lambda info: {'text': sys.argv[3], 'commit': 'a' * 40, 'counts': {'stories': 1}}
print(reportmodel.step(sys.argv[2]))
"""


class ModelCase(resume_kill.SupervisorKilled):
    """A flow, and a fake model under a real supervisor."""

    def setUp(self):
        super().setUp()
        self.tools, self.temp = self.dir / 'bin', self.dir / 'temp'
        self.temp.mkdir()
        test_autopilot.python_tool(self.tools / 'claude', FAKE)
        self.env.update({
            reportlaunch.SWITCH: None, reportlaunch.ADMIN_ROOT: str(self.dir / 'admin'),
            'FAKE_DRIVER_DIR': str(kill.SCRIPTS), 'FAKE_LOGIN': json.dumps(personal(self.dir)),
            'FAKE_ANSWER': ANSWER, 'FAKE_SECRET': SECRET,
            **dict.fromkeys(('TMPDIR', 'TEMP', 'TMP'), str(self.temp))})
        self.id = flows.start_flow('simple', 'add caching', str(self.repo))['flow']

    def start_report(self, mode='ok', timeout_s=300):
        """(session folder, identifier) of a new report session whose model runs in mode."""
        self.env['FAKE_REPORT_MODE'] = mode
        given = self.dir / 'input.txt'
        given.write_bytes(PROMPT.encode('utf-8'))
        res = kill.run_process([sys.executable, '-c', START, str(kill.SCRIPTS), self.id, str(given),
                                str(timeout_s)], self.state, cwd=self.repo, env=self.env,
                               timeout=self.CLI_S)
        self.assertEqual(res.returncode, 0, kill.explain(res))
        found = json.loads(res.stdout.strip().splitlines()[-1])
        return self.state / 'sessions' / found['session'], found['target']

    def files(self, folder):
        """The files with a text that is not clean: the input and the answer."""
        return {path.name for path in (self.dir / 'input.txt', folder / reportlaunch.ANSWER,
                                       common.flow_dir(self.id) / reportmodel.INPUT) if path.exists()}

    def assert_clean(self, folder):
        """The run left no work folder, and no state file holds the error output of the model."""
        self.wait(lambda: not list(self.temp.glob('ap-report-*')), 'the work folder goes')
        files = [p for p in self.state.rglob('*') if p.is_file()]
        self.assertIn(folder / 'output.log', files)
        for path in files:
            self.assertNotIn(SECRET.encode(), path.read_bytes(), path)
        log = (folder / 'output.log').read_text(encoding='utf-8')
        self.assertIn('===== autopilot report model ', log)
        self.assertNotIn(ANSWER, log)



class Runs(ModelCase):
    """One attempt of the model."""

    def test_the_model_reads_its_prompt_in_an_empty_folder_and_has_no_tools(self):
        folder, target = self.start_report()
        st = self.ends(folder, 'done')
        [run] = self.starts()
        self.assertEqual(run['argv'], [*FLAGS, target])
        self.assertEqual((run['files'], run['input']), ([], PROMPT))
        self.assertEqual(Path(run['cwd']).parent, self.temp)
        self.assertEqual([n for n in run['env'] if n.startswith('AUTOPILOT_')], [])
        self.assertEqual((folder / reportlaunch.ANSWER).read_text(encoding='utf-8').strip(), ANSWER)
        self.assertEqual(self.files(folder), {reportlaunch.ANSWER})  # the driver takes it
        if os.name != 'nt':
            self.assertEqual((folder / reportlaunch.ANSWER).stat().st_mode & 0o777, 0o600)
        kinds = [e['kind'] for e in common.read_jsonl(folder / 'events.jsonl')]
        self.assertEqual([k for k in kinds if k.startswith('decision-')],
                         ['decision-start', 'decision-end'])
        self.assertFalse({'wake', 'done', 'failed'} & set(kinds), kinds)
        self.assertNotIn('lingering', st)
        self.assertEqual(common.read_json(folder / 'session.json')['target'], target)
        self.assert_clean(folder)

    def test_a_failed_model_leaves_a_fixed_error_only(self):
        folder, _ = self.start_report('fail')
        self.assertEqual(self.ends(folder, 'failed')['last_error'], 'exit code 3')
        self.assertIn('===== exit code 3 =====', (folder / 'output.log').read_text(encoding='utf-8'))
        self.assertEqual(self.files(folder), set())
        self.assert_clean(folder)

    def test_a_slow_model_ends_at_its_time_limit(self):
        folder, _ = self.start_report('slow', timeout_s=3)
        self.assertEqual(self.ends(folder, 'failed')['last_error'], 'timeout')
        self.assertTrue(all(self.gone(run) for run in self.starts()))
        self.assertEqual(self.files(folder), set())
        self.assert_clean(folder)

    def test_a_stop_deletes_the_input_and_the_answer(self):
        folder, _ = self.start_report('slow')
        self.wait(self.starts, 'the model starts')
        self.cli('stop', folder.name)
        self.ends(folder, 'stopped')
        self.assertEqual(self.files(folder), set())

    @unittest.skipIf(os.name == 'nt', 'a script with an interpreter line')
    def test_a_launcher_never_runs_a_program_of_the_repository(self):
        """`claude` of npm is a script of `env node`: the `node` of the repository is first in PATH."""
        kill.executable(self.tools / 'node', FAKE)
        (self.tools / 'claude').write_text('#!/usr/bin/env node\n', encoding='utf-8')
        mark = self.dir / 'their-node-ran'
        (self.repo / 'tools').mkdir()
        kill.executable(self.repo / 'tools' / 'node', f'open({str(mark)!r}, "w").close()\n')
        self.env['PATH'] = os.pathsep.join([str(self.repo / 'tools'), self.env['PATH']])
        folder, target = self.start_report()
        self.ends(folder, 'done')
        self.assertEqual([run['argv'][1:] for run in self.starts()], [[*FLAGS, target]])
        self.assertFalse(mark.exists())


class Step(ModelCase):
    """`reportmodel` with a real supervisor. Each step of the conductor is a new process."""

    def step(self, *driver, crash=None):
        """One step; what it says about the end: may the flow close?"""
        res = kill.run_process([sys.executable, '-c', STEP, str(kill.SCRIPTS), self.id, PROMPT, *driver],
                               self.state, crash, cwd=self.repo, env=self.env, timeout=self.CLI_S)
        self.assertEqual(res.returncode, 137 if crash else 0, kill.explain(res))
        return None if crash else {'True': True, 'False': False}[res.stdout.split()[-1]]

    def begin(self, mode, crash=None):
        """The session folder of the model that a step started."""
        self.env['FAKE_REPORT_MODE'] = mode
        self.assertFalse(self.step(crash=crash))
        self.wait(self.starts, 'the model starts')
        return self.state / 'sessions' / self.record()['session']

    def record(self):
        return flows.load_flow(self.id)[flowdone.EXPLANATION]

    def assert_over(self, folder, state, reason):
        """The model is over, with no process and no file of it, and nothing starts it again."""
        rec = self.record()
        self.assertEqual((rec['state'], rec['reason'], self.files(folder)), (state, reason, set()))
        self.assertTrue(all(self.gone(run) for run in self.starts()))
        self.assertEqual((common.flow_dir(self.id) / reportmodel.TEXT).exists(), state == 'saved')
        self.assertTrue(self.step())
        self.assertEqual(len(self.starts()), 1)

    def test_a_conductor_that_dies_after_the_launch_loses_no_text(self):
        folder = self.begin('ok', crash='report.launched')
        self.ends(folder, 'done')
        self.assertTrue(self.step())
        self.assertEqual(self.starts()[0]['input'], PROMPT)
        self.assertEqual((common.flow_dir(self.id) / reportmodel.TEXT).read_text(encoding='utf-8'),
                         ANSWER + '\n')
        self.assert_over(folder, 'saved', None)

    def test_a_done_flow_gets_no_report_model(self):
        path = self.state / 'flows' / self.id / 'flow.json'
        common.write_json(path, dict(common.read_json(path), state=flows.DONE))
        given = self.dir / 'input.txt'
        given.write_bytes(PROMPT.encode('utf-8'))
        self.env['FAKE_REPORT_MODE'] = 'ok'
        res = kill.run_process([sys.executable, '-c', START, str(kill.SCRIPTS), self.id, str(given),
                                '300'], self.state, cwd=self.repo, env=self.env, timeout=self.CLI_S)
        self.assertNotEqual(res.returncode, 0, kill.explain(res))
        self.assertIn('it needs no report model', res.stdout + res.stderr)
        self.assertEqual((list(self.state.glob('sessions/*/session.json')), self.starts()), ([], []))

    def test_a_failed_launch_leaves_no_file(self):
        self.env['FAKE_REPORT_MODE'] = 'ok'
        self.assertTrue(self.step(str(self.dir / 'no-driver.py')))
        rec = self.record()
        self.assertEqual((rec['state'], rec['reason'], self.starts()), ('none', 'launch', []))
        self.assertEqual(self.files(self.state / 'sessions' / rec['session']), set())

    def lose(self, folder, spawning=False):
        """The supervisor dies, and the model lives on. spawning: before it saved the pid."""
        self.wait(lambda: self.st(folder).get('child_pid'), 'the pid is saved')
        self.kill_supervisor(folder)
        if spawning:
            common.write_json(folder / 'state.json', dict(
                self.st(folder), child_pid=None, child_token=None, spawning=True))
        self.assertEqual(self.files(folder), {reportmodel.INPUT, reportlaunch.ANSWER})

    def test_a_model_with_no_supervisor_stops_before_the_end(self):
        folder = self.begin('slow')
        self.lose(folder)
        self.assertTrue(self.step())
        self.assert_over(folder, 'none', 'lost')

    @unittest.skipIf(procinfo.process_list() is None, 'no process list')
    def test_a_model_of_no_recorded_pid_is_found_by_its_identifier(self):
        folder = self.begin('slow')
        self.lose(folder, spawning=True)
        self.assertTrue(self.step())
        self.assert_over(folder, 'none', 'lost')

    def test_flow_stop_ends_a_model_with_no_supervisor_first(self):
        folder = self.begin('slow')
        self.lose(folder)
        self.assertFalse(self.st(folder)['status'] in sessions.ENDED)
        real, seen = flowdone.owe_line, []

        def stopped(info):
            seen.append(self.gone(self.starts()[0]))
            real(info)
        with mock.patch.object(flowdone, 'owe_line', stopped):
            self.assertEqual(flowcmd.stop_flow(self.id)['state'], 'stopped')
        self.assertEqual(seen, [True])  # the model ended before the flow was `stopped`
        rec = self.record()
        self.assertEqual((rec['state'], rec['reason'], self.files(folder)), ('none', 'stopped', set()))


if __name__ == '__main__':
    unittest.main()

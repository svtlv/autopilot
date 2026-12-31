"""The flow commands: the start of a flow (`begin_flow`, `flow start --watch`) and a flow stop
during a launch."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'cli/autopilot.py'
sys.path.insert(0, str(DRIVER.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from autopilot_driver import (  # noqa: E402
    cli, common, conductlaunch, flowcmd, flows, jobs, sessions, supervisor, waiting)
from test_autopilot_flows import FlowRepo  # noqa: E402
from test_autopilot_flowwatch import FlowState, TAB  # noqa: E402


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


class LaunchCase(FlowState):
    """A simple flow (self.flow), and start_session with a fake supervisor process."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        usable = {'execution': {'usable': True}, 'code_review': {'tool': None, 'usable': True},
                  'codex_executor': {}}
        for name, value in (('require_tools', 'ralphex'), ('review_capability', usable),
                            ('runner_has_plan_review', True)):
            patcher = unittest.mock.patch.object(sessions, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # no test calls a real launchctl or systemd: the launch uses the plain start
        patcher = unittest.mock.patch.dict(os.environ, {jobs.LAUNCH_METHOD_ENV: 'popen'})
        patcher.start()
        self.addCleanup(patcher.stop)


class StopDuringALaunch(LaunchCase):
    """flow stop while start_session prepares or registers its runner."""

    def test_a_supervisor_that_registers_after_a_stop_starts_no_runner(self):
        sdir = self.state / 'sessions' / '20261201-100000-plan-0001'
        sdir.mkdir(parents=True)
        common.write_json(sdir / 'session.json', {
            'kind': 'plan', 'target': 'x', 'repo': str(self.repo), 'argv': ['ralphex'],
            'cli_args': [], 'flow': self.flow, 'executor': 'claude'})
        common.write_json(sdir / 'state.json', {'status': 'starting', 'seq': 0, 'events': []})
        # the launcher was interrupted: it holds no lock, and the stop finds no pid
        self.assertEqual(flowcmd.stop_flow(self.flow)['state'], 'stopped')
        sup = supervisor.Supervisor(sdir)
        self.addCleanup(sup.log.close)
        with unittest.mock.patch.object(sup, 'attempt') as attempt:
            sup.run()
        attempt.assert_not_called()
        state = common.read_json(sdir / 'state.json')
        self.assertEqual(state['status'], 'stopped')
        self.assertIn('is stopped (flow stop)', state['last_error'])


class StartFlow(FlowRepo):
    """begin_flow and its command, with a fake launch of the conductor."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.plan = self.repo / 'p.md'
        self.plan.write_text('### Task 1: a\n- [ ] a\n', encoding='utf-8')
        self.launch = self.patch(conductlaunch, 'start', side_effect=lambda flow, by: {
            'flow': flow, 'by': by, 'method': 'popen', 'pid': 7})

    def patch(self, target, name, **kwargs):
        patcher = unittest.mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def args(self, *words, task='add caching'):
        args = cli.build_parser().parse_args(['flow', 'start', '--task', task, *words])
        args.cli_args = ['--tasks-only']  # a flag that needs no Codex: CI has none
        return args

    def begin(self, *words):
        """(the result of begin_flow, flow.json)."""
        out = flowcmd.begin_flow(self.args(*words))
        return out, self.flow_json(out['flow'])

    def command(self, args):
        """(exit code, the printed line) of a flow command."""
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out):
            try:
                args.fn(args)
            except SystemExit as exc:
                code = exc.code
        return code, json.loads(out.getvalue())

    def flows(self):
        return sorted(p.name for p in (self.state / 'flows').glob('*'))

    def result(self, flow, kind, stage):
        """What a start gives, with each key of the command."""
        out = {'flow': flow, 'kind': kind, 'stage': stage, 'repo': str(self.repo.resolve()),
               'base_branch': self.branch, 'state_root': str(self.state),
               'flow_dir': str(self.state / 'flows' / flow), 'baseline_files': 1,
               'env': f'AUTOPILOT_STATE_DIR={self.state}'}
        if kind != 'pending':
            out['conductor'] = {'flow': flow, 'by': 'flow-start', 'method': 'popen', 'pid': 7}
        return out

    def test_the_old_arguments_give_the_same_result_and_the_same_output(self):
        plan = ['--plan', str(self.plan)]
        for words, kind, stage in (([], 'pending', 'triage'), (plan, 'pending', 'triage'),
                                   (['--kind', 'simple'], 'simple', 'plan'),
                                   (['--kind', 'complex', *plan], 'complex', 'design')):
            with self.subTest(words):
                self.launch.reset_mock()
                out, info = self.begin(*words)
                self.assertEqual(out, self.result(out['flow'], kind, stage))
                self.assertEqual((info['cli_args'], info.get('conduct', False)),
                                 (['--tasks-only'], kind != 'pending'))
                self.assertEqual(self.launch.call_count, int(kind != 'pending'))
                code, printed = self.command(self.args(*words))
                self.assertEqual((code, printed), (0, self.result(printed['flow'], kind, stage)))

    def test_a_watched_plan_file_is_one_story_and_a_watched_task_waits_for_the_triage(self):
        for words, kind, stage in ((['--plan', 'p.md'], 'simple', 'plan'),
                                   (['--plan', 'p.md', '--kind', 'simple'], 'simple', 'plan'),
                                   (['--kind', 'complex'], 'complex', 'design'),
                                   ([], 'pending', 'triage')):
            with self.subTest(words):
                self.launch.reset_mock()
                out, info = self.begin('--watch', *words)
                self.assertEqual((out['kind'], out['stage']), (kind, stage))
                # the launch intent: the watchdog recovers a start that stopped early
                self.assertEqual(info.get('conduct', False), kind != 'pending')
                self.assertEqual(info['plan'],
                                 str(self.plan.resolve()) if '--plan' in words else None)
                self.assertEqual(self.launch.call_count, int(kind != 'pending'))

    def test_a_watched_plan_file_is_never_an_epic(self):
        gate = self.patch(flowcmd.gate, 'require_ready')
        with self.assertRaisesRegex(flows.FlowError, '--watch --plan starts one story'):
            self.begin('--watch', '--plan', 'p.md', '--kind', 'complex')
        gate.assert_not_called()
        self.assertEqual(self.flows(), [])

    def test_a_watched_start_records_no_chat_to_wake(self):
        """The tab is the shell of the user: the watchdog must not type a line into it."""
        agent = {'id': 'a1', 'bin': '/usr/bin/orca'}
        self.patch(flows, 'own_tab', return_value=TAB)
        self.patch(flows, 'own_agent', return_value=agent)
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'chat-1'
        record = self.patch(flowcmd.chataccount, 'record_chat')
        _, info = self.begin('--watch')
        self.assertEqual([info[k] for k in ('owner', 'tab', 'agent')], [None, None, None])
        record.assert_not_called()
        out, info = self.begin()
        self.assertEqual([info[k] for k in ('owner', 'tab', 'agent')], ['chat-1', TAB, agent])
        record.assert_called_once_with(out['flow'], 'chat-1')

    def test_a_refused_start_is_a_flow_error_and_the_command_prints_it(self):
        for text, where, args in (
                ('not inside a git repository', self.tmp.name, self.args()),
                ('--task is empty', self.repo, self.args(task=' \n ')),
                ('--plan: no such file: gone.md', self.repo, self.args('--plan', 'gone.md'))):
            with self.subTest(text):
                os.chdir(where)
                with self.assertRaises(flows.FlowError) as caught:
                    flowcmd.begin_flow(args)
                self.assertEqual(str(caught.exception), text)
                self.assertEqual(self.command(args), (1, {'error': text}))
        self.assertEqual(self.flows(), [])


class Claims(FlowRepo):
    """The claim of a flow has no step, and a claim of a label ends the other active claims."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']

    def test_a_conductor_claim_ends_an_old_chat_worker_claim(self):
        flows.claim(self.flow, 'chat-worker', 'plan')
        flows.claim(self.flow, 'driver', 'run')
        claims = self.flow_json(self.flow)['workers']
        self.assertEqual((claims['chat-worker']['state'], claims['driver']['state']),
                         ('released', 'active'))
        self.assertIn('ended', claims['chat-worker'])
        status = waiting.status(self.flow)
        self.assertEqual(status['active_claims'], ['driver'])
        self.assertEqual(status['stage'], 'run')
        working = [c['worker'] for c in waiting.status_view(self.flow)['claims']
                   if c.get('activity') == 'working']
        self.assertEqual(working, ['driver'])

    def test_the_claim_and_the_status_hold_no_step(self):
        flows.claim(self.flow, 'driver', 'plan')
        self.assertNotIn('step', self.flow_json(self.flow)['workers']['driver'])
        for claim in waiting.status(self.flow)['claims']:
            self.assertNotIn('step', claim)

    def test_the_same_label_with_the_same_stage_renews_its_claim(self):
        first = flows.claim(self.flow, 'driver', 'plan')
        second = flows.claim(self.flow, 'driver', 'plan')
        self.assertEqual(second['claimed'], first['claimed'])
        self.assertIn('renewed', second)

    def test_a_stopping_flow_ends_its_claim_when_no_live_session_is_left(self):
        flows.claim(self.flow, 'driver', 'run')
        self.edit_flow_json(self.flow, state='stopping')
        out = flowcmd.settle_stop(self.flow)
        self.assertEqual(out['ended_claims'], ['driver'])
        self.assertEqual(out['state'], 'stopped')

    def test_a_stopped_flow_saves_its_commit_count_for_the_report(self):
        git(self.repo, 'checkout', '-qb', 'epic/users')
        git(self.repo, 'commit', '-qm', 'work', '--allow-empty')
        self.edit_flow_json(self.flow, state='stopping', kind='complex', base_branch=self.branch,
                            epic={'branch': 'epic/users'})
        self.assertEqual(flowcmd.settle_stop(self.flow)['state'], 'stopped')
        saved = self.flow_json(self.flow)['report_git']
        self.assertEqual((saved['branch'], saved['base'], saved['commits']),
                         ('epic/users', self.branch, 1))

    def test_a_stopping_flow_keeps_its_claim_while_a_session_is_live(self):
        flows.claim(self.flow, 'driver', 'run')
        self.edit_flow_json(self.flow, state='stopping')
        with unittest.mock.patch.object(flowcmd, 'live_steps', return_value={None}):
            out = flowcmd.settle_stop(self.flow)
        self.assertEqual((out['ended_claims'], out['state']), ([], 'stopping'))
        self.assertNotIn('report_git', self.flow_json(self.flow))
        self.assertEqual(self.flow_json(self.flow)['workers']['driver']['state'], 'active')


if __name__ == '__main__':
    unittest.main()

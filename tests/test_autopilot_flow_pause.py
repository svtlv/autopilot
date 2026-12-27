"""`flow pause`: the states `pausing` and `paused`, what a pause keeps, what it starts no more, and
the continuation point of the conductor record.

The tests start no runner process: a fake session has the pid of this process, so it counts as live.
"""
import contextlib
import io
import os
import sys
import types
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    askdeadline, changeapply, changes, common, conductentry, conductor, conductrec, endpass,
    flowcmd, flowlist, flowreopen, flows, qnudge, questions, recover, side, termreport, termwatch,
    watch)
from autopilot_route import no_router  # noqa: E402
from test_autopilot_guard import own_sleep  # noqa: E402
from test_autopilot_flowwatch import FlowState  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402

RUN = '20261201-100000-run-0001'
PLAN = '20261201-100100-plan-0002'
DECIDE = '20261201-100200-decide-0003'
DAY = 24 * 3600


class Killed(BaseException):
    """A kill: no `except Exception` and no `except (FlowError, OSError)` sees it."""


class PauseCase(FlowState):
    def setUp(self):
        super().setUp()
        default_policy(self)
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)

    def session(self, name, **meta):
        return self.make_session(self.flow, name, **meta)

    def end(self, sdir, status='stopped'):
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, status=status, ended=common.now()))

    def inbox(self, sdir):
        return [common.read_json(path) for path in sorted((sdir / 'inbox').glob('*.json'))]

    def info(self):
        return self.flow_json(self.flow)

    def flow_state(self):
        return self.info()['state']

    def add(self, question='Which store?', recommend=1):
        options = {'options': ['SQLite', 'Files'], 'recommend': recommend} \
            if recommend else {}
        return questions.add(self.flow, 'driver', question, 'fewer services',
                             'choice' if recommend else 'recovery', **options)['qid']

    def question(self, qid):
        return next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)

    def age(self, qid):
        """Put each time of the question far in the past."""
        path = common.flow_dir(self.flow) / 'questions' / f"q{qid.rsplit('.q', 1)[1]}.json"
        q = common.read_json(path)
        q['created'] -= 30 * DAY
        if q.get('shown'):
            q.update(shown=q['shown'] - 30 * DAY, deadline=q['shown'] - 29 * DAY)
        common.write_json(path, q)

    def notes(self):
        return [d['text'] for d in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
                if d.get('kind') == 'note']


class Pause(PauseCase):
    def test_each_runner_gets_a_stop_after_its_task_and_a_decision_model_none(self):
        run, plan = self.session(RUN), self.session(PLAN, kind='plan')
        model = self.session(DECIDE, kind='decide')
        out = flowcmd.pause_flow(self.flow, reason='lunch')
        self.assertEqual(out['state'], 'pausing')
        info = self.info()
        self.assertEqual(info['state'], 'pausing')
        halt = info['halt']
        self.assertEqual((halt['kind'], halt['by'], halt['reason']), ('pause', 'user', 'lunch'))
        self.assertEqual(sorted(halt['sessions']), [RUN, PLAN])
        for sdir in (run, plan):
            self.assertEqual(self.inbox(sdir), [{'stop_after_task': True, 'by': 'autopilot',
                                                 'reason': 'flow pause', 'pause': True}])
        self.assertEqual(self.inbox(model), [])

    def test_a_flow_with_no_runner_is_paused_at_once_and_keeps_its_work(self):
        flows.claim(self.flow, 'driver', 'run')
        qid = self.add()
        out = flowcmd.pause_flow(self.flow)
        self.assertEqual(out['state'], 'paused')
        info = self.info()
        self.assertEqual((info['state'], info['workers']['driver']['state']), ('paused', 'stopped'))
        self.assertIn('paused', info['halt'])
        self.assertEqual(self.question(qid)['state'], 'open')
        self.assertIn('the flow is paused', self.notes())

    def test_a_flow_that_is_not_active_is_refused_and_nothing_is_written(self):
        path = self.state_file()
        for state in ('done', 'stopping', 'stopped', 'pausing', 'paused'):
            with self.subTest(state):
                self.edit_flow_json(self.flow, state=state)
                before = path.read_bytes()
                with self.assertRaisesRegex(flows.FlowError, f'is {state}'):
                    flowcmd.pause_flow(self.flow)
                self.assertEqual(path.read_bytes(), before)

    def state_file(self):
        return common.flow_dir(self.flow) / 'flow.json'

    def test_a_held_flow_starts_no_runner_side_task_or_requeue(self):
        no_router(self)
        for state in flows.PAUSE_STATES:
            with self.subTest(state):
                self.edit_flow_json(self.flow, state=state)
                self.assertIn(f'is {state} (flow pause)', flows.launch_problem(self.flow))
                with self.assertRaisesRegex(flows.FlowError, 'takes no new side task'):
                    side.start(self.flow, 'read the logs', 'claude')
                self.assertIn(f'is {state}', flowreopen.blocker(self.flow))
                self.assertFalse(flowreopen.due(self.flow, self.info()))

    def test_the_conductor_of_a_paused_flow_is_idle(self):
        conductrec.update(self.flow)
        flowcmd.pause_flow(self.flow)
        out = conductentry.conduct(self.flow)
        self.assertEqual((out['conductor'], out['reason']), ('idle', 'the flow is paused'))

    def test_the_command_pauses_the_flow(self):
        out = self.ap('flow', 'pause', '--flow', self.flow, '--reason', 'lunch')
        self.assertEqual(out['state'], 'paused')
        self.assertEqual(self.ap('flow', 'status', '--flow', self.flow)['state'], 'paused')

    def test_pausing_is_written_under_the_queue_lock(self):
        real, held = flowcmd.set_halt, []

        def check(*args):
            with self.assertRaises(common.LockTimeout):
                with watch.queue_lock(self.flow, wait=0):
                    pass
            held.append(True)
            real(*args)
        with mock.patch.object(flowcmd, 'set_halt', check):
            flowcmd.pause_flow(self.flow)
        self.assertEqual(held, [True])


class Settle(PauseCase):
    def status(self):
        with contextlib.redirect_stdout(io.StringIO()):
            flowcmd.cmd_flow_status(types.SimpleNamespace(flow=self.flow))
        return self.flow_state()

    def test_the_flow_is_paused_when_its_last_session_ended(self):
        run, model = self.session(RUN), self.session(DECIDE, kind='decide')
        flowcmd.pause_flow(self.flow)
        self.end(run)
        self.assertEqual(self.status(), 'pausing')  # the decision model finishes its attempt
        self.end(model, 'done')
        self.assertEqual(self.status(), 'paused')
        self.assertEqual(self.info()['halt']['sessions'], [RUN])

    def test_a_kill_before_the_stop_requests_is_repaired_by_flow_status(self):
        run = self.session(RUN)

        def kill(name):
            if name == 'pause.written':
                raise Killed
        with mock.patch.object(common, 'crash_point', kill), self.assertRaises(Killed):
            flowcmd.pause_flow(self.flow)
        self.assertEqual((self.flow_state(), self.inbox(run)), ('pausing', []))
        for _ in range(2):  # the second call finds the queued stop
            self.assertEqual(self.status(), 'pausing')
            self.assertEqual(len(self.inbox(run)), 1)
        self.assertTrue(self.inbox(run)[0]['pause'])
        self.assertEqual(self.info()['halt']['sessions'], [RUN])

    def test_a_queued_stop_gets_no_second_request_and_its_session_is_in_the_halt(self):
        run = self.session(RUN)
        st = common.read_json(run / 'state.json')
        common.write_json(run / 'state.json', dict(st, stop_after=True))
        self.edit_flow_json(self.flow, state='pausing', halt={'kind': 'pause', 'sessions': []})
        flowcmd.settle_stop(self.flow)
        self.assertEqual(self.inbox(run), [])
        self.assertEqual(self.info()['halt']['sessions'], [RUN])

    def test_the_conductor_makes_a_pausing_flow_paused(self):
        conductrec.update(self.flow)
        run = self.session(RUN)
        flowcmd.pause_flow(self.flow)
        self.end(run)
        out = conductor.Conductor(self.flow).step()
        self.assertEqual((out['conductor'], self.flow_state()), ('quiet', 'paused'))


class Timers(PauseCase):
    def old_questions(self):
        shown, plain = self.add(), self.add('Go on?', recommend=None)
        questions.shown(shown)
        self.age(shown)
        self.age(plain)
        return shown, plain

    def test_no_time_of_a_question_runs_in_a_paused_flow(self):
        shown, plain = self.old_questions()
        self.edit_flow_json(self.flow, state='paused')
        questions.list_questions(self.flow)
        self.assertEqual(askdeadline.expire(self.flow), [])
        self.assertIsNone(qnudge.unwatched(self.flow))
        loops = mock.Mock(side_effect=AssertionError('it loops'))
        with mock.patch.object(qnudge, 'wake_chat') as wake_chat, own_sleep(qnudge, loops):
            qnudge.run(self.flow, shown)
        wake_chat.assert_not_called()
        self.assertEqual([self.question(q)['state'] for q in (shown, plain)], ['open', 'open'])
        self.edit_flow_json(self.flow, state='active')  # the same questions end then
        questions.list_questions(self.flow)
        askdeadline.expire(self.flow)
        self.assertNotIn('open', [self.question(q)['state'] for q in (shown, plain)])

    def test_a_pause_between_the_conductor_pass_and_the_expiry_ends_no_question(self):
        plain = self.add('Go on?', recommend=None)
        self.age(plain)
        real = askdeadline.queue_lock

        def lock(flow, wait=None):
            self.edit_flow_json(flow, state='pausing')  # the pause comes before the lock
            return real(flow, wait=wait)
        with mock.patch.object(askdeadline, 'queue_lock', lock):
            self.assertEqual(askdeadline.expire(self.flow), [])
        self.assertEqual(self.question(plain)['state'], 'open')


class Kept(PauseCase):
    def test_a_batch_and_a_change_request_stay_at_their_phase(self):
        conductrec.update(self.flow)
        changes.add(self.flow, None, 'use redis')
        conductrec.update_change(self.flow, 'simple', wanted=['c1'], batch=['c1'],
                                 phase='revising', session=RUN)
        entry = conductrec.change(conductrec.read(self.flow), 'simple')
        flowcmd.pause_flow(self.flow)
        conduct = types.SimpleNamespace(flow=self.flow)
        self.assertFalse(changeapply.route(conduct, conductrec.read(self.flow),
                                           flows.load_flow(self.flow)))
        conductor.Conductor(self.flow).step()
        self.assertEqual(conductrec.change(conductrec.read(self.flow), 'simple'), entry)
        self.assertEqual([v['state'] for v in changes.views(self.flow)], ['recorded'])

    def test_a_side_task_stays_and_a_stop_after_the_pause_marks_it(self):
        no_router(self)
        sid = side.start(self.flow, 'read the logs', 'claude')['id']
        flowcmd.pause_flow(self.flow)
        self.assertEqual(side.tasks_of(self.flow)[sid]['state'], 'running')
        flowcmd.stop_flow(self.flow)
        self.assertEqual(side.tasks_of(self.flow)[sid]['state'], 'stopped')

    def test_a_stop_after_a_pause_keeps_its_sessions_and_cancels_the_questions(self):
        run = self.session(RUN)
        qid = self.add()
        flowcmd.pause_flow(self.flow)
        self.end(run)
        flowcmd.settle_stop(self.flow)
        flowcmd.stop_flow(self.flow)
        info = self.info()
        self.assertEqual((info['state'], info['halt']['kind']), ('stopped', 'stop'))
        self.assertEqual(info['halt']['sessions'], [RUN])
        self.assertEqual(self.question(qid)['state'], 'cancelled')

    def test_a_stop_records_its_live_sessions_and_no_old_ones_of_an_open_flow(self):
        self.edit_flow_json(self.flow, halt={'kind': 'pause', 'sessions': ['old']})
        self.session(PLAN, kind='plan')
        self.session(DECIDE, kind='decide')
        flowcmd.stop_flow(self.flow, after_task=True)
        self.assertEqual(self.info()['halt']['sessions'], [PLAN])


class Point(PauseCase):
    def point(self):
        return conductrec.read(self.flow)['halt_point']

    def record(self):
        conductrec.update(self.flow, stage='run', step='stories',
                          stories={'simple': {'stage': 'run'}})
        return {'stage': 'run', 'step': 'stories', 'state': 'running', 'stories': {'simple': 'run'}}

    def test_a_pause_saves_the_point_and_a_later_stop_keeps_it(self):
        point = self.record()
        flowcmd.pause_flow(self.flow)
        self.assertEqual(self.point(), point)
        flowcmd.stop_flow(self.flow)
        self.assertEqual(self.point(), point)

    def test_the_conductor_saves_the_point_before_its_step_stop(self):
        point = self.record()
        with contextlib.redirect_stdout(io.StringIO()):
            conductor.Conductor(self.flow).stop('a stop answer')
        self.assertEqual((self.point(), conductrec.read(self.flow)['step']), (point, 'stop'))

    def test_the_end_pass_saves_the_point_before_its_step_stop(self):
        point = self.record()
        with mock.patch.object(endpass, 'stop_answer', return_value='a stop answer'), \
                mock.patch.object(common, 'run_quiet', return_value=(0, '')):
            endpass.stop_on_answer(self.flow)
        self.assertEqual(self.point(), point)

    def test_a_record_at_the_step_stop_gives_no_point_and_no_record_gets_none(self):
        conductrec.save_point(self.flow)
        self.assertIsNone(conductrec.read(self.flow))
        conductrec.update(self.flow, step='stop')
        conductrec.save_point(self.flow)
        self.assertIsNone(self.point())


class Views(PauseCase):
    def test_flow_list_recover_the_report_and_the_terminal_watch_show_paused(self):
        self.add()
        flowcmd.pause_flow(self.flow, reason='lunch')
        listed = flowlist.flow_list(str(self.repo))[0]
        self.assertEqual((listed['state'], listed['active']), ('paused', False))
        found = recover.plan(self.flow)
        self.assertEqual((found['items'], found['why']), ([], 'it is paused'))
        self.assertEqual(termreport.result_lines({}, self.info()), ['Result: paused (lunch)'])
        screen = io.StringIO()
        code = termwatch.Watcher(self.flow, io.StringIO(), screen).run()
        self.assertEqual(code, 1)
        self.assertIn('Result: paused (lunch)', screen.getvalue())


if __name__ == '__main__':
    unittest.main()

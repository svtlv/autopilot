"""`flow pause`: the states `pausing` and `paused`, what a pause keeps, what it starts no more, the
continuation point of the conductor record, the stop of a supervisor that waits, and the mark of a
stop of the owner.

The tests start no runner process: a fake session has the pid of this process, so it counts as live.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import types
import unittest
import unittest.mock as mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    askdeadline, changeapply, changes, common, conductentry, conductor, conductrec, control,
    delivery, endpass, flowcmd, flowlist, flowreopen, flows, gitlock, guard, journal, loginwait,
    prhost, qnudge, questions, recover, side, termhead, termwatch, watch)
from autopilot_driver.supervisor.pause import PauseMixin  # noqa: E402
from autopilot_route import no_router  # noqa: E402
from test_autopilot_guard import own_sleep  # noqa: E402
from test_autopilot_flowwatch import FlowState  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402
import test_autopilot_login as login_case  # noqa: E402  (module imports: no test runs twice)
import test_autopilot_restore as restore_case  # noqa: E402

RUN = '20261201-100000-run-0001'
PLAN = '20261201-100100-plan-0002'
DECIDE = '20261201-100200-decide-0003'
REPORT = '20261201-100300-report-0004'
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

    def test_a_report_model_goes_on_and_the_flow_is_paused_after_its_end(self):
        model = self.session(REPORT, kind='report')
        self.assertEqual(flowcmd.pause_flow(self.flow)['state'], 'pausing')
        self.assertEqual((self.inbox(model), self.info()['halt']['sessions']), ([], []))
        self.end(model, 'failed')  # its supervisor ended it at its time limit
        flowcmd.settle_stop(self.flow)
        self.assertEqual((self.flow_state(), self.info()['halt']['sessions']), ('paused', []))

    def test_a_flow_with_no_runner_is_paused_at_once_and_keeps_its_work(self):
        flows.claim(self.flow, 'driver', 'run')
        qid = self.add()
        out = flowcmd.pause_flow(self.flow)
        self.assertEqual(out['state'], 'paused')
        info = self.info()
        self.assertEqual((info['state'], info['workers']['driver']['state']), ('paused', 'stopped'))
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


    def test_a_stop_request_that_fails_is_an_entry_with_the_error(self):
        self.session(RUN)
        with mock.patch.object(flowcmd, 'stop_session', side_effect=OSError('the disk is full')):
            out = flowcmd.pause_flow(self.flow)
        self.assertEqual((out['sessions'], out['state']),
                         ([{'session': RUN, 'error': 'the disk is full'}], 'pausing'))

    def test_a_replaced_run_and_a_run_that_the_user_stopped_get_no_pause(self):
        run = self.session(RUN, status='stopped')
        conductrec.update(self.flow)
        conductrec.update_change(self.flow, 'simple', phase='revising', session=RUN)
        self.assertEqual(flowcmd.batch_runs(self.info()), [RUN])
        common.log_decision(run, kind='note', by='user', text='stop after the current task')
        self.assertEqual(flowcmd.batch_runs(self.info()), [])
        (run / 'decisions.jsonl').unlink()
        self.session(PLAN, status='done', restore_from=RUN)
        self.assertEqual(flowcmd.batch_runs(self.info()), [])


class OnlyWaits(unittest.TestCase):
    """`runner_waits`: a pause stops at once only a runner that does no work."""

    def test_a_limit_wait_that_ended_is_no_wait(self):
        ahead, past = common.now() + DAY, common.now() - 1
        for retry_at, kept, waits in ((ahead, False, True), (past, False, False),
                                      (ahead, True, False)):
            with self.subTest(past=retry_at == past, kept=kept):
                limit = {'handled_by': 'ralphex', 'next_retry_at': retry_at}
                sup = types.SimpleNamespace(state={'limit': limit}, limit_kept=kept)
                self.assertIs(PauseMixin.runner_waits(sup), waits)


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

    def test_a_queued_pause_gets_no_second_request_and_its_session_is_in_the_halt(self):
        run = self.session(RUN)
        st = common.read_json(run / 'state.json')
        common.write_json(run / 'state.json', dict(st, stop_after='pause'))
        self.edit_flow_json(self.flow, state='pausing', halt={'kind': 'pause', 'sessions': []})
        flowcmd.settle_stop(self.flow)
        self.assertEqual(self.inbox(run), [])
        self.assertEqual(self.info()['halt']['sessions'], [RUN])

    def test_a_stop_after_the_task_that_was_queued_before_gets_the_pause_too(self):
        run = self.session(RUN)
        st = common.read_json(run / 'state.json')
        common.write_json(run / 'state.json', dict(st, stop_after=True))  # of a change batch
        self.edit_flow_json(self.flow, state='pausing', halt={'kind': 'pause', 'sessions': []})
        for _ in range(2):  # the second call finds the queued pause
            flowcmd.settle_stop(self.flow)
            self.assertEqual([msg.get('pause') for msg in self.inbox(run)], [True])

    def test_a_late_settle_of_a_stop_changes_nothing_after_a_resume_or_a_new_stop(self):
        stop = {'kind': 'stop', 'sessions': []}
        for state, t in (('active', 1), ('stopping', 2)):
            with self.subTest(state):
                self.edit_flow_json(self.flow, state='stopping', halt=dict(stop, t=1))
                qid = self.add()

                def other(flow):  # other commands end this stop before the lock
                    self.edit_flow_json(flow, state=state, halt=dict(stop, t=t))
                    return False
                with mock.patch.object(flowcmd, 'refuse_changes', other):
                    self.assertIsNone(flowcmd.settle_stop(self.flow))
                self.assertEqual((self.flow_state(), self.question(qid)['state']),
                                 (state, 'open'))

    def test_the_stop_cancels_its_questions_before_a_resume_can_take_the_queue_lock(self):
        self.edit_flow_json(self.flow, state='stopping')
        qid = self.add()
        real, held = questions.delivery.cancel_one, []

        def check(*args):
            with self.assertRaises(common.LockTimeout):
                with watch.queue_lock(self.flow, wait=0):
                    pass
            held.append(self.flow_state())
            real(*args)
        real_edit = flowcmd.edit_flow

        @contextlib.contextmanager
        def edit(flow):
            with real_edit(flow) as info:
                yield info
                if info.get('state') == 'stopped':
                    with self.assertRaises(common.LockTimeout):
                        with watch.queue_lock(flow, wait=0):
                            pass
                    held.append('write')
        with mock.patch.object(questions.delivery, 'cancel_one', check), \
                mock.patch.object(flowcmd, 'edit_flow', edit):
            flowcmd.settle_stop(self.flow)
        self.assertEqual(held, ['stopping', 'write'])
        self.assertEqual(self.question(qid)['state'], 'cancelled')

    def test_a_kill_during_the_cancel_of_the_questions_keeps_the_flow_stopping(self):
        self.edit_flow_json(self.flow, state='stopping')
        qid = self.add()
        with mock.patch.object(questions.delivery, 'cancel_one', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            flowcmd.settle_stop(self.flow)
        self.assertEqual(self.flow_state(), 'stopping')
        flowcmd.settle_stop(self.flow)
        self.assertEqual((self.flow_state(), self.question(qid)['state']), ('stopped', 'cancelled'))

    def test_a_stop_that_a_resume_overtook_ends_no_new_work(self):
        self.session(RUN)
        qid = self.add()

        def resumed(flow, wanted):  # other commands end this stop and resume the flow
            self.edit_flow_json(flow, state='active', reopened=1,
                                workers={'new': {'state': 'active'}})
        with mock.patch.object(flowcmd.side, 'mark_stopped', resumed), \
                mock.patch.object(flowcmd, 'stop_session') as stop:
            out = flowcmd.stop_flow(self.flow)
        stop.assert_not_called()
        self.assertEqual((out['cancelled'], out['stopped_claims']), ([], []))
        self.assertEqual(self.question(qid)['state'], 'open')
        self.assertEqual(self.info()['workers']['new']['state'], 'active')

    def test_a_late_stop_cancels_nothing_while_a_resume_or_a_new_stop_is_at_work(self):
        halted = {'kind': 'stop', 't': 0}
        for state, halt in (('stopped', None), ('stopping', halted)):  # a resume, then a new stop
            with self.subTest(state):
                self.edit_flow_json(self.flow, state='active')
                asked = []

                def overtaken(flow, wanted):  # `reopened` is not written yet
                    kept = halt or self.info()['halt']
                    self.edit_flow_json(flow, state=state, halt=kept,
                                        workers={'new': {'state': 'active'}})
                    asked.append(self.add(f'Again in {state}?'))
                with mock.patch.object(flowcmd.side, 'mark_stopped', overtaken), \
                        mock.patch.object(flowcmd, 'settle_stop', return_value=None):
                    out = flowcmd.stop_flow(self.flow)
                self.assertEqual((out['cancelled'], out['stopped_claims']), ([], []))
                self.assertEqual(self.question(asked[0])['state'], 'open')

    def test_the_side_tasks_are_stopped_before_the_flow_is_stopped(self):
        no_router(self)
        task = side.start(self.flow, 'read the logs', 'claude')['id']
        # the command that stops the flow has not marked the task yet
        self.edit_flow_json(self.flow, state='stopping')
        flowcmd.settle_stop(self.flow)
        self.assertEqual((self.flow_state(), side.tasks_of(self.flow)[task]['state']),
                         ('stopped', 'stopped'))

    def test_a_stop_marks_a_side_task_whose_start_has_not_saved_it_yet(self):
        no_router(self)
        real_mark, real_new = side.mark_stopped, side._new_task
        for killed in (False, True):  # a kill of `start`: only the stop can mark the task then
            with self.subTest(killed=killed):
                self.edit_flow_json(self.flow, state='active')
                entered, threads = threading.Event(), []

                def mark(*args):
                    entered.set()
                    return real_mark(*args)

                def stop_now(*args):  # `flow stop` comes after the check of `start`
                    threads.append(threading.Thread(target=flowcmd.stop_flow, args=(self.flow,)))
                    threads[0].start()
                    self.assertTrue(entered.wait(30))
                    threads[0].join(0.5)  # it waits for side.lock, which `start` holds here
                    return real_new(*args)

                def crash(name):
                    if killed and name == 'side.placed':
                        raise Killed
                with mock.patch.object(flowcmd.side, 'mark_stopped', mark), \
                        mock.patch.object(side, '_new_task', stop_now), \
                        mock.patch.object(common, 'crash_point', crash):
                    with self.assertRaises(Killed if killed else flows.FlowError):
                        side.start(self.flow, 'read the logs', 'claude')
                    threads[0].join(30)
                states = {t['state'] for t in side.tasks_of(self.flow).values()}
                self.assertEqual(states, {'stopped'})

    def test_a_late_stop_marks_no_side_task_that_started_after_a_resume(self):
        no_router(self)
        real, started = side.mark_stopped, []

        def resumed(flow, wanted):  # other commands end this stop, resume and start a side task
            self.edit_flow_json(flow, state='active', reopened=1)
            started.append(side.start(flow, 'read the logs', 'claude')['id'])
            return real(flow, wanted)
        with mock.patch.object(flowcmd.side, 'mark_stopped', resumed):
            flowcmd.stop_flow(self.flow)
        self.assertEqual(side.tasks_of(self.flow)[started[0]]['state'], 'running')

    def test_a_late_pause_sends_nothing_to_the_runners_of_a_resumed_flow(self):
        run = self.session(RUN)

        def resume():  # other commands end the pause and resume the flow
            self.edit_flow_json(self.flow, state='active', reopened=1)
        with mock.patch.object(common, 'crash_point',
                               lambda name: name == 'pause.written' and resume()):
            self.assertEqual(flowcmd.pause_flow(self.flow)['sessions'], [])
        self.assertEqual(self.inbox(run), [])

        real = flowcmd.halt_ids
        for state, t in (('active', 1), ('pausing', 2)):  # a resume, then also a new pause
            with self.subTest(state):
                self.edit_flow_json(self.flow, state='pausing', halt={'kind': 'pause', 't': 1})

                def late(flow):
                    self.edit_flow_json(flow, state=state, halt={'kind': 'pause', 't': t})
                    return real(flow)
                with mock.patch.object(flowcmd, 'halt_ids', late):
                    self.assertIsNone(flowcmd.settle_stop(self.flow))
                self.assertEqual((self.inbox(run), self.flow_state()), ([], state))

    def test_no_resume_comes_during_the_refusal_of_the_change_requests(self):
        flow_lock = common.flow_dir(self.flow) / 'flow.lock'
        self.edit_flow_json(self.flow, state='stopping', kind='simple')
        seen = []

        def refuse(flow, *args, **kwargs):
            seen.append(bool(common.lock_owner(flow_lock)))
        with mock.patch.object(flowcmd.changes, 'pending', return_value=[{'id': 'c1'}]), \
                mock.patch.object(flowcmd.changes, 'refuse', refuse), \
                mock.patch.object(flowcmd, 'open_batch', return_value=False):
            flowcmd.refuse_changes(self.flow)
        self.assertEqual(seen, [True])

        def route(conductor, rec, info):
            seen.append(conductrec.locked(conductor.flow))
            return False
        with mock.patch.object(flowcmd, 'open_batch', return_value=True), \
                mock.patch.object(flowcmd.changeapply, 'route', route):
            self.assertFalse(flowcmd.refuse_changes(self.flow))
        self.assertEqual(seen, [True, True])
        self.edit_flow_json(self.flow, state='active')  # resumed: nothing is refused
        for batch in (False, True):
            with self.subTest(batch=batch), \
                    mock.patch.object(flowcmd.changes, 'pending', return_value=[{'id': 'c1'}]), \
                    mock.patch.object(flowcmd.changes, 'refuse', refuse), \
                    mock.patch.object(flowcmd.changeapply, 'route', route), \
                    mock.patch.object(flowcmd, 'open_batch', return_value=batch):
                self.assertFalse(flowcmd.refuse_changes(self.flow))
        self.assertEqual(seen, [True, True])

    def test_a_git_command_or_a_child_of_a_killed_publish_keeps_the_flow_pausing(self):
        ops = self.session(RUN, status='done') / 'ops'
        with gitlock.git_lock(self.flow):
            self.assertEqual(flowcmd.pause_flow(self.flow)['state'], 'pausing')
        self.assertEqual(self.status(), 'paused')
        self.edit_flow_json(self.flow, state='active')
        journal = common.make_dirs(ops) / 'publish-1.json'
        common.write_json(journal, {'kind': 'publish', 'children': [
            {'label': 'gh pr create', 'pid': os.getpid(), 'token': common.own_token()}]})
        self.assertEqual(flowcmd.pause_flow(self.flow)['state'], 'pausing')
        self.assertEqual(self.status(), 'pausing')
        journal.unlink()  # the publish ended
        self.assertEqual(self.status(), 'paused')

    def test_a_create_of_the_final_request_keeps_a_held_flow_until_it_ends(self):
        """A killed publish left its `pr create` at work: the journal `final-request` of the flow."""
        folder = journal.ops_dir(flow=self.flow)
        for halt, held, ended in ((flowcmd.pause_flow, 'pausing', 'paused'),
                                  (flowcmd.stop_flow, 'stopping', 'stopped')):
            with self.subTest(held):
                child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
                self.addCleanup(child.wait)
                self.addCleanup(child.kill)
                with journal.op_lock(folder, prhost.FINAL_KIND):
                    journal.begin(folder, prhost.FINAL_KIND).watched(
                        lambda: common.child_started('pr-create', child.pid))
                self.assertEqual(halt(self.flow)['state'], held)
                self.assertEqual(self.status(), held)
                child.kill()
                child.wait()
                self.assertEqual(self.status(), ended)
                self.edit_flow_json(self.flow, state='active')
                (folder / 'final-request.json').unlink()

    def test_the_conductor_makes_a_pausing_flow_paused(self):
        conductrec.update(self.flow)
        run = self.session(RUN)
        flowcmd.pause_flow(self.flow)
        self.end(run)
        out = conductor.Conductor(self.flow).step()
        self.assertEqual((out['conductor'], self.flow_state()), ('quiet', 'paused'))


    def test_a_stop_after_the_task_settles_an_expired_session_question_of_a_lost_runner(self):
        run = self.session(RUN)
        st = common.read_json(run / 'state.json')
        common.write_json(run / 'state.json', dict(st, status='waiting', waiting={
            'id': 1, 'kind': 'question', 'question': 'Which?', 'options': ['SQLite', 'Files']}))
        asked = questions.add(self.flow, 'driver', 'Which store?', 'fewer services', 'choice',
                              recommend=1, session=RUN, prompt=1)['qid']
        questions.shown(asked)
        flowcmd.stop_flow(self.flow, after_task=True)
        self.age(asked)
        ended = subprocess.Popen([sys.executable, '-c', ''])
        ended.wait()
        common.write_json(run / 'state.json',
                          dict(common.read_json(run / 'state.json'), pid=ended.pid))
        flowcmd.settle_stop(self.flow)  # the settle takes an operation lock: not under git_lock
        self.assertEqual(self.flow_state(), 'stopped')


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

    def test_a_question_that_is_not_asked_stays_open_while_the_flow_is_held_by_a_pause(self):
        with mock.patch.dict(os.environ, {'AUTOPILOT_TIMEOUTS': 'decide=0'}):
            for state in flows.PAUSE_STATES:
                with self.subTest(state):
                    self.edit_flow_json(self.flow, state=state)
                    qid = questions.add(self.flow, 'driver', f'Implement in {state}?', 'why',
                                        'decide', kind='yesno', recommend=1)['qid']
                    self.assertEqual(self.question(qid)['state'], 'open')
            self.edit_flow_json(self.flow, state='active')  # the resume takes it
            questions.list_questions(self.flow)
            self.assertEqual({q['state'] for q in flows.flow_questions(self.flow)}, {'answered'})

    def test_a_stop_after_a_long_pause_cancels_the_questions_and_answers_none(self):
        for after_task in (False, True):
            with self.subTest(after_task=after_task):
                self.edit_flow_json(self.flow, state='active')
                shown = self.add(f'Which store, {after_task}?')
                questions.shown(shown)
                self.age(shown)
                self.edit_flow_json(self.flow, state='paused')
                flowcmd.stop_flow(self.flow, after_task=after_task)
                q = self.question(shown)
                self.assertEqual((q['state'], q['answer']), ('cancelled', None))

    def test_only_a_session_question_of_a_stop_after_the_task_takes_its_time(self):
        session = {'session': 's'}
        for state in flows.HELD_STATES:
            with self.subTest(state):
                info = {'state': state, 'stop': {'after_task': True}}
                self.assertEqual(flows.takes_auto(info, session), state == 'stopping')
                self.assertFalse(flows.takes_auto(info, {'session': None}))
                self.assertFalse(flows.takes_auto(dict(info, stop={}), session))
        self.assertTrue(flows.takes_auto({'state': 'active'}, {}))

    def test_after_a_stop_after_the_task_a_session_question_passes_a_driver_question(self):
        run = self.session(RUN)
        st = common.read_json(run / 'state.json')
        common.write_json(run / 'state.json', dict(st, status='waiting', waiting={
            'id': 1, 'kind': 'question', 'question': 'Which?', 'options': ['SQLite', 'Files']}))
        driver = self.add('Go on?')
        asked = questions.add(self.flow, 'driver', 'Which store?', 'fewer services', 'choice',
                              recommend=1, session=RUN, prompt=1)['qid']
        questions.shown(driver)
        flowcmd.stop_flow(self.flow, after_task=True)
        self.age(driver)
        self.assertEqual(flows.queue_summary(self.flow)['head'], asked)  # status and list
        listed = questions.list_questions(self.flow)
        self.assertEqual((listed['head'], [q['position'] for q in listed['questions']]),
                         (asked, [2, 1]))
        # no watcher: the conductor stays while the runner waits, and it starts the timer
        process = conductor.Conductor(self.flow)
        self.assertIsNone(process.step())
        self.assertEqual(self.question(asked)['shown_by'], 'driver')
        self.age(asked)
        process.step()
        self.assertEqual([self.question(q)['state'] for q in (driver, asked)],
                         ['open', 'answered'])
        self.assertEqual(self.question(asked)['answer']['by'], 'auto')
        self.assertEqual(process.step()['conductor'], 'quiet')  # no runner waits any more

    def test_a_stop_writes_its_state_under_the_queue_lock(self):
        real, seen = flowcmd.queue_lock, []

        @contextlib.contextmanager
        def lock(flow, wait=None):
            with real(flow, wait=wait):
                before = self.flow_state()
                yield
                seen.append((before, self.flow_state()))
        with mock.patch.object(flowcmd, 'queue_lock', lock):
            flowcmd.stop_flow(self.flow, after_task=True)
        self.assertEqual(seen[0], ('active', 'stopping'))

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

    def test_a_running_side_task_can_end_in_a_paused_flow(self):
        no_router(self)
        sid = side.start(self.flow, 'read the logs', 'claude')['id']
        flowcmd.pause_flow(self.flow)
        result = self.state / 'result.md'
        result.write_text('the logs are clean\n', encoding='utf-8')
        self.assertFalse(side.done(self.flow, sid, str(result))['already'])
        self.assertEqual((side.tasks_of(self.flow)[sid]['state'], self.flow_state()),
                         ('done', 'paused'))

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


    def test_a_stop_ends_the_report_model_and_no_resume_continues_it(self):
        self.session(REPORT, kind='report')
        stops = []

        def stop(sdir, **kwargs):
            stops.append((sdir.name, kwargs['after_task']))
            self.end(sdir)
            return {'session': sdir.name}
        with mock.patch.object(flowcmd, 'stop_session', stop):
            flowcmd.stop_flow(self.flow)
        info = self.info()
        self.assertEqual((stops, info['state']), ([(REPORT, False)], 'stopped'))
        self.assertEqual((info['halt']['sessions'], info['halt']['models']), ([], [REPORT]))


class Point(PauseCase):
    def point(self):
        return conductrec.read(self.flow)['halt_point']

    def record(self):
        conductrec.update(self.flow, stage='run', step='stories',
                          stories={'simple': {'stage': 'run'}})
        return {'stage': 'run', 'step': 'stories', 'state': 'running', 'stories': {'simple': 'run'}}

    def test_a_kill_after_the_new_state_leaves_no_point_of_an_older_halt(self):
        real = conductrec.save_point

        def save(flow):
            if self.flow_state() != 'active':
                raise Killed  # the call after the write of the new state
            real(flow)
        for halt in (flowcmd.pause_flow, flowcmd.stop_flow):
            with self.subTest(halt=halt.__name__):
                point = self.record()
                conductrec.update(self.flow, halt_point={'step': 'design', 'stage': 'design'})
                self.edit_flow_json(self.flow, state='active')
                with mock.patch.object(conductrec, 'save_point', save), self.assertRaises(Killed):
                    halt(self.flow)
                self.assertEqual(self.point(), point)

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
        self.assertRegex(termhead.result_line({}, self.info()),
                         r'^\*\*Result:\*\* paused \(lunch\) · no branch · \d+ min$')
        screen = io.StringIO()
        code = termwatch.Watcher(self.flow, io.StringIO(), screen).run()
        self.assertEqual(code, 1)
        self.assertIn('**Result:** paused (lunch) · ', screen.getvalue())


class OwnerStop(PauseCase):
    def test_a_stop_of_a_moved_session_marks_the_new_one_also_after_a_kill(self):
        old = self.session(RUN)
        self.end(old)
        new = self.session(PLAN, restore_from=RUN, restart_by='watchdog')
        write = common.atomic_write

        def kill(path, *args, **kwargs):
            if Path(path).parent.name == 'inbox':  # after the mark, before the stop request
                raise Killed
            return write(path, *args, **kwargs)
        with mock.patch.object(common, 'atomic_write', kill), self.assertRaises(Killed):
            control.stop_session(old, after_task=True, owner=True)
        self.assertEqual((guard.owner_stopped(old), guard.owner_stopped(new)), (False, True))
        self.assertEqual(self.inbox(new), [])
        control.stop_session(new, cancel=True, owner=True)
        self.assertFalse(guard.owner_stopped(new))

    def test_only_the_owner_marks_and_a_refused_stop_marks_nothing(self):
        live, ended = self.session(RUN), self.session(PLAN, kind='plan')
        self.end(ended)
        control.stop_session(live, after_task=True)
        self.assertFalse(guard.owner_stopped(live))
        with self.assertRaisesRegex(flows.FlowError, 'not running'):
            control.stop_session(ended, after_task=True, owner=True)
        self.assertFalse(guard.owner_stopped(ended))
        lost = self.session('r3')  # a run whose supervisor is gone, with no end status
        st = common.read_json(lost / 'state.json')
        common.write_json(lost / 'state.json', dict(st, status='running', pid=None))
        with self.assertRaisesRegex(flows.FlowError, 'not running'):
            control.stop_session(lost, after_task=True, owner=True)
        self.assertFalse(guard.owner_stopped(lost))


class SupervisorWaits(login_case.LoginCase):
    """A supervisor in this process, with fake attempts."""

    def pause(self, sid):
        self.send(sid, stop_after_task=True, by='autopilot', reason='flow pause', pause=True)

    def test_a_pause_during_a_login_wait_keeps_the_login_question(self):
        sup = self.session()
        self.actions = [lambda: self.pause(login_case.A)]
        sup.run()
        st, qid = self.saved(login_case.A), self.open_question()['qid']
        self.assertEqual((st['status'], st['paused'], st['login']['qid']), ('stopped', True, qid))
        self.assertEqual(self.attempts, [login_case.A])
        self.assertNotIn('held_prompt', st)
        loginwait.release(login_case.FLOW, qid, login_case.B, 'its run is stopped')
        self.assertEqual(self.open_question()['qid'], qid)  # the paused session waits for it
        common.write_json(self.folder(login_case.A) / 'state.json', dict(st, pid=None))
        control.stop_session(self.folder(login_case.A), owner=True)
        self.assertEqual(self.asked()[0]['state'], 'cancelled')  # the owner stop releases it

    def test_a_pause_ends_a_restart_delay_at_once(self):
        os.environ['AUTOPILOT_BACKOFF'] = '600'
        sup = self.session(attempts=(('error: boom', 1, None),), max_restarts=5)
        self.pause(login_case.A)
        sup.run()
        st = self.saved(login_case.A)
        self.assertEqual((st['status'], st['paused'], st['stopped_after']),
                         ('stopped', True, 'the pause'))
        self.assertEqual(self.attempts, [login_case.A])


class RestoredPause(restore_case.RestoreCase):
    def send(self, sup, n, **message):
        common.atomic_write(sup.sdir / 'inbox' / f'{n}.json', json.dumps(message))

    def test_only_a_held_flow_keeps_the_queued_stop_of_a_pause(self):
        self.assertNotIn('stop_after', self.resumed(self.lost(stop_after='pause')).state)
        self.assertIs(self.resumed(self.lost(stop_after=True)).state['stop_after'], True)
        path = common.make_dirs(common.flow_dir(restore_case.FLOW)) / 'flow.json'
        common.write_json(path, {'flow': restore_case.FLOW, 'state': 'pausing'})
        sup = self.resumed(self.lost(stop_after='pause'), flow=restore_case.FLOW)
        self.assertEqual(sup.state['stop_after'], 'pause')

    def test_a_resumed_flow_drops_the_queued_stop_of_its_flow_stop(self):
        path = common.make_dirs(common.flow_dir(restore_case.FLOW)) / 'flow.json'
        flow = {'flow': restore_case.FLOW, 'state': 'stopped',
                'halt': {'kind': 'stop', 'sessions': [restore_case.OLD]}}

        def restored():
            return self.resumed(self.lost(stop_after=True), flow=restore_case.FLOW).state
        common.write_json(path, flow)
        self.assertIs(restored()['stop_after'], True)  # the flow is still held
        common.write_json(path, dict(flow, state='active'))
        self.assertNotIn('stop_after', restored())
        self.cases += 1  # the owner stopped this session too: its stop stays
        self.write(restore_case.OLD, self.lost(stop_after=True), flow=restore_case.FLOW)
        guard.mark_owner_stop(self.folder(restore_case.OLD))
        self.write(restore_case.NEW, restore_from=restore_case.OLD, flow=restore_case.FLOW)
        self.assertIs(self.start().state['stop_after'], True)

    def test_a_pause_keeps_the_prompt_that_was_not_asked_again(self):
        asked = {'key': {'kind': 'choice', 'question': 'Pick', 'options': ['a']},
                 'prompt_id': 3, 'qid': None}
        sup = self.resumed(self.lost(restored_prompt=asked))
        self.send(sup, 1, stop_after_task=True, pause=True)
        self.send(sup, 2, stop_after_task=True, pause=True)  # sent again: no second line
        self.send(sup, 3, stop_after_task=True, by='user')  # a later stop: the pause stays
        sup.process_inbox()
        self.assertEqual([d['text'] for d in common.read_jsonl(sup.sdir / 'decisions.jsonl')
                          if d['text'].startswith('pause after')], ['pause after the current step'])
        self.assertEqual(sup.state['stop_after'], 'pause')
        self.assertTrue(sup.pause_stop())
        self.assertEqual((sup.state['restored_prompt'], sup.state['paused']), (asked, True))
        self.assertNotIn('held_prompt', sup.state)

    def test_a_new_start_of_an_ended_session_keeps_nothing_of_its_pause(self):
        sup = self.same_folder({'status': 'stopped', 'seq': 0, 'events': [], 'paused': True,
                                'held_prompt': {'id': 3}, 'stop_after': 'pause'})
        for key in ('paused', 'held_prompt', 'stop_after'):
            self.assertNotIn(key, sup.state)


if __name__ == '__main__':
    unittest.main()

"""`flow pause`: the states `pausing` and `paused`, what a pause keeps, what it starts no more, the
continuation point of the conductor record, the stop of a supervisor that waits, and the mark of a
stop of the owner.

The tests start no runner process: a fake session has the pid of this process, so it counts as live.
"""
import contextlib
import io
import json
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
    askdeadline, changeapply, changes, common, conductentry, conductor, conductrec, control,
    endpass, flowcmd, flowlist, flowreopen, flows, gitlock, guard, loginwait, qnudge, questions,
    recover, side, termreport, termwatch, watch)
from autopilot_route import no_router  # noqa: E402
from test_autopilot_guard import own_sleep  # noqa: E402
from test_autopilot_flowwatch import FlowState  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402
import test_autopilot_login as login_case  # noqa: E402  (module imports: no test runs twice)
import test_autopilot_restore as restore_case  # noqa: E402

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
        self.assertEqual(termreport.result_lines({}, self.info()), ['Result: paused (lunch)'])
        screen = io.StringIO()
        code = termwatch.Watcher(self.flow, io.StringIO(), screen).run()
        self.assertEqual(code, 1)
        self.assertIn('Result: paused (lunch)', screen.getvalue())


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

"""reportmodel: the step that starts one report model for each end of a flow, and takes its text.

Each test calls the functions of `reportmodel` in this process, with a fake model
(`autopilot_reportmodel`), a fake input and a fake Git. It has its own temporary state folder. The end
paths of the conductor are in test_autopilot_report_ends, and the real supervisor is in
test_autopilot_report_launch.
"""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (no state mirror and no watchdog in tests)
from autopilot_driver import (  # noqa: E402
    common, conductprompt, decidebudget, decidetries, endpass, epicstage, flowcmd, flowdone, flowreopen,
    flows, questions, reportgit, reportinput, reportlaunch, reportmodel, sessionstop)
from autopilot_reportmodel import ANSWER, ROUTE, Model  # noqa: E402
import test_autopilot_guard as guards  # noqa: E402

COMMIT, LATER = 'a' * 40, 'b' * 40
GIVEN = 'INPUT-4711'


class StepCase(Model, guards.GuardCase):
    """An epic whose stories ended, with an input and a fake model."""

    KIND = 'complex'

    def setUp(self):
        super().setUp()
        self.flow_file()
        self.flow, self.later, self.input_error = guards.FLOW, [], None
        self.fake_model()
        for target, name, value in ((reportinput, 'build', self.build),
                                    (reportinput, 'first_parents', lambda *args: self.later),
                                    (reportgit, 'work_of', lambda info: ('epic/x', 'master'))):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def flow_file(self, **info):
        guards.GuardCase.flow(self, kind=self.KIND, repo=str(self.repo),
                              steps={'1': {'state': 'done'}, '2': {'state': 'blocked'}}, **info)

    def build(self, info):
        if self.input_error:
            raise self.input_error
        return {'text': GIVEN, 'commit': COMMIT, 'counts': {'stories': 1}}

    def edit(self, **fields):
        with flows.edit_flow(self.flow) as info:
            info.update(fields)

    def info(self):
        return flows.load_flow(self.flow)

    def step(self):
        return reportmodel.step(self.flow)

    def begin(self):
        """The step starts a model."""
        self.assertFalse(self.step())
        self.assertEqual(self.explanation()['state'], 'running')

    def late(self, seconds=0):
        """The time of the driver is `seconds` after the last end of the model."""
        rec = self.explanation()
        moment = rec['started'] + rec['limit'] + reportmodel.GRACE_S + 1 + seconds
        patcher = mock.patch.object(common, 'now', return_value=moment)
        patcher.start()
        self.addCleanup(patcher.stop)

    def killed_at(self, point):
        def kill(name):
            if name == point:
                raise guards.Killed(name)
        return mock.patch.object(common, 'crash_point', kill)

    def notes(self):
        return [(e['text'], e['reason'])
                for e in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')]


class Start(StepCase):
    def test_one_model_for_each_end_and_its_record(self):
        self.begin()
        rec = self.explanation()
        self.assertEqual(self.launches, [rec['session']])
        self.assertEqual({key: rec[key] for key in ('end', 'commit', 'limit', 'reason', 'route')}, {
            'end': 1, 'commit': COMMIT, 'limit': decidetries.wait(self.flow), 'reason': None,
            'route': {'model': 'claude-opus-5-6', 'effort': 'high', 'source': 'agrouter',
                      'fail': None}})  # no text of the router
        meta = common.read_json(self.model_folder() / 'session.json')
        self.assertEqual((Path(meta['input']).read_text(encoding='utf-8'), meta['timeout_s']),
                         (GIVEN, rec['limit']))
        # with its request, the flow would count as finished: nobody would restart a lost conductor
        self.assertTrue(self.info()['reopened'])
        self.assertFalse(self.step())
        [line] = epicstage.entries(self.flow)
        self.assertEqual((line['epic_stage'], line['epic_ref']), (epicstage.REPORT, rec['session']))
        self.model_ends(answer=f'# Summary\n\n{ANSWER}\n')
        self.assertTrue(self.step())
        self.assertTrue(self.step())
        rec = self.explanation()
        self.assertEqual((rec['state'], rec['reason'], self.left()), ('saved', None, {'text'}))
        self.assertNotIn('start', rec)
        self.assertEqual(self.text(), f'**Summary**\n\n{ANSWER}\n')  # no heading of the model
        self.assertEqual((len(self.launches), len(epicstage.entries(self.flow))), (1, 1))
        # the flow ended and opened again: the next end has its own model, and the old text goes
        self.edit(ends=1)
        self.begin()
        self.assertEqual((self.explanation()['end'], len(self.launches), self.left()),
                         (2, 2, {'input'}))

    @unittest.skipIf(common.WINDOWS, 'Windows has no file mode')
    def test_only_the_user_can_read_the_input(self):
        self.addCleanup(os.umask, os.umask(0o022))
        self.begin()
        path = common.flow_dir(self.flow) / reportmodel.INPUT
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_a_host_with_no_report_model_reads_no_input(self):
        with mock.patch.object(reportlaunch, 'no_host', return_value=reportlaunch.OTHER_HOST), \
                mock.patch.object(reportinput, 'build') as build:
            self.assertTrue(self.step())
        build.assert_not_called()
        self.assert_none(reportlaunch.OTHER_HOST)

    def test_its_limit_is_the_one_of_a_decision_and_its_start_counts_for_no_story(self):
        autopilot_fence.limits(self, decision_wait='7m', story_decision_starts=1)
        self.begin()
        self.assertEqual((self.explanation()['limit'],
                          common.read_json(self.model_folder() / 'session.json')['timeout_s']), (420, 420))
        for story in (None, '1', '2', 'epic'):
            with self.subTest(story=story):
                self.assertEqual(decidebudget.story_starts(self.flow, story), 0)
                self.assertTrue(decidebudget.starts_left(self.flow, story))

    def test_the_news_line_says_nothing_about_the_request(self):
        epicstage.write(self.flow, epicstage.CHECKS, 'decision d1')
        self.begin()
        found = common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
        self.assertEqual(epicstage.last(found)['epic_stage'], epicstage.REPORT)
        self.assertEqual(epicstage.last(found, request=True)['epic_stage'], epicstage.CHECKS)

    def test_no_model_starts_and_the_record_says_why(self):
        for number, (reason, patcher) in enumerate((
                (reportinput.NO_CHANGES, mock.patch.object(
                    self, 'input_error', reportinput.InputError(reportinput.NO_CHANGES))),
                ('managed', mock.patch.object(
                    reportlaunch, 'new_start', return_value={'reason': 'managed'})),
                ('error', mock.patch.object(self, 'input_error', ValueError('text of a file'))),
                ('error', mock.patch.object(reportlaunch, 'new_start', side_effect=SystemExit(1))))):
            self.edit(ends=number)
            with self.subTest(reason=reason), patcher:
                self.assertTrue(self.step())
                self.assertTrue(self.step())
                self.assert_none(reason)
        self.assertEqual(self.launches, [])
        self.assertEqual([reason for _, reason in self.notes()], ['ValueError', 'SystemExit'])

    def test_nothing_starts_after_a_stop_answer_or_beside_a_live_session(self):
        with mock.patch.object(endpass, 'stop_answer', return_value='the user stopped it'):
            self.assertTrue(self.step())
        with mock.patch.object(reportmodel, 'others', return_value=['a-run']):
            self.assertFalse(self.step())  # the close must not follow with no model
        self.assertEqual((self.explanation(), self.launches), ({}, []))
        self.begin()  # the session ended

    def test_nothing_starts_in_a_flow_that_is_held_or_done(self):
        for state in flows.QUIET_STATES:
            with self.subTest(state):
                self.edit(state=state)
                self.assertFalse(self.step())
        self.assertEqual((self.explanation(), self.launches), ({}, []))

    def test_nothing_starts_when_the_flow_changes_during_the_input(self):
        changes = ({'state': 'stopping'}, {'ends': 4}, {'steps': {'1': {'state': 'queued'}}})
        for fields in changes:
            self.flow_file()

            def build(info, fields=fields):
                self.edit(**fields)
                return self.build(info)
            with self.subTest(fields=fields), mock.patch.object(reportinput, 'build', build):
                self.assertFalse(self.step())
                self.assertEqual((self.explanation(), self.launches, self.left()), ({}, [], set()))

    def test_a_failed_launch_is_the_end_of_the_step(self):
        self.refusals = [SystemExit(1)]
        self.assertTrue(self.step())
        self.assert_none('launch')
        self.assertTrue(self.step())
        self.assertEqual(self.launches, [])

    def test_a_busy_lock_and_a_pause_keep_the_reserved_start(self):
        self.refusals = [common.LockTimeout('busy')]
        self.begin()
        reserved = self.explanation()['session']
        real = self.launch_model

        def paused(*args):
            self.edit(state='pausing')
            raise SystemExit(1)
        with mock.patch.object(reportmodel.sessions, 'launch_reserved', paused):
            self.assertFalse(self.step())
        self.assertEqual((self.explanation()['state'], self.left()), ('running', {'input'}))
        self.edit(state='active')
        with mock.patch.object(reportmodel.sessions, 'launch_reserved', real):
            self.assertFalse(self.step())
        self.assertEqual(self.launches, [reserved])


class Simple(StepCase):
    KIND = 'simple'

    def test_a_simple_flow_has_no_line_of_the_gate_and_no_mark(self):
        self.begin()
        self.assertEqual(epicstage.entries(self.flow), [])
        self.assertNotIn('reopened', self.info())  # `conductsimple.finished` would be false


class Restarted(StepCase):
    """A kill at each step, then a new conductor."""

    def restart(self):
        reportmodel.begin_conductor(self.flow)
        reportmodel.watch(self.flow)

    def test_a_kill_at_each_step_of_the_start_starts_one_model(self):
        for number, (point, before) in enumerate((('report.input', set()), ('report.begun', {'input'}),
                                                  ('report.launched', {'input'}))):
            self.edit(ends=number)
            self.launches.clear()
            with self.subTest(point), self.killed_at(point), self.assertRaises(guards.Killed):
                self.step()
            self.restart()
            self.assertEqual(self.left(), before, point)  # a running model needs its input
            self.assertFalse(self.step())
            self.assertFalse(self.step())
            self.assertEqual(self.launches, [self.explanation()['session']], point)
            self.model_ends()
            self.assertTrue(self.step())
            self.assertEqual(self.left(), {'text'})

    def test_the_answer_of_a_model_that_ended_with_no_conductor_is_saved(self):
        self.begin()
        self.model_ends()
        reportmodel.begin_conductor(self.flow)
        self.assertEqual(self.left(), {'answer'})  # the record is `running`: `take` reads it
        reportmodel.watch(self.flow)
        self.assertEqual((self.explanation()['state'], self.left()), ('saved', {'text'}))
        self.assertTrue(self.step())
        self.assertEqual(len(self.launches), 1)

    def test_a_kill_during_the_save_loses_no_text_and_no_delete(self):
        for number, (point, state) in enumerate((('report.text', 'running'),
                                                 ('report.finished', 'saved'))):
            self.edit(ends=number)
            self.begin()
            self.model_ends()
            with self.subTest(point), self.killed_at(point), self.assertRaises(guards.Killed):
                self.step()
            self.assertEqual((self.explanation()['state'], self.left()), (state, {'answer', 'text'}))
            self.restart()
            self.assertEqual((self.explanation()['state'], self.left()), ('saved', {'text'}))

    def test_a_new_conductor_deletes_the_files_that_a_kill_left(self):
        folder = common.flow_dir(self.flow)
        common.atomic_write(folder / reportmodel.INPUT, GIVEN)  # a kill before the record
        reportmodel.begin_conductor(self.flow)
        self.assertEqual(self.left(), set())
        self.begin()
        self.model_lost()
        with self.killed_at('report.finished'), self.assertRaises(guards.Killed):
            self.step()
        self.assertEqual((self.explanation()['state'], self.left()), ('none', {'input', 'answer'}))
        reportmodel.begin_conductor(self.flow)
        self.assert_none('lost')
        reportmodel.discard(self.flow)  # a second call does nothing


class Ends(StepCase):
    def test_each_end_with_no_text_has_its_reason_and_leaves_no_file(self):
        limit = reportmodel.ANSWER_LIMIT
        for number, (reason, end) in enumerate((
                ('empty', {'answer': ''}), ('empty', {'answer': ' \n\x07\n---\n'}),
                ('too-large', {'answer': 'x' * (limit + 1)}),
                ('exit', {'status': 'failed', 'error': 'exit code 3'}),
                ('timeout', {'status': 'failed', 'error': 'timeout'}),
                ('managed', {'status': 'failed', 'error': 'managed'}),
                ('launch', {'status': 'failed', 'error': 'start failed'}),
                ('stopped', {'status': 'stopped'}))):
            self.edit(ends=number)
            with self.subTest(reason=reason, end=str(end)[:40]):
                self.begin()
                self.model_ends(**end)
                self.assertTrue(self.step())
                self.assert_none(reason)
        self.edit(ends=99)
        self.begin()
        self.model_ends(answer='x' * limit)
        self.assertTrue(self.step())
        self.assertEqual(self.left(), {'text'})

    def test_a_text_that_cannot_be_cleaned_is_not_saved(self):
        self.begin()
        self.model_ends()
        with mock.patch.object(reportinput, 'clean_answer', side_effect=ValueError('its text')):
            self.assertTrue(self.step())
        self.assert_none('error')
        self.assertNotIn('its text', str(self.notes()))

    def test_a_secret_and_a_local_path_of_the_answer_do_not_reach_the_text(self):
        self.begin()
        self.model_ends(answer=f'It reads {self.repo}/app.py.\nAPI_KEY=sk-live-0123456789abcdef\n')
        self.assertTrue(self.step())
        self.assertNotIn('0123456789abcdef', self.text())
        self.assertNotIn(str(self.repo), self.text())

    def test_a_model_over_its_limit_stops_before_the_end(self):
        self.begin()
        self.assertFalse(self.step())
        self.late()
        self.assertTrue(self.step())
        self.assertEqual((self.stops, self.model_state()['status']),
                         ([self.explanation()['session']], 'stopped'))
        self.assert_none('timeout')

    def test_a_lost_supervisor_ends_the_step_after_the_stop(self):
        self.begin()
        self.model_lost()
        self.assertEqual(self.left(), {'input', 'answer'})
        self.stop_errors = [flows.FlowError('the runner still runs')]
        self.assertFalse(self.step())
        self.assertEqual(self.left(), {'input', 'answer'})
        self.assertTrue(self.step())
        self.assertEqual(len(self.stops), 2)
        self.assert_none('lost')

    def test_a_lost_session_json_does_not_leave_a_model(self):
        self.begin()
        self.model_lost()
        folder, target = self.model_folder(), self.explanation()['start']['target']
        common.write_json(folder / 'state.json', dict(self.model_state(), child_pid=guards.GONE - 1))
        (folder / 'session.json').unlink()
        running = [(guards.GONE - 1, f'claude -p --session-id {target}')]
        with mock.patch.object(sessionstop.procinfo, 'process_list', lambda: list(running)), \
                mock.patch.object(common, 'kill_tree') as kill:
            self.assertFalse(self.step())  # the identifier still finds a process
            kill.assert_called_with(guards.GONE - 1)
            self.assertEqual(self.explanation()['state'], 'running')
            running.clear()
            self.assertTrue(self.step())
        self.assertEqual(self.stops, [])  # the stop of a session needs session.json
        self.assert_none('lost')

    def test_a_lost_session_stops_only_what_a_command_line_names(self):
        self.begin()
        self.model_lost()
        folder = self.model_folder()
        # a saved pid with no start token can belong to another process now
        common.write_json(folder / 'state.json',
                          dict(self.model_state(), pid=os.getpid(), pid_token=None))
        (folder / 'session.json').unlink()
        running = [(os.getpid(), 'some other program')]
        self.late()
        with mock.patch.object(sessionstop.procinfo, 'process_list', lambda: list(running)), \
                mock.patch.object(common, 'kill_tree') as kill:
            self.assertTrue(self.step())
        kill.assert_not_called()
        self.assert_none('timeout')  # its saved pid lives, so the step waited for the limit

    def test_a_supervisor_with_no_session_file_stops_before_the_end(self):
        self.begin()
        folder = self.model_folder()
        for name in ('session.json', 'state.json'):  # it has not registered yet
            (folder / name).unlink(missing_ok=True)
        running = [(guards.GONE - 2, f'python autopilot.py _supervise {folder}')]
        self.late()
        with mock.patch.object(sessionstop.procinfo, 'process_list', lambda: list(running)), \
                mock.patch.object(common, 'kill_tree') as kill:
            self.assertFalse(self.step())
            kill.assert_called_with(guards.GONE - 2)
            self.assertEqual(self.explanation()['state'], 'running')
            running.clear()
            self.assertTrue(self.step())
        self.assert_none('launch')  # with no state, nobody knows that it ran

    def test_a_model_that_cannot_be_stopped_holds_the_end_for_a_limited_time(self):
        self.begin()
        self.model_lost()
        self.stop_errors = [flows.FlowError('no process list') for _ in range(9)]
        self.late()
        self.assertFalse(self.step())
        self.late(reportmodel.STOP_S)
        self.assertTrue(self.step())
        self.assert_none('lost')
        self.assertIn(self.explanation()['session'], self.notes()[-1][0])

    def test_a_supervisor_that_can_still_register_holds_the_end(self):
        self.begin()
        self.model_lost()
        with mock.patch.object(sessionstop, 'stop', return_value=sessionstop.REGISTERING):
            self.late()
            self.assertFalse(self.step())
            self.assertEqual(self.left(), {'input', 'answer'})
            self.late(reportmodel.STOP_S)
            self.assertTrue(self.step())
        self.assert_none('lost')
        self.assertIn('can still register', self.notes()[-1][1])

    def test_a_reserved_start_that_never_began_ends_at_the_limit(self):
        self.refusals = [common.LockTimeout('busy')] * 2
        self.begin()
        self.late()
        self.assertTrue(self.step())
        self.assertEqual(self.launches, [])
        self.assert_none('launch')

    def test_the_later_commits_are_in_the_record(self):
        self.begin()
        self.model_ends()
        self.assertTrue(self.step())
        self.assertNotIn('corrections', self.explanation())
        self.later = [(LATER, 'merge the base'), (COMMIT, 'API_KEY=sk-live-0123456789abcdef')]
        self.assertTrue(self.step())
        merge, secret = self.explanation()['corrections']
        self.assertEqual(merge, {'sha': LATER, 'subject': 'merge the base'})
        self.assertNotIn('0123456789abcdef', secret['subject'])
        with mock.patch.object(reportinput, 'first_parents',
                               side_effect=reportinput.InputError(reportinput.UNREAD)):
            self.assertTrue(self.step())  # a failed read holds nothing, and it keeps the list
        self.assertEqual(len(self.explanation()['corrections']), 2)


class Watch(StepCase):
    """The look of each pass, also when the gate does not reach the step."""

    def test_it_starts_nothing(self):
        reportmodel.watch(self.flow)
        self.assertEqual(self.explanation(), {})
        self.refusals = [common.LockTimeout('busy')]
        self.begin()
        reportmodel.watch(self.flow)
        self.assertEqual((self.launches, self.explanation()['state']), ([], 'running'))

    def test_it_takes_the_text_and_stops_a_model_that_nobody_watches(self):
        self.begin()
        reportmodel.watch(self.flow)
        self.assertEqual(self.explanation()['state'], 'running')
        self.model_ends()
        reportmodel.watch(self.flow)
        self.assertEqual(self.explanation()['state'], 'saved')
        self.edit(ends=1)
        self.begin()
        self.model_lost()
        reportmodel.watch(self.flow)
        self.assert_none('lost')
        self.assertEqual(self.stops[-1], self.explanation()['session'])


class NewWork(StepCase):
    """A queued story opens the flow, or the conductor goes on with it."""

    def reopen(self):
        self.edit(state='done', ends=1)
        flowreopen.reopen(self.flow, '2')

    def test_the_record_and_the_text_go(self):
        self.begin()
        self.model_ends()
        self.step()
        self.reopen()
        self.assertEqual((self.explanation()['state'], self.left()), ('dropped', {'text'}))
        self.assertFalse(self.step())  # not before the next pass
        with self.killed_at('report.cleared'), self.assertRaises(guards.Killed):
            reportmodel.watch(self.flow)
        reportmodel.begin_conductor(self.flow)
        with mock.patch.object(common, 'on_removed') as removed:
            reportmodel.watch(self.flow)
        self.assertEqual(removed.call_args.args[0].name, reportmodel.TEXT)  # the mirror too
        self.assertEqual((self.explanation(), self.left()), ({}, set()))

    def test_a_model_that_runs_stops_first(self):
        self.begin()
        self.writes()
        self.reopen()
        folder = self.model_folder()
        self.stop_errors = [flows.FlowError('it still runs')]
        reportmodel.watch(self.flow)
        self.assertEqual((self.explanation()['state'], self.left()), ('dropped', {'input', 'answer'}))
        reportmodel.watch(self.flow)
        self.assertEqual((self.explanation(), self.left()), ({}, set()))
        self.assertFalse((folder / reportlaunch.ANSWER).exists())

    def test_a_requeue_during_the_save_leaves_no_text(self):
        self.begin()
        self.model_ends()

        def requeue(name):
            if name == 'report.text':
                self.reopen()
        with mock.patch.object(common, 'crash_point', requeue):
            self.step()
        self.assertEqual((self.explanation()['state'], self.left()), ('dropped', set()))


class Halt(StepCase):
    """`flow stop`, `flow done` and the end pass: nobody takes the text."""

    def test_it_stops_the_model_and_writes_no_text(self):
        self.begin()
        self.writes()
        self.stop_errors = [flows.FlowError('it still runs')]
        self.assertFalse(reportmodel.halt(self.flow))
        self.assertEqual(self.explanation()['state'], 'running')
        self.assertTrue(reportmodel.halt(self.flow))
        self.assert_none('stopped')

    def test_a_text_that_a_kill_left_beside_a_running_record_goes(self):
        self.begin()
        self.model_ends()
        with self.killed_at('report.text'), self.assertRaises(guards.Killed):
            self.step()
        self.assertTrue(reportmodel.halt(self.flow))
        self.assert_none('stopped')

    def test_a_saved_text_stays_and_a_dropped_one_goes(self):
        self.begin()
        self.model_ends()
        with self.killed_at('report.finished'), self.assertRaises(guards.Killed):
            self.step()
        self.later = [(LATER, 'merge the base')]  # and then the conductor was lost
        self.assertTrue(reportmodel.halt(self.flow))
        self.assertEqual((self.left(), self.explanation()['corrections']),
                         ({'text'}, [{'sha': LATER, 'subject': 'merge the base'}]))
        self.edit(state='done', ends=1)
        flowreopen.reopen(self.flow, '2')
        self.assertTrue(reportmodel.halt(self.flow))
        self.assertEqual((self.explanation(), self.left()), ({}, set()))

    def test_flow_stop_ends_the_model_before_the_flow_is_stopped(self):
        self.begin()
        self.model_lost()  # so `flow stop` finds no live session
        self.stop_errors = [flows.FlowError('it still runs')]
        self.assertEqual(flowcmd.stop_flow(self.flow)['state'], 'stopping')
        self.assertEqual(flowcmd.settle_stop(self.flow)['state'], 'stopped')
        self.assert_none('stopped')
        self.edit(state='active')  # `flow resume`: the same end has no second start
        self.assertTrue(self.step())
        self.assertEqual(len(self.launches), 1)

    def test_a_pause_keeps_the_record_and_the_answer(self):
        self.begin()
        self.assertEqual(flowcmd.pause_flow(self.flow)['state'], 'pausing')  # it waits for the model
        self.model_ends()
        self.assertEqual(flowcmd.settle_stop(self.flow)['state'], 'paused')
        self.assertEqual((self.explanation()['state'], self.left()), ('running', {'answer'}))
        self.edit(state='active')
        reportmodel.begin_conductor(self.flow)
        reportmodel.watch(self.flow)
        self.assertEqual((self.explanation()['state'], self.left()), ('saved', {'text'}))
        self.assertEqual(len(self.launches), 1)

    def test_flow_done_stops_the_model_only_when_nothing_else_refuses(self):
        self.begin()
        with mock.patch.object(reportmodel, 'others', return_value=['a-run']), \
                self.assertRaises(flows.FlowError):
            flowcmd.finish_flow(self.flow)
        self.assertEqual((self.explanation()['state'], self.stops), ('running', []))
        conductprompt.driver_question(self.flow, 'Try again?', ['Stop the flow', 'Try again'], 'why',
                                      why='start')
        with self.assertRaises(flows.FlowError):
            flowcmd.finish_flow(self.flow)
        self.assertEqual((self.explanation()['state'], self.stops), ('running', []))
        questions.cancel(self.flow, 'the test')
        for held in flows.HELD_STATES:
            self.edit(state=held)
            with self.subTest(held), self.assertRaises(flows.FlowError):
                flowcmd.finish_flow(self.flow)
            self.assertEqual((self.explanation()['state'], self.stops), ('running', []))
        self.edit(state='active')
        self.stop_errors = [flows.FlowError('it still runs')]
        with self.assertRaisesRegex(flows.FlowError, 'its report model still runs'):
            flowcmd.finish_flow(self.flow)
        with mock.patch.object(flowcmd, 'tidy'):
            self.assertEqual(flowcmd.finish_flow(self.flow)['state'], 'done')
        self.assert_none('stopped')
        self.assertEqual(self.info()['ends'], self.explanation()['end'])


class Report(StepCase):
    """What the report reads. The rest of the report is in test_autopilot_report_flow."""

    def shown(self):
        return reportmodel.shown(self.flow, self.info())

    def saved(self):
        self.begin()
        self.model_ends()
        self.assertTrue(self.step())

    def test_the_text_is_for_the_done_end_of_its_record_only(self):
        self.assertIsNone(reportmodel.shown(None, None))  # a report of sessions with no flow
        self.later = [(LATER, 'merge the base')]
        self.saved()
        for state, ends, found in (('active', None, False), ('stopped', None, False), ('done', 1, True),
                                   ('done', 2, False)):
            with self.subTest(state=state, ends=ends):
                self.edit(state=state, ends=ends)
                self.assertEqual(self.shown(), {
                    'text': ANSWER + '\n', 'commit': COMMIT,
                    'corrections': [{'sha': LATER, 'subject': 'merge the base'}]} if found else None)

    def test_a_lost_text_comes_back_from_the_mirror_or_there_is_none(self):
        self.saved()
        self.edit(state='done', ends=1)
        path = common.flow_dir(self.flow) / reportmodel.TEXT
        path.unlink()
        self.assertIsNone(self.shown())

        def restore(lost):
            self.assertEqual(lost, path)
            path.write_text('the copy\n', encoding='utf-8')
        with mock.patch.object(common, 'on_lost', restore):
            self.assertEqual(self.shown()['text'], 'the copy\n')

    def test_an_end_with_no_text_has_no_explanation_and_keeps_its_start(self):
        self.begin()
        self.model_ends('failed', error='exit code 3')
        self.assertTrue(self.step())
        self.edit(state='done', ends=1)
        self.assertIsNone(self.shown())
        [row] = reportmodel.start_rows(self.info())
        self.assertEqual(row, {
            'time': self.explanation()['started'], 'decision': None, 'event': 'report-explanation',
            'story': None, 'session': self.launches[0], 'host': 'claude', 'model': ROUTE['model'],
            'effort': 'high', 'source': 'agrouter', 'reason': None, 'reused': False})

    def test_a_start_that_ran_no_model_has_no_row(self):
        self.assertEqual(reportmodel.start_rows(None), [])
        self.begin()
        for reason, count in ((None, 1), ('timeout', 1), ('launch', 0), ('managed', 0)):
            with self.subTest(reason=reason), flows.edit_flow(self.flow) as info:
                info['explanation'].update(state='none', reason=reason)
                self.assertEqual(len(reportmodel.start_rows(info)), count)
        self.edit(explanation={'end': 1, 'session': None, 'state': 'none', 'reason': 'host'})
        self.assertEqual(reportmodel.start_rows(self.info()), [])


class Identifier(guards.GuardCase):
    """The supervisor died as it started the model: no pid is recorded."""

    TARGET = '0b4c1f3e-1111-4222-8333-444455556666'

    def test_only_the_identifier_finds_the_process(self):
        folder = self.session(guards.OLD, st={'status': 'running', 'pid': guards.GONE,
                                              'spawning': True},
                              kind='report', target=self.TARGET, argv=['/x/claude', '-p'])
        running = [(11, f'node /lib/cli.js -p --session-id {self.TARGET}'), (12, '/x/claude -p')]
        with mock.patch.object(sessionstop.procinfo, 'process_list', lambda: list(running)), \
                mock.patch.object(common, 'kill_tree') as kill:
            with self.assertRaisesRegex(flows.FlowError, 'process 11'):  # it does not stop
                sessionstop.stop(guards.OLD, 'the end')
            kill.assert_called_with(11)
            kill.side_effect = lambda pid: running.pop(0)
            self.assertEqual(sessionstop.stop(guards.OLD, 'the end'), sessionstop.STOPPED)
        self.assertEqual(running, [(12, '/x/claude -p')])
        self.assertEqual(common.read_json(folder / 'state.json')['status'], 'stopped')


if __name__ == '__main__':
    unittest.main()

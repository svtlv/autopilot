"""endpass: the end of a flow whose conductor the watchdog gave up (Story 8 of the retry epic).

Each test runs the real watchdog pass of the conductors (`conductwatch.watch_pass`) in this process.
The detached start is a fake: it runs `conductentry.conduct` of the end pass at once, or it starts nothing
(`self.dies`). A complex flow is the `EndCase` of test_autopilot_flow_end: a real epic worktree, a bare
remote and a fake `gh` that keeps its requests. A SIMPLE flow is the `FailedCase` of
test_autopilot_conductor_simple. `Command` runs the real process `flow conduct --by end-pass`.
No real pull request opens.

Each test makes real Git repositories, so this file is in INTEGRATION of scripts/run_tests.py.
"""
import argparse
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductentry, conductlaunch, conductor, conductprompt, conductrec, conductwatch, endpass,
    finalpr, flowcmd, flowdone, flows, flowwatch, prhost, questions, recovertext, retry)
import test_autopilot_conductor_simple as simple_tests  # noqa: E402  (no test runs twice)
import test_autopilot_flow_end as end_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import Killed  # noqa: E402

GONE = 99_999_999  # no system gives a process this pid
END, WATCHDOG = conductlaunch.END, 'watchdog'
LIMITS = {'conductor_retries': 1, 'conductor_retry_delay': '0s', 'publish_retry_delay': '0s',
          'worktree_retries': 1, 'worktree_retry_delay': '0s'}


class Lost:
    """The conductor of the flow is dead. `check` is one check of the watchdog."""

    def lose(self, dies=False, **limits):
        autopilot_fence.limits(self, **{**LIMITS, **limits})
        self.starts, self.dies = [], dies
        for target, name, value in (
                (conductlaunch, 'start', self.start_process), (conductor, 'POLL_S', 0),
                (endpass, 'START_S', 0)):  # a dead start is seen at once
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.conductor.leases.close()
        conductrec.update(self.flow, pid=GONE, token=None, state='running')

    def start_process(self, flow, by):
        """The detached process: a kill of it never reaches the watchdog."""
        self.starts.append(by)
        if by == END and not self.dies:
            with contextlib.suppress(Killed), contextlib.redirect_stdout(io.StringIO()):
                conductentry.conduct(flow, by)
        return {'flow': flow, 'by': by, 'method': 'popen', 'pid': GONE, 'log': 'x'}

    def check(self):
        return conductwatch.watch_pass()[conductwatch.key(self.flow)]

    def give_up(self):
        """The checks until the watchdog restarts the conductor no more; the last one starts the end
        pass."""
        for _ in range(9):
            found = self.check()
            if found[0] == conductwatch.REFUSED:
                return found
        return self.fail(f'the watchdog did not give the conductor up: {found}')

    def killed_at(self, point):
        """A kill at a crash point, or after the host opened a request and before its record."""
        def kill(name):
            if name == point:
                raise Killed(name)
        return mock.patch.object(prhost, 'remember', side_effect=Killed(point)) \
            if point == 'remember' else mock.patch.object(common, 'crash_point', kill)

    def ends(self):
        """How often the end pass started."""
        return self.starts.count(END)

    def tries(self):
        """The times of the tries of the end pass."""
        return retry.check(self.flow, *endpass.ENTRY)['tries']

    def lost_problems(self):
        """The problem notes of the lost conductor: {cause: note}; `end` is the one of the last end."""
        return {found['cause']: found for found in retry.problems(self.flow).values()
                if found['class'] == conductrec.RESTARTS}

    def assert_over(self):
        """The flow ended `incomplete`, its lost conductor is an open problem, and no work is left."""
        info, rec = flows.load_flow(self.flow), conductrec.read(self.flow)
        self.assertEqual((info['state'], info['result'], rec['state']),
                         ('done', flowdone.INCOMPLETE, 'done'))
        self.assertTrue(rec['refused'])
        self.assertEqual({found['state'] for found in self.lost_problems().values()}, {retry.OPEN})
        starts = list(self.starts)
        self.assertFalse(conductwatch.has_work())
        self.assertEqual((self.check()[::2], self.starts), ((conductwatch.SKIP, False), starts))
        self.assertIsNone(endpass.go_on(self.flow))


class Epic(Lost, end_tests.EndCase):
    """Two stories are merged, story 3 is at work, and story 4 waits for it."""

    def setUp(self):
        super().setUp()
        for pid in retry.problems(self.flow):  # the block of story 3 in EndCase
            retry.solved(self.flow, pid, 'the story runs again')
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='running')
            info['steps']['4'] = {'title': 'guide', 'state': 'queued', 'depends_on': ['3']}

    def states(self):
        return {sid: step['state'] for sid, step in self.info()['steps'].items()}

    def assert_draft(self):
        """One draft from the pushed commits, and the open stories are blocked."""
        self.assertEqual(self.states(), {'1': 'done', '2': 'done', '3': 'blocked', '4': 'blocked'})
        row = self.request()
        self.assertEqual((row['draft'], row['state'], row['body'].count(finalpr.START)),
                         (True, 'open', 1))
        for text in ('- **the flow**: `the watchdog started the conductor ', '- **story 3**: `'):
            self.assertIn(text, row['body'])


class Watchdog(Epic):
    def test_the_watchdog_ends_the_flow_with_a_draft_from_the_pushed_commits(self):
        path, before = self.dirty(), self.repo_state()
        self.lose()
        self.assertEqual(self.check()[0], conductwatch.RESTARTED)
        action, why, work = self.check()
        self.assertEqual((action, work, self.starts), (conductwatch.REFUSED, True, [WATCHDOG, END]))
        self.assertIn(f'AP flow conduct --flow {self.flow}', why)
        self.assert_over()
        self.assert_draft()
        self.assertEqual((self.requests.creates, self.repo_state(), path.exists()),
                         ([True], before, True))  # no commit, no push and no base merge
        [found] = self.lost_problems().values()
        self.assertIn(flows.requeue_command(self.flow, '3'), found['action'])
        self.assertNotIn('flow conduct', found['action'])

    def test_no_merged_story_gives_an_end_with_no_request(self):
        with flows.edit_flow(self.flow) as info:
            for sid in ('1', '2'):
                info['steps'][sid].update(state='queued')
        self.lose()
        self.give_up()
        self.assert_over()
        self.assertEqual(self.requests.creates, [])
        self.assertEqual(set(self.states().values()), {'blocked'})

    def test_a_kill_at_each_step_does_nothing_twice(self):
        points = ('endpass.begun', 'giveup.problem', 'giveup.stopped', 'remember', 'finalpr.text',
                  'giveup.published')
        self.lose(conductor_retries=len(points))
        with self.killed_at('endpass.counted'), self.assertRaises(Killed):
            self.give_up()  # the watchdog itself stops after it counted the start
        self.assertEqual((self.ends(), len(self.tries())), (0, 1))
        for count, point in enumerate(points[:-1], 1):
            with self.killed_at(point):
                self.assertEqual(self.check()[0], endpass.STARTED)
            self.assertEqual((self.info()['state'], self.ends()), ('active', count), point)
            self.assertTrue(conductwatch.has_work())
        with self.killed_at(points[-1]):
            self.check()
        self.assertEqual(self.info()['state'], 'active')
        # each try is used, and the driver writes the end: the request of the earlier tries stays
        self.assertEqual(self.check()[0], endpass.ENDED)
        self.assert_over()
        self.assert_draft()
        self.assertEqual(self.requests.creates, [True])

    def test_a_kill_after_the_flow_is_done_leaves_no_work(self):
        self.lose()
        with self.killed_at('giveup.closed'):
            self.give_up()
        self.assertEqual((self.info()['state'], self.info()['result']), ('done', flowdone.INCOMPLETE))
        self.assertFalse(conductwatch.has_work())
        self.assertEqual((self.check()[0], self.ends()), (conductwatch.SKIP, 1))

    def test_an_end_pass_that_is_live_gets_no_second_start(self):
        self.lose(dies=True)
        self.give_up()
        with common.file_lock(common.flow_dir(self.flow) / conductrec.PROCESS_LOCK):
            for _ in (1, 2):
                self.assertEqual(self.check(), (conductwatch.SKIP, 'its end pass is live', True))
        with mock.patch.object(endpass, 'START_S', 60):  # it is on its way to the lock
            self.assertEqual(self.check()[0], conductwatch.SKIP)
        self.assertEqual((self.ends(), len(self.tries())), (1, 1))


class EachTryFails(Epic):
    """The process of the end pass dies each time."""

    def test_the_watchdog_writes_the_end_with_no_call_of_the_host(self):
        tick = self.clock()
        self.lose(dies=True, conductor_retries=2, conductor_retry_delay='5m')
        self.give_up()
        for count in (1, 2):
            action, why, work = self.check()
            self.assertEqual((action, work, self.ends()), (endpass.WAIT, True, count))
            self.assertIn(f'failed {count} times', why)
            tick(6)
            self.assertEqual((self.check()[0], self.ends()), (endpass.STARTED, count + 1))
        self.assertTrue(conductwatch.has_work())
        calls = []

        def run_quiet(argv, timeout, cwd=None):
            calls.append((argv[2:], cwd))
            return 1, 'the clean-up failed'  # it holds no end
        with mock.patch.object(common, 'run_quiet', run_quiet):
            self.assertEqual(self.check(), (endpass.ENDED, endpass.WHY, False))
        self.assertEqual(calls, [(['flow', 'cleanup', '--flow', self.flow, '--no-host'],
                                  self.info()['repo'])])  # its one process
        self.assertEqual((self.requests.creates, self.requests.rows, self.ends()), ([], [], 3))
        self.assertEqual(self.states(), {'1': 'done', '2': 'done', '3': 'blocked', '4': 'blocked'})
        found = self.lost_problems()[endpass.ENTRY[2]]
        self.assertEqual((len(found['tries']), found['what']), (3, endpass.FAILED.format(3)))
        self.assertIn(flows.requeue_command(self.flow, '3'), found['action'])
        self.assertIn((conductrec.STORY, '3'), self.open_problems())
        self.assert_over()

    def test_a_start_that_raises_is_a_try(self):
        self.lose(conductor_retries=0)
        with mock.patch.object(conductlaunch, 'start', side_effect=OSError('no service manager')):
            self.give_up()
            self.assertEqual(len(self.tries()), 1)
        self.assertEqual(self.check()[0], endpass.ENDED)
        self.assert_over()

    def test_a_kill_in_the_last_end_writes_each_part_once(self):
        self.lose(dies=True, conductor_retries=0)
        self.give_up()
        for _ in (1, 2):
            with self.killed_at('endpass.problem'), self.assertRaises(Killed):
                self.check()
            self.assertEqual(self.info()['state'], 'active')
        self.assertEqual(self.check()[0], endpass.ENDED)
        notes = [entry['problem']['cause'] for entry in self.flow_entries()
                 if (entry.get('problem') or {}).get('subject') == 'flow']
        self.assertEqual(notes.count(endpass.ENTRY[2]), 1)
        self.assert_over()


class Owner(Epic):
    """The owner goes on with the flow, or stops it."""

    def test_flow_conduct_continues_the_flow_before_its_end(self):
        self.lose(dies=True)
        self.give_up()
        endpass.begin(self.flow)  # an end pass is at work: it has the process lock
        self.assertTrue(endpass.is_lost(self.record()['given_up']))
        with common.file_lock(common.flow_dir(self.flow) / conductrec.PROCESS_LOCK):
            self.assertEqual(conductentry.conduct(self.flow, 'user')['conductor'], 'busy')
        rec = self.record()
        self.assertEqual((rec['refused'], rec['given_up'], rec['restarts'], self.tries()),
                         (None, None, 0, []))
        self.assertIsNone(endpass.go_on(self.flow))
        self.assertFalse(endpass.begin(self.flow))  # and its process goes on as the conductor
        self.restart()
        flows.set_step(self.flow, '3', 'blocked', reason='the run failed')
        self.head_checks(end_tests.run_check('SUCCESS'))
        self.assertEqual(self.ended(), flowdone.INCOMPLETE)
        self.assertEqual({found['state'] for found in self.lost_problems().values()}, {retry.SOLVED})

    def test_flow_conduct_during_the_last_end_keeps_the_flow_open(self):
        """The last end has the process lock, so the new conductor exits. The flow keeps its work."""
        real = flowdone.block_open

        def blocks(*args):
            self.assertEqual(conductentry.conduct(self.flow, 'user')['conductor'], 'busy')
            return real(*args)

        def crash_point(name):
            if name == 'endpass.problem':
                conductentry.conduct(self.flow, 'user')
        self.lose(dies=True, conductor_retries=0)
        for target, name, value, story in ((flowdone, 'block_open', blocks, 'running'),
                                           (common, 'crash_point', crash_point, 'blocked')):
            with self.subTest(name):
                conductrec.update(self.flow, refused='it made no progress', state='running')
                retry.failed(self.flow, *endpass.ENTRY, 'try-1')
                with mock.patch.object(target, name, value):
                    self.assertIsNone(endpass.go_on(self.flow))
                self.assertEqual((self.info()['state'], self.states()['3'],
                                  self.record()['refused']), ('active', story, None))

    def test_the_end_pass_keeps_the_end_that_the_conductor_began(self):
        self.lose(dies=True)
        self.give_up()
        own = {'subject': 'epic', 'reason': 'x', 'cause': 'q1', 'action': None}
        with conductrec.edit(self.flow) as rec:
            rec['given_up'] = own
        self.assertTrue(endpass.begin(self.flow))
        endpass.take_back(self.flow, self.info())
        self.assertEqual((self.record()['given_up'], self.record()['refused']), (own, None))

    def test_the_action_of_a_flow_with_each_story_merged_is_the_publish(self):
        info = {'flow': self.flow, 'kind': 'complex', 'steps': {'1': {'state': 'done'}}}
        self.assertEqual(endpass.next_command(self.flow, info),
                         f'AP design publish --flow {self.flow}')

    def test_a_requeue_after_the_end_opens_the_flow_and_a_conductor_solves_the_problem(self):
        self.lose()
        self.give_up()
        with flows.edit_flow(self.flow) as info:
            del info['steps']['4']
        self.requeue()
        rec = self.record()
        self.assertEqual((self.info()['state'], rec['refused'], rec['given_up'], self.tries()),
                         ('active', None, None, []))
        self.merge_story_3()
        self.head_checks(end_tests.run_check('SUCCESS'))
        self.assertIsNone(self.step())
        self.head_checks(end_tests.run_check('SUCCESS'))  # the publish moved the design: a new head
        self.assertEqual(self.ended(), flowdone.COMPLETE)
        self.assertEqual((self.requests.creates, self.request()['draft'], self.open_problems()),
                         ([True], False, []))

    def test_a_stopped_flow_gets_no_end_and_no_request(self):
        self.lose(dies=True)
        self.give_up()
        for state in ('stopping', 'stopped'):
            with self.subTest(state):
                with flows.edit_flow(self.flow) as info:
                    info['state'] = state
                self.assertIsNone(endpass.go_on(self.flow))
                self.assertFalse(endpass.begin(self.flow))
                self.assertEqual(conductentry.conduct(self.flow, END)['conductor'], 'idle')
                self.assertEqual((self.info()['state'], self.ends(), self.requests.creates),
                                 (state, 1, []))

    def test_a_stop_during_the_end_pass_opens_no_request(self):
        def stop(name):
            if name == 'giveup.problem':
                with flows.edit_flow(self.flow) as info:
                    info['state'] = 'stopped'
        self.lose()
        with mock.patch.object(common, 'crash_point', stop):
            self.give_up()
        self.assertEqual((self.info()['state'], self.requests.creates), ('stopped', []))
        self.assertNotIn('result', self.info())


class StopAnswer(Epic):
    """The dead conductor left a question that recommends the stop answer."""

    def setUp(self):
        super().setUp()
        self.qid = conductprompt.driver_question(
            self.flow, 'Story 3 stopped. Stop the flow, or try again?',
            ['Stop the flow', 'Try again'], 'its run failed', why='run-failed', sid='3')

    def answer(self):
        questions.answer(self.qid, choice=1)

    def answer_at(self, point):
        """The user answers while the end is at work."""
        def crash_point(name):
            if name == point:
                self.answer()
        return mock.patch.object(common, 'crash_point', crash_point)

    def assert_stopped(self, requests=0):
        """Stopped, and no look at the flow goes on with it. requests: the requests of the host."""
        self.assertEqual((self.info()['state'], self.record()['state'], len(self.requests.rows)),
                         ('stopped', 'stopped', requests))
        self.assertIn(self.qid, self.record()['stop_reason'])
        self.assertIsNone(endpass.go_on(self.flow))
        self.assertFalse(conductwatch.has_work())

    def test_the_end_pass_stops_the_flow_and_opens_no_request(self):
        self.lose(dies=True)
        self.give_up()
        self.answer()
        result = conductentry.conduct(self.flow, END)
        self.assertEqual((result['conductor'], result['reason']),
                         ('idle', self.record()['stop_reason']))
        self.assert_stopped()

    def test_the_last_end_stops_the_flow_too(self):
        self.lose(dies=True, conductor_retries=0)
        self.give_up()
        self.answer()
        self.assertEqual(self.check(), (endpass.STOPPED, endpass.stop_answer(self.flow), False))
        self.assert_stopped()

    def test_an_answer_during_the_last_clean_up_stops_the_flow(self):
        self.lose(dies=True, conductor_retries=0)
        self.give_up()
        with mock.patch.object(endpass, 'clean_up', side_effect=lambda *args: self.answer()) as clean:
            self.assertEqual(self.check()[0], endpass.STOPPED)
        self.assertEqual(clean.call_count, 1)
        self.assert_stopped()

    def test_an_answer_during_the_end_stops_the_flow(self):
        cases = (('giveup.stopped', 1, 0), ('giveup.published', 1, 1),  # after the writes
                 ('endpass.problem', 0, 0))  # in the last end
        for index, (point, retries, requests) in enumerate(cases):
            if index:
                self.doCleanups()
                self.setUp()
            with self.subTest(point):
                self.lose(dies=not retries, conductor_retries=retries)
                with self.answer_at(point):
                    self.give_up()
                    self.check()
                self.assert_stopped(requests)

    def test_a_flow_stop_that_fails_is_in_the_flow_log(self):
        self.answer()
        with mock.patch.object(common, 'run_quiet', return_value=(1, 'x')):
            self.assertIn(self.qid, endpass.stop_on_answer(self.flow))
        self.assertEqual(conductrec.read(self.flow)['state'], 'stopped')
        self.assertIn('the end pass could not stop the flow',
                      [entry.get('text') for entry in self.flow_entries()])
        # also the state after a kill between the record and `flow stop`: a second stop ends it
        self.assertEqual(self.info().get('state') or 'active', 'active')
        flowcmd.stop_flow(self.flow)
        self.assertEqual(self.info()['state'], 'stopped')

    def test_only_the_words_of_the_conductor_stop_for_a_prompt_or_a_model_question(self):
        def reply(sender, text, **more):
            qid = questions.add(self.flow, sender, f'{sender}: {text}?', 'why', 'recovery', **more)['qid']
            questions.answer(qid, text=text)
            return qid
        sent = reply('driver', 'Stop')
        path = common.flow_dir(self.flow) / 'questions' / f"{sent.rpartition('.')[2]}.json"
        common.write_json(path, {**common.read_json(path), 'session': 's1'})  # its session got it
        reply('decision-d1', 'Stop')  # the conductor used it as a normal answer
        self.assertIsNone(endpass.stop_answer(self.flow))
        self.assertIn(reply('decision-d2', 'Stop the flow'), endpass.stop_answer(self.flow))

    def test_a_stop_settles_the_flow_after_the_process_lock_is_free(self):
        for index, retries in enumerate((1, 0)):  # the end pass, then the last end
            if index:
                self.doCleanups()
                self.setUp()
            with self.subTest(retries=retries):
                self.lose(dies=True, conductor_retries=retries)
                self.give_up()
                self.answer()
                locked = []
                with mock.patch.object(endpass, 'settle_stopped',
                                       lambda flow: locked.append(conductrec.locked(flow))):
                    conductentry.conduct(self.flow, END) if retries else self.check()
                self.assertEqual(locked, [False])

    def test_an_answer_of_the_timer_stops_no_flow(self):
        self.lose(dies=True)
        self.give_up()
        questions.shown(self.qid)
        with mock.patch.object(questions, 'now', return_value=common.now() + 10**6):
            questions.list_questions(self.flow)
        self.assertEqual(flows.flow_questions(self.flow)[-1]['answer']['by'], 'auto')
        self.assertEqual(conductentry.conduct(self.flow, END)['conductor'], 'done')
        self.assert_over()
        self.assert_draft()


class DesignReview(Epic):
    """The dead conductor left the design-review question of the epic."""

    def ask(self, recommend=1):
        path = Path(self.info()['repo']) / 'epic-review.md'
        path.write_text('# Epic\n')
        return questions.add(self.flow, 'driver', f'Start the stories? {recommend}', 'why', 'design',
                             recommend=recommend, approve_design=str(path))['qid']

    def test_a_no_of_the_user_stops_the_flow(self):
        self.lose(dies=True)
        self.give_up()
        qid = self.ask()
        questions.answer(qid, choice=2)
        self.assertEqual(conductentry.conduct(self.flow, END)['conductor'], 'idle')
        self.assertEqual((self.info()['state'], self.record()['state'], self.requests.creates),
                         ('stopped', 'stopped', []))
        self.assertIn(qid, self.record()['stop_reason'])

    def test_a_yes_a_timer_answer_and_a_superseded_no_stop_no_flow(self):
        questions.answer(self.ask(), choice=1)
        self.assertIsNone(endpass.stop_answer(self.flow))
        timed = self.ask(recommend=2)
        questions.shown(timed)
        with mock.patch.object(questions, 'now', return_value=common.now() + 10**6):
            questions.list_questions(self.flow)
        answer = flows.flow_questions(self.flow)[-1]['answer']
        self.assertEqual((answer['by'], answer['summary']), ('auto', 'no'))
        self.assertIsNone(endpass.stop_answer(self.flow))
        refused = self.ask(recommend=1)
        questions.answer(refused, choice=2)
        self.assertIn(refused, endpass.stop_answer(self.flow))
        with flows.edit_flow(self.flow) as info:
            info['superseded'] = [refused]
        self.assertIsNone(endpass.stop_answer(self.flow))


class NoWatchdog(Epic):
    """No watchdog runs on this computer: the commands that show the flow end it."""

    def setUp(self):
        super().setUp()
        self.lose(dies=True)
        self.give_up()
        self.dies, self.starts = False, []
        retry.clear_step(self.flow, endpass.ENTRY[0])

    def test_flow_next(self):
        report = flowwatch.flow_next(self.flow, 0)
        self.assertEqual((self.starts, report['state']), ([END], 'done'))
        self.assert_over()

    def test_flow_status(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            flowcmd.cmd_flow_status(argparse.Namespace(flow=self.flow))
        self.assertEqual((self.starts, json.loads(out.getvalue())['state']), ([END], 'done'))
        self.assert_draft()

    def test_flow_recover(self):
        recovertext.repaired_plan(self.flow)
        self.assertEqual(self.starts, [END])
        self.assert_over()

    def test_an_error_of_the_end_pass_never_stops_the_command(self):
        with mock.patch.object(endpass, 'go_on', side_effect=OSError('x')):
            self.assertEqual(flowwatch.flow_next(self.flow, 0)['state'], 'active')


class Simple(Lost, simple_tests.FailedCase):
    """The end pass of a SIMPLE flow: the publish choice says what the host gets."""

    def end_flow(self, status='failed', choice=None, **fields):
        self.run_session(status, choice=choice)
        self.end_session(status, pid=GONE, **fields)
        self.lose()
        self.give_up()
        self.assert_over()
        self.assertEqual(self.ends(), 1)

    def action(self):
        [found] = self.lost_problems().values()
        return found['action']

    def test_a_failed_run_with_the_choice_pr_gets_a_draft(self):
        self.end_flow(choice='pr')
        self.assert_ended(True, conductrec.RESTARTS)
        [create] = self.creates()
        self.assertIn('--draft', create)
        self.assert_draft('**the flow**: `the watchdog started the conductor 1 times',
                          f'AP resume {self.RUN}')
        self.assertIn(f'AP resume {self.RUN}', self.action())

    def test_a_done_run_is_published_too(self):
        self.end_flow('done', choice='pr')
        self.assert_ended(True, conductrec.RESTARTS)
        self.assert_draft('**the flow**: `the watchdog started the conductor 1 times')
        self.assertEqual((len(self.creates()), self.story()['published']['pushed']), (1, True))

    def test_a_newer_run_that_nobody_recorded_is_the_one_that_counts(self):
        self.run_session('failed', choice='pr')
        self.new_run(self.NEWER, 'done')
        self.end_session('done', pid=GONE)
        self.lose()
        self.give_up()
        self.assert_over()
        self.assertEqual((len(self.creates()), self.story()['run_session']), (1, self.NEWER))
        self.assertIn(f'AP publish {self.NEWER}', self.action())

    def test_a_temporary_error_gets_a_new_try_before_the_end(self):
        with mock.patch.dict(common.os.environ, {'FAKE_PR_CREATE_ERRORS': '1',
                                                 'FAKE_PR_CREATE_ERROR': 'HTTP 502: Bad Gateway'}):
            self.end_flow(choice='pr')
        self.assertEqual((len(self.creates()), self.request()['draft']), (2, True))

    def test_the_choice_push_pushes_only_and_off_does_nothing(self):
        for choice, pushed in (('push', True), ('off', False)):
            with self.subTest(choice):
                self.end_flow(choice=choice)
                self.assert_ended(pushed, conductrec.RESTARTS)
                self.assertEqual((self.creates(), self.writes()), ([], []))
            if pushed:
                self.doCleanups()
                self.setUp()

    def test_a_run_that_the_owner_stopped_gets_no_publish(self):
        self.end_flow('stopped', choice='pr')
        self.assert_ended(False, conductrec.RESTARTS)
        self.assertEqual((self.creates(), self.story()['published']), ([], None))

    def test_a_live_run_stops_and_its_work_is_published_once_after_a_kill(self):
        self.run_session('running', choice='pr')
        self.end_session('running', pid=common.os.getpid())
        self.lose(conductor_retries=4)
        with self.killed_at('endpass.run'):
            self.give_up()
        self.assertEqual(common.read_json(self.sdir / 'state.json')['status'], 'running')
        with self.killed_at('giveup.stopped'):
            self.check()
        self.assertEqual(common.read_json(self.sdir / 'state.json')['status'], 'stopped')
        with simple_tests.FailedCase.killed_at(self, 'published'):  # after the publish
            self.check()
        self.check()
        self.assert_ended(True, conductrec.RESTARTS)
        self.assertEqual((len(self.creates()), self.request()['draft'], self.ends()), (1, True, 4))

    def test_a_flow_with_no_run_ends_with_no_publish(self):
        self.lose()
        self.give_up()
        self.assert_over()
        self.assertIn('start a new flow for the task', self.action())
        self.assertEqual(self.creates(), [])

    def last_end(self, stops=True):
        """The last end of a flow with a live run. stops: `AP stop` can end the run."""
        def run_quiet(argv, *args, **kwargs):
            if argv[2:4] == ['flow', 'cleanup']:
                self.assertEqual(argv[-1], '--no-host')
                return 0, ''
            self.assertEqual(argv[:4], [sys.executable, str(common.SCRIPT), 'stop', self.RUN])
            if stops:
                self.fake_stop(self.sdir)
            return 0, ''
        with mock.patch.object(common, 'run_quiet', run_quiet):
            return self.check()

    def test_the_last_end_stops_the_run_first_and_calls_no_host(self):
        self.run_session('running', choice='pr')
        self.end_session('running', pid=common.os.getpid())
        self.lose(dies=True, conductor_retries=0)
        self.give_up()
        action, why, work = self.last_end(stops=False)
        self.assertEqual((action, work), (endpass.HELD, True))
        self.assertIn(self.RUN, why)
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')
        self.assertEqual(self.last_end()[0], endpass.ENDED)
        self.assert_over()
        self.assertEqual((self.gh(), self.remote_sha(self.BRANCH)), ([], None))


class Command(Lost, simple_tests.FailedCase):
    """The real process of the end pass."""

    def test_the_process_ends_the_flow(self):
        self.run_session(choice='off')
        self.end_session('failed', pid=GONE)
        self.lose(dies=True)
        self.give_up()
        with common.file_lock(common.flow_dir(self.flow) / conductrec.PROCESS_LOCK):
            self.assertEqual(self.conduct()['conductor'], 'busy')
        self.assertEqual(self.conduct(), {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual(self.record()['state'], 'done')
        self.assert_over()

    def conduct(self):
        found = subprocess.run(
            [sys.executable, str(common.SCRIPT), 'flow', 'conduct', '--flow', self.flow, '--by', END],
            capture_output=True, text=True, encoding='utf-8', env={**self.env, **self.limits_env()},
            timeout=120)
        self.assertEqual(found.returncode, 0, found.stderr)
        return json.loads(found.stdout[found.stdout.index('{'):])

    @staticmethod
    def limits_env():
        return {'AUTOPILOT_CONFIG': common.os.environ['AUTOPILOT_CONFIG']}


if __name__ == '__main__':
    unittest.main()

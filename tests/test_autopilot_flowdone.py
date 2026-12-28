"""The state `done` of a flow: what sets it, what opens the flow again, and what stays quiet.

Each test has its own temporary state folder. No test starts a watchdog or a runner, types into a
terminal or sends a notification; `gh` is a fake script.
"""
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    common, conductrec, flowdone, flows, retry, simplestory, waiting, wake, wakecmd,
    wakeplan)
from autopilot_driver.supervisor import attention  # noqa: E402
import test_autopilot_wake as wakes  # noqa: E402
from test_autopilot_flowwatch import FlowState  # noqa: E402

SID = '20261201-100000-run-aaaa'
PR = 'https://github.com/o/r/pull/7'


def finish(flow):
    with flows.edit_flow(flow) as info:
        info['state'] = flows.DONE


class Finished(unittest.TestCase):
    """flow_finished: the test of the watchdog."""

    SIMPLE = {'kind': 'simple', 'state': 'active', 'publish': {'pr': PR}}
    COMPLEX = {'kind': 'complex', 'state': 'active', 'epic': {'pr': PR},
               'steps': {'1': {'state': 'done'}, '2': {'state': 'failed'}}}

    def test_an_older_flow_with_its_publish_is_finished_until_a_run_opens_it(self):
        for info in (self.SIMPLE, self.COMPLEX):
            with self.subTest(info['kind']):
                self.assertTrue(flowdone.flow_finished(info))
                self.assertFalse(flowdone.flow_finished(dict(info, reopened=1.0)))


class Proof(unittest.TestCase):
    """A saved proof counts only for the request, the base and the merges of flow.json."""

    PROOF = {'url': PR, 'base': 'main', 'head': 'h', 'stories': {'1': 'a'}}

    def test_a_proof_of_another_request_base_or_story_set_is_none(self):
        steps = {'1': {'state': 'done', 'merged_sha': 'a'}, '2': {'state': 'failed'}}
        for change, proved in (({}, True), ({'url': PR + '0'}, False), ({'base': 'release'}, False),
                               ({'stories': {}}, False)):
            with self.subTest(change=change):
                proof = dict(self.PROOF, **change)
                info = {'base_branch': 'main', 'epic': {'pr': PR, 'proof': proof}, 'steps': steps}
                self.assertEqual(flowdone.epic_proved(info), proved)
                if 'stories' not in change:  # a simple flow has no story
                    saved = {'pr': PR, 'base': 'main', 'done': True, 'proof': proof}
                    self.assertEqual(flowdone.publish_done(saved), proved)


class Result(FlowState):
    """The field `result` of a flow that ends: `incomplete` while one of its problems is open."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('complex', 'build it', str(self.repo))['flow']
        with flows.edit_flow(self.flow) as info:
            info['steps'] = {'1': {'state': 'done'}, '2': {'state': 'blocked'}}

    def problem(self, subject):
        retry.problem(self.flow, 'story', subject, 'q1', 'the driver question q1 has no reply')

    def close(self):
        with flows.edit_flow(self.flow) as info:
            self.assertIsNone(flowdone.close(info, 'the test ends it'))
        result = flows.load_flow(self.flow)['result']
        self.assertEqual(waiting.status(self.flow)['result'], result)  # the chat reads it there
        return result

    def states(self):
        return {found['subject']: found['state'] for found in retry.problems(self.flow).values()}

    def test_a_flow_with_no_problem_is_complete(self):
        self.assertEqual(self.close(), flowdone.COMPLETE)

    def test_the_problem_of_a_merged_story_is_solved_at_the_end(self):
        self.problem('1')
        self.assertEqual((self.close(), self.states()), (flowdone.COMPLETE, {'1': retry.SOLVED}))

    def test_each_other_open_problem_makes_the_flow_incomplete(self):
        for subject in ('1', '2', 'epic'):
            self.problem(subject)
        self.assertEqual((self.close(), self.states()), (
            flowdone.INCOMPLETE, {'1': retry.SOLVED, '2': retry.OPEN, 'epic': retry.OPEN}))

    def test_the_publish_of_the_done_run_solves_the_problems_of_a_simple_flow(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        for name in ('publish', flowdone.CHANGE):
            retry.problem(flow, name, simplestory.SIMPLE_ID, 'x', 'it failed')
        self.assertTrue(flowdone.close_run(flow))
        self.assertEqual({found['class']: found['state'] for found in retry.problems(flow).values()},
                         {'publish': retry.SOLVED, flowdone.CHANGE: retry.OPEN})
        self.assertEqual(flows.load_flow(flow)['result'], flowdone.INCOMPLETE)

    def test_a_second_end_keeps_the_result_of_the_first_one(self):
        self.close()
        self.problem('epic')
        self.assertEqual(self.close(), flowdone.COMPLETE)

    def test_a_held_flow_does_not_become_done_and_gets_no_result(self):
        for state in flows.HELD_STATES:
            with self.subTest(state=state), flows.edit_flow(self.flow) as info:
                info['state'] = state
                by = 'flow pause' if state in flows.PAUSE_STATES else 'flow stop'
                self.assertIn(by, flowdone.close(info, 'the test ends it'))
                self.assertEqual((info['state'], info.get('result')), (state, None))


class Question(FlowState):
    """A new question opens a done flow; a runner launch goes through `flowreopen`."""

    def test_it_opens_the_flow_and_gives_no_conductor_back(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        conductrec.update(flow, state='done', step='done')
        with flows.edit_flow(flow) as info:
            flowdone.close(info, 'the test ends it')
        self.assertEqual(flows.load_flow(flow)['result'], 'complete')
        with common.file_lock(common.flow_dir(flow) / 'flow.lock'):
            flowdone.reopen(flow)
        info = flows.load_flow(flow)
        self.assertEqual(info['state'], 'active')
        self.assertIn('reopened', info)
        self.assertNotIn('result', info)
        self.assertEqual(conductrec.read(flow)['state'], 'done')


class Supervisor(FlowState):
    """The line that a supervisor sends to the chat while no chat watches the flow."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('complex', 'build it', str(self.repo))['flow']
        self.lines = []

        def deliver(record, text, notice):
            self.lines.append(text)
            return wake.NOTIFIED, None
        for name, new in (('wake_mode', lambda: 'type'), ('deliver', deliver)):
            patcher = mock.patch.object(attention, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def supervisor(self, status='done', **state):
        """The supervisor of a session that waits long enough for its line."""
        sup = attention.AttentionMixin()
        sup.sdir = self.make_session(self.flow, SID, step='1', owner='chat-1', status=status)
        sup.meta = common.read_json(sup.sdir / 'session.json')
        sup.state = dict(common.read_json(sup.sdir / 'state.json'), **state)
        sup.unwritable, sup.save, sup.event = False, lambda: None, lambda kind, **kw: None
        sup.unwatched_since = common.now() - 3600
        return sup

    def test_a_lingering_supervisor_ends_when_the_flow_is_done(self):
        sup, sleeps = self.supervisor(), []

        def sleep(seconds):
            sleeps.append(seconds)
            finish(self.flow)
        with mock.patch.object(attention, 'time', types.SimpleNamespace(sleep=sleep)):
            sup.linger()
            self.assertEqual((len(self.lines), len(sleeps)), (1, 1))  # the line of an active flow
            sup.wake_checked = sup.woke_at = 0
            sup.linger()
        self.assertEqual((len(self.lines), len(sleeps)), (1, 1))


class WakeUp(wakes.PassCase):
    """The wake-up at a limit reset."""

    def test_a_done_flow_cancels_it_and_arms_none(self):
        self.handed_over()
        wakeplan.arm(self.flow, self.at, 'usage limit')
        finish(self.flow)
        self.assertFalse(self.work(self.at))
        self.assertEqual(self.tick(self.at)[0], wakeplan.CANCELLED)
        self.assertEqual((self.sent, self.record()['at']), ([], None))
        with self.assertRaisesRegex(flows.FlowError, 'done'):
            wakeplan.arm(self.flow, self.at, 'usage limit')
        out = wakecmd.fire(self.flow)
        self.assertFalse(out['fired'])


if __name__ == '__main__':
    unittest.main()

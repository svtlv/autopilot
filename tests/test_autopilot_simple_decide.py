"""simpledecide: the explanation, the implement question and its answers of a SIMPLE flow
(Story 15).

The classes start no process. They call `Conductor.step` in this process, as
test_autopilot_conductor_simple does, over a flow that started with a plan file. The decision model
is the fake launch of test_autopilot_decision: the test writes its end and its result.json. The
repository is a real Git repository in a temporary folder, so `AP place` gives real places.
"""
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductstory, decidebudget, flowdone, flows, questions, retry, simpledecide,
    simpleexplain)
import test_autopilot_conductor_simple as simple  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import Killed, timer_answer  # noqa: E402
from test_autopilot_conductor_simple import PLAN_TEXT  # noqa: E402
from test_autopilot_flows import git  # noqa: E402

NEW_PLAN = PLAN_TEXT + '\n### Task 2: Redis\n\n- [ ] add the Redis store\n- [ ] write tests\n'
NEWER_PLAN = NEW_PLAN + '\n### Task 3: the guide\n\n- [ ] write the guide\n- [ ] write tests\n'
UNASKED = {'AUTOPILOT_TIMEOUTS': 'decide=0'}


class DecideCase(simple.SimpleCase):
    """A SIMPLE flow whose given plan passed the plan check."""

    TIMEOUTS = {}  # more environment for the class, after the policy of the fixture

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, self.TIMEOUTS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.given()
        self.step()

    # helpers ------------------------------------------------------------------------------------

    def steps(self, n):
        for _ in range(n):
            self.assertIsNone(self.step())

    def asked(self, text=simpleexplain.QUESTION):
        """The questions of the flow with this text, oldest first."""
        return [q for q in flows.flow_questions(self.flow) if q['question'] == text]

    def question(self):
        """The newest implement question; the pass that adds it is the next one."""
        self.steps(1)
        return self.asked()[-1]

    def choose(self, option, text=None):
        """The user answers the newest implement question with the option that starts with this."""
        q = self.asked()[-1]
        n = next(n for n, o in enumerate(q['options'], 1) if o.startswith(option))
        return questions.answer(q['qid'], choice=n, text=text)

    def assert_stopped(self, out, reason):
        self.assertEqual((out['conductor'], out['reason']), ('stopped', reason))
        self.assertEqual(self.record()['state'], 'stopped')
        self.assertIn(flows.load_flow(self.flow)['state'], flows.STOP_STATES)


class Explain(DecideCase):
    """The stage `explain`: the explanation file, then one question."""

    def test_with_no_place_a_stop_word_stops_the_flow(self):
        git(self.repo, 'checkout', '-q', '--detach')
        self.steps(1)
        [q] = self.asks()
        questions.answer(q['qid'], text='stop')
        self.assert_stopped(self.step(), f"the driver question {q['qid']}: stop")

    def test_the_timer_looks_for_a_place_one_time_and_then_the_flow_ends(self):
        git(self.repo, 'checkout', '-q', '--detach')
        self.steps(1)
        [q] = self.asks()
        self.assertEqual(q['recommend']['summary'], conductstory.TRY_AGAIN)
        timer_answer(self.flow, q['qid'])
        self.steps(2)  # the answer, then the same checkout again
        self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual(len(self.asks()), 1)
        [found] = retry.problems(self.flow).values()
        self.assertEqual((found['class'], found['cause']), ('question', simpledecide.NO_PLACE))
        self.assertEqual(flows.load_flow(self.flow)['result'], flowdone.INCOMPLETE)

    def test_a_free_reply_looks_for_a_place_again(self):
        branch = git(self.repo, 'branch', '--show-current')
        git(self.repo, 'checkout', '-q', '--detach')
        self.steps(1)
        [q] = self.asks()
        git(self.repo, 'checkout', '-q', branch)
        questions.answer(q['qid'], text='the branch is back')
        self.steps(1)
        self.assertEqual(self.question()['state'], 'open')


class Revision(DecideCase):
    """`Revise the plan`: one `plan-change` decision, the plan check, then a new question."""

    def setUp(self):
        super().setUp()
        self.q = self.question()

    def no_reply(self):
        """The user wants a change and gives no reply to `what must change?`: the qid of it."""
        self.choose(simpleexplain.REVISE)
        self.steps(2)
        [q] = self.asked(simpledecide.CHANGE_QUESTION.format(1))
        self.assertEqual((q['decision'], q['timeout'], q['recommend']), ('recovery', 900, None))
        self.assertTrue(q['reason'].endswith(f'. {decidebudget.NO_REPLY}'))
        self.steps(1)  # no chat watches: the conductor starts its time
        t = common.now() + 901
        with mock.patch.object(questions, 'now', lambda: t), \
                mock.patch.object(common, 'now', lambda: t):
            self.steps(2)
        [q] = self.asked(q['question'])
        self.assertEqual((q['state'], q['shown_by']), ('cancelled', 'driver'))
        return q['qid']

    def problem(self):
        [found] = retry.problems(self.flow).values()
        return found['class'], found['cause'], found['state']

    def result(self):
        """The result of the flow when its done run is published now."""
        self.assertTrue(flowdone.close_run(self.flow))
        return flows.load_flow(self.flow)['result']

    def test_with_no_reply_to_what_must_change_the_implement_question_comes_again(self):
        qid = self.no_reply()
        self.assertEqual([x['state'] for x in self.asked()], ['answered', 'open'])
        self.assertEqual(self.problem(), (flowdone.CHANGE, qid, retry.OPEN))
        # the timer starts the run of the plan as it is: the change is still not made
        timer_answer(self.flow, self.asked()[-1]['qid'])
        self.steps(1)
        self.assertEqual((self.story()['stage'], self.problem()),
                         ('run', (flowdone.CHANGE, qid, retry.OPEN)))
        self.assertEqual((self.result(), self.problem()[2]), (flowdone.INCOMPLETE, retry.OPEN))

    def test_the_next_answer_of_the_user_solves_the_change_with_no_reply(self):
        qid = self.no_reply()
        self.choose('Implement in a new branch')
        self.steps(1)
        self.assertEqual((self.story()['stage'], self.problem()),
                         ('run', (flowdone.CHANGE, qid, 'solved')))
        self.assertEqual(self.result(), flowdone.COMPLETE)

    def test_no_reply_to_the_question_of_the_model_is_the_same_problem(self):
        self.choose(simpleexplain.REVISE, 'use Redis')
        self.steps(2)
        [ref] = self.decision_refs()
        q = questions.add(self.flow, f'decision-{ref}', 'Which Redis?', 'two servers', 'recovery',
                          options=['Local', 'Cloud'], recommend=1)
        self.end(self.decision(f'{self.flow}.{ref}'), result={
            'outcome': 'asked', 'qid': q['qid'], 'summary': 'ask the user'})
        self.steps(1)
        questions.cancel(self.flow, 'no reply', qid=q['qid'])
        self.steps(2)
        self.assertEqual(self.problem(), (flowdone.CHANGE, q['qid'], retry.OPEN))
        self.assertEqual([x['state'] for x in self.asked()], ['answered', 'open'])

    def test_a_kill_after_the_problem_of_the_change_writes_no_second_one(self):
        with mock.patch.object(simpledecide, 'no_change', side_effect=Killed('no_change')), \
                self.assertRaises(Killed):
            self.no_reply()
        self.new_conductor()
        self.steps(2)
        self.assertEqual(self.problem()[0], flowdone.CHANGE)
        self.assertEqual([x['state'] for x in self.asked()], ['answered', 'open'])


class Restarts(DecideCase):
    """A kill in these stages asks nothing twice and starts no second decision."""

    def killed(self, target, name, after=True):
        """One pass that dies in the function name of target, after its work or before it."""
        real, dead = getattr(target, name), []

        def call(*args, **kwargs):
            out = real(*args, **kwargs) if after else None
            dead.append(out)
            raise Killed(name)
        with mock.patch.object(target, name, call), self.assertRaises(Killed):
            self.step()
        self.assertEqual(len(dead), 1)
        self.new_conductor()

    def test_a_kill_after_the_question_for_the_text_asks_no_second_one(self):
        self.question()
        self.choose(simpleexplain.REVISE)
        self.steps(1)
        self.killed(questions, 'add')
        self.steps(2)
        self.assertEqual(len(self.asked('Revision 1 of the plan: what must change?')), 1)


if __name__ == '__main__':
    unittest.main()

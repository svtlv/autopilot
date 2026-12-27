"""`flow resume`: the answers and question ids that count no more (`superseded` of flow.json), and the
questions that a resume asks again (`decideask.reask`).

The tests write `superseded` and the state `active` by hand, as `flow resume` does. They start no
process: the decision model is the fake launch of test_autopilot_decision, and a session stop is a
write of its state.
"""
import contextlib
import io
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductor, conductprompt, conductrec, decide, decideask, decidejob, decidelost,
    decideroute, decidestore, endpass, epicexplain, flowcmd, flows, questions, simpledecide,
    simpleexplain)
import test_autopilot_decision as decision_tests  # noqa: E402  (no test runs twice)
from test_autopilot_questions import default_policy  # noqa: E402

PLAN_REL = 'docs/plans/x.md'
EPIC_REL = 'docs/designs/x.md'
STOP_OPTIONS = ['Stop the flow', 'Try again']


class Killed(BaseException):
    """A kill: no `except Exception` sees it."""


class ResumeCase(decision_tests.DecisionCase):
    """A simple flow with a queue, decision models with a patched launch and a fake session stop."""

    def setUp(self):
        super().setUp()
        default_policy(self)
        patcher = mock.patch.object(flowcmd, 'stop_session', self.fake_stop)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def fake_stop(sdir, after_task=False, by='user', reason=None):
        st = common.read_json(Path(sdir) / 'state.json', {}) or {}
        common.write_json(Path(sdir) / 'state.json', dict(st, status='stopped', ended=common.now()))
        return {'session': Path(sdir).name, 'stopped': True}

    def stop_flow(self):
        with contextlib.redirect_stdout(io.StringIO()):
            flowcmd.stop_flow(self.flow)

    def state_of_flow(self):
        return flows.load_flow(self.flow)['state']

    def set_state(self, state):
        with flows.edit_flow(self.flow) as info:
            info['state'] = state

    def supersede(self):
        """The first write of `flow resume`: the ids of the answers that count no more."""
        found = [q['qid'] for q in flows.flow_questions(self.flow) if conductrec.obsolete(q)]
        with flows.edit_flow(self.flow) as info:
            info['superseded'] = list(dict.fromkeys([*(info.get('superseded') or []), *found]))

    def resume(self):
        """What `flow resume` does with the questions: the ids, the questions again, `active`."""
        self.supersede()
        added = decideask.reask(self.flow)
        self.set_state('active')
        return added

    def ask(self, text='Stop the flow, or try again?', options=STOP_OPTIONS, sender='driver',
            **more):
        fields = dict({'options': options, 'recommend': 2, 'kind': 'choice'}, **more)
        return questions.add(self.flow, sender, text, 'a reason', decidejob.QUESTION_KEY,
                             **fields)['qid']

    def answer(self, qid, choice):
        questions.answer(qid, choice=choice, by='user')

    def question(self, qid):
        return next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)

    def record(self):
        return conductrec.read(self.flow)


class Rule(unittest.TestCase):
    """`conductrec.obsolete`: the questions whose answers a resume makes count no more."""

    @staticmethod
    def answered(summary, **more):
        answer = {'summary': summary, 'by': 'user', **more.pop('answer', {})}
        return {'state': 'answered', 'answer': answer, **more}

    def test_a_cancelled_question_and_a_stop_answer_count_no_more(self):
        self.assertTrue(conductrec.obsolete({'state': 'cancelled'}))
        for word in conductrec.STOPS:
            with self.subTest(word=word):
                self.assertTrue(conductrec.obsolete(self.answered(word.title())))
                self.assertTrue(conductrec.obsolete(
                    self.answered(word, answer={'by': 'auto'})))

    def test_a_rejected_draft_and_a_review_that_is_not_yes_count_no_more(self):
        draft = {'kind': 'draft'}
        self.assertTrue(conductrec.obsolete(
            self.answered('reject', answer={'action': 'reject'}, **draft)))
        self.assertFalse(conductrec.obsolete(
            self.answered('accept', answer={'action': 'accept'}, **draft)))
        review = {'design_review': {'path': EPIC_REL, 'blob': 'abc'}}
        self.assertTrue(conductrec.obsolete(self.answered('no', **review)))
        self.assertFalse(conductrec.obsolete(self.answered('yes', **review)))

    def test_an_open_question_and_another_answer_stay_valid(self):
        for q in ({'state': 'open'}, {'state': 'stale'},
                  {'state': 'open', 'kept_answer': {'summary': 'Stop the flow'}},
                  {'state': 'open', 'design_review': {'blob': 'abc'}},
                  self.answered('Try again'), self.answered('no')):
            with self.subTest(q=q):
                self.assertFalse(conductrec.obsolete(q))


class Readers(ResumeCase):
    """Each reader of an old answer skips a superseded question."""

    def stopped_answer(self, **more):
        qid = self.ask(**more)
        self.answer(qid, 1)
        return qid

    def test_an_old_stop_answer_stops_nothing_and_a_new_one_stops(self):
        old = self.stopped_answer()
        self.assertIn(old, endpass.stop_answer(self.flow))
        before = self.question(old)
        self.supersede()
        self.assertEqual(conductrec.superseded(self.flow), {old})
        self.assertIsNone(endpass.stop_answer(self.flow))
        found = conductprompt.find_question(self.flow, old)
        self.assertEqual((found['state'], found['answer']), ('cancelled', None))
        self.assertEqual(self.question(old), before)  # the question and its answer stay
        new = self.stopped_answer()
        self.assertNotEqual(new, old)
        self.assertIn(new, endpass.stop_answer(self.flow))

    def test_a_question_that_was_asked_before_is_asked_again_with_a_new_id(self):
        old = self.ask(simpleexplain.QUESTION, sender=epicexplain.SENDER)
        self.answer(old, 1)
        rec = {'flow': self.flow}
        self.assertEqual(simpledecide.asked_before(self.flow, simpleexplain.QUESTION), old)
        self.assertEqual(decideask.asked_before(rec, simpleexplain.QUESTION), old)
        self.supersede()
        self.assertIsNone(simpledecide.asked_before(self.flow, simpleexplain.QUESTION))
        self.assertIsNone(decideask.asked_before(rec, simpleexplain.QUESTION))
        new = self.ask(simpleexplain.QUESTION, sender=epicexplain.SENDER)
        self.assertNotEqual(new, old)
        self.assertEqual(simpledecide.asked_before(self.flow, simpleexplain.QUESTION), new)

    def test_the_stop_answer_of_a_lost_decision_counts_one_time(self):
        rec = {'flow': self.flow, 'ref': f'{self.flow}.d1'}
        old = self.stopped_answer(sender=f"decision-{rec['ref']}")
        self.assertEqual(decidelost.stop_answer(rec), old)
        self.supersede()
        self.assertIsNone(decidelost.stop_answer(rec))

    def test_an_old_rejected_draft_rejects_nothing(self):
        key = conductprompt.DESIGN.draft_key
        qid = questions.add(self.flow, 'driver', 'Accept the draft?', 'a reason', key,
                            kind='draft', recommend=1)['qid']
        self.answer(qid, 4)
        flow, record = types.SimpleNamespace(flow=self.flow), {'handled': {'s:1': qid}}
        self.assertTrue(conductor.Conductor.draft_rejected(flow, record))
        self.supersede()
        self.assertFalse(conductor.Conductor.draft_rejected(flow, record))

    def test_the_new_job_has_no_superseded_answer(self):
        old, new = self.ask('Old question?'), self.ask('New question?')
        self.answer(old, 1)
        self.answer(new, 2)
        self.assertIn('Old question?', '\n'.join(decidejob.flow_rules(self.flow)))
        self.supersede()
        rules = '\n'.join(decidejob.flow_rules(self.flow))
        self.assertNotIn('Old question?', rules)
        self.assertIn('New question?', rules)
        rec = self.begin()
        job = Path(rec['job']).read_text(encoding='utf-8')
        self.assertNotIn('Old question?', job)
        self.assertIn('New question?', job)


class DesignReview(ResumeCase):
    """The design-review question of an epic."""

    def setUp(self):
        super().setUp()
        with flows.edit_flow(self.flow) as info:
            info['kind'] = 'complex'
        self.epic = self.repo / EPIC_REL
        self.epic.parent.mkdir(parents=True, exist_ok=True)
        self.epic.write_text('# Epic\n', encoding='utf-8')
        self.me = types.SimpleNamespace(flow=self.flow)

    def review(self):
        details = self.state / 'explain.md'
        details.write_text('the epic\n', encoding='utf-8')
        return questions.add(**epicexplain.design_question(self.flow, EPIC_REL, details))['qid']

    def find(self):
        return conductor.Conductor.find_review(self.me, self.epic)

    def test_a_rejected_review_is_asked_again(self):
        qid = self.review()
        self.answer(qid, 2)
        self.assertEqual(self.find(), qid)
        self.supersede()
        self.assertIsNone(self.find())
        self.assertNotEqual(self.review(), qid)

    def test_a_paused_flow_keeps_its_open_questions_and_review(self):
        qid, other = self.review(), self.ask()
        conductrec.update(self.flow, review_qid=qid)
        self.set_state('paused')
        self.supersede()
        self.assertEqual(conductrec.superseded(self.flow), set())
        self.assertEqual(self.find(), qid)
        self.assertEqual(self.record()['review_qid'], qid)
        self.assertEqual(conductprompt.find_question(self.flow, other)['state'], 'open')


class StoppedModel(ResumeCase):
    """A decision model that `flow stop` ended gets its retry."""

    def halt(self):
        return flows.load_flow(self.flow).get('halt') or {}

    def test_a_model_that_the_flow_stop_ended_starts_again(self):
        rec = self.begin()
        self.stop_flow()
        self.assertEqual(self.halt()['models'], [rec['session']])
        self.resume()
        rec = self.advance(rec)  # the conductor reads the stopped model only now
        self.assertEqual(rec['starts'][0]['problem'], decidelost.STOPPED)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 2))
        self.assertEqual(self.driver_questions(), [])

    def test_a_held_flow_keeps_the_decision_open(self):
        rec = self.begin()
        self.stop_flow()
        rec = self.advance(rec)
        self.assertEqual((rec['state'] != 'settled', rec['outcome'], len(self.launch.calls)),
                         (True, None, 1))
        self.assertEqual(self.driver_questions(), [])
        self.resume()
        rec = self.advance(rec)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 2))

    def test_an_attempt_that_ends_in_a_pause_starts_again_after_it(self):
        rec = self.begin()
        self.set_state('paused')
        self.end(rec, result={'outcome': 'gave-up', 'summary': 'no answer'})
        rec = self.advance(rec)
        self.assertEqual((rec['outcome'], len(self.launch.calls)), (None, 1))
        self.assertEqual(self.driver_questions(), [])
        self.set_state('active')
        rec = self.advance(rec)
        self.assertEqual((rec['state'], len(self.launch.calls)), ('running', 2))

    def test_a_failed_check_in_a_pause_asks_its_question_after_it(self):
        rec = self.begin()
        self.set_state('paused')
        self.end(rec, result={'outcome': 'answered', 'summary': 'done'})  # no such session
        rec = self.advance(rec)
        self.assertEqual((rec['state'], rec['driver_question']), ('asking', None))
        self.set_state('active')
        rec = self.advance(rec)
        self.assert_gave_up(rec, 'session')

    def test_a_launch_in_a_held_flow_waits_for_the_resume(self):
        with mock.patch.object(decideroute, 'announce', lambda *a: self.set_state('paused')):
            rec = self.begin()
        self.assertEqual((self.launch.calls, rec['state'], rec['outcome']), ([], 'starting', None))
        self.set_state('active')
        session = rec['session']
        rec = self.advance(rec)
        self.assertEqual([c['sid'] for c in self.launch.calls], [session])
        self.assertEqual(rec['state'], 'running')

    def test_a_model_that_the_owner_stopped_gets_no_retry(self):
        rec = self.begin()
        self.fake_stop(self.folder(rec['session']))  # `AP stop`
        rec = self.advance(rec)
        self.assert_gave_up(rec, 'session-stopped')

    def test_the_stopped_models_of_each_stop_stay(self):
        first = self.begin()
        self.stop_flow()
        self.resume()
        second = self.begin()
        self.stop_flow()
        self.assertEqual(self.halt()['models'], [first['session'], second['session']])
        self.resume()
        with contextlib.redirect_stdout(io.StringIO()):
            flowcmd.pause_flow(self.flow)
        self.assertEqual(self.halt()['models'], [first['session'], second['session']])


class Reask(ResumeCase):
    """`decideask.reask`: the questions of the decisions that the conductor follows."""

    def setUp(self):
        super().setUp()
        plan = self.repo / PLAN_REL
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text('# Plan\n\n### Task 1: one\n\n- [ ] add it\n', encoding='utf-8')

    def asked_decision(self):
        """A `plan-change` decision of the SIMPLE story whose model asked the user."""
        rec = self.begin('plan-change', {'story': 'simple', 'file': PLAN_REL})
        qid = self.ask('Which place?', ['A', 'B'], f"decision-{rec['ref']}", recommend=1)
        self.end(rec, result={'outcome': 'asked', 'summary': 'a choice', 'qid': qid})
        rec = self.advance(rec)
        self.assertEqual((rec['outcome'], rec['qid']), ('asked', qid))
        conductrec.update_story(self.flow, 'simple', stage='decide', revise={
            'text': 'use a file', 'ask': None, 'ref': rec['ref'], 'after': None, 'answer': None})
        return rec, qid

    def gave_up_decision(self, **check):
        """A `design-format` decision that gave up, with its driver question."""
        rec = self.begin('design-format', {'file': PLAN_REL}, decision_tests.SECRET_TEXT)
        qid = rec['driver_question']
        conductrec.update(self.flow, check={'file': PLAN_REL, 'verdict': 'format',
                                            'decision': rec['ref'], **check})
        return rec, qid

    def saved(self, rec):
        return decidestore.read_record(self.flow, rec['id'])

    def open_from(self, sender):
        return [q for q in flows.flow_questions(self.flow)
                if q['from'] == sender and flows.unanswered(q)]

    def test_a_model_question_comes_again_and_the_change_request_stays(self):
        rec, old = self.asked_decision()
        self.stop_flow()
        self.assertEqual(self.question(old)['state'], 'cancelled')
        added = self.resume()
        [new] = self.open_from(f"decision-{rec['ref']}")
        self.assertEqual(added, [new['qid']])
        self.assertNotEqual(new['qid'], old)
        was = self.question(old)
        for key in ('question', 'options', 'kind', 'reason', 'decision', 'recommend'):
            self.assertEqual(new[key], was[key], key)
        self.assertEqual(self.saved(rec)['qid'], new['qid'])
        self.assertEqual(decideask.reask(self.flow), [])  # a second run adds no second one
        story = conductrec.story(self.record(), 'simple')
        view = self.advance(rec)
        self.assertIsNone(simpledecide.asked(
            types.SimpleNamespace(flow=self.flow), story, None, view))
        self.assertEqual(conductrec.story(self.record(), 'simple')['revise']['ref'], rec['ref'])

    def test_a_kill_before_the_save_adds_no_second_question(self):
        rec, old = self.asked_decision()
        self.stop_flow()
        self.supersede()
        with mock.patch.object(decidestore, 'save', side_effect=Killed), \
                self.assertRaises(Killed):
            decideask.reask(self.flow)
        [first] = self.open_from(f"decision-{rec['ref']}")
        self.assertEqual(self.saved(rec)['qid'], old)
        self.assertEqual(decideask.reask(self.flow), [first['qid']])
        self.assertEqual(len(self.open_from(f"decision-{rec['ref']}")), 1)
        self.assertEqual(self.saved(rec)['qid'], first['qid'])

    def test_a_driver_question_comes_again_and_a_kill_adds_no_second_one(self):
        rec, old = self.gave_up_decision()
        self.stop_flow()
        self.supersede()
        with mock.patch.object(decidestore, 'save', side_effect=Killed), \
                self.assertRaises(Killed):
            decideask.reask(self.flow)
        [first] = self.open_from(decideask.DRIVER)
        self.assertEqual(decideask.reask(self.flow), [first['qid']])
        self.assertEqual(self.saved(rec)['driver_question'], first['qid'])
        self.assertNotEqual(first['qid'], old)
        self.assertEqual(first['question'], self.question(old)['question'])
        self.assertEqual(decideask.reask(self.flow), [])

    def test_a_decision_that_the_conductor_does_not_follow_gets_no_question(self):
        self.gave_up_decision(verdict='ready')  # the design check passed
        self.stop_flow()
        self.assertEqual(self.resume(), [])

    def test_a_decision_of_an_ended_story_gets_no_question(self):
        rec = self.begin('plan-change', {'story': 'simple', 'file': PLAN_REL},
                         decision_tests.SECRET_TEXT)
        conductrec.update_story(self.flow, 'simple', stage='ended', revise={'ref': rec['ref']})
        self.stop_flow()
        self.assertEqual(self.resume(), [])
        self.assertEqual(self.open_from(decideask.DRIVER), [])

    def test_a_prompt_decision_gets_no_question(self):
        rec = self.begin(text=decision_tests.SECRET_TEXT)
        conductrec.update(self.flow, handled={'no-such-session:p1': rec['ref']},
                          check={'decision': rec['ref']})
        self.stop_flow()
        self.assertEqual(self.resume(), [])

    def test_the_question_of_a_lost_decision_comes_again(self):
        rec, _ = self.gave_up_decision()
        data = {'state': 'unrecovered', 'event': 'design-format', 'story': None,
                'subject': {'file': PLAN_REL}}
        lost = decideask.lost_rec(self.flow, rec['id'], data)
        old = decideask.add_lost(lost)
        decidestore.save_pointer(self.flow, rec['id'], {**data, 'question': old})
        self.stop_flow()
        added = self.resume()
        self.assertEqual(len(added), 1)
        self.assertNotIn(added[0], (old, None))
        self.assertEqual(self.question(added[0])['question'], decideask.lost_text(lost))
        self.assertEqual(
            common.read_json(decide.folder(self.flow, rec['id']) / 'replaced.json')['question'],
            added[0])
        self.assertEqual(decideask.reask(self.flow), [])

    def test_a_lost_decision_of_a_story_of_steps_gets_no_question(self):
        rec, _ = self.gave_up_decision()
        data = {'state': 'unrecovered', 'event': 'design-format', 'story': '1',
                'subject': {'file': PLAN_REL}}
        old = self.ask()
        decidestore.save_pointer(self.flow, rec['id'], {**data, 'question': old})
        with flows.edit_flow(self.flow) as info:
            info['steps'] = {'1': {'state': 'running'}}
        self.stop_flow()
        self.assertEqual(self.resume(), [])


class Followed(unittest.TestCase):
    """`decideask.followed`: the newest decision of each cycle that the conductor reads."""

    def test_the_followed_decisions_of_each_cycle(self):
        record = {
            'check': {'verdict': 'format', 'decision': 'f.d1'},
            'stories': {
                '1': {'stage': 'run', 'run_session': 's2', 'failed': {
                    's1': {'refs': ['f.d2']}, 's2': {'refs': ['f.d3', 'f.d4']}}},
                '2': {'stage': 'ci', 'fix': {
                    'ci-failed': {'refs': ['f.d5', 'f.d6']},
                    'merge-conflict': {'refs': ['f.d7'], 'exhausted': True}}},
                '3': {'stage': 'ci', 'fix': {'ci-failed': {'refs': ['f.d8']}}},
                '4': {'stage': 'ci', 'fix': {'ci-failed': {'refs': ['f.d9'], 'taken': 'f.d9'}}},
                'simple': {'stage': 'decide', 'revise': {'ref': 'f.d10'}},
                'epic': {'fix': {'ci-failed': {'refs': ['f.d11']}}},
            },
            'changes': {'1': {'batch': ['c1', 'c2'], 'done': ['c1'],
                              'refs': {'c1': 'f.d12', 'c2': 'f.d13', 'c3': 'f.d14'}},
                        '3': {'batch': ['c4'], 'refs': {'c4': 'f.d16'}}},
            'handled': {'s:1': 'f.d15'},
        }
        info = {'steps': {'1': {'state': 'running'}, '2': {'state': 'blocked', 'conflicts': ['a']},
                          '3': {'state': 'blocked'}, '4': {'state': 'running'}}}
        self.assertEqual(decideask.followed(info, record),
                         ['f.d1', 'f.d4', 'f.d6', 'f.d10', 'f.d11', 'f.d13'])


if __name__ == '__main__':
    unittest.main()

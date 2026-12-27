"""`flow resume`: the answers and question ids that count no more (`superseded` of flow.json), the
questions that a resume asks again (`decideask.reask`) and the command that opens a held flow
(`flowresume`).

The tests of the readers write `superseded` and the state `active` by hand, as `flow resume` does.
The tests of the command run it in this process with a fake start of the conductor. They start no
process: the decision model is the fake launch of test_autopilot_decision, and a session stop is a
write of its state.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    askdeadline, changeapply, cihost, cli, common, conductentry, conductlaunch, conductor,
    conductprompt, conductrec, conductstart, decide, decideask, decidejob, decidelost,
    decideroute, decidestore, delivery, endpass, epicexplain, flowcmd, flowdone, flowreopen,
    flowresume, flows, guard, questions, sessions, side, simpledecide, simpleexplain, wakeplan,
    watchdogjob, worktree)
from autopilot_driver.answers import prompt_key  # noqa: E402
from autopilot_driver.supervisor import restore  # noqa: E402
import test_autopilot_decision as decision_tests  # noqa: E402  (no test runs twice)
from test_autopilot_flows import git as git  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402

PLAN_REL = 'docs/plans/x.md'
EPIC_REL = 'docs/designs/x.md'
STOP_OPTIONS = ['Stop the flow', 'Try again']
DAY = 24 * 3600
PLAN_TEXT = '# Plan\n\n### Task 1: add\n\n- [ ] do it\n'
NO_REVIEW = sessions.NO_REVIEW
# the crash points of `flow resume`, in their order
POINTS = ('resume.marked', 'resume.record', 'resume.decisions', 'resume.times', 'resume.watchdog',
          'resume.opened', 'resume.started')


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

    def gave_up_decision(self, **check):
        """A `design-format` decision that gave up, with its driver question."""
        rec = self.begin('design-format', {'file': PLAN_REL}, decision_tests.SECRET_TEXT)
        qid = rec['driver_question']
        conductrec.update(self.flow, check={'file': PLAN_REL, 'verdict': 'format',
                                            'decision': rec['ref'], **check})
        return rec, qid

    def open_from(self, sender):
        return [q for q in flows.flow_questions(self.flow)
                if q['from'] == sender and flows.unanswered(q)]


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

    def test_an_answer_that_paused_the_flow_counts_no_more(self):
        self.assertTrue(conductrec.obsolete(self.answered(conductrec.KEEP_PAUSED)))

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

    def saved(self, rec):
        return decidestore.read_record(self.flow, rec['id'])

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


class CommandCase(ResumeCase):
    """`flow resume` in this process, with a fake start of the conductor and of the watchdog."""

    def setUp(self):
        super().setUp()
        self.starts, self.watchdogs = [], []
        for target, name, fake in ((conductlaunch, 'start', self.fake_start),
                                   (watchdogjob, 'session_start', self.fake_watchdog)):
            patcher = mock.patch.object(target, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_start(self, flow, by):
        self.starts.append(by)
        return {'flow': flow, 'by': by, 'method': 'popen', 'pid': 1}

    def fake_watchdog(self, folder):
        self.watchdogs.append(flows.load_flow(Path(folder).name)['state'])

    def resume_flow(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return flowresume.resume_flow(self.flow)

    def pause(self):
        with contextlib.redirect_stdout(io.StringIO()):
            flowcmd.pause_flow(self.flow)

    def halted(self):
        """A simple flow whose conductor ran in the stage `run`, and that `flow stop` stopped as
        the stop path of its conductor does."""
        conductrec.update(self.flow, stage='run', step='story')
        conductrec.update_story(self.flow, 'simple', stage='run', run_session='r1')
        self.stop_flow()
        conductrec.update(self.flow, state='stopped', step='stop', stop_reason='flow stop')

    def info(self):
        return flows.load_flow(self.flow)

    def files(self):
        """The bytes of each record of the flow folder."""
        folder = common.flow_dir(self.flow)
        return {p.relative_to(folder).as_posix(): p.read_bytes()
                for p in sorted(folder.rglob('*.json*'))}

    def refused(self, pattern):
        before = self.files()
        with self.assertRaisesRegex(flows.FlowError, pattern):
            self.resume_flow()
        self.assertEqual(self.files(), before)  # a refusal writes nothing
        self.assertEqual(self.starts, [])


class Open(CommandCase):
    """What `flow resume` writes."""

    def test_a_stopped_flow_opens_and_keeps_its_work(self):
        conductrec.update(self.flow, stage='run', step='story', design_session='d1')
        old = self.ask()
        conductrec.update_story(self.flow, 'simple', stage='run', run_session='r1',
                                ask={'qid': old, 'why': 'run-failed', 'session': None})
        conductrec.update(self.flow, ask={'qid': old, 'why': 'plan', 'session': None},
                          review_qid=old, epic={'pr': None, 'ask': {'qid': old, 'why': 'ci'}},
                          handled={'s:1': old, 's:2': 'default'})
        self.stop_flow()
        conductrec.update(self.flow, state='stopped', step='stop', stop_reason='x', refused='y',
                          restarts=3, restart_mark='m', taken={'simple': ['run-failed']},
                          given_up={'subject': 'simple', 'reason': 'r'})
        with flows.edit_flow(self.flow) as info:
            info.update(result='incomplete', reported=1)
        out = self.resume_flow()
        self.assertEqual((out['state'], out['conductor']), ('active', 'started'))
        info, rec = self.info(), self.record()
        self.assertEqual((info['state'], info['superseded']), ('active', [old]))
        self.assertIn('reopened', info)
        self.assertEqual([k for k in ('stop', 'result', 'reported', 'resuming') if k in info], [])
        self.assertEqual((rec['state'], rec['step'], rec['stage'], rec['design_session']),
                         ('running', 'story', 'run', 'd1'))
        self.assertEqual((rec['refused'], rec['restarts'], rec['restart_mark'], rec['given_up'],
                          rec['taken'], rec['stop_reason']), (None, 0, None, None, {}, None))
        self.assertEqual((rec['ask'], rec['review_qid'], rec['epic']['ask']), (None, None, None))
        self.assertEqual(rec['stories']['simple']['ask'], None)
        self.assertEqual(rec['handled'], {'s:2': 'default'})
        self.assertEqual((self.starts, self.watchdogs[0]), (['flow-resume'], 'stopped'))

    def test_a_question_of_the_revision_is_forgotten_only_when_it_counts_no_more(self):
        kept, cancelled = self.ask(), self.ask('Revise?')
        rec = {'stories': {'simple': {'revise': {'ask': cancelled}}, '2': {'revise': {'ask': kept}}},
               'ask': {'qid': kept}, 'handled': {'s': kept}}
        flowresume.drop_questions(rec, {cancelled})
        self.assertIsNone(rec['stories']['simple']['revise']['ask'])
        self.assertEqual(rec['stories']['2']['revise']['ask'], kept)
        self.assertEqual((rec['ask'], rec['handled']), ({'qid': kept}, {'s': kept}))

    def test_a_story_that_went_on_after_the_point_stays_there(self):
        rec = {'stories': {'1': {'stage': 'ci'}, '2': {'stage': 'plan'}}, 'halt_point': {
            'stage': 'stories', 'step': 'stories', 'state': 'waiting',
            'stories': {'1': 'run', '2': 'run'}}}
        flowresume.restore_point(rec, {'steps': {'1': {}, '2': {}}})
        self.assertEqual((rec['stories']['1']['stage'], rec['stories']['2']['stage']),
                         ('ci', 'run'))
        self.assertEqual((rec['stage'], rec['step']), ('stories', 'stories'))

    def test_a_record_of_an_older_version_gets_its_step_from_the_flow(self):
        for steps, step, expected in (({'1': {}}, 'stop', ('stories', 'stories')),
                                      ({}, 'stop', ('design', None)),
                                      ({'1': {}}, None, ('stories', 'stories')),
                                      ({}, 'review', ('design', 'review'))):
            with self.subTest(steps=steps, step=step):
                rec = {'stage': 'design', 'step': step, 'halt_point': None}
                flowresume.restore_point(rec, {'steps': steps})
                self.assertEqual((rec['stage'], rec['step']), expected)

    def test_after_a_stop_answer_a_lost_conductor_does_not_stop_the_flow_again(self):
        conductrec.update(self.flow, stage='run', step='story')
        self.answer(self.ask(), 1)  # `Stop the flow`
        self.stop_flow()
        conductrec.update(self.flow, state='stopped', step='stop')
        self.resume_flow()
        self.assertIsNone(endpass.stop_answer(self.flow))
        self.assertIsNone(endpass.stop_on_answer(self.flow))
        self.assertTrue(conductrec.restart_due(self.flow, flowdone.flow_finished))  # it is lost
        self.assertEqual(self.state_of_flow(), 'active')

    def test_a_rejected_design_review_is_asked_again(self):
        with flows.edit_flow(self.flow) as info:
            info['kind'] = 'complex'
        epic = self.repo / EPIC_REL
        epic.parent.mkdir(parents=True, exist_ok=True)
        epic.write_text('# Epic\n', encoding='utf-8')
        details = self.state / 'explain.md'
        details.write_text('the epic\n', encoding='utf-8')

        def add():
            return questions.add(**epicexplain.design_question(self.flow, EPIC_REL, details))['qid']
        old = add()
        conductrec.update(self.flow, stage='design-review', step='review', review_qid=old,
                          check={'file': EPIC_REL, 'verdict': 'ready', 'decision': None})
        self.answer(old, 2)  # `no`
        self.stop_flow()
        conductrec.update(self.flow, state='stopped', step='stop')
        self.resume_flow()
        rec = self.record()
        self.assertEqual((rec['step'], rec['review_qid']), ('review', None))
        finder = types.SimpleNamespace(flow=self.flow)
        self.assertIsNone(conductor.Conductor.find_review(finder, epic))
        self.assertNotEqual(add(), old)

    def test_a_paused_flow_keeps_its_open_question_and_its_id(self):
        conductrec.update(self.flow, stage='run', step='story')
        qid = self.ask()
        conductrec.update(self.flow, ask={'qid': qid, 'why': 'plan', 'session': None},
                          handled={'s:1': qid})
        self.pause()
        self.assertEqual(self.state_of_flow(), 'paused')
        self.resume_flow()
        self.assertEqual(self.info()['superseded'], [])
        self.assertEqual((self.record()['ask']['qid'], self.record()['handled']), (qid, {'s:1': qid}))
        self.assertEqual(self.question(qid)['state'], 'open')

    def test_each_open_question_counts_its_times_from_now(self):
        self.pause()
        shown, other = self.ask(), self.ask('Another?')
        questions.shown(shown)
        for qid in (shown, other):
            path = common.flow_dir(self.flow) / 'questions' / f"q{qid.rsplit('.q', 1)[1]}.json"
            q = common.read_json(path)
            q['created'] -= 30 * DAY
            q['shown'] = q['shown'] and q['shown'] - 30 * DAY
            q['deadline'] = q['deadline'] and q['deadline'] - 30 * DAY
            common.write_json(path, q)
        before = common.now()
        self.resume_flow()
        for qid in (shown, other):
            q = self.question(qid)
            self.assertGreaterEqual(q['resumed'], before)
            self.assertGreaterEqual(askdeadline.ends_at(q, DAY), before + DAY)
        q = self.question(shown)
        self.assertGreaterEqual(q['shown'], before)
        self.assertGreater(q['deadline'], before)
        self.assertIsNone(self.question(other)['shown'])
        self.assertEqual(askdeadline.expire(self.flow), [])
        self.assertEqual([q['state'] for q in flows.flow_questions(self.flow)], ['open', 'open'])

    def test_the_output_names_what_stays_stopped(self):
        self.halted()
        side_task = {'id': 's1', 'state': 'stopped'}
        with mock.patch.object(side, 'tasks_of', return_value={'s1': side_task}), \
                mock.patch.object(flowresume.changes, 'views', return_value=[
                    {'change': 'f.c1', 'story': None, 'state': 'refused', 'reason': 'flow-stopping'},
                    {'change': 'f.c2', 'story': None, 'state': 'recorded', 'reason': None}]):
            out = self.resume_flow()
        self.assertEqual(out['refused_changes'],
                         [{'change': 'f.c1', 'story': None, 'reason': 'flow-stopping'}])
        self.assertEqual(out['stopped_side_tasks'], ['s1'])

    def test_a_record_that_was_done_before_the_stop_stays_done(self):
        conductrec.update(self.flow, stage='done', step='done', state='done')
        self.stop_flow()
        self.resume_flow()
        self.assertEqual((self.record()['state'], self.record()['step']), ('done', 'done'))

    def test_a_stop_during_a_resume_wins(self):
        self.pause()

        def stop(flow):
            self.stop_flow()
        with mock.patch.object(flowresume, 'restart_times', stop), \
                self.assertRaisesRegex(flows.FlowError, 'stays held'):
            self.resume_flow()
        self.assertEqual((self.state_of_flow(), self.starts), ('stopped', []))

    def test_a_pending_flow_gets_no_conductor(self):
        self.flow = flows.start_flow(None, 'add caching', str(self.repo))['flow']
        self.stop_flow()
        args = cli.build_parser().parse_args(['flow', 'resume', '--flow', self.flow])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            args.fn(args)
        self.assertEqual((json.loads(out.getvalue())['conductor'], self.starts), ('none', []))
        self.assertEqual(self.state_of_flow(), 'active')
        self.assertNotIn('resuming', self.info())
        self.assertIsNone(self.record())


class Refusals(CommandCase):
    """A refused resume writes nothing."""

    def test_a_flow_that_is_not_held_is_refused(self):
        self.refused('only a paused or stopped flow')

    def test_a_done_flow_refuses_a_stop_and_a_resume(self):
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'done'
        before = self.files()
        with self.assertRaisesRegex(flows.FlowError, 'is done'), \
                contextlib.redirect_stdout(io.StringIO()):
            flowcmd.stop_flow(self.flow)
        self.assertEqual(self.files(), before)
        self.refused('is done')

    def test_a_flow_that_is_still_pausing_or_stopping_is_refused(self):
        run = self.make_session(self.flow, '20261201-100000-run-0001')  # its runner still works
        st = common.read_json(run / 'state.json')
        common.write_json(run / 'state.json', dict(st, stop_after='pause'))  # no second stop
        for state, target in (('pausing', 'paused'), ('stopping', 'stopped')):
            with self.subTest(state=state):
                self.set_state(state)
                with self.assertRaisesRegex(flows.FlowError, f'it is {target}'):
                    self.resume_flow()
                info = self.info()
                self.assertEqual((info['state'], 'resuming' in info, self.starts), (state, False, []))

    def test_a_merged_final_request_is_refused(self):
        self.halted()
        with flows.edit_flow(self.flow) as info:
            info['publish'] = {'pr': 'https://example.test/pull/1'}
        with mock.patch.object(cihost, 'read', return_value=types.SimpleNamespace(state='merged')):
            self.refused('is merged')

    def test_a_lost_integration_branch_is_refused_and_named(self):
        self.halted()
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/gone'}
        self.refused('epic/gone of flow .* is gone')
        git(self.repo, 'branch', 'epic/gone')
        self.assertEqual(self.resume_flow()['state'], 'active')


class Kills(CommandCase):
    """A kill at each write of `flow resume`, then a second `flow resume`."""

    def test_a_second_resume_completes_each_kill(self):
        for point in POINTS:
            with self.subTest(point=point):
                self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
                self.gave_up_decision()
                self.halted()
                self.starts.clear()

                def kill(name, point=point):
                    if name == point:
                        raise Killed
                with mock.patch.object(common, 'crash_point', kill), self.assertRaises(Killed):
                    self.resume_flow()
                self.assertIn('resuming', self.info())
                self.assertEqual(self.resume_flow()['state'], 'active')
                self.assertEqual((self.state_of_flow(), 'resuming' in self.info()), ('active', False))
                self.assertEqual(self.record()['state'], 'running')
                self.assertEqual(len(self.open_from('driver')), 1)  # the question comes once
                self.assertEqual(self.starts[-1], 'flow-resume')

    def test_after_a_kill_past_the_last_write_a_second_resume_starts_the_conductor(self):
        self.halted()

        def kill(name):
            if name == 'resume.opened':
                raise Killed
        with mock.patch.object(common, 'crash_point', kill), self.assertRaises(Killed):
            self.resume_flow()
        self.assertEqual((self.state_of_flow(), self.starts), ('active', []))
        with mock.patch.object(flowresume, 'open_flow') as again:
            self.assertEqual(self.resume_flow()['conductor'], 'started')
        again.assert_not_called()
        self.assertEqual(self.starts, ['flow-resume'])

    def test_a_live_conductor_finishes_the_resume(self):
        self.halted()
        with flows.edit_flow(self.flow) as info:
            info.update(state='active', resuming=[])
        with common.file_lock(common.flow_dir(self.flow) / conductrec.PROCESS_LOCK):
            out = self.resume_flow()
        self.assertEqual((out['conductor'], self.starts), ('running', []))
        self.assertIn('resuming', self.info())
        self.assertIn('finishes', out['next'])

    def test_a_conductor_that_runs_drops_the_mark(self):
        self.halted()
        with flows.edit_flow(self.flow) as info:
            info.update(state='active', resuming=[])
        fake = mock.Mock()
        fake.return_value.run.side_effect = lambda: self.info()
        with mock.patch.object(conductor, 'Conductor', fake), \
                mock.patch.object(conductentry, 'idle_reason', side_effect=[None, 'over']):
            seen = conductentry.conduct(self.flow, 'watchdog')
        self.assertNotIn('resuming', seen)

    def test_a_held_flow_keeps_the_mark_and_a_stop_keeps_its_sessions(self):
        self.halted()
        with flows.edit_flow(self.flow) as info:
            info['resuming'] = ['s-old']
        flowresume.drop_mark(self.flow)
        self.assertIn('resuming', self.info())
        with flows.edit_flow(self.flow) as info:
            info['state'] = 'active'
        self.stop_flow()
        self.assertEqual(self.info()['halt']['sessions'], ['s-old'])


class Held(CommandCase):
    """Only `flow resume` opens a held flow."""

    def test_no_other_path_starts_or_opens_a_held_flow(self):
        for hold in (self.stop_flow, self.pause):
            with self.subTest(hold=hold.__name__):
                self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
                conductrec.update(self.flow, stage='run', step='story')
                hold()
                info = self.info()
                self.assertFalse(conductrec.restart_due(self.flow, flowdone.flow_finished))
                self.assertFalse(flowreopen.due(self.flow, info))
                self.assertIn('AP flow resume', flowreopen.blocker(self.flow))
                with self.assertRaisesRegex(flows.FlowError, 'arms no wake-up'):
                    wakeplan.arm(self.flow, common.now() + 60, 'a limit')
                self.assertEqual(conductentry.conduct(self.flow, 'watchdog')['conductor'], 'idle')
                self.assertEqual(askdeadline.expire(self.flow), [])
                self.assertEqual(self.state_of_flow(), info['state'])
                self.assertEqual(self.starts, [])


class SessionCase(CommandCase):
    """Runner sessions that a stop or a pause ends, with a fake launch of each resume: it writes
    the new session with the pid of this process."""

    def setUp(self):
        super().setUp()
        self.launched, self.kill_after = [], None
        patcher = mock.patch.object(sessions, 'launch_reserved', self.fake_resume)
        patcher.start()
        self.addCleanup(patcher.stop)
        plan = self.repo / PLAN_REL
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(PLAN_TEXT, encoding='utf-8')
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-q', '-m', 'plan')

    def fake_resume(self, sid, kind, target, cli_args, max_restarts, flow=None, extra=None,
                    prompt=None):
        source = extra['restore_from']
        self.launched.append((source, os.path.realpath(os.getcwd())))
        self.make_session(flow, sid, kind=kind, target=target, repo=os.getcwd(),
                          argv=['ralphex', target], cli_args=cli_args, created=common.now(),
                          **extra)
        if source == self.kill_after:
            self.kill_after = None
            raise Killed
        return {'session': sid}

    def session(self, sid, repo=None, step=None, **more):
        """A live run session of the plan in repo, on the branch of that folder."""
        repo = repo or self.repo
        return self.make_session(
            self.flow, sid, step=step, repo=str(repo), argv=['ralphex', '--no-color', PLAN_REL],
            cli_args=[], created=common.now(), target=PLAN_REL,
            start_branch=guard.current_branch(repo), **more)

    def state_file(self, sid):
        return common.read_json(self.folder(sid) / 'state.json')

    def ended(self, sid, t):
        common.write_json(self.folder(sid) / 'state.json',
                          dict(self.state_file(sid), status='stopped', ended=t))

    def epic(self, stories=('1', '2')):
        """A complex flow with a worktree of each story, on a branch with the owner mark."""
        folder = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        git(self.repo, 'branch', 'epic/x')
        steps = {}
        for sid in stories:
            branch, path = f'feature/x-{sid}', folder / f's{sid}'
            git(self.repo, 'worktree', 'add', '-q', '-b', branch, str(path))
            git(self.repo, 'config', worktree.owner_key(branch), self.flow)
            steps[sid] = {'state': 'running', 'branch': branch, 'worktree': str(path)}
        with flows.edit_flow(self.flow) as info:
            info.update(kind='complex', steps=steps, epic={'branch': 'epic/x'})
        return steps

    @staticmethod
    def resumed(out):
        return {r['session']: r['new'] for r in out['resumed_sessions']}


class Sessions(SessionCase):
    """`flow resume` continues each session that a stop or a pause ended, one time."""

    def test_the_session_of_flow_stop_goes_on_one_time_and_the_folder_stays(self):
        self.session('r1')
        self.halted()
        os.chdir(self.state)
        here = os.getcwd()
        out = self.resume_flow()
        self.assertEqual(os.getcwd(), here)
        self.assertEqual(out['refused_sessions'], [])
        self.assertEqual(self.launched, [('r1', os.path.realpath(self.repo))])
        new = self.resumed(out)['r1']
        self.assertEqual(self.meta(new)['restore_from'], 'r1')
        self.assertNotIn('resuming', self.info())
        self.assertEqual(flowresume.finish(self.flow), {'resumed': [], 'refused': []})
        self.assertEqual(len(self.launched), 1)

    def test_the_run_of_a_simple_flow_goes_on_one_time_also_after_a_kill(self):
        self.session('r1')
        self.halted()
        self.kill_after = 'r1'
        with self.assertRaises(Killed):
            self.resume_flow()
        self.assertIn('r1', self.info()['resuming'])
        out = self.resume_flow()
        self.assertEqual([source for source, _ in self.launched], ['r1'])
        self.assertIn('r1', self.resumed(out))
        self.assertNotIn('resuming', self.info())

    def test_a_stop_of_the_owner_and_a_finished_session_stay(self):
        guard.mark_owner_stop(self.session('r1'))
        self.session('r2', status='done')
        self.stop_flow()
        out = self.resume_flow()
        self.assertEqual((out['resumed_sessions'], out['refused_sessions'], self.launched),
                         ([], [], []))

    def test_a_flow_that_an_older_version_stopped_finds_its_sessions(self):
        self.session('old')
        self.ended('old', common.now() - DAY)
        self.session('noend', status='stopped')
        self.session('new')
        self.stop_flow()
        with flows.edit_flow(self.flow) as info:
            info.pop('halt')
            info['stop']['t'] += DAY  # a second `flow stop` of that version wrote a later time
        self.assertEqual(flowcmd.halt_sessions(self.info()), ['new'])
        self.assertEqual(list(self.resumed(self.resume_flow())), ['new'])

    def test_each_run_of_an_epic_goes_on_one_time_also_after_a_kill(self):
        stories = self.epic()
        self.session('s1', repo=stories['1']['worktree'], step=1)
        self.session('s2', repo=stories['2']['worktree'], step=2)
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'] = {'state': 'queued'}
        self.stop_flow()
        self.kill_after = 's2'
        with self.assertRaises(Killed):
            self.resume_flow()
        self.assertEqual(self.state_of_flow(), 'active')
        self.assertIn('s2', self.info()['resuming'])
        out = self.resume_flow()
        self.assertEqual(sorted(source for source, _ in self.launched), ['s1', 's2'])
        self.assertIn('s2', self.resumed(out))
        self.assertNotIn('resuming', self.info())
        for step, source in (('1', 's1'), ('2', 's2')):
            new = self.info()['steps'][step]['session']
            self.assertEqual(self.meta(new)['restore_from'], source)
        self.assertNotIn('worktree', self.info()['steps']['3'])

    def test_an_open_merge_and_uncommitted_changes_stay(self):
        stories = self.epic(('1',))
        wt = Path(stories['1']['worktree'])
        git(wt, 'checkout', '-q', '-b', 'other')
        (wt / 'a.txt').write_text('theirs\n', encoding='utf-8')
        git(wt, 'add', 'a.txt')
        git(wt, 'commit', '-q', '-m', 'theirs')
        git(wt, 'checkout', '-q', 'feature/x-1')
        (wt / 'a.txt').write_text('mine\n', encoding='utf-8')
        git(wt, 'add', 'a.txt')
        git(wt, 'commit', '-q', '-m', 'mine')
        self.assertNotEqual(subprocess.run(['git', '-C', str(wt), 'merge', 'other'],
                                           capture_output=True).returncode, 0)
        (wt / 'new.txt').write_text('mine\n', encoding='utf-8')
        conflict = (wt / 'a.txt').read_bytes()
        self.session('s1', repo=wt, step=1)
        self.stop_flow()
        out = self.resume_flow()
        self.assertEqual(list(self.resumed(out)), ['s1'])
        self.assertEqual(out['changed_worktrees'], [{'worktree': str(wt), 'files': 2}])
        self.assertEqual((wt / 'a.txt').read_bytes(), conflict)
        git(wt, 'rev-parse', '-q', '--verify', 'MERGE_HEAD')
        self.assertEqual((wt / 'new.txt').read_text(encoding='utf-8'), 'mine\n')

    def test_a_removed_worktree_comes_back_and_a_lost_branch_is_reported(self):
        stories = self.epic()
        one, two = (Path(stories[sid]['worktree']) for sid in '12')
        self.session('s1', repo=one, step=1)
        self.session('s2', repo=two, step=2)
        self.stop_flow()
        shutil.rmtree(one)
        shutil.rmtree(two)
        git(self.repo, 'worktree', 'prune')
        git(self.repo, 'branch', '-q', '-D', 'feature/x-2')
        before = self.state_file('s2')
        out = self.resume_flow()
        self.assertEqual(guard.current_branch(one), 'feature/x-1')
        self.assertTrue((one / PLAN_REL).is_file())
        self.assertEqual(list(self.resumed(out)), ['s1'])
        [refused] = out['refused_sessions']
        self.assertEqual(refused['session'], 's2')
        self.assertIn('is gone', refused['reason'])
        self.assertFalse(two.exists())
        self.assertEqual(self.state_file('s2'), before)

    def test_a_checkout_on_another_branch_starts_no_session(self):
        self.session('r1')
        self.halted()
        git(self.repo, 'checkout', '-q', '-b', 'other')
        before = self.state_file('r1')
        out = self.resume_flow()
        [refused] = out['refused_sessions']
        self.assertIn('is on other, not on', refused['reason'])
        self.assertEqual((self.launched, self.state_file('r1')), ([], before))

    def test_ticked_work_with_no_commit_is_refused_and_changes_nothing(self):
        self.session('r1')
        self.halted()
        plan = self.repo / PLAN_REL
        plan.write_text(PLAN_TEXT.replace('[ ]', '[x]'), encoding='utf-8')
        (self.repo / 'src.py').write_text('done = True\n', encoding='utf-8')
        out = self.resume_flow()
        [refused] = out['refused_sessions']
        self.assertIn('src.py', refused['reason'])
        self.assertEqual(self.launched, [])
        self.assertIn('[x]', plan.read_text(encoding='utf-8'))
        self.assertTrue((self.repo / 'src.py').is_file())

    def test_a_pause_in_a_plan_change_or_side_work_resumes_no_story_of_a_batch(self):
        self.session('r1')
        self.pause()
        side_task = {'id': 's1', 'state': 'running'}
        with mock.patch.object(changeapply, 'owns', return_value=True), \
                mock.patch.object(side, 'tasks_of', return_value={'s1': side_task}):
            out = self.resume_flow()
        self.assertEqual((out['resumed_sessions'], out['refused_sessions'],
                          out['stopped_side_tasks'], self.launched), ([], [], [], []))


class Identity(SessionCase):
    """A stop or a pause, then `flow resume`: the flow stays the same one."""

    def test_a_stopped_flow_keeps_its_work_and_gets_no_new_branch(self):
        self.keeps(self.stop_flow)

    def test_a_paused_flow_keeps_its_work_and_gets_no_new_branch(self):
        self.keeps(self.pause)

    def keeps(self, hold):
        worktree_path = self.epic(('1',))['1']['worktree']
        self.session('s1', repo=worktree_path, step=1)
        with flows.edit_flow(self.flow) as info:
            info['steps']['1'].update(plan=PLAN_REL, session='s1')
        conductrec.update(self.flow, stage='stories', step='stories', design_session='d1')
        conductrec.update_story(self.flow, '1', stage='run', run_session='s1', plan_file=PLAN_REL)
        flowcmd.flow_note(self.flow, 'a decision of the run', 'before the hold')
        before, log = self.identity(worktree_path), self.log()
        hold()
        out = self.resume_flow()
        self.assertEqual(self.identity(worktree_path), before)
        self.assertEqual(self.log()[:len(log)], log)  # the log only grows
        new = self.resumed(out)['s1']
        self.assertEqual((self.info()['steps']['1']['session'], self.meta(new)['restore_from']),
                         (new, 's1'))

    def log(self):
        return common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')

    def identity(self, folder):
        """What a resume must not change."""
        info, rec = self.info(), self.record()
        steps = {sid: {k: v for k, v in step.items() if k != 'session'}
                 for sid, step in info['steps'].items()}
        return {'flow': info['flow'], 'epic': info['epic'], 'steps': steps,
                'branches': git(self.repo, 'branch', '--format=%(refname:short)'),
                'worktrees': git(self.repo, 'worktree', 'list', '--porcelain'),
                'plan': (Path(folder) / PLAN_REL).read_bytes(),
                'old_session': (self.folder('s1') / 'session.json').read_bytes(),
                'design_session': rec['design_session'],
                'story': conductrec.story(rec, '1')['plan_file']}


class Folders(SessionCase):
    """The conductor makes the removed worktree of a story again."""

    def test_a_story_with_work_gets_its_folder_again_or_one_question(self):
        step = self.epic()['1']
        one = Path(step['worktree'])
        self.assertFalse(conductstart.folder_gone(step, {'ask': None}))
        shutil.rmtree(one)
        self.assertTrue(conductstart.folder_gone(step, {'ask': None}))
        for state in ('queued', 'done', 'failed', 'blocked'):
            self.assertFalse(conductstart.folder_gone(dict(step, state=state), {'ask': None}))
        conflict = dict(step, state='blocked', conflicts=['a'])
        self.assertTrue(conductstart.folder_gone(conflict, {'ask': None}))
        self.assertFalse(conductstart.folder_gone(step, {'ask': {'qid': 'f.q1'}}))

        def again():
            return conductstart.folder_again(self.flow, '1', str(one), step['branch'],
                                             lambda why: {'asked': why})
        self.assertEqual(again(), (True, None))
        self.assertTrue((one / PLAN_REL).is_file())
        shutil.rmtree(one)
        git(self.repo, 'worktree', 'prune')
        git(self.repo, 'branch', '-q', '-D', step['branch'])
        self.assertEqual(again(), (False, {'asked': 'branch-gone'}))
        self.assertFalse(one.exists())


class Reviewer(CommandCase):
    """A run that a stop or a pause ended takes the reviewer setting of now."""

    def reviewer(self, rest, cli_args, usable, source='r1', repo_args=()):
        with flows.edit_flow(self.flow) as info:
            info.update(halt={'sessions': ['r1']}, cli_args=list(repo_args))
        review = {'code_review': {'tool': 'codex', 'usable': usable, 'reason': 'no login'}}
        with mock.patch.object(sessions, 'review_capability', return_value=review), \
                mock.patch.object(sessions.gate, 'effective_config', return_value={}):
            return sessions.reviewer_of_now(source, {'flow': self.flow, 'kind': 'run'}, rest,
                                            cli_args, str(self.repo))[:2]

    def test_the_flag_that_the_driver_added_goes_with_the_new_setting(self):
        rest = ['--no-color', PLAN_REL, NO_REVIEW]
        self.assertEqual(self.reviewer(list(rest), [], True), (rest[:2], []))
        self.assertEqual(self.reviewer(list(rest), [], False), (rest, []))
        # the rule that skipped the review after a limit added it to the flags of the run
        conductrec.update_story(self.flow, 'simple', limit_rule='r1')
        self.assertEqual(self.reviewer(list(rest), [NO_REVIEW], True), (rest[:2], []))

    def test_a_flag_of_the_user_and_a_session_that_no_stop_ended_stay(self):
        rest = ['--no-color', PLAN_REL, NO_REVIEW]
        self.assertEqual(self.reviewer(list(rest), [NO_REVIEW], True, repo_args=[NO_REVIEW]),
                         (rest, [NO_REVIEW]))
        self.assertEqual(self.reviewer(list(rest), [], True, source='r9'), (rest, []))
        extra = ['--no-color', PLAN_REL, '--wait=1s']
        self.assertEqual(self.reviewer(list(extra), ['--wait=1s'], False),
                         (['--no-color', PLAN_REL, NO_REVIEW, '--wait=1s'], ['--wait=1s']))


class HeldPrompt(ResumeCase):
    """A stopped session gives a question only the prompt that is its own."""

    def test_the_prompt_of_a_pause_counts_only_for_its_question(self):
        sdir = self.make_session(self.flow, 'r1', status='stopped')
        held = {'id': 2, 'kind': 'choice', 'question': 'Which?', 'options': ['A', 'B']}
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, held_prompt=held, paused=True))
        self.set_state('paused')

        def of(**fields):
            state, _, detail = delivery.open_prompt_of(
                dict({'flow': self.flow, 'session': 'r1'}, **fields))
            return state, detail
        self.assertEqual(of(prompt_id=2), (delivery.PENDING, held))
        self.assertEqual(of(prompt_id=1)[0], delivery.STALE)
        other = prompt_key(dict(held, question='Other?'))
        self.assertEqual(of(prompt_id=None, rebound_from_prompt=1, rebound_prompt=other)[0],
                         delivery.STALE)
        self.assertEqual(of(prompt_id=None, rebound_from_prompt=1, rebound_prompt=prompt_key(held)),
                         (delivery.PENDING, held))
        self.assertEqual(of(prompt_id=None), (delivery.PENDING, None))


class Restored(unittest.TestCase):
    """What a new supervisor takes over from a session that a pause ended."""

    class Sup(restore.RestoreMixin):
        def __init__(self, sdir, meta):
            self.sdir, self.meta, self.state = sdir, meta, {}
            self.restored = self.dropped_login = None

    def test_a_paused_source_gives_its_prompt_and_its_login_pause_only(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        prompt = {'id': 3, 'kind': 'choice', 'question': 'Which?', 'options': ['A', 'B']}
        login = {'tool': 'claude', 'qid': 'f.q1', 'since': 1}
        old = {'status': 'stopped', 'paused': True, 'held_prompt': prompt, 'login': login,
               'restarts': [1], 'limit': {'since': 1}, 'network': {'since': 1}}
        (root / 'old').mkdir()
        common.write_json(root / 'old' / 'state.json', old)
        sup = self.Sup(root / 'new', {'restore_from': 'old'})
        source, prior = sup.prior_state()
        self.assertEqual((source, prior),
                         ('old', {'held_prompt': prompt, 'login': login, 'of_pause': True}))
        sup.restore_state(source, prior)
        self.assertEqual(sup.state['login'], login)
        self.assertEqual(sup.state['restored_prompt']['prompt_id'], 3)
        self.assertEqual([k for k in ('restarts', 'limit', 'network', 'lost') if k in sup.state],
                         [])
        common.write_json(root / 'old' / 'state.json', dict(old, paused=False))
        self.assertIsNone(self.Sup(root / 'new', {'restore_from': 'old'}).prior_state())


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

"""conductstop: a timer never stops the whole flow (Story 14).

A driver question of a story has `Stop the flow` as its recommendation. When the timer takes it, only
that story is blocked (its dependents with it), and the other stories go on. Only an answer by the
user stops the flow. A question that can only stop the whole flow (the SIMPLE story, the epic step,
the design stage, a decision with no story) never recommends the stop answer.

The classes start no process. They call the passes of the conductor in this process over the
fixtures of test_autopilot_conductor_story (the stages of a story) and test_autopilot_conductor_end
(the end stages, with a fake `gh`). The timer is `timer_answer`: the answer `by auto`.
"""
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    askdeadline, common, conductanswer, conductend, conductepic, conductfix, conductheal,
    conductprompt, conductrec, conductstop, decidebudget, finalpr, flows, questions, retry)
import test_autopilot_conductor_end as end_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_fail as fail_tests  # noqa: E402
import test_autopilot_conductor_story as story_tests  # noqa: E402
from test_autopilot_conductor_prompt import Killed, timer_answer  # noqa: E402

CI, MERGE = conductend.CI, conductend.MERGE
STOP_FLOW = conductend.STOP_FLOW


class StoryTimer(story_tests.StoryCase):
    """Two stories of the flow ask a question at once (the worktree did not open)."""

    def asks_of(self, sid):
        return next(q for q in self.story_asks() if f'story {sid}.' in q['question'])

    def test_the_timer_blocks_one_story_and_the_other_stories_go_on(self):
        self.open_error = flows.FlowError('the epic branch epic/digest is gone')
        self.advance()
        q1, q3 = self.asks_of('1'), self.asks_of('3')
        self.assertEqual(q1['recommend']['summary'], STOP_FLOW)
        self.assertIn(conductstop.BLOCKS_ONLY, q1['reason'])
        timer_answer(self.flow, q1['qid'])
        self.assertIsNone(self.advance())  # the flow does not stop
        steps = flows.load_flow(self.flow)['steps']
        self.assertEqual({sid: s['state'] for sid, s in steps.items()},
                         {'1': 'blocked', '2': 'blocked', '3': 'queued'})
        self.assertEqual((steps['2'].get('blocked_by'), steps['3'].get('blocked_by')), (['1'], None))
        self.assertIn('only story 1 is blocked', steps['1']['reason'])
        self.assertIn(conductstop.command(self.flow, '1'), steps['1']['reason'])
        self.assertEqual((flows.load_flow(self.flow)['state'], self.record()['state']),
                         ('active', 'running'))
        self.advance()
        story = self.story('1')
        self.assertEqual((story['stage'], story['ask']), ('ended', None))
        # story 3 goes on: its question waits, and its answer starts the worktree
        self.assertTrue(flows.unanswered(self.asks_of('3')))
        self.open_error = None
        self.answer(q3, 'Try again')
        self.advance()
        self.advance()
        self.assertEqual(self.states()['3'], 'planning')

    def test_an_answer_by_the_user_still_stops_the_flow(self):
        self.open_error = flows.FlowError('the epic branch epic/digest is gone')
        self.advance()
        timer_answer(self.flow, self.asks_of('1')['qid'])
        self.advance()
        self.answer(self.asks_of('3'), 'Stop the flow')  # by the user
        out = self.advance()
        self.assertEqual((out['conductor'], self.record()['state']), ('stopped', 'stopped'))

    def test_a_cancelled_question_blocks_its_story_too(self):
        self.open_error = flows.FlowError('the epic branch epic/digest is gone')
        self.advance()
        questions.cancel(self.flow, 'the user cancelled it', qid=self.asks_of('1')['qid'])
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertIn('the question ended with no answer', flows.load_flow(
            self.flow)['steps']['1']['reason'])

    def test_a_session_that_cannot_be_stopped_blocks_nothing_yet(self):
        self.open_error = flows.FlowError('the epic branch epic/digest is gone')
        self.advance()
        timer_answer(self.flow, self.asks_of('1')['qid'])
        with mock.patch.object(conductheal, 'stop_old', return_value=False):
            self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'queued')  # the next pass tries again
        self.advance()
        self.assertEqual(self.states()['1'], 'blocked')


class PromptTimer(fail_tests.FailCase):
    """The decision of a plan prompt gives up: the timer takes `Stop the story` and blocks the story;
    the user stops the flow."""

    PROMPT = {'id': 1, 'kind': 'choice', 'question': 'Which store should the cache use?',
              'options': ['SQLite', 'Files'], 'free_text': False}

    def gave_up(self):
        """Story 1 plans; its session waits on a prompt, and the decision for it gives up. The
        driver question of the decision."""
        self.advance()
        self.advance()
        plan = self.story('1')['plan_session']
        sdir = self.state / 'sessions' / plan
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, status='waiting', waiting=self.PROMPT))
        self.advance()  # a decision starts for the prompt
        ref = conductprompt.newest_decision(
            self.flow, 'plan-prompt', {'session': plan, 'prompt': '1'})
        qid = self.model_gives_up(ref)
        self.assertIsNone(self.advance())  # it waits for the driver question
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)
        self.assertEqual(q['recommend']['summary'], 'Stop the story')
        return plan, q

    def test_the_timer_blocks_the_story_and_stops_its_plan_session(self):
        plan, q = self.gave_up()
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())  # no stop of the flow
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertIn(plan, self.stops)  # its session does not wait for ever
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_the_stop_answer_of_the_user_stops_the_flow(self):
        plan, q = self.gave_up()
        self.choose(q['qid'], 'Stop the story')
        self.assertEqual(self.advance()['conductor'], 'stopped')


class RunEnds(fail_tests.FailCase):
    """A run that only the owner can go on with: the timer blocks its story, and the one problem of
    the story has the action of the owner."""

    PROMPT = {'id': 1, 'kind': 'text', 'prompt': 'Which name? token=abc123', 'question': None}

    def problems(self):
        return [found for found in retry.problems(self.flow).values()
                if found['state'] == retry.OPEN]

    def waits(self, run):
        """The run waits on a text prompt, and its queue question got no reply."""
        path = self.state / 'sessions' / run / 'state.json'
        common.write_json(path, dict(common.read_json(path), status='waiting', waiting=self.PROMPT))
        self.assertIsNone(self.advance())
        [q] = [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]
        self.assertIsNone(q['recommend'])
        self.assertIsNone(self.advance())  # it waits for the owner
        self.assertEqual(self.states()['1'], 'running')
        questions.cancel(self.flow, 'no reply', qid=q['qid'])
        return q

    def assert_blocked(self, words):
        for _ in range(2):  # the second pass ends the stages of the story
            self.assertIsNone(self.advance())
        self.assertEqual((self.states()['1'], self.story('1')['stage']), ('blocked', 'ended'))
        [found] = self.problems()
        self.assertEqual((found['class'], found['subject'], found['names']), ('story', '1', ['2']))
        for word in (*words, conductstop.command(self.flow, '1')):
            self.assertIn(word, found['action'])
        self.assertNotIn('abc123', str(found) + str(self.record()))
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_a_stopped_run_names_the_resume(self):
        run = self.to_run('1')
        self.end(run, status='stopped')
        self.assertIsNone(self.advance())
        [q] = self.story_asks()
        with mock.patch.object(common, 'now', lambda: time.time() + 30 * 24 * 3600):
            self.assertEqual(askdeadline.expire(self.flow), [])  # no timer and no last deadline
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'running')  # not blocked: the question waits
        questions.cancel(self.flow, 'the user cancelled it', qid=q['qid'])
        self.assert_blocked([f'AP resume {run}'])

    def test_a_text_prompt_with_no_reply_stops_the_run(self):
        run = self.to_run('1')
        self.waits(run)
        self.assert_blocked(['The runner asked: ', 'Which name?'])
        self.assertIn(run, self.stops)

    def test_a_kill_after_the_stop_of_the_run_asks_no_question_about_it(self):
        run = self.to_run('1')
        self.waits(run)
        with mock.patch.object(flows, 'set_step', side_effect=Killed('blocked')), \
                self.assertRaises(Killed):
            self.advance()
        self.assertIn(run, self.stops)
        self.assert_blocked(['The runner asked: '])
        self.assertEqual(self.story_asks(), [])

    def test_a_resume_of_the_owner_wins_over_the_end_of_the_prompt(self):
        run = self.to_run('1')
        self.waits(run)
        with mock.patch.object(conductheal, 'stop_old', return_value=False):
            self.assertIsNone(self.advance())  # the session does not stop yet
        new = self.resume(run, 'run')
        self.assertIsNone(self.advance())
        self.assertIsNone(self.advance())
        self.assertEqual((self.states()['1'], self.story('1')['run_session']), ('running', new))

    def test_a_text_prompt_of_the_plan_session_with_no_start_left(self):
        self.advance()
        self.advance()
        plan = self.story('1')['plan_session']
        path = self.state / 'sessions' / plan / 'state.json'
        common.write_json(path, dict(common.read_json(path), status='waiting', waiting=self.PROMPT))
        with mock.patch.object(decidebudget, 'starts_left', return_value=False):
            self.assertIsNone(self.advance())
            [q] = [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]
            questions.cancel(self.flow, 'no reply', qid=q['qid'])
            self.assert_blocked(['The runner asked: '])
        self.assertIn(plan, self.stops)


class EndTimer(end_tests.EpicHead):
    """The limit question of a fix cycle: the timer ends the story, and its conflict is saved."""

    def setUp(self):
        super().setUp()
        self.conflict_questions = []  # the limit questions of a merge conflict

    def limit_question(self):
        """Story 1 spends each attempt of the `merge-conflict` cycle; its limit question."""
        self.to_merge()
        self.conflicts['1'] = end_tests.FILES
        self.assertIsNone(self.advance())
        for _ in range(conductfix.attempts(self.flow)):  # a wrong `fixed`: a used attempt
            self.model_ends(self.newest(MERGE), {'outcome': 'fixed', 'summary': 'fixed, it says'})
            self.advance()
        q = self.asked(MERGE)
        self.conflict_questions.append(q['qid'])
        return q

    def timer_blocks(self, q):
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())  # the flow goes on
        step = self.step_info()
        self.assertEqual(step['state'], 'blocked')
        self.assertEqual([k for k in ('conflicts', 'conflict_sha') if k in step], [])
        self.assertEqual(step.get('saved_conflict'), {
            'conflicts': end_tests.FILES, 'conflict_sha': step['published_sha']}
            if q['qid'] in self.conflict_questions else None)
        self.assertTrue(conductend.ended(step))
        return step

    def assert_ended(self):
        self.advance()
        story = self.story()
        self.assertEqual((story['stage'], story['ask']), ('ended', None))
        for event in (CI, MERGE):  # the cycles are closed: no attempt is open, no limit is due
            entry = conductfix.entry_of(story, event)
            self.assertEqual((entry['exhausted'], conductfix.used(entry)), (False, 0))
        questions_before = len(flows.flow_questions(self.flow))
        self.advance()  # no later pass asks or stops the same story again
        self.assertEqual(len(flows.flow_questions(self.flow)), questions_before)
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_the_timer_on_the_merge_conflict_question_blocks_the_story_with_no_conflicts(self):
        self.timer_blocks(self.limit_question())
        self.assert_ended()
        flows.set_step(self.flow, '1', 'queued')  # a requeue starts the story again
        self.advance()
        self.assertNotEqual(self.stage(), 'ended')

    def test_a_saved_conflict_does_not_hold_the_end_and_a_requeue_moves_it_back(self):
        def all_ended():
            return conductend.all_ended(flows.load_flow(self.flow), self.record())
        q = self.limit_question()
        self.others_merged()
        self.assertFalse(all_ended())  # the active conflict of story 1 holds the end
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())
        saved = self.step_info()['saved_conflict']
        self.assertTrue(all_ended())
        flows.set_step(self.flow, '1', 'queued')
        step = self.step_info()
        self.assertEqual({k: step.get(k) for k in ('conflicts', 'conflict_sha')}, saved)
        self.assertNotIn('saved_conflict', step)
        self.assertTrue(conductend.conflicted(step))
        self.assertFalse(all_ended())

    def test_the_timer_on_an_old_question_about_failed_checks_blocks_the_story(self):
        self.to_ci()
        conductend.ask(self.conductor, '1', CI)  # an older driver asked it
        self.timer_blocks(self.asked(CI))
        self.assert_ended()

    def test_a_requeue_renews_the_allowance_and_a_merge_solves_the_problem_of_the_cycle(self):
        self.to_ci()
        self.checks_fail()
        self.advance()
        for _ in range(conductfix.attempts(self.flow)):  # a wrong `fixed`: a used attempt
            self.model_ends(self.newest(CI), {'outcome': 'fixed', 'summary': 'fixed, it says'})
            self.advance()
        self.assertEqual((self.states()['1'], self.story()['ask']), ('blocked', None))
        conductfix.save(self.flow, '1', CI, allowance='q1')
        self.restart()
        self.assert_ended()
        self.assertEqual((len(self.problems()), len(retry.problems(self.flow))), (1, 1))
        self.assertEqual(self.story()['allowance'], {CI: 'q1'})  # the end of the story keeps it
        flows.set_step(self.flow, '1', 'queued')
        self.checks_pass()
        self.advance()
        self.assertEqual(self.story()['allowance'], {})
        self.others_merged()
        for _ in range(8):  # it goes on with its done run: publish, checks, merge
            self.conductor.step()
        self.assertEqual((self.states()['1'], self.stage()), ('done', 'ended'))
        self.assertEqual((self.problems(), len(self.problems('solved'))), ([], 1))

    def test_a_kill_between_the_block_and_the_record_does_the_record_write_next(self):
        self.timer_blocks(self.limit_question())
        real = conductrec.update_story
        killed = []

        def update(flow, sid, **fields):
            if fields.get('stage') == 'ended' and not killed:
                killed.append(sid)
                raise Killed('ended')
            return real(flow, sid, **fields)

        with mock.patch.object(conductrec, 'update_story', update), self.assertRaises(Killed):
            self.advance()
        self.assertEqual(self.stage(), 'merge')  # flow.json is blocked, the record is not ended
        self.restart()
        self.assert_ended()

    def test_the_answer_by_the_user_stops_the_flow(self):
        q = self.limit_question()
        self.answer(q, STOP_FLOW)
        self.assertEqual(self.advance()['conductor'], 'stopped')
        self.assertEqual(self.states()['1'], 'blocked')  # the stop path leaves the story as it is
        self.assertTrue(conductanswer.by_of(self.open_or_answered(q)) == 'user')

    def open_or_answered(self, q):
        return conductprompt.find_question(self.flow, q['qid'])

    def test_the_epic_ends_when_the_blocked_story_has_a_saved_conflict(self):
        q = self.limit_question()
        self.others_merged()
        timer_answer(self.flow, q['qid'])
        for _ in range(8):
            out = self.conductor.step()
            if out:
                break
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual((self.epic_drafts, self.notes(conductepic.NO_EPIC_PR)), ([True], []))
        draft, text = self.final_request()  # the other stories are merged: a draft that lists story 1
        self.assertTrue(draft and text.startswith(finalpr.START), text)
        self.assertIn('- **story 1**: ', text)
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], info['result']), ('done', 'incomplete'))
        self.assertEqual(self.step_info()['saved_conflict']['conflicts'], end_tests.FILES)


class TypedStop(unittest.TestCase):
    """A reply that the user types: a stop word stops, any other free text is `Try again`."""

    def question(self, summary, by='user', kind='question'):
        return {'state': 'answered', 'kind': kind, 'options': ['Try again', 'Stop the flow'],
                'answer': {'by': by, 'summary': summary}}

    def test_a_typed_stop_word_is_no_free_text_and_other_text_is(self):
        for word in ('stop', ' Stop the flow ', 'STOP HERE', 'stop the story'):
            with self.subTest(word=word):
                self.assertTrue(conductanswer.is_stop(word))
                self.assertFalse(conductanswer.free_text(self.question(word), word))
        for text in ('please look at the logs', 'stopping later'):
            with self.subTest(text=text):
                self.assertFalse(conductanswer.is_stop(text))
                self.assertTrue(conductanswer.free_text(self.question(text), text))

    def test_a_typed_reply_counts_only_for_the_user_on_a_question_that_takes_one(self):
        text = 'check again'
        self.assertFalse(conductanswer.free_text(self.question(text, by='auto'), text))
        self.assertFalse(conductanswer.free_text(self.question(text, kind='choice'), text))
        self.assertFalse(conductanswer.free_text(self.question('Try again'), 'Try again'))


if __name__ == '__main__':
    unittest.main()

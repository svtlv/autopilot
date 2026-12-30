"""conductfail: the failed runs of the story stages (Story 11).

The classes start no process. They call `conductstory.advance` in this process over the fixture of
test_autopilot_conductor_story: a complex flow after `design start`, fake starts of the story
stages, and the fake decision launch with a fake `claude` on the program lookup (the test writes
the end and the result.json of each decision model by hand). `wake.deliver` refuses each call.
"""
import json
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    changeresume, common, conductfail, conductheal, conductor, conductprompt, conductrec,
    conductstop, conductstory, decide, flows, journal, questions, retry, sessions, simplestory)
import test_autopilot_conductor_story as story_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import timer_answer  # noqa: E402

STARTS = 1 + retry.SHIPPED['decision']['retries']  # the starts of one decision by default
STORY_STARTS = retry.DEFAULTS[retry.STORY_STARTS]

REVIEW_LIMIT = {'status': 'failed', 'phase': 'external review',
                'limit': {'handled_by': 'agent', 'tool': 'codex', 'resets': 'Jan 2, 09:00'}}


class FailCase(story_tests.StoryCase):
    """A story whose run ended failed, and the fake decision model."""

    def fail_run(self, sid='1', **fields):
        """Advance story sid to its run, then the run ends failed."""
        run = self.to_run(sid)
        fields = fields or {'status': 'failed'}
        self.end(run, **dict(fields, last_error='the runner exited with code 1'))
        return run

    def entry(self, session, sid='1'):
        return conductfail.entry_of(self.story(sid), session)

    def refs(self, session, sid='1'):
        return self.entry(session, sid)['refs']

    def run_failed(self):
        root = decide.decisions_dir(self.flow)
        found = [common.read_json(d / 'decision.json') for d in sorted(root.iterdir())
                 if decide.ID_RE.fullmatch(d.name)] if root.is_dir() else []
        return [rec for rec in found if rec.get('event') == conductfail.EVENT]

    def model_ends(self, ref, result):
        """The decision model of ref ends with result (its result.json)."""
        view = self.decision(ref)
        sdir = self.folder(view['session'])
        common.write_json(sdir / 'state.json',
                          dict(common.read_json(sdir / 'state.json'), status='done'))
        decide.result_file(self.flow, view['id']).write_text(json.dumps(result),
                                                             encoding='utf-8')

    def model_asks(self, ref, options=('Resume after the reset', 'Stop the story')):
        """The model adds a critical question with a recommendation and ends `asked`."""
        q = questions.add(self.flow, f'decision-{ref}', 'Resume the run of story 1 at the reset?',
                          'the reset is far away', 'recovery', options=list(options),
                          kind='choice', recommend=1)
        self.model_ends(ref, {'outcome': 'asked', 'qid': q['qid'], 'summary': 'ask the user'})
        return q

    def model_gives_up(self, ref):
        """Each start of the decision ends `gave-up`: decide retries once, then it settles with
        its driver question."""
        for _ in range(STARTS):
            if self.decision(ref)['state'] == 'settled':
                break
            self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no fix found'})
            decide.advance(ref)
        view = self.decision(ref)
        self.assertEqual((view['state'], view['outcome']), ('settled', 'gave-up'))
        return view['driver_question']

    def choose(self, qid, option):
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)
        questions.answer(qid, choice=q['options'].index(option) + 1)

    def spend(self, sid):
        """Old decisions of story sid that used each decision start of its budget, so no model
        starts: the record holds the starts, and no process runs."""
        rec = decide.new_record(self.flow, 'plan-prompt',
                                {'story': sid, 'session': 'no-such-session', 'prompt': 'p0'}, 60)
        start = {'session': None, 'time': 1, 'end': 1, 'problem': 'no-result'}
        decide.save(dict(rec, starts=[dict(start) for _ in range(STORY_STARTS)],
                         state='settled', outcome='gave-up'))


class Decisions(FailCase):
    """A failed run gets one `run-failed` decision; its outcome decides what comes next."""

    def test_a_new_run_of_the_story_is_followed_too(self):
        run = self.fail_run()
        new = self.session(self.new_id('run', '1'), 'run', '1', self.worktree('1'))
        self.advance()
        self.assertEqual(self.story('1')['run_session'], new)
        self.assertEqual(self.run_failed(), [])


class NoRetryForReplacedWork(FailCase):
    """A decision that waits for its retry starts no model when its run is replaced."""

    def waiting(self):
        autopilot_fence.limits(self, decision_retry_delay='5m')
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no fix found'})
        self.advance()
        self.assertEqual(self.decision(ref)['state'], 'waiting')
        return ref

    def assert_no_new_start(self, ref):
        with mock.patch.object(common, 'now', return_value=time.time() + 600):
            decide.advance(ref)
        rec = self.decision(ref)
        self.assertEqual((rec['state'], len(rec['starts']), rec['driver_question']),
                         ('settled', 1, None))

    def test_a_newer_run_of_the_story(self):
        ref = self.waiting()
        self.session(self.new_id('run', '1'), 'run', '1', self.worktree('1'))
        self.advance()
        self.assert_no_new_start(ref)

    def test_the_end_of_the_story(self):
        ref = self.waiting()
        flows.set_step(self.flow, '1', 'blocked', reason='the user blocks it')
        self.advance()
        self.assert_no_new_start(ref)

    def test_no_other_caller_starts_a_retry_while_a_batch_ends(self):
        ref = self.waiting()

        def stop_old(*_):  # `decide wait` of another process, when the delay is over
            with mock.patch.object(common, 'now', return_value=time.time() + 600):
                decide.advance(ref)
            return True

        with mock.patch.object(conductheal, 'stop_old', stop_old):
            self.assertTrue(changeresume.end_decisions(self.flow, '1', [ref]))
        self.assertEqual(len(self.decision(ref)['starts']), 1)

    def test_a_batch_does_not_end_while_a_resume_runs(self):
        ref = self.waiting()
        session = self.decision(ref)['starts'][-1]['session']
        folder = common.state_root() / 'sessions' / session
        with common.file_lock(journal.ops_dir(sdir=folder) / 'resume.lock'), \
                mock.patch.object(conductheal, 'stop_old', return_value=True):
            self.assertFalse(changeresume.end_decisions(self.flow, '1', [ref]))

    def test_the_end_of_a_change_batch(self):
        ref = self.waiting()
        self.assertTrue(changeresume.end_decisions(self.flow, '1', [ref]))
        self.assert_no_new_start(ref)


class TryAgainLimit(FailCase):
    """`Try the decision again` of a failed run: `decision_retries` times, at least once."""

    def use_each_retry(self, retries, again):
        autopilot_fence.limits(self, decision_retry_delay='0s', decision_retries=retries)
        run = self.fail_run()
        self.advance()
        for _ in range(again + 1):
            ref = self.refs(run)[-1]
            while self.decision(ref)['state'] != 'settled':
                self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no fix found'})
                decide.advance(ref)
            self.choose(self.decision(ref)['driver_question'], decide.OPTIONS[1])
            self.advance()
        self.assertEqual((len(self.refs(run)), self.story('1')['ask'].get('why')),
                         (again + 1, conductfail.WHY))

    def test_no_retry_still_permits_one(self):
        self.use_each_retry(0, 1)

    def test_two_retries(self):
        self.use_each_retry(2, 2)


class RetryAcrossRestarts(FailCase):
    """A conductor that starts again keeps the used tries and the time of the next one."""

    def entry_of_retry(self, ref):
        entries = common.read_json(common.flow_dir(self.flow) / 'retry.json')['entries']
        return entries[f"decision|1|{ref.partition('.')[2]}"]

    def test_a_restart_keeps_the_count_and_the_time_and_makes_one_new_start(self):
        autopilot_fence.limits(self, decision_retry_delay='5m')
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no fix found'})
        self.advance()
        before, launches = self.entry_of_retry(ref), len(self.decision(ref)['starts'])
        self.assertEqual((self.decision(ref)['state'], launches, len(before['tries'])),
                         ('waiting', 1, 1))
        self.conductor = conductor.Conductor(self.flow, 'test')  # a new process reads the same records
        self.advance()
        self.assertEqual((self.entry_of_retry(ref), len(self.decision(ref)['starts'])),
                         (before, 1))
        with mock.patch.object(common, 'now', return_value=before['next']):
            self.advance()
            self.advance()
        self.assertEqual((self.decision(ref)['state'], len(self.decision(ref)['starts']),
                          len(self.entry_of_retry(ref)['tries'])), ('running', 2, 2))


class SimpleFlow(FailCase):
    """Story 15: the failed run of a SIMPLE flow, whose sessions have no `step`."""

    SID = simplestory.SIMPLE_ID

    def setUp(self):
        super().setUp()
        with flows.edit_flow(self.flow) as info:
            info.update(kind='simple', steps={}, design=None)
        self.run_id = self.session(self.new_id('run', None), 'run', None, self.repo)
        conductrec.update_story(self.flow, self.SID, stage='run', run_session=self.run_id)

    def handle(self):
        """`conductfail.handle` for the failed run, as a stage of the flow calls it."""
        def refuse(*args):
            raise AssertionError(f'no question: {args}')
        return conductfail.handle(self.conductor, self.SID, self.story(self.SID), self.run_id,
                                  conductstory.state_of(self.run_id), refuse)

    def test_a_failed_run_gets_one_decision_and_its_resume_is_found(self):
        self.end(self.run_id, status='failed', last_error='the runner exited with code 1')
        self.session(self.new_id('run', '1'), 'run', '1', self.repo)  # a run of another kind
        self.assertIsNone(conductfail.newer_run(self.flow, self.SID, self.run_id))
        self.assertIsNone(self.handle())
        self.assertIsNone(self.handle())
        [ref] = self.refs(self.run_id, self.SID)
        rec = self.decision(ref)
        self.assertEqual((rec['event'], rec['subject'], rec['folder']), (
            conductfail.EVENT, {'story': self.SID, 'session': self.run_id},
            str(self.repo.resolve())))
        self.assertEqual(len(self.run_failed()), 1)
        new = self.resume(self.run_id, 'run')  # the model ran AP resume
        self.assertEqual(conductfail.newer_run(self.flow, self.SID, self.run_id), new)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'resumed the run'})
        self.assertIsNone(self.handle())
        self.assertEqual((self.decision(ref)['state'], self.decision(ref)['outcome']),
                         ('settled', 'fixed'))


    def test_no_timer_stops_the_flow_of_the_simple_story(self):
        """No other story can go on: the driver question recommends a retry. A stop answer that a
        timer gave to a question of the model ends the flow with no result: no stop, no question."""
        self.end(self.run_id, status='failed', last_error='the runner exited with code 1')
        asks = []

        def handle():
            return conductfail.handle(
                self.conductor, self.SID, self.story(self.SID), self.run_id,
                conductstory.state_of(self.run_id),
                lambda why, session=None: asks.append(why))
        self.assertIsNone(handle())
        [ref] = self.refs(self.run_id, self.SID)
        qid = self.model_gives_up(ref)
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)
        self.assertEqual((q['kind'], q['recommend']['summary']), ('question', conductprompt.RETRY))
        self.assertNotIn(conductstop.BLOCKS_ONLY, q['reason'])
        questions.answer(qid, text='please try once more')  # a free reply is a retry
        self.assertIsNone(handle())
        self.assertEqual(len(self.refs(self.run_id, self.SID)), 2)
        new = self.refs(self.run_id, self.SID)[-1]
        old = self.model_asks(new, options=('Stop the flow', 'Resume after the reset'))
        self.assertIsNone(handle())
        timer_answer(self.flow, old['qid'])
        self.assertIsNone(handle())  # the timer stops nothing
        given = self.record()['given_up']
        self.assertEqual((asks, given['subject'], given['cause']), ([], self.SID, old['qid']))

    def test_the_timer_takes_one_retry_of_the_failed_run_and_then_no_question_comes(self):
        self.end(self.run_id, status='failed', last_error='the runner exited with code 1')
        for number, given in ((1, None), (2, self.SID)):
            self.assertIsNone(self.handle())  # the decision starts
            ref = self.refs(self.run_id, self.SID)[-1]
            qid = self.model_gives_up(ref)
            self.assertEqual((len(self.refs(self.run_id, self.SID)), qid is None),
                             (number, bool(given)))
            if qid:
                timer_answer(self.flow, qid)
            self.assertIsNone(self.handle())
            self.assertEqual((self.record()['given_up'] or {}).get('subject'), given)
        self.assertEqual(list(self.record()['taken']), [self.SID])


class StoryBudget(FailCase):
    """The decision starts are a budget of each story: a story that spent them gets the driver
    question, and the failed run of another story still gets its decision."""

    def test_a_story_with_no_start_left_asks_and_another_story_starts_its_decision(self):
        self.advance()  # the worktrees
        self.advance()  # the plan sessions
        for sid in ('1', '3'):
            self.end_plan(sid)
        self.advance()  # the plan check
        self.advance()  # the runs
        runs = {sid: self.story(sid)['run_session'] for sid in ('1', '3')}
        for run in runs.values():
            self.end(run, status='failed', last_error='the runner exited with code 1')
        self.spend('1')
        self.advance()
        [q] = self.story_asks()
        self.assertIn('story 1 of flow', q['question'])
        self.assertIn('no decision start left', q['question'])
        self.assertEqual(q['options'], [conductstory.STOP_FLOW, conductstory.RESUMED])
        self.assertEqual(self.story('1')['ask']['why'], conductfail.BUDGET)
        self.assertEqual(self.refs(runs['1'], '1'), [])
        [ref] = self.refs(runs['3'], '3')  # the budget of story 3 is not spent
        self.assertEqual(self.decision(ref)['subject']['story'], '3')
        self.assertEqual([rec['subject']['story'] for rec in self.run_failed()], ['3'])
        self.assertTrue(self.model_gives_up(ref))  # it gave up after its one retry
        self.assertEqual(len(self.decision(ref)['starts']), STARTS)  # one retry
        self.assertEqual(STARTS, 2)


class Timer(FailCase):
    """Story 14: a timer on a question of a failed run blocks that story only; the user stops the
    flow."""

    def gave_up(self):
        """The failed run of story 1 gets its decision, which gives up; the driver question."""
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        qid = self.model_gives_up(ref)
        self.advance()  # it waits for the driver question
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)
        self.assertEqual((q['kind'], q['recommend']['summary']), ('choice', decide.OPTIONS[0]))
        self.assertIn(conductstop.BLOCKS_ONLY, q['reason'])
        return q

    def test_the_timer_on_the_question_of_a_decision_that_gave_up_blocks_the_story_only(self):
        q = self.gave_up()
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())  # no stop of the flow
        self.assertEqual((self.states()['1'], self.states()['2'], self.states()['3']),
                         ('blocked', 'blocked', 'planning'))  # story 3 goes on
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_the_stop_answer_of_the_user_stops_the_flow(self):
        q = self.gave_up()
        self.choose(q['qid'], decide.OPTIONS[0])
        self.assertEqual(self.advance()['conductor'], 'stopped')

    def test_a_model_question_that_the_timer_answered_with_a_stop_word_blocks_the_story(self):
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        q = self.model_asks(ref, options=('Stop the story', 'Resume after the reset'))
        self.advance()
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'blocked')


class Asked(FailCase):
    """`asked`: the queue question waits; its answer starts one follow-up decision."""

    def asked(self):
        """The decision of the failed run asks the user; the conductor sees its outcome."""
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        q = self.model_asks(ref)
        self.advance()
        self.assertEqual(self.decision(ref)['outcome'], 'asked')
        return run, ref, q

    def test_a_kill_before_the_record_write_finds_the_follow_up(self):
        run, ref, q = self.asked()
        self.choose(q['qid'], 'Resume after the reset')
        real = conductfail.save
        with mock.patch.object(conductfail, 'save', side_effect=story_tests.Killed('save')):
            with self.assertRaises(story_tests.Killed):
                self.advance()
        with mock.patch.object(conductfail, 'save', real):
            self.advance()
        self.assertEqual((len(self.refs(run)), len(self.run_failed())), (2, 2))


class LongLimit(FailCase):
    """A run that failed on a long limit gets `run-failed`, also with `rule: skip-review`: only the
    supervisor ends a limited review, so the conductor starts no new run."""

    def test_a_long_review_limit_with_the_rule_gets_a_decision_and_no_new_run(self):
        run = self.fail_run(**REVIEW_LIMIT)
        common.log_decision(common.flow_dir(self.flow), kind='decision', by='user',
                            text='rule: skip-review')
        self.advance()
        self.assertEqual((self.story('1')['run_session'], len(self.refs(run))), (run, 1))
        self.assertIsNone(conductfail.newer_run(self.flow, '1', run))

    def test_a_recovery_of_a_limit_rule_run_of_an_older_cli_keeps_its_flag(self):
        self.to_run('1')
        opened = {'data': {'cli_args': [sessions.NO_REVIEW]}}
        with mock.patch.object(conductstory, 'start_run', return_value='r9') as start:
            conductstory.recover_run(mock.Mock(flow=self.flow), '1', {}, self.story('1'),
                                     {}, opened, None)
        self.assertEqual(start.call_args[0][5], [sessions.NO_REVIEW])
        self.assertEqual((self.story('1')['run_session'], self.story('1')['limit_rule']),
                         ('r9', 'r9'))


if __name__ == '__main__':
    unittest.main()

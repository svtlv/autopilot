"""askdeadline: the last deadline of each open question of a flow (`answer_wait` of `[limits]`).

No process starts. The clock is fake in each class. `EachQuestion` calls `askdeadline.expire` over the
queue of a flow. `Passes` calls the passes of a conductor object over the fixture of
test_autopilot_conductor, with no watcher. `RunPrompts` reads the queue question of a runner prompt.
"""
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    askdeadline, common, conductor, conductprompt, decidebudget, flows, journal, loginwait,
    questions)
import test_autopilot_conductor as conduct_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_prompt as prompt_tests  # noqa: E402
import test_autopilot_questions as question_tests  # noqa: E402

MIN, H = 60, 3600
DAY = 24 * H  # the shipped `answer_wait`


def later(case, seconds):
    """Move the clock of the driver to seconds from now, until the end of the test or the next call."""
    for module in (common, questions):
        patcher = mock.patch.object(module, 'now', lambda: time.time() + seconds)
        patcher.start()
        case.addCleanup(patcher.stop)


class EachQuestion(question_tests.Queue):

    def setUp(self):
        super().setUp()
        self.start = self.clock
        patcher = mock.patch.object(common, 'now', lambda: self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def times(self, text):
        """The response times of the user: AUTOPILOT_TIMEOUTS."""
        patcher = mock.patch.dict(os.environ, {'AUTOPILOT_TIMEOUTS': text})
        patcher.start()
        self.addCleanup(patcher.stop)

    def expire(self, at):
        """The questions that end at the time `at`, in seconds from the start of the test."""
        self.clock = self.start + at
        return askdeadline.expire(self.flow)

    def record(self, qid):
        """The question as its file has it, with no sweep of the queue."""
        return conductprompt.find_question(self.flow, qid)

    def open_question(self, text='What is the name?', decision='recovery', **kw):
        """A question with no recommendation: its qid."""
        return self.add(text, options=None, recommend=None, kind='question', decision=decision,
                        **kw)['qid']

    def test_each_kind_ends_with_recovery_never_and_no_watcher(self):
        self.times('recovery=never')
        text = self.session({'id': 3, 'kind': 'text', 'prompt': 'Which name?'})
        pick = self.session({'id': 4, 'kind': 'choice', 'question': 'Which store?',
                             'options': ['SQLite', 'Files']})
        taken = {
            self.add()['qid']: 'SQLite',
            self.add('Go on?', options=None, kind='yesno', recommend=2)['qid']: 'no',
            self.add('Accept?', options=None, kind='draft', decision='draft')['qid']: 'accept',
            self.add('Which name?', options=None, recommend=None,
                     recommend_text='cache')['qid']: 'cache',
            self.add('Stop the flow, or try again?', decision='recovery',
                     recommend=2)['qid']: 'Files',
            self.add(options=None, session=pick.name, prompt=4)['qid']: 'SQLite'}
        ended = [self.open_question(), self.open_question('And the port?', 'choice'),
                 self.add('Which name?', options=None, recommend=None, decision='recovery',
                          session=text.name, prompt=3)['qid']]
        self.assertEqual(self.expire(DAY - 1), [])
        self.assertEqual(self.expire(DAY), [*taken, *ended])  # at each position of the queue
        for qid, answer in taken.items():
            with self.subTest(question=qid):
                q = self.record(qid)
                self.assertEqual((q['state'], q['shown'], q['answer']['by'], q['answer']['summary'],
                                  q['answer']['waited_min']),
                                 ('answered', None, 'auto', answer, 1440))
                self.assertTrue(q['answer']['reason'].startswith(
                    'no reply in 1440 min: took the recommended option. '))
        for qid in ended:
            with self.subTest(question=qid):
                q = self.record(qid)
                self.assertEqual((q['state'], q['shown'], q['answer']), ('cancelled', None, None))
                self.assertIn('no recommended option', q['stale_reason'])
        self.assertEqual(([m['by'] for m in self.inbox(pick)], self.inbox(text)), (['auto'], []))
        self.assertFalse((common.flow_dir(self.flow) / 'watcher.json').exists())
        self.assertEqual(self.expire(2 * DAY), [])  # each one ended one time

    def test_a_shown_question_of_the_driver_ends_after_its_response_time(self):
        first, second = self.open_question(), self.open_question('And the port?')
        self.assertEqual(self.expire(10 * MIN), [])
        questions.shown(first)
        self.assertEqual(self.expire(25 * MIN - 1), [])
        self.assertEqual(self.expire(25 * MIN), [first])  # `recovery`: 15 min after the show
        self.assertEqual(self.record(second)['state'], 'open')  # nobody saw it
        self.assertEqual(self.expire(DAY), [second])

    def test_more_time_of_the_owner_counts_from_its_moment(self):
        shown, hidden = self.open_question(), self.open_question('And the port?')
        questions.shown(shown)
        questions.extend(hidden, by='30h')
        self.clock = self.start + 10 * MIN
        questions.extend(shown, by='30m')
        self.assertEqual(self.expire(40 * MIN - 1), [])
        self.assertEqual(self.expire(40 * MIN), [shown])
        self.assertEqual(self.expire(30 * H - 1), [])  # also after `answer_wait`
        self.assertEqual(self.expire(30 * H), [hidden])

    def test_the_questions_that_the_owner_holds_have_no_end(self):
        self.times('draft=never')
        self.add('Accept?', options=None, kind='draft', decision='draft')
        loginwait.ask(self.flow, 'claude', None, lambda qid: None)
        never = self.open_question()
        questions.extend(never, never=True)
        self.assertEqual(self.expire(30 * DAY), [])
        questions.extend(never, by='1h')  # the owner gives it an end again
        self.assertEqual(self.expire(30 * DAY + H - 1), [])
        self.assertEqual(self.expire(30 * DAY + H), [never])

    def test_the_limit_of_the_config_counts_at_the_next_check(self):
        qid = self.open_question()
        autopilot_fence.limits(self, answer_wait='3h')
        self.assertEqual(self.expire(2 * H), [])
        autopilot_fence.limits(self, answer_wait='2h')
        self.assertEqual(self.expire(2 * H), [qid])

    def test_a_busy_queue_gives_the_question_to_the_next_pass(self):
        qid = self.open_question()
        with questions.queue_lock(self.flow):
            self.assertEqual(self.expire(DAY), [])
        self.assertEqual(self.record(qid)['state'], 'open')
        self.assertEqual(self.expire(DAY), [qid])

    def test_a_question_whose_journal_cannot_be_read_holds_no_other_one(self):
        damaged, other = self.add()['qid'], self.add('Which port?')['qid']
        (journal.ops_dir(flow=self.flow) / f'answer-{damaged}.json').write_text('{', encoding='utf-8')
        self.assertEqual(self.expire(DAY), [other])
        self.assertEqual(self.record(damaged)['state'], 'open')

    def test_the_reason_says_one_time_what_no_reply_does(self):
        once = f'the log has the reason. {decidebudget.NO_REPLY}'
        for reason in ('the log has the reason', 'the log has the reason.', once):
            self.assertEqual(decidebudget.no_option(reason), once)


class Passes(conduct_tests.ConductCase):
    """The passes of a conductor that nobody watches."""

    def restart(self):
        self.conductor.leases.close()
        self.conductor = conductor.Conductor(self.flow, 'test')
        self.addCleanup(self.conductor.leases.close)

    def test_a_restart_keeps_the_start_time_of_a_question_with_no_timer(self):
        with mock.patch.dict(os.environ, {'AUTOPILOT_TIMEOUTS': 'recovery=never'}):
            self.finish(rel=None, result=False, status='failed')
            self.step()
            [q] = self.driver_asks()
            self.assertEqual((q['timeout'], q['recommend']), (None, None))
            self.assertTrue(q['reason'].endswith(f'. {decidebudget.NO_REPLY}'))
            for hours, state in ((12, 'open'), (23, 'open'), (24, 'cancelled')):
                with self.subTest(hours=hours):
                    later(self, hours * H + 1)
                    self.restart()
                    self.assertIsNone(self.step())
                    now = conductprompt.find_question(self.flow, q['qid'])
                    self.assertEqual((now['state'], now['created']), (state, q['created']))
            self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_a_question_whose_time_is_over_is_shown_to_nobody(self):
        self.epic()
        self.finish()
        while not self.reviews():  # the pass that asks; the next pass shows the question
            self.assertIsNone(self.step())
        [q] = self.reviews()
        self.assertEqual(q['shown'], None)
        later(self, DAY + 1)
        self.assertIsNone(self.step())
        now = conductprompt.find_question(self.flow, q['qid'])
        self.assertEqual((now['shown'], now['answer']['by'], now['answer']['summary']),
                         (None, 'auto', 'yes'))


class RunPrompts(prompt_tests.PromptCase):
    """The queue question of a prompt of a run."""

    def ask_run(self, prompt):
        out = conductprompt.ask_run(self.flow, prompt_tests.SID, self.ask(prompt), self.record())
        return conductprompt.find_question(self.flow, out['qid'])

    def test_a_prompt_with_no_safe_answer_has_the_key_recovery(self):
        q = self.ask_run({'kind': 'text', 'prompt': 'Which name?'})
        self.assertEqual((q['kind'], q['decision'], q['timeout'], q['recommend'], q['reason']),
                         ('text', 'recovery', 15 * MIN, None,
                          f'{conductprompt.TEXT_REASON}. {decidebudget.NO_REPLY}'))

    def test_a_prompt_with_a_safe_answer_keeps_the_key_runtime(self):
        q = self.ask_run(prompt_tests.CHOICE)
        self.assertEqual((q['decision'], q['recommend']['summary'], q['reason']),
                         ('runtime', 'SQLite', conductprompt.RUN_REASON))


if __name__ == '__main__':
    unittest.main()

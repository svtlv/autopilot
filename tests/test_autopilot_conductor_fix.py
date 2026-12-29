"""conductfix: the fix cycle of the end stages (Story 12), the events `ci-failed` and
`merge-conflict`.

The classes start no model and no supervisor (`EpicCycle` runs Git on a real epic worktree with a
bare remote, `autopilot_epicgit`). They call `conductfix.handle` in this process over the fixture of
test_autopilot_conductor_fail: a complex flow after `design start`, and the fake decision launch
with a fake `claude` on the program lookup (the test writes the end and the result.json of each
decision model by hand). The read of the host is a fake too: the CI record of the commit is real
(`cicommit`). The limit question of the caller is a function that records its calls. `wake.deliver`
refuses each call.
"""
import functools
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
    cihost, ciwait, common, conductasks, conductend, conductfix, conductor, conductprogress,
    conductprompt, conductrec, conductstop, decide, decidebudget, decidecheck, epicstory,
    fixtries, flows, journal, questions, retry)
import autopilot_epicgit  # noqa: E402
import test_autopilot_conductor_fail as fail_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import Killed, timer_answer  # noqa: E402

CI, MERGE, FIXED, WAIT = conductfix.CI, conductfix.MERGE, conductfix.FIXED, conductfix.WAIT
USER, LATER = conductfix.USER, conductfix.LATER
PR = 'https://github.com/o/r/pull/7'
RUN = '20261210-120000-run-s1'
RETRY, STOP = conductprompt.RETRY, conductprompt.STOP


class FixCase(fail_tests.FailCase):
    """Story 1 after its run: its checks failed, or its merge stopped on a conflict."""

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=1)  # 2 attempts
        self.asks = []
        # the publish of the story is complete: a request, and the commit that it pushed
        flows.record_step(self.flow, '1', pr=PR, published_sha='sha-1')
        # what the host shows: the state of each check, the request, its head (None: the published
        # commit) and if it accepts a skip. `checks` None: the host gives no answer
        self.checks, self.request, self.head, self.skip = ('failed', 'passed'), 'open', None, True
        for target, name, value in ((cihost, 'read', self.read), (cihost, 'rules', self.rules),
                                    (ciwait, 'POLL_S', 0),  # failed checks are final at once
                                    (ciwait, 'ERROR_POLL_S', 0)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    # the host -------------------------------------------------------------------------------------

    def published(self):
        return flows.load_flow(self.flow)['steps']['1']['published_sha']

    def read(self, url, folder=None):
        """`cihost.read`."""
        if self.checks is None:
            return None
        checks = tuple(cihost.Check(f'check-{n}', state) for n, state in enumerate(self.checks))
        return cihost.Read(self.request, 'clean', self.head or self.published(), 'master', checks)

    def rules(self, url, seen, folder=None):
        """`cihost.rules`: each check is required."""
        return cihost.Rules((True,) * len(seen.checks), (), self.skip)

    def at(self, hours):
        """The clock of the driver, so many hours later."""
        return mock.patch.object(common, 'now', return_value=time.time() + hours * 3600)

    # the call of the end stages -------------------------------------------------------------------

    def limit_question(self, why):
        """The question function of the caller; a test can give another result."""
        self.asks.append(why)

    def handle(self, event=CI, sid='1', gone=None):
        subject = {'story': sid, 'pr': PR} if event == CI else {'story': sid}
        facts = {'session': RUN, 'pr': PR, 'checks': {'failed': 2, 'total': 5},
                 'branch': 'epic/digest', 'worktree': '/wt/epic', 'conflicts': ['src/app.py']}
        return conductfix.handle(
            self.conductor, sid, self.story(sid), event, subject,
            functools.partial(conductfix.event_text, event, self.flow, sid, facts),
            self.limit_question, gone)

    def cycle(self, event=CI, sid='1'):
        return conductfix.entry_of(self.story(sid), event)

    # the outcomes of the model --------------------------------------------------------------------

    def first(self, event=CI, sid='1'):
        """The first attempt runs; its ref."""
        self.assertEqual(self.handle(event, sid), WAIT)
        return self.cycle(event, sid)['refs'][-1]

    def gives_up(self, ref, then, event=CI):
        """The decision of ref gives up, and the user picks `then` in its driver question."""
        qid = self.model_gives_up(ref)
        self.assertEqual(self.handle(event), WAIT)  # its driver question waits
        self.assertEqual(self.cycle(event)['refs'][-1], ref)
        self.choose(qid, then)

    def wrong_fix(self, event=CI, sid='1'):
        """The model of the newest attempt says `fixed`, and the real state refutes it: the attempt is
        used with no question, and the next one starts when one is left."""
        self.model_ends(self.cycle(event, sid)['refs'][-1],
                        {'outcome': 'fixed', 'summary': 'fixed it, it says'})
        self.assertEqual(self.handle(event, sid), WAIT)

    def spend_cycle(self, event=CI):
        """Each attempt of the cycle is used, and no answer accepts one more: the limit question."""
        self.first(event)
        for _ in range(conductfix.attempts(self.flow)):
            self.wrong_fix(event)
        self.assertEqual(self.asks[-1:], [event])

    def last_attempt(self, event=CI):
        """Each attempt but the last one is used; the ref of the last one, which runs."""
        self.first(event)
        for _ in range(conductfix.attempts(self.flow) - 1):
            self.wrong_fix(event)
        self.assertEqual(self.asks, [])
        return self.cycle(event)['refs'][-1]

    def restart(self):
        self.conductor = conductor.Conductor(self.flow, 'test')  # a new process, the same record


class Limits(FixCase):
    """1 + `fix_retries` attempts, then the limit question; `renew` starts a new cycle."""

    def test_the_default_cycle_has_three_attempts_and_a_restart_keeps_the_used_ones(self):
        autopilot_fence.limits(self, decision_retry_delay='0s')  # no fix_retries: the default
        self.first()
        self.wrong_fix()
        self.restart()
        self.wrong_fix()
        third = self.cycle()['refs'][-1]
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, []))
        self.assertIn('fix attempt 3 of 3',
                      Path(self.decision(third)['job']).read_text(encoding='utf-8'))
        self.wrong_fix()
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, [CI]))

    def test_a_new_fix_limit_applies_to_the_cycle_that_runs(self):
        ref = self.first()
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=0)
        self.wrong_fix()
        self.assertEqual((self.cycle()['refs'], self.asks), ([ref], [CI]))

    def test_a_cycle_is_idle_before_its_first_attempt_and_at_its_limit_only(self):
        self.assertTrue(conductfix.idle(self.story('1')))
        self.assertEqual(self.handle(), WAIT)  # the first attempt runs
        self.assertFalse(conductfix.idle(self.story('1')))
        self.spend_cycle()
        self.assertTrue(conductfix.idle(self.story('1')))


class RepositoryLimits(FixCase):
    """The config of the flow repository sets the limits; a story worktree never does."""

    def test_the_repository_file_of_the_flow_wins_and_the_story_worktree_has_no_effect(self):
        story_tree = Path(self.repo).parent / 'story-1-tree'
        flows.record_step(self.flow, '1', worktree=str(story_tree))
        for folder, text in ((self.repo, 'fix_retries = 0\ndecision_retries = 0\n'),
                             (story_tree, 'fix_retries = 5\ndecision_retries = 3\n')):
            path = Path(folder) / '.autopilot' / 'config'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('[limits]\n' + text, encoding='utf-8')
        ref = self.first()
        self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no fix found'})
        self.assertEqual(self.handle(), WAIT)
        rec = self.decision(ref)
        self.assertEqual((rec['state'], len(rec['starts'])), ('settled', 1))
        self.assertEqual(fixtries.fail(self.flow, '1', CI, self.cycle()), 'spent')
        self.choose(rec['driver_question'], RETRY)
        self.assertEqual(self.handle(), WAIT)
        self.wrong_fix()  # the attempt of that answer
        self.assertEqual((len(self.cycle()['refs']), self.asks), (2, [CI]))


class Waiting(FixCase):
    """A decision model that waits for its retry starts none when nobody needs it."""

    def waiting(self, event=CI):
        autopilot_fence.limits(self, decision_retry_delay='5m', fix_retries=1)
        ref = self.first(event)
        self.model_ends(ref, {'outcome': 'gave-up', 'summary': 'no fix found'})
        self.assertEqual(self.handle(event), WAIT)
        self.assertEqual(self.decision(ref)['state'], 'waiting')
        return ref

    def later(self):
        return mock.patch.object(common, 'now', return_value=time.time() + 600)

    def assert_abandoned(self, ref):
        with self.later():
            decide.advance(ref)
        rec = self.decision(ref)
        self.assertEqual((rec['state'], rec['outcome'], len(rec['starts']),
                          rec['driver_question']), ('settled', 'gave-up', 1, None))

    def test_a_story_that_leaves_its_stages_starts_no_retry(self):
        ref = self.waiting()
        self.assertTrue(conductfix.settled(self.flow, '1', self.story('1'), 'replaced', stop=True))
        self.assert_abandoned(ref)

    def test_a_merged_story_does_not_wait_for_the_retry(self):
        ref = self.waiting(MERGE)
        self.assertTrue(conductfix.settled(self.flow, '1', self.story('1'), 'merged'))
        self.assert_abandoned(ref)

    def test_a_cause_that_is_gone_when_the_delay_ends_starts_no_retry(self):
        ref = self.waiting(MERGE)
        asked = []

        def gone():
            asked.append(1)
            return True
        self.assertEqual(self.handle(MERGE, gone=gone), WAIT)  # the delay runs: no lookup
        self.assertEqual(asked, [])
        with self.later():
            self.assertEqual(self.handle(MERGE, gone=gone), FIXED)
        self.assert_abandoned(ref)

    def test_a_resume_of_a_decision_that_was_given_up_blocks_nothing_when_it_fails(self):
        ref = self.waiting(MERGE)
        lock = journal.ops_dir(sdir=self.folder(self.decision(ref)['session'])) / 'resume.lock'
        with self.later(), common.file_lock(lock):  # `AP resume` runs: the decision stays open
            self.assertEqual(self.handle(MERGE, gone=lambda: True), WAIT)
        old, new = self.decision(ref)['session'], '20991231-235959-decide-beef'
        self.make_session(self.flow, new, kind='decide', restore_from=old,
                          created=common.now() + 1)
        common.write_json(self.folder(new) / 'state.json', {'status': 'failed'})
        with self.later():
            self.assertEqual(self.handle(MERGE, gone=lambda: True), FIXED)
        self.assertEqual(self.decision(ref)['outcome'], 'gave-up')
        self.assertEqual(len(self.cycle(MERGE)['refs']), 1)

    def test_try_again_after_a_push_of_the_user_reads_no_checks_and_starts_no_model(self):
        ref = self.first()
        self.gives_up(ref, RETRY)
        with mock.patch.object(decidecheck, 'check') as check:
            self.assertEqual(self.handle(gone=lambda: True), FIXED)
        check.assert_not_called()
        self.assertEqual(self.cycle()['refs'], [ref])

    def test_the_stop_answer_of_the_user_comes_before_a_push(self):
        ref, asked = self.first(), []
        self.gives_up(ref, STOP)
        self.assertEqual(self.handle(gone=lambda: asked.append(1) or True)['conductor'], 'stopped')
        self.assertEqual(asked, [])

    def test_a_cause_that_stays_starts_the_retry(self):
        ref = self.waiting(MERGE)
        with self.later():
            self.assertEqual(self.handle(MERGE, gone=lambda: False), WAIT)
        self.assertEqual(len(self.decision(ref)['starts']), 2)


class Timer(FixCase):
    """Story 14: a stop answer of the timer blocks the story only; a stop answer of the user stops
    the flow."""

    def test_the_timer_on_the_question_of_a_decision_that_gave_up_blocks_the_story(self):
        qid = self.model_gives_up(self.first())
        self.assertEqual(self.handle(), WAIT)
        timer_answer(self.flow, qid)
        self.assertIsNone(self.handle())
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_the_stop_answer_of_the_user_stops_the_flow(self):
        qid = self.model_gives_up(self.first())
        self.assertEqual(self.handle(), WAIT)
        self.choose(qid, STOP)
        self.assertEqual(self.handle()['conductor'], 'stopped')

    def test_a_model_question_that_the_timer_answered_with_a_stop_word_blocks_the_story(self):
        ref = self.first(MERGE)
        q = self.model_asks(ref, options=('Stop the story', 'Ours'))
        self.assertEqual(self.handle(MERGE), WAIT)
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.handle(MERGE))
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertEqual(self.asks, [])  # no limit question: the story ended

    def test_a_stop_word_of_the_user_on_a_model_question_stops_the_flow(self):
        q = self.model_asks(self.first(MERGE), options=('Stop the story', 'Ours'))
        self.assertEqual(self.handle(MERGE), WAIT)
        self.choose(q['qid'], 'Stop the story')
        self.assertEqual(self.handle(MERGE)['conductor'], 'stopped')


class Taken(FixCase):
    """The commit of a decision that gave up is there (`conductprogress`, faked here)."""

    def asked(self):
        """The first attempt gave up, and its driver question waits: (ref, qid)."""
        ref = self.first()
        qid = self.model_gives_up(ref)
        self.assertEqual(self.handle(), WAIT)
        return ref, qid

    def commit_is_there(self):
        return mock.patch.object(conductprogress, 'open_stage', return_value=conductprogress.RAN)

    def test_a_taken_attempt_is_used_and_the_cause_starts_the_next_one_up_to_the_limit(self):
        for count in (1, 2):
            ref = self.first()
            self.assertEqual(conductfix.used(self.cycle()), count)
            self.model_gives_up(ref)
            with self.commit_is_there():
                self.assertEqual(self.handle(), conductfix.TAKEN)
            conductrec.update_story(self.flow, '1',
                                    fix=conductfix.with_taken(self.story('1'), CI))
            self.assertTrue(conductfix.idle(self.story('1')))
        self.assertEqual((self.handle(), self.asks, len(self.cycle()['refs'])), (WAIT, [CI], 2))

    def test_the_delay_of_a_taken_attempt_counts_from_its_failed_checks(self):
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retry_delay='5m')
        self.asked()
        with self.commit_is_there():
            self.assertEqual(self.handle(), conductfix.TAKEN)
        conductrec.update_story(self.flow, '1', fix=conductfix.with_taken(self.story('1'), CI))
        for seconds, count in ((400, 1), (800, 2)):  # the checks of its commit failed at 400
            with mock.patch.object(common, 'now', return_value=time.time() + seconds):
                self.assertEqual(self.handle(), WAIT)
            self.assertEqual(len(self.cycle()['refs']), count)

    def test_the_commit_wins_over_a_timer_but_not_over_the_stop_of_the_user(self):
        ref, qid = self.asked()
        timer_answer(self.flow, qid)
        with self.commit_is_there():
            self.assertEqual(self.handle(), conductfix.TAKEN)
        self.assertNotEqual(self.states()['1'], 'blocked')
        conductrec.update_story(self.flow, '1', fix=conductfix.with_taken(self.story('1'), CI))
        ref, qid = self.asked()
        self.choose(qid, STOP)
        with self.commit_is_there():
            self.assertEqual(self.handle()['conductor'], 'stopped')

    def test_try_again_of_the_user_takes_the_commit_and_starts_no_model(self):
        ref, qid = self.asked()
        self.choose(qid, RETRY)
        with self.commit_is_there():
            self.assertEqual(self.handle(), conductfix.TAKEN)
        self.assertEqual(self.cycle()['refs'], [ref])

    def test_only_an_answer_of_the_user_takes_a_commit_that_no_model_made(self):
        ref, qid = self.asked()
        self.assertIsNone(self.decision(ref)['end_head'])  # no start moved the branch
        with self.commit_is_there() as found:
            timer_answer(self.flow, qid)
            self.handle()
        self.assertIsNone(found.call_args.args[-1])
        conductrec.update_story(self.flow, '1', fix=conductfix.with_taken(self.story('1'), CI))
        ref, qid = self.asked()
        self.choose(qid, RETRY)
        with self.commit_is_there() as found:
            self.handle()
        self.assertIs(found.call_args.args[-1], conductprogress.ANY)

    def test_try_again_with_checks_that_need_the_user_starts_no_model(self):
        ref, qid = self.asked()
        self.choose(qid, RETRY)
        with mock.patch.object(decidecheck, 'check', return_value=(False, 'closed')):
            self.assertEqual(self.handle(), USER)
        self.assertEqual(self.cycle()['refs'], [ref])


class FixChecks(FixCase):
    """The checks of a fix come from the CI record of the published commit (`cicommit`)."""

    def fixed(self, sha='sha-2'):
        """The model of the first attempt published the commit sha and says `fixed`; its ref."""
        ref = self.first()
        flows.record_step(self.flow, '1', published_sha=sha)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        return ref

    def commit(self, sha='sha-2'):
        return conductrec.commit(conductrec.read(self.flow), sha)

    def assert_needs_the_user(self, ref, why):
        """The decision ended with this problem: no new attempt, and no question."""
        self.assertEqual((self.decision(ref)['problem'], self.decision(ref)['driver_question']),
                         (why, None))
        self.assertEqual((self.cycle()['refs'], self.asks), ([ref], []))

    def test_reads_of_the_host_that_are_used_up_start_no_new_attempt(self):
        autopilot_fence.limits(self, host_retries=2)
        ref = self.fixed()
        self.checks = None
        for errors in (1, 2):
            self.assertEqual(self.handle(), WAIT)
            self.assertEqual((self.decision(ref)['state'], self.commit()['errors']),
                             ('checking', errors))
        self.assertEqual(self.handle(), USER)
        self.assert_needs_the_user(ref, 'unknown')

    def test_a_result_with_no_proof_starts_no_new_attempt(self):
        cases = (('closed', {'request': 'closed'}), ('skip-refused', {'checks': ('skipped',),
                                                                      'skip': False}),
                 ('unavailable', {'checks': ('no-runner', 'passed')}))
        ref = self.fixed()
        for why, host in cases:
            with self.subTest(why=why):
                self.request, self.checks, self.skip = 'open', ('passed',), True
                for name, value in host.items():
                    setattr(self, name, value)
                rec = self.decision(ref)
                conductrec.update_commit(self.flow, 'sha-2', {'url': PR, 't': 5})  # `ci_wait` ended
                rec.update(state='running', outcome=None, problem=None)
                decide.save(rec)
                self.assertEqual(self.handle(), USER)
                self.assert_needs_the_user(ref, why)
                self.assertEqual(conductfix.checked(self.flow, '1', self.story('1')),
                                 ('sha-2', PR))

    def test_the_wait_for_the_checks_ends_with_ci_wait_also_after_a_restart(self):
        autopilot_fence.limits(self, ci_wait='3h')
        ref = self.fixed()
        self.checks = ('runs',)
        self.assertEqual(self.handle(), WAIT)
        began = self.commit()['t']
        with self.at(2.9):
            self.conductor = conductor.Conductor(self.flow, 'test')  # a new process
            self.assertEqual(self.handle(), WAIT)
        self.assertEqual((self.decision(ref)['state'], self.commit()['t']), ('checking', began))
        with self.at(3.1):
            self.assertEqual(self.handle(), USER)
        self.assert_needs_the_user(ref, 'unfinished')
        self.assertEqual(self.commit()['t'], began)

    def test_a_lost_network_gives_the_checks_back_at_the_end_of_ci_wait(self):
        ref = self.fixed()
        self.checks = None
        with mock.patch.dict('os.environ', {'AUTOPILOT_NET_CHECK': 'off'}):
            self.assertEqual(self.handle(), WAIT)
            with self.at(4.1):
                self.assertEqual(self.handle(), LATER)  # no failure, and no result of the host
        self.assertEqual(self.commit()['errors'], 0)
        self.assert_needs_the_user(ref, 'lookup')

    def test_the_time_before_the_decision_counts_in_ci_wait(self):
        ref = self.fixed()
        self.checks = ('runs',)
        conductrec.update_commit(self.flow, 'sha-2', {'url': PR, 't': common.now() - 5 * 3600})
        self.assertEqual(self.handle(), USER)
        self.assert_needs_the_user(ref, 'unfinished')

    def test_old_failed_checks_of_the_same_commit_are_read_again(self):
        ref = self.first()
        conductrec.update_commit(self.flow, 'sha-1', {
            'url': PR, 't': common.now() - 60, 'polled': common.now(), 'result': 'failed'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'started the job again'})
        self.checks = ('passed',)
        self.assertEqual(self.handle(), FIXED)

    def test_failed_checks_right_after_the_model_are_not_final(self):
        ref = self.fixed()
        with mock.patch.object(ciwait, 'POLL_S', 60):
            self.assertEqual(self.handle(), WAIT)  # a new commit: its first read comes later
            self.assertEqual(self.decision(ref)['state'], 'checking')
            self.assertIsNone(self.commit()['polled'])
            with self.at(0.02):
                self.assertEqual(self.handle(), WAIT)  # the checks failed: the next attempt
        self.assertEqual((self.decision(ref)['problem'], len(self.cycle()['refs'])), ('checks', 2))


class StoryBudget(FixCase):
    """The decision starts are a budget of each story: a story that spent them gets the limit
    question of the cycle, and another story still starts its attempt."""

    def test_a_story_with_no_start_left_gets_the_limit_question_and_another_story_starts(self):
        flows.record_step(self.flow, '3', pr=PR, published_sha='sha-3')
        self.spend('1')
        for event in (CI, MERGE):
            self.assertEqual(self.handle(event, '1'), WAIT)
            entry = self.cycle(event, '1')
            self.assertEqual((entry['refs'], entry['exhausted']), ([], True))
        # the block of the story writes the problem of `ci-failed` (`conductend.no_proof`)
        self.assertEqual({pid: found['what'] for pid, found in retry.problems(self.flow).items()},
                         {'fix:1:merge-conflict:0':
                          'no decision start is left for the event merge-conflict'})
        self.assertEqual(self.asks, [CI, MERGE])
        for event in (CI, MERGE):
            ref = self.first(event, '3')  # story 3 has its starts
            self.assertEqual(self.decision(ref)['subject']['story'], '3')
            self.assertFalse(self.cycle(event, '3')['exhausted'])
        self.assertEqual(self.asks, [CI, MERGE])  # no more question
        self.assertTrue(self.model_gives_up(self.cycle(CI, '3')['refs'][-1]))
        self.assertEqual(len(self.decision(self.cycle(CI, '3')['refs'][-1])['starts']),
                         fail_tests.STARTS)  # the retry of one for each event is unchanged
        self.assertEqual(fail_tests.STARTS, 2)


class Accepted(FixCase):
    """An answer that accepts a retry gets an attempt (`fixtries`): the grant of the owner and the one
    of the timer."""

    AGAIN = 'Run the check again'

    def answer(self, by='user', event=CI):
        """The model of the newest attempt asks, and the user or the timer takes its proposal: qid."""
        ref = self.cycle(event)['refs'][-1]
        q = questions.add(self.flow, f'decision-{ref}', f'Run the check of {ref} again?',
                          'no runner took it', 'recovery', options=[self.AGAIN, STOP],
                          kind='choice', recommend=1)
        self.model_ends(ref, {'outcome': 'asked', 'qid': q['qid'], 'summary': 'ask the user'})
        self.assertEqual(self.handle(event), WAIT)
        self.assertEqual(self.cycle(event)['refs'][-1], ref)  # it waits for the answer
        if by == 'user':
            self.choose(q['qid'], self.AGAIN)
        else:
            timer_answer(self.flow, q['qid'])
        return q['qid']

    def grants(self, event=CI):
        """(question, author) of the grant of each decision of the event, None for none."""
        found = [self.decision(ref)['grant'] for ref in self.cycle(event)['refs']]
        return [grant and (grant['question'], grant['by']) for grant in found]

    def allowance(self, sid='1'):
        return self.story(sid)['allowance']

    def problem_numbers(self):
        """{problem id: [the number and the state of each note]} of the class `fix`."""
        found = {}
        for d in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl'):
            note = d.get('problem') or {}
            if note.get('class') == fixtries.STEP:
                found.setdefault(note['id'], []).append((note['number'], note['state']))
        return found


class OwnerAnswer(Accepted):
    """The owner always gets one more attempt, with its decision starts when none is left."""

    def test_an_answer_after_the_last_attempt_starts_one_more_attempt_each_time(self):
        self.last_attempt()
        first = self.answer()
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, []))
        job = Path(self.decision(self.cycle()['refs'][-1])['job']).read_text(encoding='utf-8')
        for words in ('fix attempt 3 of 3', f'The answer: {self.AGAIN}', 'Apply this answer.'):
            self.assertIn(words, job)
        second = self.answer()
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((self.grants(), self.asks), (
            [None, None, (first, 'user'), (second, 'user')], []))
        self.assertEqual((self.cycle()['grant'], self.allowance()), (None, {}))
        self.assertEqual(self.problem_numbers(), {})  # no end of the cycle, so no problem
        self.wrong_fix()  # an attempt that no answer asked for is not there any more
        self.assertEqual((len(self.cycle()['refs']), self.asks), (4, [CI]))

    def test_try_the_decision_again_after_the_last_attempt_starts_one_more_attempt(self):
        ref = self.last_attempt(MERGE)
        self.gives_up(ref, RETRY, MERGE)
        self.assertEqual(self.handle(MERGE), WAIT)
        qid = self.decision(ref)['driver_question']
        self.assertEqual((self.grants(MERGE), self.asks), ([None, None, (qid, 'user')], []))

    def test_an_answer_with_no_start_left_adds_the_starts_of_one_attempt(self):
        self.first()  # an attempt is left, and no decision start
        qid = self.answer()
        self.spend('1')
        before = decidebudget.story_starts(self.flow, '1')
        self.assertFalse(decidebudget.starts_left(self.flow, '1'))
        self.assertEqual(self.handle(), WAIT)
        ref = self.cycle()['refs'][-1]
        self.assertEqual(self.decision(ref)['grant'], {
            'question': qid, 'by': 'user', 'starts': fail_tests.STARTS})
        again = self.model_gives_up(ref)  # the grant covers the second start of the decision too
        self.assertEqual((len(self.decision(ref)['starts']), self.decision(ref)['problem']),
                         (fail_tests.STARTS, 'gave-up'))
        self.assertEqual(decidebudget.story_starts(self.flow, '1'), before)
        self.assertEqual(self.handle(), WAIT)
        self.choose(again, RETRY)
        self.assertEqual(self.handle(), WAIT)  # after the last attempt, and with no start left
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, []))
        self.wrong_fix()  # nobody asked for the next one
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, [CI]))

    def test_try_again_starts_a_new_cycle_also_with_no_start_left(self):
        self.spend_cycle()
        self.spend('1')
        q = {'qid': 'q90', 'answer': {'by': 'user'}}
        conductfix.renew(self.flow, '1', CI, q)
        conductfix.renew(self.flow, '1', CI, q)  # a kill before the question was cleared
        self.assertEqual((conductfix.used(self.cycle()), self.cycle()['grant']),
                         (0, {'question': 'q90', 'by': 'user'}))
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((self.grants()[-1], conductfix.used(self.cycle())), (('q90', 'user'), 1))
        self.wrong_fix()  # an attempt of the new cycle is left, but the grant was for one attempt
        self.assertEqual((conductfix.used(self.cycle()), self.asks), (1, [CI, CI]))

    def test_checks_that_pass_need_no_accepted_retry(self):
        self.spend_cycle()
        conductfix.renew(self.flow, '1', CI, {'qid': 'q90', 'answer': {'by': 'user'}})
        fields = conductfix.over(self.flow, '1', self.story('1'))
        self.assertIsNone(fields['fix'][CI]['grant'])


class TimerAnswer(Accepted):
    """An answer of the timer gives one more attempt for each event of a story, one time only."""

    def extra_attempt(self, event=CI):
        """The timer answers after the last attempt, and the extra one runs: the question."""
        self.last_attempt(event)
        qid = self.answer('auto', event)
        self.assertEqual(self.handle(event), WAIT)
        self.assertEqual((self.grants(event)[-1], self.allowance()[event]), ((qid, 'auto'), qid))
        self.assertEqual(self.asks, [])
        return qid

    def assert_no_more(self, event=CI):
        """The timer answers again after the last attempt: the limit question."""
        count, asks = len(self.cycle(event)['refs']), len(self.asks)
        self.answer('auto', event)
        self.assertEqual(self.handle(event), WAIT)
        self.assertEqual((len(self.cycle(event)['refs']), len(self.asks)), (count, asks + 1))

    def test_one_extra_attempt_also_after_a_new_cycle_and_a_restart(self):
        qid = self.extra_attempt()
        self.restart()
        self.assert_no_more()
        conductfix.renew(self.flow, '1', CI, {'qid': 'q90', 'answer': {'by': 'user'}})
        self.assertEqual(self.handle(), WAIT)
        self.wrong_fix()
        self.restart()
        self.assert_no_more()  # after the last attempt of the new cycle
        self.assertEqual(self.allowance(), {CI: qid})
        self.asks.clear()
        self.extra_attempt(MERGE)  # another event has its own one

    def test_try_again_of_the_timer_gives_one_attempt_of_the_same_cycle_and_no_new_cycle(self):
        self.spend_cycle()
        for number, asks in ((1, [CI]), (2, [CI, CI])):
            conductfix.renew(self.flow, '1', CI, {'qid': f'q9{number}', 'answer': {'by': 'auto'}})
            self.assertEqual(self.handle(), WAIT)
            self.assertEqual((len(self.cycle()['refs']), self.asks), (3, asks))
            if number == 1:
                self.wrong_fix()
                self.asks.pop()  # the limit question of the extra attempt
        self.assertEqual(self.cycle()['base'], 0)

    def test_an_answer_with_an_attempt_left_keeps_the_extra_one(self):
        self.first()
        self.answer('auto')
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((len(self.cycle()['refs']), self.allowance()), (2, {}))

    def test_an_answer_with_no_start_left_gives_no_attempt(self):
        self.last_attempt()
        self.answer('auto')
        self.spend('1')
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((len(self.cycle()['refs']), self.asks, self.allowance()), (2, [CI], {}))

    def test_a_kill_before_and_after_the_decision_start_gives_the_attempt_one_time(self):
        self.last_attempt()
        qid, real = self.answer('auto'), decide.start

        def after(*args, **kwargs):
            real(*args, **kwargs)
            raise Killed('after the start')
        for start in (mock.Mock(side_effect=Killed('before the start')), after):
            with mock.patch.object(decide, 'start', start), self.assertRaises(Killed):
                self.handle()
            self.assertEqual((len(self.cycle()['refs']), self.cycle()['grant'], self.allowance()),
                             (2, {'question': qid, 'by': 'auto'}, {CI: qid}))
            self.restart()
        self.assertEqual(self.handle(), WAIT)  # the decision is found, not started again
        self.assertEqual((len(self.cycle()['refs']), self.cycle()['grant'], self.asks), (3, None, []))
        root = decide.decisions_dir(self.flow)
        self.assertEqual(len([d for d in root.iterdir() if decide.ID_RE.fullmatch(d.name)]), 3)
        self.assert_no_more()


class RetryEntry(Accepted):
    """The `fix` entry of the retry rule decides about the next attempt."""

    def view(self, event=CI):
        return retry.check(*fixtries.key(self.flow, '1', event, self.cycle(event)))

    def at(self, seconds):
        return mock.patch.object(common, 'now', return_value=time.time() + seconds)

    def test_the_delay_counts_from_the_end_of_the_attempt(self):
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=1,
                               fix_retry_delay='5m')
        self.first()
        self.wrong_fix()
        self.assertEqual((len(self.cycle()['refs']), self.view()['state']), (1, 'waiting'))
        due = self.view()['next']
        self.restart()
        with self.at(200):
            self.assertEqual(self.handle(), WAIT)
        self.assertEqual((len(self.cycle()['refs']), self.view()['next']), (1, due))
        with self.at(400):
            self.assertEqual(self.handle(), WAIT)
        self.assertEqual((len(self.cycle()['refs']), self.view()['state']), (2, 'trying'))

    def test_an_answer_waits_for_the_rest_of_the_delay_with_no_lookup_of_the_host(self):
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=1,
                               fix_retry_delay='5m')
        self.gives_up(self.first(), RETRY)
        with mock.patch.object(cihost, 'read', side_effect=AssertionError('a read')):
            self.assertEqual(self.handle(), WAIT)
        self.assertEqual(len(self.cycle()['refs']), 1)
        with self.at(400):
            self.assertEqual(self.handle(), WAIT)
        self.assertEqual(len(self.cycle()['refs']), 2)

    def test_a_spent_cycle_writes_one_problem_and_a_success_solves_it(self):
        self.spend_cycle(MERGE)
        self.assertEqual((self.view(MERGE)['state'], self.view(MERGE)['used']), ('spent', 2))
        pid = 'fix:1:merge-conflict:0'
        self.restart()
        self.assertEqual(self.handle(MERGE), WAIT)
        self.assertEqual(self.problem_numbers(), {pid: [(1, 'open')]})
        note = retry.problems(self.flow)[pid]
        self.assertEqual((note['count'], note['action'], note['skipped']), (
            2, conductstop.command(self.flow, '1'), 'the merge of story 1'))
        conductfix.renew(self.flow, '1', MERGE, {'qid': 'q90', 'answer': {'by': 'user'}})
        self.assertEqual(self.handle(MERGE), WAIT)
        self.assertEqual(self.view(MERGE)['state'], 'trying')
        conductfix.solve(self.flow, '1', self.story('1'), 'checked', (CI,))  # another event
        self.assertEqual(self.problem_numbers(), {pid: [(1, 'open')]})
        for _ in range(2):  # a kill repeats it
            conductfix.solve(self.flow, '1', self.story('1'), 'checked', (MERGE,))
        self.assertEqual(self.view(MERGE)['state'], 'done')
        self.assertEqual(self.problem_numbers(), {pid: [(1, 'open'), (2, 'solved')]})

    def test_a_spent_cycle_of_failed_checks_leaves_the_problem_to_the_block_of_the_story(self):
        self.spend_cycle()
        self.assertEqual((self.view()['state'], self.problem_numbers()), ('spent', {}))
        conductfix.over(self.flow, '1', self.story('1'))
        self.assertEqual(self.view()['state'], 'done')

    def test_a_cycle_of_an_older_version_keeps_its_used_attempts(self):
        self.last_attempt()
        path = common.flow_dir(self.flow) / retry.TRIES_FILE
        data = common.read_json(path)
        data['entries'] = {k: v for k, v in data['entries'].items() if not k.startswith('fix|')}
        common.write_json(path, data)
        self.wrong_fix()
        self.assertEqual((self.view()['used'], len(self.cycle()['refs']), self.asks), (2, 2, [CI]))


EPIC = epicstory.EPIC_ID


class EpicCycle(FixCase):
    """Story 14, Part B: the final pull request of the epic is the virtual story `epic`. Its fix
    cycle is the cycle of a story, over a real epic worktree with a bare remote (the host checks
    and the work of the model are faked by hand)."""

    def setUp(self):
        super().setUp()
        self.git = autopilot_epicgit.build(self, pr=PR)

    def published(self):
        return self.git.head()

    def handle(self, event=CI, sid=EPIC, gone=None):
        info = flows.load_flow(self.flow)
        facts = epicstory.facts(info, checks={'failed': 1, 'total': 2}, conflicts=['README.md'])
        return conductfix.handle(
            self.conductor, EPIC, self.story(EPIC), event, epicstory.subject(event, info),
            functools.partial(conductfix.event_text, event, self.flow, EPIC, facts),
            functools.partial(conductend.ask, self.conductor, EPIC), gone)

    def conflict(self):
        """The base moved against a change of the epic: the merge of the base is open."""
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.git.open_merge()
        self.assertTrue(self.git.merge_open())

    def start(self, event):
        self.assertEqual(self.handle(event), WAIT)
        [ref] = self.cycle(event, EPIC)['refs']
        return ref

    def test_a_conflict_starts_one_decision_that_works_in_the_epic_worktree(self):
        self.conflict()
        ref = self.start(MERGE)
        rec = self.decision(ref)
        self.assertEqual((rec['event'], rec['subject'], rec['story']), (MERGE, {'story': EPIC}, EPIC))
        self.assertEqual(rec['folder'], str(self.git.worktree.resolve()))
        info = flows.load_flow(self.flow)
        text = conductfix.event_text(MERGE, self.flow, EPIC, epicstory.facts(
            info, conflicts=['README.md']), 1)
        self.assertIn(text, Path(rec['job']).read_text(encoding='utf-8'))
        for words in ('fix attempt 1 of 2 for the epic', 'conflicts with its base branch',
                      autopilot_epicgit.BRANCH, str(self.git.worktree), '- README.md',
                      'Never rebase, never force a push'):
            self.assertIn(words, text)
        for words in ('AP publish', 'AP design merge'):
            self.assertNotIn(words, text)  # nothing to publish and no story to merge
        self.assertEqual(self.handle(MERGE), WAIT)  # the same decision: no second start
        self.assertEqual(len(self.cycle(MERGE, EPIC)['refs']), 1)
        self.git.model_merges(resolve={'README.md': 'both\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base and pushed'})
        self.assertEqual(self.handle(MERGE), FIXED)
        self.assertEqual(self.asks, [])
        self.assertEqual(self.git.remote_head(), self.git.head())

    def test_a_merge_that_is_not_pushed_is_a_wrong_fix_and_the_next_attempt_starts(self):
        self.conflict()
        ref = self.start(MERGE)
        self.git.model_merges(push=False, resolve={'README.md': 'both\n'})
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged the base'})
        self.assertEqual(self.handle(MERGE), WAIT)  # the driver checked: the remote has no merge
        self.assertEqual((self.decision(ref)['outcome'], self.decision(ref)['problem']),
                         ('gave-up', 'no-merge'))
        self.assertEqual(len(self.cycle(MERGE, EPIC)['refs']), 2)  # a used attempt, no question
        self.assertEqual(self.asks, [])

    def test_failed_checks_start_one_decision_and_the_checks_of_the_pushed_head_pass(self):
        ref = self.start(CI)
        rec = self.decision(ref)
        self.assertEqual(rec['subject'], {'story': EPIC, 'pr': PR})
        self.assertIn('The checks of the final pull request', Path(rec['job']).read_text())
        head = self.git.work({'fix.txt': 'fixed\n'})  # the model fixes the cause and pushes
        self.checks = ('passed',)
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.assertEqual(self.handle(CI), FIXED)
        story = self.story(EPIC)
        self.assertEqual(conductfix.checked(self.flow, EPIC, story), (head, PR))
        self.assertEqual(conductfix.request_of(self.flow, EPIC, story), PR)

    def test_a_ci_fix_that_is_not_pushed_is_a_wrong_fix_and_the_next_attempt_starts(self):
        ref = self.start(CI)
        self.git.work({'fix.txt': 'fixed\n'}, push=False)
        self.checks, self.head = ('passed',), self.git.remote_head()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        with mock.patch.object(epicstory.remotes, 'remote_sha', return_value=None):
            self.assertEqual(self.handle(CI), WAIT)  # no network: nothing is known yet
        self.assertEqual((self.decision(ref)['state'], self.decision(ref)['check']),
                         ('checking', 'lookup'))
        self.assertEqual(self.handle(CI), WAIT)
        self.assertEqual((self.decision(ref)['problem'], len(self.cycle(CI, EPIC)['refs'])),
                         ('checks', 2))

    def test_the_checks_of_an_older_head_are_no_result_of_the_fix(self):
        ref = self.start(CI)
        old = self.git.head()
        self.git.work({'fix.txt': 'fixed\n'})
        self.checks, self.head = ('passed',), old  # the host shows the head before the fix
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.assertEqual(self.handle(CI), WAIT)
        self.assertEqual((self.decision(ref)['state'], self.decision(ref)['check']),
                         ('checking', 'pending'))
        with self.at(4.1):  # the end of `ci_wait`
            self.assertEqual(self.handle(CI), USER)
        self.assertEqual((self.decision(ref)['problem'], len(self.cycle(CI, EPIC)['refs'])),
                         ('unknown', 1))

    def test_a_wrong_fix_counts_as_an_attempt_and_the_limit_question_has_no_timer(self):
        for number in (1, 2):  # the model says `fixed`, the checks still fail
            ref = self.start(CI) if number == 1 else self.cycle(CI, EPIC)['refs'][-1]
            self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed it, it says'})
            self.assertEqual(self.handle(CI), WAIT)
            self.assertEqual(self.decision(ref)['problem'], 'checks')
        self.assertEqual(len(self.cycle(CI, EPIC)['refs']), 2)
        self.assertEqual(self.handle(CI), WAIT)  # no attempt is left: the limit question
        entry = self.cycle(CI, EPIC)
        self.assertEqual((len(entry['refs']), entry['exhausted']), (2, True))
        asked = self.story(EPIC)['ask']
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == asked['qid'])
        self.assertEqual((q['kind'], q['recommend'], q['options']), (
            'question', None, ['Stop the flow', 'Try again']))
        self.assertEqual(q['question'], conductasks.ask_text(CI, self.flow, EPIC))
        self.assertNotIn(conductstop.BLOCKS_ONLY, q['reason'])
        self.assertNotIn('story', q['question'])  # the ids of the flow only
        # no reply: nothing answers it and the flow stays active
        self.assertEqual(questions.sweep(self.flow)[0]['state'], 'open')
        self.assertIsNone(conductend.wait_ask(self.conductor, EPIC, self.story(EPIC)))
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_the_stop_of_the_user_stops_the_flow_and_try_again_starts_a_new_cycle(self):
        self.conflict()
        for _ in range(2):
            self.assertEqual(self.handle(MERGE), WAIT)
            ref = self.cycle(MERGE, EPIC)['refs'][-1]
            self.model_ends(ref, {'outcome': 'fixed', 'summary': 'merged'})
            self.assertEqual(self.handle(MERGE), WAIT)
        self.assertEqual(self.handle(MERGE), WAIT)
        asked = self.story(EPIC)['ask']
        self.assertEqual(asked['why'], MERGE)
        self.choose(asked['qid'], 'Try again')
        self.assertIsNone(conductend.wait_ask(self.conductor, EPIC, self.story(EPIC)))
        self.assertEqual(conductfix.used(self.cycle(MERGE, EPIC)), 0)  # a new cycle
        self.assertEqual(self.handle(MERGE), WAIT)
        self.assertEqual(len(self.cycle(MERGE, EPIC)['refs']), 3)
        for _ in range(2):
            self.model_ends(self.cycle(MERGE, EPIC)['refs'][-1], {'outcome': 'fixed', 'summary': '.'})
            self.assertEqual(self.handle(MERGE), WAIT)
        self.assertEqual(self.handle(MERGE), WAIT)
        self.choose(self.story(EPIC)['ask']['qid'], 'Stop the flow')
        out = conductend.wait_ask(self.conductor, EPIC, self.story(EPIC))
        self.assertEqual(out['conductor'], 'stopped')


if __name__ == '__main__':
    unittest.main()

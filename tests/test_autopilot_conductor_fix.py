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
    cihost, ciwait, common, conductasks, conductend, conductfix, conductor, conductprompt, conductrec,
    conductstop, decide, epicstory, flows, journal, questions)
import autopilot_epicgit  # noqa: E402
import test_autopilot_conductor_fail as fail_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import timer_answer  # noqa: E402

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

    def two_attempts(self, event=CI):
        """Both attempts of the cycle give up, and the user wants one more try each time."""
        self.gives_up(self.first(event), RETRY, event)
        self.assertEqual(self.handle(event), WAIT)
        self.gives_up(self.cycle(event)['refs'][-1], RETRY, event)


class Limits(FixCase):
    """1 + `fix_retries` attempts, then the limit question; `renew` starts a new cycle."""

    def test_the_default_cycle_has_three_attempts_and_a_restart_keeps_the_used_ones(self):
        autopilot_fence.limits(self, decision_retry_delay='0s')  # no fix_retries: the default
        self.two_attempts(CI)
        self.conductor = conductor.Conductor(self.flow, 'test')  # a new process, the same record
        self.assertEqual(self.handle(), WAIT)
        third = self.cycle()['refs'][-1]
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, []))
        self.assertIn('fix attempt 3 of 3',
                      Path(self.decision(third)['job']).read_text(encoding='utf-8'))
        self.gives_up(third, RETRY)
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((len(self.cycle()['refs']), self.asks), (3, [CI]))

    def test_a_new_fix_limit_applies_to_the_cycle_that_runs(self):
        ref = self.first()
        autopilot_fence.limits(self, decision_retry_delay='0s', fix_retries=0)
        self.gives_up(ref, RETRY)
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((self.cycle()['refs'], self.asks), ([ref], [CI]))

    def test_a_cycle_is_idle_before_its_first_attempt_and_at_its_limit_only(self):
        self.assertTrue(conductfix.idle(self.story('1')))
        self.assertEqual(self.handle(), WAIT)  # the first attempt runs
        self.assertFalse(conductfix.idle(self.story('1')))
        self.two_attempts(CI)
        self.assertEqual(self.handle(), WAIT)  # the limit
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
        self.choose(rec['driver_question'], RETRY)
        self.assertEqual(self.handle(), WAIT)
        self.assertEqual((self.cycle()['refs'], self.asks), ([ref], [CI]))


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

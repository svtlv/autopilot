"""conductprogress: a story goes on at its first end stage that is not complete (Story 4).

The classes make the passes of the conductor in this process over the fixtures of
test_autopilot_conductor_end (`EndCase`) and test_autopilot_conductor_epic (`GateCase`): fake story
stages, fake decision models and a fake `gh`. The integration worktree and the worktree of each story
are real Git worktrees of one repository. A model works by hand: the test commits in the worktree,
and then the model ends at its time limit with no result. No CI job and no request is real.

It makes a real Git repository, a bare remote and worktrees for each test: it is in INTEGRATION of
scripts/run_tests.py.
"""
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    ciwait, conductci, conductfix, conductprogress, conductrec, decide, decidecheck, epicstory,
    flows, publish, retry)
import autopilot_epicgit  # noqa: E402
import autopilot_fakegh  # noqa: E402
import test_autopilot_conductor_end as end_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_epic as gate_tests  # noqa: E402
from test_autopilot_conductor_end import FILES, RETRY, request, run_check  # noqa: E402

CI, MERGE, EPIC = conductfix.CI, conductfix.MERGE, epicstory.EPIC_ID
PASSED = conductci.tests_of
git = autopilot_epicgit.git


class TimeLimit:
    """The end of a decision model with no result."""

    def times_out(self, ref, status='failed'):
        """The model of the decision reached its time limit (or `AP stop` ended it)."""
        self.end(self.decision(ref)['session'], status=status, last_error='timeout')

    def limits(self, **values):
        autopilot_fence.limits(self, **{'decision_retry_delay': '0s', 'fix_retries': 1, **values})

    def assert_committed(self, ref):
        """The decision has one start, no question and the class `committed`."""
        rec = self.decision(ref)
        self.assertEqual(
            (rec['state'], rec['outcome'], rec['problem'], len(rec['starts']),
             rec['driver_question']), ('settled', 'gave-up', decidecheck.COMMITTED, 1, None))


class ResumeCase(TimeLimit, end_tests.EndCase):
    """Story 1 in a real worktree of the repository, next to the real integration worktree."""

    def setUp(self):
        self.on_remote = {}  # branch: a commit that somebody pushed there by hand
        super().setUp()
        self.tree = autopilot_epicgit.build(self, pr=None)
        self.limits()

    def fake_open(self, flow, sid):
        wt = Path(self.tmp.name) / 'wt' / sid
        if not wt.exists():
            git(self.repo, 'worktree', 'add', '-q', '-b', f'story/{sid}', str(wt),
                autopilot_epicgit.BRANCH)
        return super().fake_open(flow, sid)

    def fake_remote_sha(self, folder, remote, branch):
        return self.on_remote.get(branch) or super().fake_remote_sha(folder, remote, branch)

    def model_publishes(self):
        with decide.in_folder(self.worktree('1')):
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))

    def model_merges_epic(self):
        """The model merges the epic branch into the story branch and commits; the new tip."""
        git(self.worktree('1'), 'merge', '-q', '--no-ff', '--no-edit', autopilot_epicgit.BRANCH)
        return git(self.worktree('1'), 'rev-parse', 'HEAD')

    def failed_checks(self):
        """The first `ci-failed` attempt of story 1 runs; its ref."""
        self.to_ci()
        self.checks_fail()
        self.assertIsNone(self.advance())
        return self.newest(CI)

    def conflict(self):
        """The merge of story 1 stopped on a conflict with a new commit of the epic: (ref of the
        first attempt, the commit that conflicted, the commit of the epic)."""
        self.to_merge()
        other = self.tree.work({'epic.txt': 'epic\n'}, push=False)
        self.conflicts['1'] = FILES
        self.assertIsNone(self.advance())
        return self.newest(MERGE), self.step_info()['published_sha'], other

    def used(self, event):
        return conductfix.used(self.cycle(event))

    def merged(self):
        return [sha for _, sha, _, _ in self.merges]


class Timeout(ResumeCase):
    """A fix model that ends at its time limit after its commit."""

    def test_between_the_commit_and_the_publish_of_a_fix_of_the_checks(self):
        ref = self.failed_checks()
        fix = self.commit('1', 'fix.txt')
        self.times_out(ref)
        self.assertIsNone(self.advance())
        self.assert_committed(ref)
        self.assertEqual((self.stage(), self.cycle(CI)['taken'], self.used(CI)), ('ran', ref, 1))
        self.checks_pass()
        self.advance()  # the publish of the commit, then its own CI wait
        self.assertEqual((self.stage(), self.story()['ci']['sha'], len(self.publishes)),
                         ('ci', fix, 2))
        self.advance()
        self.assertEqual((self.stage(), self.used(CI)), ('merge', 0))  # the fix works: a new cycle
        self.advance()
        self.advance()
        self.assertEqual((self.states()['1'], self.merged(), self.stage()), ('done', [fix], 'ended'))
        self.assertEqual((self.decisions(CI), self.open_questions()), ([ref], []))
        progress = self.story()['progress']
        self.assertEqual(progress['publish'], {'sha': fix, 'pr': request('1')})
        self.assertEqual(progress['merge'], {'sha': fix, 'epic': f'merged-{fix}'})

    def test_between_the_commit_and_the_publish_of_a_conflict_fix(self):
        ref, old, other = self.conflict()
        fix = self.model_merges_epic()
        self.times_out(ref)
        self.advance()
        self.assert_committed(ref)
        self.assertEqual(self.story()['progress']['conflict'], {'story': old, 'epic': other})
        self.assertEqual((self.stage(), self.cycle(MERGE)['taken']), ('ran', ref))
        for stage in ('ci', 'merge', 'merge'):  # publish, checks, merge
            self.advance()
            self.assertEqual(self.stage(), stage)
        self.assertEqual((self.merged(), self.states()['1']), ([old, fix], 'done'))
        self.assertEqual((self.decisions(MERGE), self.open_questions()), ([ref], []))

    def test_between_the_publish_and_the_merge_with_a_restart_at_each_stage(self):
        ref, old, _ = self.conflict()
        fix = self.model_merges_epic()
        self.model_publishes()
        self.times_out(ref)
        published = len(self.publishes)
        for stage in ('ran', 'ci', 'merge', 'merge'):
            self.restart()
            self.advance()
            self.assertEqual((self.stage(), self.used(MERGE)), (stage, 1))
        self.assertEqual((self.merged(), len(self.publishes)), ([old, fix], published))
        self.assertEqual((self.states()['1'], self.decisions(MERGE)), ('done', [ref]))

    def test_a_fixed_outcome_with_no_merge_goes_on_with_its_commit(self):
        ref, _, _ = self.conflict()
        self.model_merges_epic()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'resolved it'})
        self.advance()
        self.assertEqual((self.decision(ref)['problem'], self.stage()), ('no-merge', 'ran'))
        self.assertEqual(self.decisions(MERGE), [ref])

    def test_a_commit_during_the_delay_of_the_retry_starts_no_model(self):
        self.limits(decision_retry_delay='5m')
        ref = self.failed_checks()
        self.times_out(ref)
        self.advance()
        self.assertEqual(self.decision(ref)['state'], 'waiting')
        self.commit('1', 'fix.txt')
        self.advance()
        self.assert_committed(ref)
        self.assertEqual(self.stage(), 'ran')

    def test_a_commit_while_the_question_waits_cancels_the_question(self):
        ref = self.failed_checks()
        qid = self.model_gives_up(ref)
        self.advance()
        self.assertEqual([q['qid'] for q in self.open_questions()], [qid])
        problem = f"decision:1:{ref.partition('.')[2]}"
        self.assertEqual(retry.problems(self.flow)[problem]['state'], retry.OPEN)
        self.commit('1', 'fix.txt')
        self.advance()
        self.assertEqual((self.stage(), self.open_questions()), ('ran', []))
        self.assertEqual(retry.problems(self.flow)[problem]['state'], retry.SOLVED)

    def test_the_commit_of_a_model_that_the_user_stopped_waits_for_the_user(self):
        ref = self.failed_checks()
        self.commit('1', 'fix.txt')
        self.times_out(ref, status='stopped')
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), len(self.open_questions())), ('ci', 1))
        self.choose(self.decision(ref)['driver_question'], RETRY)
        self.advance()
        self.assertEqual((self.stage(), len(self.cycle(CI)['refs'])), ('ci', 2))


class NotReady(ResumeCase):
    """Work that is no complete fix gets a new model start, as before."""

    def goes_on(self, ref):
        self.times_out(ref)
        self.advance()
        rec = self.decision(ref)
        self.assertEqual((rec['state'], len(rec['starts'])), ('running', 2))

    def test_a_commit_with_more_changed_files(self):
        ref = self.failed_checks()
        self.commit('1', 'fix.txt')
        (self.worktree('1') / 'fix.txt').write_text('half done\n', encoding='utf-8')
        self.goes_on(ref)

    def test_a_commit_that_does_not_have_the_commit_of_the_epic(self):
        ref, _, _ = self.conflict()
        self.commit('1', 'other.txt')
        self.goes_on(ref)

    def test_a_merge_that_is_still_open(self):
        ref, _, _ = self.conflict()
        git(self.worktree('1'), 'merge', '-q', '--no-ff', '--no-commit', autopilot_epicgit.BRANCH)
        self.goes_on(ref)


class SameCycle(ResumeCase):
    """The commit of a used attempt goes through the stages in the same fix cycle."""

    def taken(self):
        """A conflict fix that ended at its time limit is published and its checks passed: the next
        pass merges it. The ref of the attempt."""
        ref, _, _ = self.conflict()
        self.model_merges_epic()
        self.times_out(ref)
        for _ in range(3):
            self.advance()
        self.assertEqual((self.stage(), self.used(MERGE)), ('merge', 1))
        return ref

    def test_a_new_conflict_starts_the_next_attempt(self):
        ref = self.taken()
        other = self.tree.work({'more.txt': 'more\n'}, push=False)
        self.conflicts['1'] = FILES
        self.advance()
        self.assertEqual((len(self.merges), self.used(MERGE)), (2, 2))
        self.assertNotEqual(self.newest(MERGE), ref)
        self.assertEqual(self.story()['progress']['conflict'],
                         {'story': self.step_info()['published_sha'], 'epic': other})
        self.assertIn('fix attempt 2 of 2', Path(
            self.decision(self.newest(MERGE))['job']).read_text(encoding='utf-8'))

    def test_a_publish_again_and_a_recheck_keep_the_used_attempts(self):
        ref = self.taken()
        self.commit('1', 'by-hand.txt')  # `publish_again`: a commit that is not published
        self.advance()
        self.assertEqual((self.stage(), self.cycle(MERGE)['taken'], self.used(MERGE)),
                         ('ran', ref, 1))
        self.advance()
        self.advance()
        self.assertEqual(self.stage(), 'merge')
        self.commit('1', 'and-more.txt')
        self.model_publishes()  # `recheck`: a published commit with no checks
        self.advance()
        self.assertEqual((self.stage(), self.cycle(MERGE)['taken'], self.used(MERGE)),
                         ('ci', ref, 1))
        self.advance()
        self.advance()
        self.assertEqual((self.states()['1'], self.decisions(MERGE)), ('done', [ref]))

    def test_failed_checks_of_the_commit_start_the_next_attempt_and_then_the_limit_question(self):
        ref = self.failed_checks()
        for count, name in enumerate(('one.txt', 'two.txt'), 1):
            self.assertEqual(self.used(CI), count)
            self.commit('1', name)
            self.times_out(self.newest(CI))
            for _ in range(3):  # the commit is taken, published, and its checks fail
                self.advance()
        self.assertEqual((len(self.decisions(CI)), self.used(CI)), (2, 2))
        self.assertNotEqual(self.newest(CI), ref)
        self.asked(CI)


class Facts(ResumeCase):
    """The four facts, and the first stage that is not complete."""

    def stage_of(self, event, head):
        return conductprogress.open_stage(self.flow, '1', event, head)

    def test_each_fact_opens_its_own_stage(self):
        self.to_ci()
        head = self.step_info()['published_sha']
        self.assertEqual(self.stage_of(CI, head), 'fix')
        fix = self.commit('1', 'fix.txt')
        self.assertEqual(self.stage_of(CI, head), 'ran')
        self.model_publishes()
        self.assertEqual(self.stage_of(CI, head), 'ci')
        self.on_remote['story/1'] = head  # the request has another head than the record says
        self.assertEqual(self.stage_of(CI, head), 'ran')
        self.on_remote.clear()
        with mock.patch.object(ciwait, 'look_up',
                               return_value={'result': 'passed', 'head': fix}):
            conductrec.update_story(self.flow, '1',
                                    ci=conductci.new(request('1'), fix))
            self.advance()
        self.assertEqual(self.stage_of(CI, head), 'merge')
        self.commit('1', 'later.txt')  # another commit has no result
        self.model_publishes()
        self.assertEqual(self.stage_of(CI, head), 'ci')
        git(self.tree.worktree, 'merge', '-q', '--ff-only', 'story/1')
        self.assertEqual(self.stage_of(CI, head), 'merge')


class Results(ResumeCase):
    """A test result belongs to one commit and one request."""

    def head_checks(self, head, *rows):
        self.answer_file.write_text(autopilot_fakegh.answer(*rows, head=head))

    def tests(self):
        return self.story()['progress']['tests']

    def test_only_a_pass_of_the_recorded_commit_is_kept(self):
        self.to_ci()
        sha = self.step_info()['published_sha']
        self.head_checks('f' * 40, run_check('SUCCESS'))  # the host shows another head
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['checks']['result'], self.tests()),
                         ('ci', None, None))
        self.checks_pass()  # the host shows no head: the result counts, and nothing is kept
        self.advance()
        self.assertEqual((self.stage(), self.tests()), ('merge', None))
        conductrec.update_story(self.flow, '1', stage='ran', ci=None)
        self.advance()
        self.head_checks(sha, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.stage(), self.tests()), ('merge', PASSED(request('1'), sha)))

    def test_a_kept_pass_needs_no_lookup_and_a_new_commit_needs_its_own_checks(self):
        self.to_ci()
        self.head_checks(self.step_info()['published_sha'], run_check('SUCCESS'))
        self.advance()
        self.checks_run()
        lookups = self.lookups()
        conductrec.update_story(self.flow, '1', stage='ran', ci=None)  # the same commit again
        self.restart()
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), self.lookups()), ('merge', lookups))
        new = self.commit('1', 'new.txt')
        self.advance()  # `behind`: back to the publish
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.lookups(), self.merges),
                         ('ci', new, lookups + 1, []))

    def test_a_push_by_hand_during_the_wait_goes_to_the_publish(self):
        self.to_ci()
        pushed = 'a' * 40
        self.head_checks(pushed, run_check('SUCCESS'))
        self.on_remote['story/1'] = pushed
        self.advance()
        self.assertEqual((self.stage(), self.merges), ('ran', []))

    def test_the_check_of_a_fix_takes_no_result_of_another_head(self):
        ref = self.failed_checks()
        fix = self.commit('1', 'fix.txt')
        self.model_publishes()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.head_checks('f' * 40, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.decision(ref)['state'], self.tests()), ('checking', None))
        self.head_checks(fix, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.stage(), self.tests()), ('merge', PASSED(request('1'), fix)))


class EpicCommit(TimeLimit, gate_tests.GateCase):
    """The epic: the driver pushes a commit that the fix model did not push."""

    def setUp(self):
        super().setUp()
        self.limits()

    def conflict(self):
        """The base conflicts with the epic branch: the ref of the first attempt."""
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.assertIsNone(self.step())
        return self.ref(MERGE)

    def resolved(self):
        """The model committed the merge, did not push it and reached its time limit; the ref."""
        ref = self.conflict()
        self.git.model_merges(push=False, resolve={'README.md': 'both\n'})
        self.assertNotEqual(self.git.remote_head(), self.git.head())
        self.times_out(ref)
        self.assertIsNone(self.step())
        self.assert_committed(ref)
        return ref

    def epic_cycle(self, event):
        return conductfix.entry_of(conductrec.story(self.record(), EPIC), event)

    def test_a_merge_with_no_push_is_pushed_and_the_flow_is_done(self):
        ref = self.resolved()
        self.assertEqual(self.epic_cycle(MERGE)['taken'], ref)
        self.restart()
        self.assertIsNone(self.step())
        self.assertEqual(self.git.remote_head(), self.git.head())
        self.assertEqual(conductfix.used(self.epic_cycle(MERGE)), 0)  # the cycle is over
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.decisions(MERGE), self.merge_commits()), ([ref], 1))

    def test_a_merge_with_no_push_ends_the_wait_of_a_story_that_is_left(self):
        self.resolved()
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='queued')
        self.assertIsNone(self.step())
        self.assertEqual(self.git.remote_head(), self.git.head())
        self.assertEqual(conductfix.used(self.epic_cycle(MERGE)), 0)

    def test_a_base_that_conflicts_again_starts_the_next_attempt_of_the_cycle(self):
        ref = self.resolved()
        self.git.move_base({'README.md': 'base again\n'})
        self.assertIsNone(self.step())
        entry = self.epic_cycle(MERGE)
        self.assertEqual((len(entry['refs']), conductfix.used(entry), entry['refs'][0]), (2, 2, ref))
        self.assertTrue(self.git.merge_open())

    def test_a_fix_of_the_checks_with_no_push_is_pushed_and_tested(self):
        self.head_checks(run_check('FAILURE'))
        for _ in range(3):
            self.step()
        ref = self.ref(CI)
        fix = self.git.work({'fix.txt': 'fixed\n'}, push=False)
        self.times_out(ref)
        self.step()
        self.assert_committed(ref)
        self.head_checks(run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.git.remote_head(), self.epic_ci()['sha'], self.decisions(CI)),
                         (fix, fix, [ref]))


if __name__ == '__main__':
    unittest.main()

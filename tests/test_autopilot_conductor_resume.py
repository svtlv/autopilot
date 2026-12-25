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
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductci, conductfix, conductprogress, conductrec, decide, decidecheck, epicstory,
    flows, openmerge, publish, retry)
import autopilot_epicgit  # noqa: E402
import autopilot_fakegh  # noqa: E402
import test_autopilot_conductor_end as end_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_epic as gate_tests  # noqa: E402
from test_autopilot_conductor_end import (  # noqa: E402
    FILES, RETRY, TRY_AGAIN, request, run_check)
from test_autopilot_conductor_prompt import timer_answer  # noqa: E402

CI, MERGE, EPIC = conductfix.CI, conductfix.MERGE, epicstory.EPIC_ID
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
            there = git(self.repo, 'branch', '--list', f'story/{sid}')
            git(self.repo, 'worktree', 'add', '-q', *(
                (str(wt), f'story/{sid}') if there
                else ('-b', f'story/{sid}', str(wt), autopilot_epicgit.BRANCH)))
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

    def test_a_commit_of_the_owner_during_the_delay_is_not_taken(self):
        self.limits(decision_retry_delay='5m')
        ref = self.failed_checks()
        self.times_out(ref)
        self.advance()
        published = len(self.publishes)
        self.commit('1', 'by-owner.txt')
        self.advance()
        self.assertEqual(self.decision(ref)['state'], 'waiting')
        with mock.patch.object(common, 'now', return_value=time.time() + 600):
            self.advance()
        self.assertEqual(len(self.decision(ref)['starts']), 2)
        self.times_out(ref)  # the second start makes no commit
        self.advance()
        rec = self.decision(ref)
        self.assertEqual((rec['state'], rec['problem']), ('settled', 'session-failed'))
        self.assertEqual((self.stage(), len(self.publishes), len(self.open_questions())),
                         ('ci', published, 1))

    def waits_with_a_commit_of_the_owner(self):
        """The driver question waits, and then the owner commits a part of a fix: (ref, qid,
        the publishes before)."""
        ref = self.failed_checks()
        qid = self.model_gives_up(ref)
        self.advance()
        published = len(self.publishes)
        self.commit('1', 'part.txt')
        self.advance()
        return ref, qid, published

    def test_a_commit_of_the_owner_while_the_question_waits_needs_try_again(self):
        ref, qid, published = self.waits_with_a_commit_of_the_owner()
        self.assertEqual([q['qid'] for q in self.open_questions()], [qid])
        problem = f"decision:1:{ref.partition('.')[2]}"
        self.assertEqual(retry.problems(self.flow)[problem]['state'], retry.OPEN)
        self.assertEqual((self.stage(), len(self.publishes)), ('ci', published))
        self.choose(qid, RETRY)
        self.advance()
        self.assertEqual((self.stage(), self.open_questions()), ('ran', []))
        self.assertEqual(retry.problems(self.flow)[problem]['state'], retry.SOLVED)
        self.assertEqual(self.decisions(CI), [ref])

    def test_the_timer_is_no_answer_of_the_owner_for_the_commit_of_the_owner(self):
        _, qid, published = self.waits_with_a_commit_of_the_owner()
        timer_answer(self.flow, qid)
        self.advance()
        self.assertEqual((self.states()['1'], len(self.publishes)), ('blocked', published))

    def resume_ends(self, ref):
        """`AP resume` of the newest session of the decision, which then ends with no new result."""
        old, new = self.decision(ref)['session'], '20991231-235959-decide-beef'
        self.make_session(self.flow, new, kind='decide', restore_from=old,
                          created=common.now() + 1)
        common.write_json(self.folder(new) / 'state.json', {'status': 'failed'})

    def test_a_commit_of_the_model_after_a_resume_is_taken(self):
        self.limits(decision_retry_delay='5m')
        ref = self.failed_checks()
        self.times_out(ref)
        self.advance()
        self.assertEqual(self.decision(ref)['state'], 'waiting')
        fix = self.commit('1', 'fix.txt')  # the resumed model
        self.resume_ends(ref)
        self.advance()
        self.assert_committed(ref)
        self.assertEqual((self.decision(ref)['end_head'], self.stage()), (fix, 'ran'))

    def test_a_commit_of_the_owner_during_the_check_keeps_the_end(self):
        ref = self.failed_checks()
        first = self.commit('1', 'fix.txt')
        self.model_publishes()
        self.checks_run()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.advance()
        self.commit('1', 'owner.txt')
        self.advance()
        self.assertEqual(self.decision(ref)['end_head'], first)

    def test_a_resume_during_the_check_records_the_end_again(self):
        ref = self.failed_checks()
        first = self.commit('1', 'fix.txt')
        self.model_publishes()
        self.checks_run()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.advance()
        rec = self.decision(ref)
        self.assertEqual((rec['state'], rec['end_head']), ('checking', first))
        more = self.commit('1', 'more.txt')  # the resumed model
        self.resume_ends(ref)
        self.advance()
        self.assertEqual(self.decision(ref)['end_head'], more)

    def test_a_record_with_no_end_head_takes_no_commit_and_gives_no_error(self):
        ref = self.failed_checks()
        qid = self.model_gives_up(ref)
        self.advance()
        with decide.record_lock(*decide.parse_ref(ref)):
            rec = self.decision(ref)
            del rec['end_head']
            for begun in rec['starts']:
                del begun['head']
            decide.save(rec)
        self.commit('1', 'fix.txt')
        self.advance()
        self.assertEqual((self.stage(), [q['qid'] for q in self.open_questions()]), ('ci', [qid]))

    def older_version(self, event, ref, work):
        """The decision has no `head`: the commit that failed or conflicted counts then."""
        with decide.record_lock(*decide.parse_ref(ref)):
            rec = self.decision(ref)
            self.assertTrue(rec.pop('head'))
            decide.save(rec)
        self.assertIsNone(conductprogress.fix_commit(self.flow, '1', event))
        work()
        self.times_out(ref)
        self.advance()
        self.assert_committed(ref)
        self.assertEqual((self.stage(), self.cycle(event)['taken']), ('ran', ref))

    def test_a_fix_of_the_checks_of_an_older_version_is_found(self):
        self.older_version(CI, self.failed_checks(), lambda: self.commit('1', 'fix.txt'))

    def test_a_conflict_fix_of_an_older_version_is_found(self):
        self.older_version(MERGE, self.conflict()[0], self.model_merges_epic)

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

    def test_the_entry_of_an_older_conflict_does_not_count(self):
        """The commit has the epic commit of that conflict, and not the one that conflicts now."""
        _, old, other = self.conflict()
        story = conductrec.story(self.record(), '1')
        conductrec.update_story(self.flow, '1', progress=conductrec.stage_progress(
            story, conflict={'story': '0' * 40, 'epic': git(self.repo, 'rev-parse', f'{other}~1')}))
        self.commit('1', 'other.txt')
        self.assertIsNone(conductprogress.fix_commit(self.flow, '1', MERGE, old))
        fix = self.model_merges_epic()
        self.assertEqual(conductprogress.fix_commit(self.flow, '1', MERGE, old), fix)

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

    def test_failed_checks_of_the_commit_start_the_next_attempt_and_then_block_the_story(self):
        ref = self.failed_checks()
        for count, name in enumerate(('one.txt', 'two.txt'), 1):
            self.assertEqual(self.used(CI), count)
            self.commit('1', name)
            self.times_out(self.newest(CI))
            for _ in range(3):  # the commit is taken, published, and its checks fail
                self.advance()
        self.assertEqual((len(self.decisions(CI)), self.used(CI)), (2, 2))
        self.assertNotEqual(self.newest(CI), ref)
        self.advance()
        self.assertEqual((self.states()['1'], self.story()['ask'], len(self.problems())),
                         ('blocked', None, 1))


class Requeue(ResumeCase):
    """A story that the user queues again goes on with its done run. An open merge in its worktree is
    never published, and no new plan starts on it."""

    def queue_again(self):
        flows.set_step(self.flow, '1', 'blocked', reason='by hand')
        self.advance()
        flows.set_step(self.flow, '1', 'queued')

    def readme(self, wt, text):
        """A commit of README.md in the worktree."""
        (wt / 'README.md').write_text(text, encoding='utf-8')
        git(wt, 'commit', '-qam', text.strip())

    def merges_epic(self):
        """A merge of the epic branch stops on README.md in the worktree of story 1, with more.txt
        staged: the commit of the epic."""
        self.readme(self.worktree('1'), 'story\n')
        tip = self.tree.work({'README.md': 'epic\n', 'more.txt': 'more\n'}, push=False)
        git(self.worktree('1'), 'merge', '--no-ff', autopilot_epicgit.BRANCH, check=False)
        self.assertEqual(self.open_merge(), tip)
        return tip

    def merges_other(self):
        """A merge of a branch that the epic does not have, with a staged file of a model."""
        other, wt = Path(self.tmp.name) / 'other', self.worktree('1')
        git(self.repo, 'worktree', 'add', '-q', '-b', 'other', str(other), autopilot_epicgit.BRANCH)
        self.readme(other, 'other\n')
        git(wt, 'merge', '-q', '--no-ff', '--no-commit', 'other')
        (wt / 'work.txt').write_text('work\n', encoding='utf-8')
        git(wt, 'add', 'work.txt')

    def open_merge(self):
        return openmerge.merge_head(self.worktree('1'))

    def saved(self):
        """(kind, files) of each save of story 1."""
        return [(rec['kind'], sorted(rec['files'])) for _, rec in openmerge.saves(self.flow, '1')]

    def starts(self):
        return [sum(sid == '1' for sid, *_ in found) for found in (self.plans, self.runs)]

    def job(self):
        return Path(self.decision(self.newest(MERGE))['job']).read_text(encoding='utf-8')

    def test_an_open_merge_of_the_epic_ends_before_the_next_publish(self):
        self.to_ci()
        published = self.step_info()['published_sha']
        tip = self.merges_epic()
        self.queue_again()
        self.advance()
        step = self.step_info()
        self.assertEqual((self.stage(), step['state'], step['conflicts'], step['conflict_sha']),
                         ('merge', 'running', ['README.md'], published))
        self.advance()
        self.assertIn(f'A merge of the commit {tip[:12]} is open in this worktree', self.job())
        self.assertEqual((self.open_merge(), len(self.publishes), self.merges, self.saved()),
                         (tip, 1, [], []))
        wt = self.worktree('1')
        (wt / 'README.md').write_text('both\n', encoding='utf-8')
        git(wt, 'commit', '-qam', 'merge the epic')  # the model ends the merge, then its time ends
        fix = git(wt, 'rev-parse', 'HEAD')
        self.times_out(self.newest(MERGE))
        for _ in range(4):  # its commit is taken, published, tested and merged
            self.advance()
        self.assertEqual((self.states()['1'], self.merged(), len(self.publishes), self.starts()),
                         ('done', [fix], 2, [1, 1]))

    def test_a_removed_worktree_with_its_branch_needs_no_new_run(self):
        self.to_ci()
        git(self.repo, 'worktree', 'remove', '--force', str(self.worktree('1')))
        self.queue_again()
        self.advance()
        self.assertEqual((self.stage(), self.states()['1'], self.starts()),
                         ('ran', 'running', [1, 1]))

    def test_a_killed_story_merge_goes_on_with_an_open_merge_in_the_story_worktree(self):
        """`merging`: the published commit goes on, and the work in the worktree is not in it."""
        self.to_merge()
        sha = self.step_info()['published_sha']
        tip = self.merges_epic()
        with flows.edit_flow(self.flow) as info:
            info['steps']['1'].update(state='merging', merging_sha=sha, conflicts=FILES,
                                      conflict_sha=sha)
        self.advance()
        self.assertEqual((self.states()['1'], self.merged(), self.decisions(MERGE)),
                         ('done', [sha], []))
        self.assertEqual(self.open_merge(), tip)

    def test_a_run_with_no_publish_and_an_open_merge_is_not_published(self):
        self.ran()
        tip = self.merges_epic()
        head = git(self.worktree('1'), 'rev-parse', 'HEAD')
        self.queue_again()
        self.advance()
        self.assertEqual((self.stage(), self.step_info()['conflict_sha']), ('merge', head))
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), len(self.decisions(MERGE)), self.publishes, self.open_merge()),
                         ('merge', 1, [], tip))

    def test_another_open_merge_is_saved_and_a_failed_save_asks(self):
        self.to_ci()
        self.merges_other()
        self.queue_again()
        with mock.patch.object(openmerge, 'verified', return_value=False):
            self.advance()
        q = self.asked('worktree')
        self.assertEqual((self.stage(), bool(self.open_merge()), self.saved()),
                         ('worktree', True, []))
        self.answer(q, TRY_AGAIN)
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), self.states()['1'], self.open_merge(), self.saved()),
                         ('ran', 'running', None, [('other', ['README.md', 'work.txt'])]))
        self.assertEqual((len(self.publishes), self.starts()), (1, [1, 1]))

    def merges_nothing(self):
        """An open merge of a new commit of the epic branch that changes no file of the story."""
        self.tree.work({'epic.txt': 'epic\n'}, push=False)
        git(self.worktree('1'), 'merge', '-q', '--no-ff', '--no-commit', '-s', 'ours',
            autopilot_epicgit.BRANCH)
        self.assertTrue(self.open_merge())

    def test_an_open_merge_with_no_change_does_not_skip_the_checks(self):
        """It has no conflict file, so no fix attempt can take it: the publish goes on."""
        self.times_out(self.failed_checks(), 'stopped')
        self.merges_nothing()
        self.queue_again()
        for stage in ('ran', 'ci', 'ci'):
            self.advance()
            self.assertEqual((self.stage(), self.merged()), (stage, []))
        self.assertEqual((self.open_merge(), self.saved()), (None, []))

    def test_an_open_merge_with_no_change_before_a_publish_makes_no_loop(self):
        ref = self.failed_checks()
        fix = self.commit('1', 'fix.txt')
        self.times_out(ref, 'stopped')
        self.queue_again()
        self.advance()
        self.merges_nothing()  # after the start of the story, before its publish
        self.advance()
        self.assertEqual((self.stage(), self.step_info()['published_sha'], self.open_merge()),
                         ('ci', fix, None))

    def test_a_git_failure_is_not_a_merge_with_no_change(self):
        self.ran()
        self.merges_nothing()
        real = openmerge.git

        def broken(wt, *argv, **kw):
            if argv[0] == 'diff':
                raise flows.FlowError('git diff failed')
            return real(wt, *argv, **kw)

        with mock.patch.object(openmerge, 'git', broken):
            self.advance()
        self.asked('publish')
        self.assertEqual((bool(self.open_merge()), self.publishes), (True, []))

    def test_a_run_that_the_user_starts_during_the_question_keeps_its_merge(self):
        run = self.to_ci()
        self.merges_other()
        self.queue_again()
        with mock.patch.object(openmerge, 'verified', return_value=False):
            self.advance()
        new = self.resume(run, 'run')
        self.answer(self.asked('worktree'), TRY_AGAIN)
        for _ in range(3):
            self.advance()
        self.assertEqual((self.stage(), self.story()['run_session'], self.step_info()['session']),
                         ('run', new, new))
        self.assertEqual((bool(self.open_merge()), self.saved(), self.stops), (True, [], []))

    def test_a_new_plan_never_starts_on_an_open_merge(self):
        self.end(self.to_run(), status='failed')
        self.merges_epic()
        self.queue_again()
        with mock.patch.object(openmerge, 'verified', return_value=False):
            self.advance()
        q = self.asked('worktree')
        self.advance()
        self.assertEqual((self.stage(), bool(self.open_merge()), self.starts()),
                         ('worktree', True, [1, 1]))
        self.answer(q, TRY_AGAIN)
        self.advance()
        self.advance()
        self.assertEqual((self.stage(), self.open_merge(), self.saved(), self.starts()),
                         ('plan', None, [('base', ['README.md', 'more.txt'])], [1, 1]))
        self.advance()
        self.assertEqual(self.starts(), [2, 1])

    def test_a_conflict_that_a_timer_blocked_merges_after_a_later_tested_publish(self):
        ref, old, _ = self.conflict()
        qid = self.model_gives_up(ref)
        self.advance()
        timer_answer(self.flow, qid)
        self.advance()
        self.advance()
        step = self.step_info()
        self.assertEqual((step['state'], self.stage(), step['saved_conflict']['conflict_sha']),
                         ('blocked', 'ended', old))
        fix = self.model_merges_epic()  # the user resolves the conflict and publishes it
        self.model_publishes()
        flows.set_step(self.flow, '1', 'queued')
        for stage in ('ran', 'ci', 'merge', 'merge'):
            self.assertEqual(self.merged(), [old])
            self.advance()
            self.assertEqual(self.stage(), stage)
        self.assertEqual((self.states()['1'], self.merged(), len(self.publishes)),
                         ('done', [old, fix], 2))
        self.assertEqual((self.decisions(MERGE), self.starts()), ([ref], [1, 1]))

    def test_a_merge_that_opens_before_the_publish_waits_or_is_saved(self):
        self.ran()
        self.merges_other()
        with mock.patch.object(openmerge, 'verified', return_value=False):
            self.advance()
        self.answer(self.asked('publish'), TRY_AGAIN)
        self.assertEqual((bool(self.open_merge()), self.publishes), (True, []))
        self.advance()
        git(self.worktree('1'), 'merge', '--abort')
        self.merges_epic()
        self.advance()
        self.assertEqual((self.stage(), self.step_info()['conflicts'], self.publishes),
                         ('merge', ['README.md'], []))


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
        self.checks(run_check('SUCCESS'), head=fix)
        conductrec.update_story(self.flow, '1', ci=conductci.new(request('1'), fix))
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
        self.checks(*rows)
        self.host_has(request('1'), headRefOid=head)

    def result_of(self, sha):
        """The result in the CI record of the commit sha."""
        return conductrec.commit(self.record(), sha)['result']

    def test_only_a_pass_of_the_recorded_commit_counts(self):
        self.to_ci()
        sha = self.step_info()['published_sha']
        self.head_checks('f' * 40, run_check('SUCCESS'))  # the host shows another head
        self.advance()
        self.assertEqual((self.stage(), self.result_of(sha)), ('ci', None))
        self.head_checks(sha, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.stage(), self.result_of(sha)), ('merge', 'passed'))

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

    def test_a_publish_by_hand_during_the_wait_starts_the_checks_of_its_commit(self):
        self.to_ci()
        new = self.commit('1', 'new.txt')
        self.model_publishes()  # the user runs `AP publish`: the record has the old commit
        self.head_checks(new, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.merges), ('ci', new, []))
        for _ in range(3):
            self.advance()
        self.assertEqual((self.states()['1'], self.merged()), ('done', [new]))

    def test_a_publish_by_hand_during_the_wait_of_a_fix_keeps_the_used_attempts(self):
        ref = self.failed_checks()
        fix = self.commit('1', 'fix.txt')
        self.model_publishes()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.checks_run()
        with mock.patch.object(decidecheck, 'time_left', return_value=0):
            self.advance()  # slow checks: the same cycle waits for them
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.used(CI)), ('ci', fix, 1))
        new = self.commit('1', 'new.txt')
        self.model_publishes()
        self.head_checks(new, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.stage(), self.story()['ci']['sha'], self.used(CI)), ('ci', new, 1))
        self.advance()
        self.assertEqual((self.stage(), self.result_of(new)), ('merge', 'passed'))

    def test_the_check_of_a_fix_takes_no_result_of_another_head(self):
        ref = self.failed_checks()
        fix = self.commit('1', 'fix.txt')
        self.model_publishes()
        self.model_ends(ref, {'outcome': 'fixed', 'summary': 'fixed the test'})
        self.head_checks('f' * 40, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.decision(ref)['state'], self.result_of(fix)), ('checking', None))
        self.head_checks(fix, run_check('SUCCESS'))
        self.advance()
        self.assertEqual((self.stage(), self.result_of(fix)), ('merge', 'passed'))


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

    def refused_with_a_story_left(self, problem):
        """The driver cannot push the committed merge, and a story is left: one question, and one
        note for it. `Try again` of the user goes on."""
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='queued')
        for _ in range(3):
            self.assertIsNone(self.step())
        why, q = self.epic_ask()
        self.assertEqual((why, openmerge.base_first(self.flow)), ('epic-publish', True))
        [note] = self.notes('the conductor could not bring the base into the epic branch')
        self.assertIn(problem, note['reason'])
        return q

    def goes_on(self, q):
        self.answer(q, TRY_AGAIN)
        self.step()
        self.step()
        self.assertEqual((self.git.remote_head(), openmerge.base_first(self.flow)),
                         (self.git.head(), False))

    def test_a_file_that_the_model_left_asks_the_user_while_a_story_is_left(self):
        autopilot_fence.limits(self, worktree_retries=1, worktree_retry_delay='0s')
        self.resolved()
        scratch = self.git.worktree / 'scratch.txt'
        scratch.write_text('notes\n', encoding='utf-8')
        with flows.edit_flow(self.flow) as info:
            info['steps']['3'].update(state='queued')
        self.assertIsNone(self.step())  # the first look: the driver waits for a clean worktree
        self.is_open()
        for _ in range(2):
            self.assertIsNone(self.step())
        why, q = self.epic_ask()
        self.assertEqual((why, openmerge.base_first(self.flow)), ('epic-publish', True))
        [problem] = [note for note in retry.problems(self.flow).values()
                     if note['class'] == 'worktree']
        self.assertEqual(problem['names'][0], 'scratch.txt')
        self.assertEqual(self.epics, [])
        self.assertFalse(flows.load_flow(self.flow)['epic'].get('pr'))  # no final request while a story is left
        scratch.unlink()
        self.goes_on(q)

    def test_a_push_that_the_remote_refuses_asks_the_user_while_a_story_is_left(self):
        self.resolved()
        mine, tree = self.git.head(), self.git.worktree
        git(tree, 'checkout', '-q', '--detach', 'HEAD~1')
        (tree / 'host.txt').write_text('host\n', encoding='utf-8')
        git(tree, 'add', 'host.txt')
        git(tree, 'commit', '-qm', 'by hand')
        git(tree, 'push', '-q', 'origin', f'HEAD:{autopilot_epicgit.BRANCH}')
        theirs = git(tree, 'rev-parse', 'HEAD')
        git(tree, 'checkout', '-q', autopilot_epicgit.BRANCH)
        self.assertEqual(self.git.head(), mine)
        q = self.refused_with_a_story_left('never forced')
        self.assertEqual(self.git.remote_head(), theirs)
        git(tree, 'merge', '-q', '--no-edit', theirs)
        self.goes_on(q)

    def test_the_open_merge_names_the_base_commit_also_after_the_base_moved(self):
        self.conflict()
        opened = openmerge.merge_head(self.git.worktree)
        self.assertNotEqual(self.git.move_base({'base.txt': 'later\n'}), opened)
        conductprogress.save_conflict(self.flow, EPIC)
        self.assertEqual(conductrec.story(self.record(), EPIC)['progress']['conflict']['epic'],
                         opened)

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

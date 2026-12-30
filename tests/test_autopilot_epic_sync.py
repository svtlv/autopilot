"""epicsync.sync: the base branch goes into epic/<slug> with a merge commit and a normal push.

The repository, its bare remote and the epic worktree are real (the fixture EpicRepo). A change of
the base is a commit that the test pushes to the remote from the main checkout. No gh, no model.
The kill test of the two crash points is in test_autopilot_kill (EpicSyncKill).

It makes a real Git repository with a bare remote for each test, so the file is in INTEGRATION of
scripts/run_tests.py.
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
    common, conductpush, epicstory, epicsync, flows, netwait, openmerge, remotes, retry, steps)
from test_autopilot_flows import git  # noqa: E402
from test_autopilot_steps import EPIC, EpicRepo  # noqa: E402


class SyncCase(EpicRepo):
    """An epic that started: its branch is pushed, its worktree is clean."""

    def setUp(self):
        super().setUp()
        self.flow, started = self.start()
        self.wt = Path(started['worktree'])

    def info(self):
        return self.flow_json(self.flow)

    def sync(self):
        return epicsync.sync(self.flow, self.info())

    def move_base(self, files, message='base moves'):
        """A commit on the base branch, pushed to the remote from the main checkout."""
        for name, text in files.items():  # not `work`: it adds the untracked design file too
            (self.repo / name).write_text(text, encoding='utf-8')
        git(self.repo, 'add', '--', *files)
        git(self.repo, 'commit', '-qm', message)
        git(self.repo, 'push', '-q', 'origin', self.branch)
        return git(self.repo, 'rev-parse', 'HEAD')

    def push_from_clone(self, branch):
        """A commit on the branch of the remote that this repository does not have."""
        clone = Path(self.tmp.name) / f'clone-{branch.replace("/", "-")}'
        git(self.repo, 'clone', '-q', '-b', branch, str(self.remote), str(clone))
        tip = self.work(clone, {f'{clone.name}.txt': 'x\n'}, 'from a clone')
        git(clone, 'push', '-q', 'origin', branch)
        return tip

    def head(self):
        return git(self.wt, 'rev-parse', 'HEAD')

    def merge_head(self):
        return steps.git(self.wt, 'rev-parse', '-q', '--verify', 'MERGE_HEAD')[0] == 0


class Merge(SyncCase):
    def test_a_base_that_moved_is_merged_and_pushed(self):
        before = self.head()
        base = self.move_base({'base.txt': 'base\n'})
        out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed'], out['files']),
                         (epicsync.MERGED, True, True, []))
        self.assertEqual(out['head'], self.head())
        self.assertEqual(self.remote_sha(EPIC), self.head())
        self.assertEqual(self.merges(self.flow), [f'Merge {self.branch} into {EPIC}'])
        self.assertEqual(git(self.wt, 'rev-parse', 'HEAD^2'), base)
        self.assertEqual(git(self.wt, 'rev-parse', 'HEAD^1'), before)  # no rebase
        self.assertTrue((self.wt / 'base.txt').is_file())
        self.assertEqual((self.remote_sha(self.branch), git(self.repo, 'rev-parse', self.branch)),
                         (base, base))  # the base is never written
        self.assertEqual(git(self.wt, 'status', '--porcelain', '--untracked-files=no'), '')

    def test_a_base_that_did_not_move_is_current(self):
        before = self.head()
        out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed'], out['head']),
                         (epicsync.CURRENT, False, False, before))
        self.assertEqual(self.merges(self.flow), [])
        self.assertEqual(self.sync()['result'], epicsync.CURRENT)

    def test_an_epic_that_is_ahead_is_pushed_and_a_second_pass_changes_nothing(self):
        self.move_base({'base.txt': 'base\n'})
        self.assertEqual(self.sync()['result'], epicsync.MERGED)
        tip = self.work(self.wt, {'more.txt': 'more\n'}, 'work of the epic')  # not pushed
        out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed']),
                         (epicsync.CURRENT, False, True))
        self.assertEqual(self.remote_sha(EPIC), tip)
        again = self.sync()
        self.assertEqual((again['result'], again['pushed']), (epicsync.CURRENT, False))
        self.assertEqual(len(self.merges(self.flow)), 1)

    def test_a_remote_epic_that_is_ahead_is_taken_first_and_nothing_is_forced(self):
        other = self.work(self.wt, {'host.txt': 'host\n'}, 'pressed on the host')
        git(self.wt, 'push', '-q', 'origin', EPIC)
        git(self.wt, 'reset', '-q', '--hard', 'HEAD~1')  # the worktree is behind the remote
        base = self.move_base({'base.txt': 'base\n'})
        out = self.sync()
        self.assertEqual((out['result'], out['pushed']), (epicsync.MERGED, True))
        self.assertEqual((git(self.wt, 'rev-parse', 'HEAD^1'), git(self.wt, 'rev-parse', 'HEAD^2')),
                         (other, base))
        self.assertEqual(self.remote_sha(EPIC), self.head())

    def test_a_remote_epic_that_both_sides_changed_is_refused_and_stays(self):
        self.work(self.wt, {'host.txt': 'host\n'}, 'pressed on the host')
        git(self.wt, 'push', '-q', 'origin', EPIC)
        theirs = self.remote_sha(EPIC)
        git(self.wt, 'reset', '-q', '--hard', 'HEAD~1')
        mine = self.work(self.wt, {'mine.txt': 'mine\n'}, 'my own work')
        self.move_base({'base.txt': 'base\n'})
        with self.assertRaisesRegex(flows.FlowError, 'never forced'):
            self.sync()
        self.assertEqual(self.remote_sha(EPIC), theirs)
        self.assertTrue(steps.is_ancestor(self.wt, mine, EPIC))  # nothing is lost or rebased


class Ahead(SyncCase):
    """`epicstory.ahead`: has a branch on the remote a commit that `epic/<slug>` does not have?"""

    def ahead(self):
        """(the base, the epic branch)."""
        return tuple(epicstory.ahead(self.info(), name) for name in (self.branch, EPIC))

    def test_a_branch_with_nothing_new_is_not_ahead_and_needs_no_fetch(self):
        self.work(self.wt, {'more.txt': 'more\n'}, 'not pushed')
        with mock.patch.object(remotes, 'fetch_pushed') as fetch:
            self.assertEqual(self.ahead(), (False, False))
            self.assertIs(epicstory.ahead(self.info(), 'gone'), False)  # no such branch there
        fetch.assert_not_called()

    def test_a_new_commit_is_ahead_until_the_sync_takes_it(self):
        self.move_base({'base.txt': 'base\n'})
        self.assertEqual(self.ahead(), (True, False))
        self.assertEqual(self.sync()['result'], epicsync.MERGED)
        self.assertEqual(self.ahead(), (False, False))
        for branch, ahead in ((self.branch, (True, False)), (EPIC, (True, True))):
            tip, head = self.push_from_clone(branch), self.head()
            self.assertEqual((self.ahead(), self.head()), (ahead, head))
            self.assertEqual(self.remote_sha(branch), tip)  # it only reads
        self.sync()
        self.assertEqual(self.ahead(), (False, False))

    def test_a_branch_that_both_sides_changed_is_ahead(self):
        self.push_from_clone(EPIC)
        self.work(self.wt, {'mine.txt': 'mine\n'}, 'my own work')
        self.assertEqual(self.ahead(), (False, True))

    def test_no_answer_of_the_remote_is_none(self):
        self.push_from_clone(EPIC)
        with mock.patch.object(remotes, 'remote_read', return_value=(None, 'no route')):
            self.assertEqual(self.ahead(), (None, None))
        with mock.patch.object(remotes, 'fetch_pushed', return_value=(1, 'no route')):
            self.assertEqual(self.ahead(), (False, None))  # the new commit is not here
        self.assertIsNone(epicstory.ahead({}, EPIC))


class Push(SyncCase):
    """A push of the user to the epic branch: `epicstory.new_push`, `epicstory.push_ends_conflict` and
    `epicsync.take_push`."""

    def solves(self, known=()):
        return epicstory.push_ends_conflict(self.info(), known)

    def push_with_the_base(self):
        """A clone merges the base into the epic branch and pushes it."""
        clone = Path(self.tmp.name) / 'clone-solution'
        git(self.repo, 'clone', '-q', '-b', EPIC, str(self.remote), str(clone))
        git(clone, 'merge', '-q', '--no-ff', '-m', 'merge the base', f'origin/{self.branch}')
        git(clone, 'push', '-q', 'origin', EPIC)
        return git(clone, 'rev-parse', 'HEAD')

    def test_a_head_that_the_driver_knows_is_no_push(self):
        head = self.head()
        self.assertFalse(epicstory.new_push(self.info(), {head}))
        self.assertFalse(epicstory.new_push(self.info(), None))
        self.assertTrue(epicstory.new_push(self.info(), {'another'}))
        self.work(self.wt, {'mine.txt': 'mine\n'}, 'not pushed')
        self.assertFalse(epicstory.new_push(self.info(), {head}))
        self.assertFalse(epicstory.new_push({}, set()))

    def test_only_a_push_with_the_base_and_the_local_head_ends_a_conflict(self):
        self.move_base({'base.txt': 'base\n'})
        self.assertFalse(self.solves())  # equal heads, and the base is not in the branch
        self.push_from_clone(EPIC)
        self.assertFalse(self.solves())  # a push with no base
        self.push_with_the_base()
        self.assertTrue(self.solves())
        self.work(self.wt, {'mine.txt': 'mine\n'}, 'not pushed')
        self.assertFalse(self.solves())  # the push does not have this commit

    def test_a_solution_in_the_epic_worktree_counts_only_with_a_new_head(self):
        self.move_base({'base.txt': 'base\n'})
        self.sync()
        self.assertTrue(self.solves())
        self.assertFalse(self.solves({self.head()}))
        self.assertFalse(self.solves(None))

    def test_a_failed_read_ends_no_conflict(self):
        self.move_base({'base.txt': 'base\n'})
        self.push_with_the_base()
        with mock.patch.object(remotes, 'remote_read', return_value=(None, 'no route')):
            self.assertFalse(self.solves())
        with mock.patch.object(remotes, 'fetch_pushed', return_value=(1, 'no route')):
            self.assertFalse(self.solves())
        self.assertFalse(epicstory.push_ends_conflict({}, set()))

    def test_a_push_goes_in_as_a_fast_forward_only(self):
        tip = self.push_from_clone(EPIC)
        self.assertTrue(epicsync.take_push(self.flow, self.info()))
        self.assertEqual(self.head(), tip)
        self.assertTrue(epicsync.take_push(self.flow, self.info()))  # it is there already
        git(self.wt, 'reset', '-q', '--hard', 'HEAD~1')
        mine = self.work(self.wt, {'mine.txt': 'mine\n'}, 'my own work')
        with self.assertRaisesRegex(flows.FlowError, 'cannot go into'):
            epicsync.take_push(self.flow, self.info())
        self.assertEqual((self.head(), self.remote_sha(EPIC)), (mine, tip))

    def test_a_push_goes_into_no_other_branch_of_the_worktree(self):
        self.push_from_clone(EPIC)
        git(self.wt, 'checkout', '-q', '-b', 'other-work')
        before = self.head()
        with self.assertRaises(flows.FlowError):
            epicsync.take_push(self.flow, self.info())
        self.assertEqual(self.head(), before)

    def test_a_flow_that_another_one_took_over_takes_no_push(self):
        before = self.head()
        self.push_from_clone(EPIC)
        self.edit_flow_json(self.flow, taken_over='another-flow')
        with self.assertRaisesRegex(flows.FlowError, 'took over'):
            epicsync.take_push(self.flow, self.info())
        self.assertEqual(self.head(), before)


class Conflict(SyncCase):
    def conflict(self):
        self.work(self.wt, {'shared.txt': 'epic\n'}, 'epic work')
        git(self.wt, 'push', '-q', 'origin', EPIC)
        self.move_base({'shared.txt': 'base\n'})
        return self.remote_sha(EPIC)

    def test_a_conflict_stays_open_and_pushes_nothing(self):
        pushed = self.conflict()
        out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed'], out['files']),
                         (epicsync.CONFLICT, False, False, ['shared.txt']))
        self.assertTrue(self.merge_head())
        self.assertEqual(self.remote_sha(EPIC), pushed)
        self.assertEqual(self.sync()['files'], ['shared.txt'])  # an open merge is no dirty worktree
        self.assertTrue(self.merge_head())

    def test_a_merge_that_the_decision_committed_is_pushed_and_then_current(self):
        pushed = self.conflict()
        self.assertEqual(self.sync()['result'], epicsync.CONFLICT)
        (self.wt / 'shared.txt').write_text('both\n', encoding='utf-8')  # what the model does
        git(self.wt, 'add', 'shared.txt')
        git(self.wt, 'commit', '-qm', 'resolve the conflict')
        out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed']),
                         (epicsync.CURRENT, False, True))
        self.assertNotEqual(self.remote_sha(EPIC), pushed)
        self.assertEqual(self.remote_sha(EPIC), self.head())
        self.assertEqual(self.sync()['pushed'], False)

    def test_an_open_merge_of_another_branch_is_saved_and_the_sync_goes_on(self):
        self.work(self.wt, {'shared.txt': 'epic\n'}, 'epic work')
        git(self.repo, 'checkout', '-q', '-b', 'other')
        self.move_base({'shared.txt': 'other\n'})  # on the branch `other`: the base stays
        git(self.repo, 'checkout', '-q', self.branch)
        steps.git(self.wt, 'merge', '--no-edit', 'other')
        self.assertTrue(self.merge_head())
        self.move_base({'base.txt': 'base\n'})
        self.assertEqual((self.sync()['result'], self.merge_head()), (epicsync.MERGED, False))
        [(_, rec)] = openmerge.saves(self.flow, 'epic')
        self.assertEqual((rec['kind'], list(rec['files'])), (openmerge.OTHER, ['shared.txt']))


class Dirty(SyncCase):
    def test_a_file_of_the_runner_does_not_refuse_the_sync(self):
        log = self.wt / '.ralphex' / 'progress' / 'progress-x.txt'
        log.parent.mkdir(parents=True)
        log.write_text('log\n', encoding='utf-8')
        self.move_base({'base.txt': 'base\n'})
        self.assertEqual(self.sync()['result'], epicsync.MERGED)
        self.assertTrue(log.is_file())

    def test_an_untracked_copy_of_a_repository_config_does_not_refuse_the_sync(self):
        for name in ('.agrouter/config', '.ralphex/scripts/wrap.sh'):  # `copy_configs` made them
            (self.wt / name).parent.mkdir(parents=True, exist_ok=True)
            (self.wt / name).write_text('x\n', encoding='utf-8')
        self.move_base({'base.txt': 'base\n'})
        self.assertEqual(self.sync()['result'], epicsync.MERGED)

    def test_another_changed_file_refuses_the_sync_and_changes_nothing(self):
        tip = self.remote_sha(EPIC)
        self.move_base({'base.txt': 'base\n'})
        for name, text in (('notes.txt', 'new\n'), ('README.md', 'changed\n')):
            with self.subTest(name=name):
                (self.wt / name).write_text(text, encoding='utf-8')
                with self.assertRaisesRegex(flows.FlowError, rf'not committed \({name}\)'):
                    self.sync()
                self.assertEqual((self.remote_sha(EPIC), self.merges(self.flow)), (tip, []))
                git(self.wt, 'checkout', '-q', '--', 'README.md')
                (self.wt / 'notes.txt').unlink(missing_ok=True)
        self.assertEqual(self.sync()['result'], epicsync.MERGED)


class Network(SyncCase):
    def test_a_base_that_is_not_on_the_remote_is_refused(self):
        self.edit_flow_json(self.flow, base_branch='gone')
        with self.assertRaisesRegex(flows.FlowError, 'base branch gone is not on origin'):
            self.sync()

    def test_a_lost_network_is_offline_and_a_later_pass_goes_on(self):
        self.move_base({'base.txt': 'base\n'})
        before = self.head()
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}), \
                mock.patch.object(remotes, 'remote_read', return_value=(None, 'no route')):
            out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed'], out['head']),
                         (epicsync.OFFLINE, False, False, before))
        notes = (self.state / 'flows' / self.flow / 'decisions.jsonl').read_text(encoding='utf-8')
        self.assertEqual(notes.count('the network is off'), 1)
        self.assertEqual(self.sync()['result'], epicsync.MERGED)

    def test_a_network_that_stays_off_is_a_refusal_and_a_sync_that_works_ends_the_wait(self):
        autopilot_fence.limits(self, network_wait='1h')
        self.move_base({'base.txt': 'base\n'})
        start = common.now()

        def lost(minute):
            with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}), \
                    mock.patch.object(remotes, 'remote_read', return_value=(None, 'no route')), \
                    mock.patch.object(common, 'now', return_value=start + minute * 60):
                return self.sync()['result']
        self.assertEqual([lost(minute) for minute in (0, 30, 59)], [epicsync.OFFLINE] * 3)
        with self.assertRaisesRegex(flows.FlowError, 'check the network'):
            lost(60)
        pid = 'network:epic:merge'
        self.assertEqual(retry.problems(self.flow)[pid]['state'], 'open')
        self.assertEqual(self.sync()['result'], epicsync.MERGED)
        self.assertEqual(retry.problems(self.flow)[pid]['state'], 'solved')
        self.assertEqual(lost(70), epicsync.OFFLINE)  # a second loss has a new start

    def test_a_push_that_fails_with_no_network_leaves_the_merge_for_the_next_pass(self):
        base = self.move_base({'base.txt': 'base\n'})
        with mock.patch.object(steps, 'push_branch', side_effect=flows.FlowError('no route')), \
                mock.patch.object(conductpush, 'offline', return_value=True):
            out = self.sync()
        self.assertEqual((out['result'], out['merged'], out['pushed']),
                         (epicsync.OFFLINE, True, False))
        self.assertEqual(git(self.wt, 'rev-parse', 'HEAD^2'), base)
        self.assertNotEqual(self.remote_sha(EPIC), self.head())
        again = self.sync()  # the merge commit is found, so it is pushed and made once
        self.assertEqual((again['result'], again['merged'], again['pushed']),
                         (epicsync.CURRENT, False, True))
        self.assertEqual((self.remote_sha(EPIC), len(self.merges(self.flow))), (self.head(), 1))

    def test_a_push_that_fails_with_a_network_is_raised(self):
        self.move_base({'base.txt': 'base\n'})
        with mock.patch.object(steps, 'push_branch', side_effect=flows.FlowError('refused')), \
                mock.patch.object(netwait, 'online', return_value=True):
            with self.assertRaisesRegex(flows.FlowError, 'refused'):
                self.sync()


if __name__ == '__main__':
    unittest.main()

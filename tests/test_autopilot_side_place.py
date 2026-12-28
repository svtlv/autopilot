"""Story 3: the work place of a side task (`sideplace`): the `--dir` and `--repo` refusals, the base
of a worktree, the sibling worktree and the count of commits that no other branch holds.

Every test makes its own temporary folder with its own Git repositories and its own state folder.
It starts no conductor: a flow is made in-process with `flows.start_flow`.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import flows, sideplace  # noqa: E402
from autopilot_driver.flows import FlowError  # noqa: E402

GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
          'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=str(cwd), check=True, capture_output=True,
                          text=True).stdout.strip()


def make_repo(path):
    """A repository on `main` with one commit."""
    path.mkdir(parents=True)
    git(path, 'init', '-q')
    git(path, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    commit(path, 'readme.txt', 'readme\n', 'init')
    return path


def commit(repo, name, text, message):
    (Path(repo) / name).write_text(text, encoding='utf-8')
    git(repo, 'add', '--', name)
    git(repo, 'commit', '-qm', message)
    return git(repo, 'rev-parse', 'HEAD')


class PlaceCase(unittest.TestCase):
    """A state folder, a flow in repository `repo`, and room for more folders."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-side-place-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state = self.tmp / 'state'
        env = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state), **GIT_ID})
        env.start()
        self.addCleanup(env.stop)
        self.repo = make_repo(self.tmp / 'work' / 'repo')
        self.flow = flows.start_flow('simple', 'a task', str(self.repo))['flow']

    def record(self, flow=None, **fields):
        """Add fields to the flow.json of a flow."""
        with flows.edit_flow(flow or self.flow) as info:
            info.update(fields)

    def linked(self, name, branch):
        """A linked worktree of the flow repository on a new branch."""
        path = self.tmp / 'work' / name
        git(self.repo, 'worktree', 'add', '-q', '-b', branch, str(path))
        return path

    def refused(self, call, *args, text):
        with self.assertRaises(FlowError) as caught:
            call(self.flow, *args)
        self.assertIn(text, str(caught.exception))
        return str(caught.exception)


class CheckDir(PlaceCase):
    def test_a_folder_outside_git_passes(self):
        free = self.tmp / 'free'
        free.mkdir()
        self.assertEqual(sideplace.check_dir(self.flow, str(free)), free)

    def test_a_folder_of_another_repository_passes(self):
        other = make_repo(self.tmp / 'other')
        self.assertEqual(sideplace.check_dir(self.flow, str(other)), other)

    def test_a_relative_path_a_file_and_a_missing_folder_are_refused(self):
        self.refused(sideplace.check_dir, 'work/repo', text='absolute path')
        self.refused(sideplace.check_dir, str(self.repo / 'readme.txt'), text='not a folder')
        self.refused(sideplace.check_dir, str(self.tmp / 'nothing'), text='not a folder')

    def test_the_state_folder_its_inside_and_its_parent_are_refused(self):
        inner = self.state / 'flows'
        inner.mkdir(parents=True, exist_ok=True)
        for path in (self.state, inner, self.state.parent):
            self.refused(sideplace.check_dir, str(path), text='the state folder')

    def test_the_checkout_of_the_flow_is_refused_also_from_inside_and_from_above(self):
        sub = self.repo / 'sub'
        sub.mkdir()
        for path in (self.repo, sub, self.repo.parent):
            self.refused(sideplace.check_dir, str(path), text=f'the checkout of flow {self.flow}')

    def test_a_story_a_run_and_an_epic_worktree_are_refused(self):
        story = self.linked('story-1', 'story/one')
        run = self.linked('run', 'run/one')
        epic = self.linked('epic', 'epic/x')
        self.record(steps={'1': {'worktree': str(story)}}, run={'path': str(run)},
                    epic={'worktree': str(epic)})
        self.refused(sideplace.check_dir, str(story), text='the worktree of story 1')
        self.refused(sideplace.check_dir, str(run), text='the run worktree')
        self.refused(sideplace.check_dir, str(epic), text='the epic worktree')
        (story / 'sub').mkdir()
        self.refused(sideplace.check_dir, str(story / 'sub'), text='the worktree of story 1')

    def test_the_worktree_of_another_active_flow_is_refused_but_not_of_a_done_flow(self):
        other = flows.start_flow('simple', 'other task', str(self.repo))['flow']
        old = flows.start_flow('simple', 'old task', str(self.repo))['flow']
        busy, finished = self.linked('busy', 'b/one'), self.linked('finished', 'f/one')
        self.record(other, run={'path': str(busy)})
        self.record(old, run={'path': str(finished)}, state='done')
        self.refused(sideplace.check_dir, str(busy), text=f'the run worktree of flow {other}')
        self.assertEqual(sideplace.check_dir(self.flow, str(finished)), finished)
        for state in flows.PAUSE_STATES:  # `flow resume` goes on in its worktrees
            self.record(other, state=state)
            self.refused(sideplace.check_dir, str(busy), text=f'the run worktree of flow {other}')
        self.record(other, state='stopping')
        self.assertEqual(sideplace.check_dir(self.flow, str(busy)), busy)

    def test_a_damaged_record_is_no_reason_and_no_crash(self):
        self.record(steps={'1': 'no object', '2': {'worktree': None}}, run='x', epic=[])
        free = self.tmp / 'free'
        free.mkdir()
        self.assertEqual(sideplace.check_dir(self.flow, str(free)), free)

    def test_an_unknown_flow_is_an_error(self):
        with self.assertRaises(FlowError):
            sideplace.check_dir('flow-20260101-000000-0000', str(self.tmp))


class CheckRepo(PlaceCase):
    def test_the_checkout_of_the_flow_and_another_repository_pass(self):
        other = make_repo(self.tmp / 'other')
        self.assertEqual(sideplace.check_repo(self.flow, str(self.repo)), str(self.repo))
        self.assertEqual(sideplace.check_repo(self.flow, str(other)), str(other))

    def test_a_relative_path_a_missing_folder_and_a_folder_outside_git_are_refused(self):
        free = self.tmp / 'free'
        free.mkdir()
        self.refused(sideplace.check_repo, 'work/repo', text='absolute path')
        self.refused(sideplace.check_repo, str(self.tmp / 'nothing'), text='not a folder')
        self.refused(sideplace.check_repo, str(free), text='top folder of a Git work tree')

    def test_a_folder_below_the_top_of_a_work_tree_is_refused(self):
        sub = self.repo / 'sub'
        sub.mkdir()
        other = make_repo(self.tmp / 'other')
        (other / 'sub').mkdir()
        self.refused(sideplace.check_repo, str(sub), text='top folder of a Git work tree')
        self.refused(sideplace.check_repo, str(other / 'sub'), text='top folder of a Git work tree')

    def test_a_bare_repository_is_refused(self):
        bare = self.tmp / 'bare.git'
        git(self.tmp, 'init', '-q', '--bare', str(bare))
        self.refused(sideplace.check_repo, str(bare), text='top folder of a Git work tree')

    def test_a_repository_inside_the_state_folder_is_refused(self):
        inner = make_repo(self.state / 'inner')
        self.refused(sideplace.check_repo, str(inner), text='inside the state folder')

    def test_a_worktree_of_an_active_flow_is_refused(self):
        story = self.linked('story-1', 'story/one')
        run = self.linked('run', 'run/one')
        self.record(steps={'1': {'worktree': str(story)}}, run={'path': str(run)})
        self.refused(sideplace.check_repo, str(story), text='the worktree of story 1')
        self.refused(sideplace.check_repo, str(run), text='the run worktree')

    def test_a_worktree_of_a_flow_that_is_done_passes(self):
        story = self.linked('story-1', 'story/one')
        self.record(steps={'1': {'worktree': str(story)}}, state='done')
        # the flow itself is the one that `check_repo` is asked about, so its own worktrees count
        other = flows.start_flow('simple', 'another', str(self.repo))['flow']
        self.assertEqual(sideplace.check_repo(other, str(story)), str(story))

    def test_a_repository_inside_the_checkout_of_the_flow_is_refused(self):
        nested = make_repo(self.repo / 'vendor' / 'lib')
        self.refused(sideplace.check_repo, str(nested), text='inside the checkout of flow')


class ResolveBase(PlaceCase):
    def test_a_branch_a_default_and_head(self):
        git(self.repo, 'branch', 'other')
        old = git(self.repo, 'rev-parse', 'HEAD')
        new = commit(self.repo, 'b.txt', 'b\n', 'second')
        self.assertEqual(sideplace.resolve_base(self.repo, 'other', 'main'), ('other', old))
        self.assertEqual(sideplace.resolve_base(self.repo, None, 'main'), ('main', new))
        self.assertEqual(sideplace.resolve_base(self.repo, None, None), ('HEAD', new))
        self.assertEqual(sideplace.resolve_base(self.repo, new, None), (new, new))

    def test_another_repository_takes_its_head(self):
        other = make_repo(self.tmp / 'other')
        git(other, 'checkout', '-q', '-b', 'feature')
        tip = commit(other, 'f.txt', 'f\n', 'feature work')
        self.assertEqual(sideplace.resolve_base(other, None, 'HEAD'), ('HEAD', tip))

    def test_a_bad_ref_an_option_and_a_tag_of_no_commit_are_refused(self):
        for ref in ('nothing', '--output=x', '-x', 'main..other', 'refs/heads/'):
            with self.assertRaises(FlowError, msg=ref):
                sideplace.resolve_base(self.repo, ref, 'main')

    def test_a_repository_with_no_commit_is_refused(self):
        empty = self.tmp / 'empty'
        empty.mkdir()
        git(empty, 'init', '-q')
        with self.assertRaises(FlowError):
            sideplace.resolve_base(empty, None, None)


class MakeWorktree(PlaceCase):
    def test_the_sibling_folder_the_branch_and_the_start_commit(self):
        base = git(self.repo, 'rev-parse', 'HEAD')
        commit(self.repo, 'later.txt', 'later\n', 'later')
        made = sideplace.make_worktree(str(self.repo), self.flow, 's1', base)
        branch = f'side/{self.flow}-s1'
        self.assertEqual(made, {'path': str(self.repo.with_name('repo-side-s1')), 'branch': branch})
        self.assertEqual(sideplace.branch_name(self.flow, 's1'), branch)
        self.assertEqual(git(made['path'], 'rev-parse', 'HEAD'), base)
        self.assertEqual(git(made['path'], 'branch', '--show-current'), branch)
        self.assertFalse((Path(made['path']) / 'later.txt').exists())
        self.assertIn(Path(made['path']).as_posix(), git(self.repo, 'worktree', 'list'))

    def test_a_taken_folder_name_gets_a_number(self):
        base = git(self.repo, 'rev-parse', 'HEAD')
        (self.repo.with_name('repo-side-s1')).mkdir()
        first = sideplace.make_worktree(str(self.repo), self.flow, 's1', base)
        second = sideplace.make_worktree(str(self.repo), self.flow, 's2', base)
        self.assertEqual(Path(first['path']).name, 'repo-side-s1-2')
        self.assertEqual(Path(second['path']).name, 'repo-side-s2')

    def test_each_taken_name_counts_up(self):
        base = git(self.repo, 'rev-parse', 'HEAD')
        for name in ('repo-side-s1', 'repo-side-s1-2'):
            self.repo.with_name(name).mkdir()
        made = sideplace.make_worktree(str(self.repo), self.flow, 's1', base)
        self.assertEqual(Path(made['path']).name, 'repo-side-s1-3')

    def test_a_branch_that_exists_is_an_error_and_makes_nothing(self):
        base = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'branch', f'side/{self.flow}-s1')
        with self.assertRaises(FlowError) as caught:
            sideplace.make_worktree(str(self.repo), self.flow, 's1', base)
        self.assertIn('exists already', str(caught.exception))
        self.assertFalse(self.repo.with_name('repo-side-s1').exists())
        self.assertEqual(git(self.repo, 'worktree', 'list').count('\n'), 0)

    def test_a_bad_commit_is_an_error_and_makes_nothing(self):
        with self.assertRaises(FlowError):
            sideplace.make_worktree(str(self.repo), self.flow, 's1', 'f' * 40)
        self.assertFalse(self.repo.with_name('repo-side-s1').exists())
        self.assertEqual(git(self.repo, 'branch', '--list', 'side/*'), '')

    def test_a_worktree_of_another_repository(self):
        other = make_repo(self.tmp / 'other')
        base = git(other, 'rev-parse', 'HEAD')
        made = sideplace.make_worktree(str(other), self.flow, 's2', base)
        self.assertEqual(made['path'], str(self.tmp / 'other-side-s2'))
        self.assertIn(made['branch'], git(other, 'branch', '--list'))
        self.assertEqual(git(self.repo, 'branch', '--list', 'side/*'), '')


class UniqueCommits(PlaceCase):
    def side_branch(self):
        git(self.repo, 'branch', 'side/x')
        return 'side/x'

    def test_a_branch_with_no_commit_of_its_own_has_none(self):
        self.assertEqual(sideplace.unique_commits(str(self.repo), self.side_branch()), 0)

    def test_a_commit_that_another_branch_holds_is_not_counted(self):
        branch = self.side_branch()
        git(self.repo, 'checkout', '-q', branch)
        commit(self.repo, 'one.txt', '1\n', 'one')
        git(self.repo, 'checkout', '-q', 'main')
        git(self.repo, 'merge', '-q', '--ff-only', branch)
        self.assertEqual(sideplace.unique_commits(str(self.repo), branch), 0)

    def test_a_commit_that_only_the_branch_holds_is_counted(self):
        branch = self.side_branch()
        git(self.repo, 'checkout', '-q', branch)
        commit(self.repo, 'one.txt', '1\n', 'one')
        commit(self.repo, 'two.txt', '2\n', 'two')
        git(self.repo, 'checkout', '-q', 'main')
        self.assertEqual(sideplace.unique_commits(str(self.repo), branch), 2)

    def test_a_branch_checked_out_in_a_worktree_is_counted_the_same_way(self):
        made = sideplace.make_worktree(str(self.repo), self.flow, 's1',
                                       git(self.repo, 'rev-parse', 'HEAD'))
        commit(made['path'], 'one.txt', '1\n', 'one')
        self.assertEqual(sideplace.unique_commits(str(self.repo), made['branch']), 1)

    def test_a_remote_tracking_branch_holds_a_commit_too(self):
        branch = self.side_branch()
        git(self.repo, 'checkout', '-q', branch)
        tip = commit(self.repo, 'one.txt', '1\n', 'one')
        git(self.repo, 'checkout', '-q', 'main')
        self.assertEqual(sideplace.unique_commits(str(self.repo), branch), 1)
        git(self.repo, 'update-ref', 'refs/remotes/origin/elsewhere', tip)
        self.assertEqual(sideplace.unique_commits(str(self.repo), branch), 0)

    def test_a_remote_copy_of_the_same_branch_name_holds_it(self):
        branch = self.side_branch()
        git(self.repo, 'checkout', '-q', branch)
        tip = commit(self.repo, 'one.txt', '1\n', 'one')
        git(self.repo, 'checkout', '-q', 'main')
        git(self.repo, 'update-ref', f'refs/remotes/origin/{branch}', tip)
        self.assertEqual(sideplace.unique_commits(str(self.repo), branch), 0)

    def test_the_count_stops_at_the_tip_that_the_caller_read(self):
        branch = self.side_branch()
        git(self.repo, 'checkout', '-q', branch)
        first = commit(self.repo, 'one.txt', '1\n', 'one')
        commit(self.repo, 'two.txt', '2\n', 'two')
        git(self.repo, 'checkout', '-q', 'main')
        self.assertEqual(sideplace.unique_commits(str(self.repo), branch, first), 1)

    def test_a_branch_that_does_not_exist_is_an_error(self):
        with self.assertRaises(FlowError):
            sideplace.unique_commits(str(self.repo), 'side/none')

    def test_branch_tip(self):
        branch = self.side_branch()
        self.assertEqual(sideplace.branch_tip(str(self.repo), branch),
                         git(self.repo, 'rev-parse', branch))
        self.assertIsNone(sideplace.branch_tip(str(self.repo), 'side/none'))


if __name__ == '__main__':
    unittest.main()

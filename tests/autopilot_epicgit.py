"""A real epic worktree with a bare remote, for the tests of the story `epic` (Story 14).

`build(case)` gives a test case that has a committed repository (`case.repo`, `case.branch`) and a
temporary folder (`case.tmp`) the pieces of an epic that started: a bare remote with the base
branch, the integration branch `epic/digest` in its own worktree (pushed), and the `epic` record
of the flow (branch, worktree, remote, the final pull request). No host and no model: the tests
fake the host checks (`cihost.read`) and the work of the decision model by hand.

    epic = autopilot_epicgit.build(self)
    epic.move_base({'base.txt': 'x\\n'})             # a commit on the base, pushed
    epic.other_epic(files); epic.owner_merges()     # another epic that the owner merges
    epic.clone_pushes(files)                        # a push of the user to the epic branch
    epic.clone_pushes(files, base=True)             # the same, with the base merged into it
    epic.model_merges()                             # what a fix does: merge the base and push

Every Git call is `check=True`: a failed set-up fails the test where it happens.
"""
from pathlib import Path
import subprocess
import tempfile

import autopilot_fence  # noqa: F401  (the fences of every autopilot test)
from autopilot_driver import flows, worktree as worktrees

BRANCH = 'epic/digest'
PR = 'https://github.com/o/r/pull/9'


def git(cwd, *argv, check=True):
    done = subprocess.run(['git', *argv], cwd=cwd, check=check, capture_output=True, text=True)
    return done.stdout.strip()


class Epic:
    """The epic of a case: the folders, and the actions of the base and of a fix."""

    def __init__(self, case, remote, worktree):
        self.case, self.remote, self.worktree = case, remote, worktree

    def head(self):
        return git(self.worktree, 'rev-parse', f'refs/heads/{BRANCH}')

    def remote_head(self):
        found = git(self.worktree, 'ls-remote', str(self.remote), f'refs/heads/{BRANCH}')
        return found.split()[0] if found else None

    def move_base(self, files, message='base moves'):
        """A commit on the base branch that the main checkout pushes to the remote."""
        for name, text in files.items():
            (self.case.repo / name).write_text(text, encoding='utf-8')
        git(self.case.repo, 'add', '--', *files)
        git(self.case.repo, 'commit', '-qm', message)
        git(self.case.repo, 'push', '-q', 'origin', self.case.branch)
        return git(self.case.repo, 'rev-parse', 'HEAD')

    def other_epic(self, files, branch='epic/other'):
        """A second epic branch from the base with one commit, pushed: the work of another flow."""
        git(self.case.repo, 'checkout', '-q', '-b', branch)
        for name, text in files.items():
            (self.case.repo / name).write_text(text, encoding='utf-8')
        git(self.case.repo, 'add', '--', *files)
        git(self.case.repo, 'commit', '-qm', 'work on the other epic')
        git(self.case.repo, 'push', '-q', 'origin', branch)
        git(self.case.repo, 'checkout', '-q', self.case.branch)

    def owner_merges(self, branch='epic/other'):
        """The owner merges the final request of that epic: a merge commit on the base, pushed."""
        git(self.case.repo, 'merge', '-q', '--no-ff', '-m', 'merge the other epic', branch)
        git(self.case.repo, 'push', '-q', 'origin', self.case.branch)
        return git(self.case.repo, 'rev-parse', 'HEAD')

    def clone_pushes(self, files, message='a push of the user', branch=BRANCH, base=False):
        """A commit on branch that another clone pushes: the repository of the flow does not have it.
        base: the commit is a merge of the base, and files has the solution of its conflicts."""
        clone = Path(tempfile.mkdtemp(prefix='clone-', dir=self.case.tmp.name))
        git(clone, 'clone', '-q', '-b', branch, str(self.remote), '.')
        if base:
            git(clone, '-c', 'user.name=t', '-c', 'user.email=t@example.org', 'merge', '--no-ff',
                '--no-commit', f'origin/{self.case.branch}', check=False)
        for name, text in files.items():
            (clone / name).write_text(text, encoding='utf-8')
        git(clone, 'add', '--', *files)
        git(clone, '-c', 'user.name=t', '-c', 'user.email=t@example.org', 'commit', '-qm', message)
        git(clone, 'push', '-q', 'origin', branch)
        return git(clone, 'rev-parse', 'HEAD')

    def work(self, files, message='work on the epic', push=True):
        """A commit on the epic branch (pushed by default); its commit."""
        for name, text in files.items():
            (self.worktree / name).write_text(text, encoding='utf-8')
        git(self.worktree, 'add', '--', *files)
        git(self.worktree, 'commit', '-qm', message)
        if push:
            git(self.worktree, 'push', '-q', 'origin', BRANCH)
        return self.head()

    def open_merge(self):
        """`git merge` of the base in the worktree: it stops on a conflict and stays open."""
        git(self.worktree, 'fetch', '-q', 'origin', self.case.branch)
        git(self.worktree, 'merge', '--no-ff', '--no-edit', 'FETCH_HEAD', check=False)

    def merge_open(self):
        return subprocess.run(['git', 'rev-parse', '-q', '--verify', 'MERGE_HEAD'],
                              cwd=self.worktree, capture_output=True).returncode == 0

    def model_merges(self, push=True, resolve=None):
        """The work of a fix of the conflict: merge the base, take `resolve` (name: text) for the
        files, commit, and push (by default)."""
        if not self.merge_open():
            self.open_merge()
        for name, text in (resolve or {}).items():
            (self.worktree / name).write_text(text, encoding='utf-8')
            git(self.worktree, 'add', '--', name)
        git(self.worktree, '-c', 'core.editor=true', 'commit', '-q', '--no-edit', check=False)
        if push:
            git(self.worktree, 'push', '-q', 'origin', BRANCH)
        return self.head()


def build(case, pr=PR):
    """Make the epic of the case (see the top) and write its `epic` record into its flow.json."""
    base = Path(case.tmp.name)
    remote, worktree = base / 'remote.git', base / 'epic-wt'
    git(base, 'init', '-q', '--bare', str(remote))
    git(case.repo, 'remote', 'add', 'origin', str(remote))
    git(case.repo, 'push', '-q', 'origin', case.branch)
    git(case.repo, 'worktree', 'add', '-q', '-b', BRANCH, str(worktree), case.branch)
    git(worktree, 'push', '-q', '-u', 'origin', BRANCH)
    git(case.repo, 'config', worktrees.owner_key(BRANCH), case.flow)  # this flow made the branch
    with flows.edit_flow(case.flow) as info:
        info['base_branch'] = case.branch
        info['epic'] = {'branch': BRANCH, 'worktree': str(worktree), 'remote': 'origin',
                        'pr': pr, 'slug': 'digest', 'base': case.branch, 'title': 'Digest'}
    return Epic(case, remote, worktree)

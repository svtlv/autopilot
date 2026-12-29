"""The work place of a side task: the checks of `--dir` and `--repo`, the base of a new worktree and
the worktree itself.

A side task (`side`) has a work place of kind `none`, `worktree` or `dir`. This module makes
and checks the last two. It starts only `git` and makes no network call.

    check_dir     a folder for `--dir`: the driver never makes it, never removes it
    check_repo    the repository for `--worktree --repo`
    resolve_base  the base ref of a new worktree, and its commit
    target_of     the branch of this base: the clean-up looks for the merged work there
    make_worktree the sibling worktree `<parent of repo>/<repo name>-side-<id>` on the branch
                  `side/<flow>-<id>`

`protected` lists the folders that `--dir` and `--repo` refuse: a side task never works in the
state folder, in the checkout of the flow or in a worktree that a flow of the driver uses. A stopped
flow uses its worktrees too (`flow resume`), and so does a `done` flow while the clean-up can still
remove them.

Layer: it imports `common`, `flows`, `layout`, `backlog`, `creation`, `remotes` and `steps`. `side`
imports it.
"""
from pathlib import Path
import re

from . import common, creation
from .backlog import same_path
from .flows import DONE, FlowError, abs_state_root, require_flow
from .layout import inside
from .remotes import git_remote
from .steps import git, git_ok

BRANCH_PREFIX = 'side/'
SHA_RE = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')


def _dict(value):
    return value if isinstance(value, dict) else {}


def worktrees_of(flow, info):
    """[(folder, label)] of the epic, story and run worktrees that flow.json records and that are not
    removed. Not the ones that another flow took over: they are in its own record."""
    rows = [(_dict(info.get('epic')), 'worktree', 'the epic worktree'),
            (_dict(info.get('run')), 'path', 'the run worktree'),
            *((_dict(step), 'worktree', f'the worktree of story {sid}')
              for sid, step in _dict(info.get('steps')).items())]
    return [(Path(row[key]), f'{label} of flow {flow}') for row, key, label in rows
            if row.get(key) and isinstance(row[key], str) and not row.get('worktree_removed')
            and not creation.has_moved(info, row[key], row.get('branch'))]


def left_worktrees(flow, info):
    """[(folder, label)] of the epic, story and run worktrees of a `done` flow that the clean-up can
    still remove: the flow made them, and they are not its result (`creation.DELIVERABLE`)."""
    return [(Path(entry['folder']), f"the {entry['kind']} worktree of flow {flow}, which its clean-up "
                                    'removes')
            for entry in creation.entries(info)
            if entry['kind'] != creation.SIDE and entry['worktree_state'] == creation.MADE
            and not creation.is_removed(entry)
            and creation.result(entry, creation.KEEP) != creation.DELIVERABLE]


def work_folders(flow):
    """The worktrees of the flow and of each other flow that uses them: [(folder, label)]."""
    found = worktrees_of(flow, require_flow(flow))
    for path in sorted((common.state_root() / 'flows').glob('*/flow.json')):
        info, other = common.read_json(path), path.parent.name
        if other != flow and isinstance(info, dict):
            found += (left_worktrees if info.get('state') == DONE else worktrees_of)(other, info)
    return found


def protected(flow):
    """The folders that `--dir` and `--repo` refuse: [(folder, label)]. The state folder, the
    checkout of the flow, and the worktrees of `work_folders`."""
    info = require_flow(flow)
    return [(abs_state_root(), 'the state folder'),
            (Path(info['repo']), f'the checkout of flow {flow}'), *work_folders(flow)]


def check_dir(flow, path):
    """The folder for `--dir` as a Path. A FlowError when it is relative, is no folder, or is,
    holds or is inside a folder of `protected`. The folder may be outside Git."""
    folder = Path(path)
    if not folder.is_absolute():
        raise FlowError(f'--dir needs an absolute path, not {path}: give the full path')
    if not folder.is_dir():
        raise FlowError(f'--dir {path} is not a folder that exists: make it first')
    for guarded, label in protected(flow):
        if inside(folder, guarded) or inside(guarded, folder):
            raise FlowError(f'--dir {path} is, holds or is inside {label}: pick another folder')
    return folder


def check_repo(flow, path):
    """The top folder of a Git work tree for `--repo`, as a path text. A FlowError when it is
    relative, is no top folder of a work tree, is inside the state folder or is, or is inside, a
    worktree of `work_folders`. The checkout of the flow itself is allowed; a folder inside it is
    not, because the sibling worktree would land in the checkout."""
    folder = Path(path)
    if not folder.is_absolute():
        raise FlowError(f'--repo needs an absolute path, not {path}: give the full path')
    if not folder.is_dir():
        raise FlowError(f'--repo {path} is not a folder that exists')
    code, top = git(folder, 'rev-parse', '--show-toplevel')
    if code != 0 or not same_path(top, folder):
        raise FlowError(f'--repo {path} is not the top folder of a Git work tree: give the top '
                        'folder of the repository')
    if inside(folder, abs_state_root()):
        raise FlowError(f'--repo {path} is inside the state folder: pick another repository')
    for guarded, label in work_folders(flow):
        if inside(folder, guarded):
            raise FlowError(f'--repo {path} is, or is inside, {label}: pick another repository')
    checkout = Path(require_flow(flow)['repo'])
    if inside(folder, checkout) and not same_path(folder, checkout):
        raise FlowError(f'--repo {path} is inside the checkout of flow {flow}: pick another '
                        'repository')
    return str(folder.resolve())


def resolve_base(repo, base, default):
    """(ref, commit) of the base of a new worktree in repo: `base`, else `default` (the base
    branch of the flow for its own repository, else HEAD). A FlowError when it names no commit."""
    ref = base or default or 'HEAD'
    if ref.startswith('-'):
        raise FlowError(f'the base {ref} starts with a dash: give a branch or a commit')
    code, out = git(repo, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}')
    sha = out.strip()
    if code != 0 or not SHA_RE.fullmatch(sha):
        raise FlowError(f'the base {ref} is not a branch or a commit of {repo}: give one that '
                        'exists')
    return ref, sha


def target_of(repo, ref):
    """The branch that the work of a side task with the base ref goes into, or None when nobody can
    say it: a commit, a tag or a detached `HEAD`. For `HEAD`, the branch that it names now: the
    checkout can move later. A remote-tracking ref counts only for the remote of the repository
    (`git_remote`), because the clean-up reads the target there."""
    code, out = git(repo, 'rev-parse', '--verify', '-q', '--symbolic-full-name', ref)
    name = out.strip() if code == 0 else ''
    remote = git_remote(repo)[0]
    for prefix in ('refs/heads/', f'refs/remotes/{remote}/' if remote else None):
        if prefix and name.startswith(prefix) and name != f'{prefix}HEAD':
            return name[len(prefix):]
    return None


def branch_name(flow, sid):
    return f'{BRANCH_PREFIX}{flow}-{sid}'


def make_worktree(repo, flow, sid, base_sha):
    """Make the worktree of side task sid on a new branch `side/<flow>-<sid>` at base_sha:
    {'path', 'branch'}. The folder is `<parent of repo>/<repo name>-side-<sid>`, with `-2`, `-3`
    and so on when the name is taken (like a story worktree). A branch that exists is an error:
    the driver never takes over a branch. The flow gets its creation record, also in another
    repository, and the branch gets the owner mark of the flow."""
    branch = branch_name(flow, sid)
    if git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] == 0:
        raise FlowError(f'the branch {branch} exists already in {repo}: delete or rename it, '
                        'then start the task again')
    target = Path(repo).with_name(f'{Path(repo).name}-side-{sid}')
    path, n = target, 2
    while path.exists() or path.is_symlink():
        path = target.with_name(f'{target.name}-{n}')
        n += 1
    with creation.Record(flow, repo, branch, creation.SIDE, sid).adding(path, new=True):
        git_ok(repo, 'worktree', 'add', '-b', branch, str(path), base_sha, timeout=120,
               what='git worktree add')
    return {'path': str(path), 'branch': branch}

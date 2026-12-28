"""The work place of a side task: the checks of `--dir` and `--repo`, the base of a new worktree,
the worktree itself and the test of a branch that no other branch holds.

A side task (`side`) has a work place of kind `none`, `worktree` or `dir`. This module makes
and checks the last two. It starts only `git` and makes no network call.

    check_dir     a folder for `--dir`: the driver never makes it, never removes it
    check_repo    the repository for `--worktree --repo`
    resolve_base  the base ref of a new worktree, and its commit
    make_worktree the sibling worktree `<parent of repo>/<repo name>-side-<id>` on the branch
                  `side/<flow>-<id>`
    branch_tip, unique_commits   the facts that `cleanup.remove_side` checks before it deletes
                  a branch

`protected` lists the folders that `--dir` and `--repo` refuse: a side task never works in the
state folder, in the checkout of the flow or in a worktree that a flow of the driver uses.

Layer: it imports `common`, `flows`, `layout`, `backlog`, `creation` and `steps`. `side` imports it.
"""
from pathlib import Path
import re

from . import common, creation
from .backlog import same_path
from .flows import DONE, STOP_STATES, FlowError, abs_state_root, require_flow
from .layout import inside
from .steps import git, git_ok, tail

BRANCH_PREFIX = 'side/'
SHA_RE = re.compile(r'[0-9a-f]{40}(?:[0-9a-f]{24})?')


def _dict(value):
    return value if isinstance(value, dict) else {}


def active_flows(skip=None):
    """(flow id, flow.json) of each flow in the state root that is not done, stopping or stopped,
    but the flow `skip`. A paused flow counts: `flow resume` goes on in its worktrees."""
    for path in sorted((common.state_root() / 'flows').glob('*/flow.json')):
        info = common.read_json(path)
        if path.parent.name != skip and isinstance(info, dict) \
                and (info.get('state') or 'active') not in (*STOP_STATES, DONE):
            yield path.parent.name, info


def worktrees_of(flow, info):
    """[(folder, label)] of the epic, story and run worktrees that flow.json records."""
    found = [((_dict(info.get('epic'))).get('worktree'), f'the epic worktree of flow {flow}'),
             ((_dict(info.get('run'))).get('path'), f'the run worktree of flow {flow}')]
    for sid, step in _dict(info.get('steps')).items():
        found.append((_dict(step).get('worktree'), f'the worktree of story {sid} of flow {flow}'))
    return [(Path(path), label) for path, label in found if path and isinstance(path, str)]


def work_folders(flow):
    """The worktrees of the flow and of every active flow: [(folder, label)]."""
    found = worktrees_of(flow, require_flow(flow))
    for other, info in active_flows(skip=flow):
        found += worktrees_of(other, info)
    return found


def protected(flow):
    """The folders that `--dir` and `--repo` refuse: [(folder, label)]. The state folder, the
    checkout of the flow, and the epic, story and run worktrees of the flow and of every active
    flow."""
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
    worktree of an active flow. The checkout of the flow itself is allowed; a folder inside it is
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


def branch_tip(repo, branch):
    """The commit of the local branch, or None when it has none."""
    code, out = git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')
    return out.strip() if code == 0 and SHA_RE.fullmatch(out.strip()) else None


def unique_commits(repo, branch, tip=None):
    """The number of commits of the local branch (up to `tip`: the commit that the caller read)
    that no other branch holds, local or remote-tracking. A FlowError when Git cannot say.

    `--exclude=<branch>` goes before `--branches` and leaves only that branch out of it; it
    stays out of `--remotes`, so a remote-tracking copy of the branch counts as a holder.
    """
    code, out = git(repo, 'rev-list', '--count', tip or f'refs/heads/{branch}', '--not',
                    f'--exclude={branch}', '--branches', '--remotes')
    if code != 0 or not out.strip().isdigit():
        raise FlowError(f'cannot count the commits of {branch} in {repo}: {tail(out)}')
    return int(out.strip())

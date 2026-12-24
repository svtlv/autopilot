"""Bring the base branch into the integration branch `epic/<slug>` and push it (Story 14, Part B).

The final pull request can merge only when `epic/<slug>` has the commits of the base. `sync` is the
one place that does this for the conductor:

    fetch the base ──► base is in epic/<slug>? ──yes──► `current` (push when the epic is ahead)
                              │ no
                              ▼
                  merge --no-ff in the epic worktree ──► push ──► `merged`
                              │ a conflict
                              ▼
                  the merge stays open ──► `conflict` (nothing is pushed)

Note: `sync` makes at most one merge commit and one push. Git and the remote are the state: a rerun
after a kill finds the merge commit (the base is an ancestor of the epic branch) and the push (the
remote has the commit of the branch), so it merges once and pushes once.

Rules:
- Consent: the approval of the epic allows the merge of the base into `epic/<slug>` and the pushes
  to it. Nothing here writes to the base, makes a rebase or forces a push. A push that the remote
  refuses is a `FlowError`.
- An open merge in the epic worktree is the conflict that a decision works on: `sync` leaves it
  as it is and gives `conflict` again, with the files that are still unmerged. A dirty worktree
  with no open merge is refused. The files of the runner (`worktree.without_runner`) and the
  untracked copies of the repository configs (`steps.untracked_configs`) are no change.
- The remote epic branch can be ahead (a user pressed "Update branch" on the host): the worktree
  takes it as a fast-forward first, so the push is never refused for it.
- Each merge of the base gives a new head, and its checks start again. `base_merges` counts these
  merges in Git, so a kill after a merge loses none. The gate stops them (`take_base`) after the
  common `retries`.
- A lost network is `offline` (`conductpush.offline`), no failure: a later pass tries again.

Layer: it imports `common`, `conductpush`, `flows`, `gitlock`, `prhost`, `remotes`, `steps` and
`worktree`.
"""
from . import common, conductpush, flows, gitlock, prhost, remotes, steps
from .worktree import porcelain_paths, without_runner

CURRENT, MERGED, CONFLICT, OFFLINE = 'current', 'merged', 'conflict', 'offline'  # the results
EPIC_SYNC_POINTS = ('epic-sync.merged', 'epic-sync.pushed')  # test-only
SHOWN = 5  # file names in a refusal
WHAT = 'merge of the base into the epic branch'  # the note of a lost network


def result(kind, wt, branch, merged=False, pushed=False, files=()):
    """The answer of `sync`: the result, the epic head and what this call changed.

    merged: this call made a merge commit. pushed: this call pushed the epic branch. files: the
    unmerged files of a conflict.
    """
    head = steps.git(wt, 'rev-parse', f'refs/heads/{branch}')[1]
    return {'result': kind, 'merged': merged, 'pushed': pushed, 'files': list(files), 'head': head}


def merge_open(wt):
    """True while a merge is open in the worktree: MERGE_HEAD exists."""
    return steps.git(wt, 'rev-parse', '-q', '--verify', 'MERGE_HEAD')[0] == 0


def unmerged(wt):
    """The files that the open merge of the worktree has not merged yet."""
    _, names = steps.git(wt, 'diff', '--name-only', '--diff-filter=U')
    return sorted(n for n in (names or '').splitlines() if n.strip())


def dirty_files(wt):
    """The files of the worktree with changes that are not committed. The files of the runner and
    the untracked copies of the repository configs are no change."""
    own = set(steps.untracked_configs(wt))
    return [p for p in without_runner(porcelain_paths(str(wt))) if p not in own]


def refuse_dirty(wt):
    """FlowError when the worktree has a change that a merge could take or lose."""
    dirty = dirty_files(wt)
    if dirty:
        names = ', '.join(dirty[:SHOWN]) + (', ...' if len(dirty) > SHOWN else '')
        raise flows.FlowError(
            f'the epic worktree {wt} has changes that are not committed ({names}): the base is '
            'merged into it only with a clean worktree; commit or remove them')


def take_epic(wt, remote, branch):
    """Fast-forward the worktree to its branch on the remote when the remote is ahead; never a
    merge, so it makes no commit. A branch that both sides changed stays: the push refuses it."""
    tip = remotes.remote_sha(wt, remote, branch)
    if not tip or steps.is_ancestor(wt, tip, branch):
        return
    remotes.fetch_pushed(wt, remote, branch)
    steps.git(wt, 'merge', '--ff-only', tip, timeout=300)


def merge_text(base, branch):
    """The subject of a merge commit of `sync`."""
    return f'Merge {base} into {branch}'


def base_merges(info, most, since=None):
    """How many merges of the base (`sync`) are at the top of `epic/<slug>`, at most `most`. The count
    goes down the first parents. It stops at the first other commit, or at the commit `since`."""
    epic = info.get('epic') or {}
    text = merge_text(info.get('base_branch') or epic.get('base'), epic.get('branch'))
    # `log.showSignature` of the user adds lines that are no commit, as a warning on stderr does
    code, out = common.run_quiet(
        ['git', 'log', '--no-show-signature', '--first-parent', f'--max-count={most}',
         '--format=%H%x09%P%x09%s', f"refs/heads/{epic.get('branch')}"],
        cwd=str(epic.get('worktree')), timeout=60, stderr=False)
    count = 0
    for line in out.splitlines() if code == 0 else ():
        sha, parents, subject = line.split('\t', 2)
        if sha == since or len(parents.split()) != 2 or subject != text:
            break
        count += 1
    return count


def merge_base(wt, base, branch, tip):
    """Merge tip (the commit of the base) into the epic worktree with a merge commit: None, or the
    unmerged files of a conflict (the merge stays open for the decision)."""
    code, out = steps.git(wt, 'merge', '--no-ff', '--no-edit', '-m', merge_text(base, branch), tip,
                          timeout=300)
    if code == 0:
        return None
    files = unmerged(wt)
    if files:
        return files
    if merge_open(wt):
        steps.git(wt, 'merge', '--abort')
    raise flows.FlowError(f'git merge of {base} into {branch} failed in {wt}: {steps.tail(out)}')


def fetched(flow, wt, remote, base):
    """The commit of the base on the remote, taken into the repository: (commit, None); (None,
    the answer of an offline `sync`) with no network. FlowError when the remote has no base."""
    tip, why = remotes.remote_read(wt, remote, base)
    # the server error line comes near the start: the conductor keeps the start only
    problem = (f'cannot read the branches of {remote}: {prhost.error_line(why, 160)}: '
               'check the network and the login')
    if tip is not None:
        if not tip:
            raise flows.FlowError(f'the base branch {base} is not on {remote}: the epic takes '
                                  'the base from there; push it and try again')
        code, out = remotes.fetch_pushed(wt, remote, base)
        if code == 0:
            return tip, None
        problem = f'git fetch of {base} failed: {prhost.error_line(out, 160)}'
    if conductpush.offline(flow, WHAT, problem):
        return None, True
    raise flows.FlowError(problem)


def locked(flow, info, take_base):
    """`sync` while it holds the Git lock of the flow."""
    epic = steps.require_epic(info)
    wt, branch, remote = epic['worktree'], epic['branch'], epic['remote']
    base = info.get('base_branch') or epic.get('base')
    steps.require_checkout(wt, branch)
    if merge_open(wt):
        return result(CONFLICT, wt, branch, files=unmerged(wt))
    refuse_dirty(wt)
    take_epic(wt, remote, branch)
    tip, off = fetched(flow, wt, remote, base) if take_base else (None, None)
    if off:
        return result(OFFLINE, wt, branch)
    merged = False
    if tip and not steps.is_ancestor(wt, tip, branch):
        files = merge_base(wt, base, branch, tip)
        if files is not None:
            return result(CONFLICT, wt, branch, files=files)
        merged = True
        common.crash_point('epic-sync.merged')  # a rerun finds the merge commit and pushes it
    try:
        pushed = steps.push_branch(wt, remote, branch)
    except flows.FlowError as exc:
        if conductpush.offline(flow, WHAT, common.one_line(exc)):
            return result(OFFLINE, wt, branch, merged=merged)
        raise
    common.crash_point('epic-sync.pushed')  # a rerun finds the push: nothing is pushed twice
    return result(MERGED if merged else CURRENT, wt, branch, merged=merged, pushed=pushed)


def sync(flow, info, take_base=True):
    """Bring the base of the flow into `epic/<slug>` and push the branch, under the Git lock of
    the flow. info: the `flow.json` of the flow. take_base: False makes no merge and does not read
    the base; a branch that a kill left ahead of its remote is still pushed. The result (a dict):

        result  `current` (the base was in the branch), `merged`, `conflict` or `offline`
        merged  this call made a merge commit
        pushed  this call pushed the branch (also a branch that only the last kill left ahead)
        files   the unmerged files of a `conflict`
        head    the commit of the epic branch now: the checks of the final request must be its

    FlowError: no epic, a dirty worktree, a wrong checkout, a refused push, a base that is not on
    the remote. The remote must be readable, or `offline` is the result.
    """
    with gitlock.git_lock(flow):
        return locked(flow, info, take_base)

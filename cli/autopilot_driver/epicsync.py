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
- An open merge of the base in the epic worktree is the conflict that a decision works on: `sync`
  leaves it as it is and gives `conflict` again, with the files that are still unmerged. Another
  open merge is saved and aborted first (`openmerge`). A conflict of a new merge gets the saved work
  of an earlier merge of the base back.
- A dirty worktree with no open merge is refused (`steps.refuse_dirty`, also when `git status`
  fails).
- The remote epic branch can be ahead (a user pressed "Update branch" on the host): the worktree
  takes it as a fast-forward first, so the push is never refused for it.
- `take_push` takes a push of the user that ended the cause of a fix cycle. It fetches the commit
  first. Then it saves and aborts an open merge, because the push has its solution, and it makes the
  fast-forward. A failed save keeps the merge open. After a failed fast-forward, the save stays.
- Each merge of the base gives a new head, and its checks start again. `base_merges` counts these
  merges in Git, so a kill after a merge loses none. The gate stops them (`take_base`) after
  `retry.base_limit`: the common `retries`, but at least 1.
- A lost network is `offline` (`conductpush.offline`), no failure: a later pass tries again. After
  `network_wait`, it is a `FlowError`.

Layer: it imports `common`, `conductpush`, `epicstory`, `flows`, `gitlock`, `openmerge`, `prhost`,
`remotes` and `steps`.
"""
from . import (
    common, conductpush, epicstory, flows, gitlock, openmerge, prhost, remotes, steps)

CURRENT, MERGED, CONFLICT, OFFLINE = 'current', 'merged', 'conflict', 'offline'  # the results
EPIC_SYNC_POINTS = ('epic-sync.merged', 'epic-sync.pushed')  # test-only
WHAT = 'merge of the base into the epic branch'  # the note of a lost network


def result(kind, wt, branch, merged=False, pushed=False, files=()):
    """The answer of `sync`: the result, the epic head and what this call changed.

    merged: this call made a merge commit. pushed: this call pushed the epic branch. files: the
    unmerged files of a conflict.
    """
    head = steps.git(wt, 'rev-parse', f'refs/heads/{branch}')[1]
    return {'result': kind, 'merged': merged, 'pushed': pushed, 'files': list(files), 'head': head}


def unmerged(wt):
    """The files that the open merge of the worktree has not merged yet."""
    _, names = steps.git(wt, 'diff', '--name-only', '--diff-filter=U')
    return sorted(n for n in (names or '').splitlines() if n.strip())


def take_epic(wt, remote, branch):
    """Fast-forward the worktree to its branch on the remote when the remote is ahead; never a
    merge, so it makes no commit. A branch that both sides changed stays: the push refuses it."""
    tip = remotes.remote_sha(wt, remote, branch)
    if not tip or steps.is_ancestor(wt, tip, branch):
        return
    remotes.fetch_pushed(wt, remote, branch)
    steps.git(wt, 'merge', '--ff-only', tip, timeout=300)


def take_push(flow, info):
    """Take the push of the user to the epic branch into its worktree, under the Git lock of the flow:
    True, or False while the network is off (nothing changed). `openmerge` saves the work of an open
    merge before the fast-forward. FlowError: another flow owns the branch, the save failed (the merge
    stays open), or no fast-forward is possible (the save stays)."""
    with gitlock.git_lock(flow):
        epic = steps.require_epic(flows.require_flow(flow))  # read under the lock: a takeover
        wt, branch, remote = epic['worktree'], epic['branch'], epic['remote']
        steps.require_checkout(wt, branch)
        tip, off = fetched(flow, wt, remote, branch, 'epic')
        if off:
            return False
        if steps.is_ancestor(wt, tip, branch):
            return True  # a push from this worktree, or a kill came after the fast-forward
        openmerge.save_and_abort(flow, info, openmerge.EPIC, wt)
        code, out = steps.git(wt, 'merge', '--ff-only', tip, timeout=300)
        if code != 0:
            raise flows.FlowError(f'the pushed commit {tip[:12]} of {branch} cannot go into {wt}: '
                                  f'{steps.tail(out)}')
        return True


def base_merges(info, most, since=None):
    """How many merges of the base (`sync`) are at the top of `epic/<slug>`, at most `most`. The count
    goes down the first parents. It stops at the first other commit, or at the commit `since`."""
    epic = info.get('epic') or {}
    text = openmerge.base_message(info.get('base_branch') or epic.get('base'), epic.get('branch'))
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


def merge_base(flow, info, wt, base, branch, tip):
    """Merge tip (the commit of the base) into the epic worktree with a merge commit: None, or the
    unmerged files of a conflict (the merge stays open for the decision, with the saved work of an
    earlier one)."""
    code, out = steps.git(wt, 'merge', '--no-ff', '--no-edit', '-m',
                          openmerge.base_message(base, branch), tip, timeout=300)
    if code == 0:
        return None
    if unmerged(wt):
        openmerge.put_saved(flow, wt)
        return unmerged(wt)
    openmerge.save_and_abort(flow, info, openmerge.EPIC, wt, fresh=True)
    raise flows.FlowError(f'git merge of {base} into {branch} failed in {wt}: {steps.tail(out)}')


def fetched(flow, wt, remote, name, what='base'):
    """The commit of the branch name on the remote, taken into the repository: (commit, None); (None,
    the answer of an offline `sync`) with no network. FlowError when the remote has no such branch.
    what: `base` or `epic`, for the text of the error."""
    tip, why = remotes.remote_read(wt, remote, name)
    # the server error line comes near the start: the conductor keeps the start only
    problem = (f'cannot read the branches of {remote}: {prhost.error_line(why, 160)}: '
               'check the network and the login')
    if tip is not None:
        if not tip:
            raise flows.FlowError(f'the {what} branch {name} is not on {remote}: the epic takes '
                                  f'the {what} from there; push it and try again')
        code, out = remotes.fetch_pushed(wt, remote, name)
        if code == 0:
            return tip, None
        problem = f'git fetch of {name} failed: {prhost.error_line(out, 160)}'
    if conductpush.offline(flow, 'merge', problem, what=WHAT):
        return None, True
    raise flows.FlowError(problem)


def locked(flow, info, take_base):
    """`sync` while it holds the Git lock of the flow."""
    epic = steps.require_epic(flows.require_flow(flow))  # read under the lock: a takeover
    wt, branch, remote = epic['worktree'], epic['branch'], epic['remote']
    base = info.get('base_branch') or epic.get('base')
    steps.require_checkout(wt, branch)
    head = openmerge.merge_head(wt)
    if head and openmerge.kind_of(info, openmerge.EPIC, wt, head) == openmerge.BASE:
        return result(CONFLICT, wt, branch, files=unmerged(wt))
    openmerge.save_and_abort(flow, info, openmerge.EPIC, wt)  # nothing happens with no open merge
    steps.refuse_dirty(wt, 'the base is merged into it only with a clean worktree')
    take_epic(wt, remote, branch)
    tip, off = fetched(flow, wt, remote, base) if take_base else (None, None)
    if off:
        return result(OFFLINE, wt, branch)
    merged = False
    if tip and not steps.is_ancestor(wt, tip, branch):
        files = merge_base(flow, info, wt, base, branch, tip)
        if files is not None:
            return result(CONFLICT, wt, branch, files=files)
        merged = True
        common.crash_point('epic-sync.merged')  # a rerun finds the merge commit and pushes it
    try:
        pushed = steps.push_branch(flow, wt, remote, branch)
    except flows.FlowError as exc:
        if conductpush.offline(flow, 'merge', common.one_line(exc), what=WHAT):
            return result(OFFLINE, wt, branch, merged=merged)
        raise
    common.crash_point('epic-sync.pushed')  # a rerun finds the push: nothing is pushed twice
    conductpush.went_through(flow, epicstory.EPIC_ID)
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

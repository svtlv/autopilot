"""How far the work of a story is in its end stages, read from the real state (Story 4).

A time limit, a kill or a usage limit can end a fix model after its commit. Its work is then
complete up to some stage, and only the rest must follow. This module finds that stage:

    fix_commit: the branch has the commit of the fix, and nothing is half done
        │ no ──► `fix`: a fix attempt goes on
        ▼
    merged_there: the epic branch has it ──► `merge` (the merge stage closes the story)
        ▼ no
    pushed: `flow.json` and the branch on the remote have it ── no ──► `ran`: publish it
        ▼
    `conductci.merge_ci`: the CI record of this commit permits the merge ── no ──► `ci`: wait
        ▼
    `merge`

Note: these are four separate facts. No fact follows from another one, and a report of a model
proves none of them.

Rules:
- The commit of a fix is there when the tip of the branch is newer than the commit at the start of
  the decision (`head` of its record, `head_now`), no merge is open and no tracked file has a change.
  A model that stopped between two commits is not ready: its next start goes on with its files.
- For `merge-conflict`, the tip must also have the other side of the conflict (`save_conflict`: the
  commit of the epic branch, or for the story `epic` the commit of the base).
- A decision of an older version has no `head`: the commit that failed or conflicted counts then.
- The model must have made the commit: the tip is `end_head` of the decision (`decide`). A commit of
  the owner is no fix. Only the retry that the user chose takes each later commit (`ANY`).
- `fix_commit` makes no network call and ends at its first `no`: `decide` and `conductfix` call it
  in each pass. `open_stage` reads the remote once, after the commit is found.

Layer: it imports `conductci`, `conductrec`, `epicstory`, `flows`, `openmerge`, `readiness`,
`remotes`, `steps` and `uncommitted`. `decide`, `conductfix`, `conductend` and `conductepic` import it.
"""
from pathlib import Path

from . import (
    conductci, conductrec, epicstory, flows, openmerge, readiness, remotes, steps, uncommitted)

CHECKS_FAILED, CONFLICT = 'ci-failed', openmerge.EVENT  # the events whose fix is a commit
FIX, RAN, CI, MERGE = 'fix', 'ran', 'ci', 'merge'  # the stages; `fix` is a fix attempt
ANY = object()  # `end` of `fix_commit`: no check of who made the commit


def step_of(info, sid):
    """The story of flow.json, or the epic in the form of a story."""
    if epicstory.is_epic(sid):
        return epicstory.step_of(info)
    return ((info or {}).get('steps') or {}).get(str(sid)) or {}


def tip_of(step):
    """The commit of the branch in the worktree of the story, or None."""
    wt, branch = step.get('worktree'), step.get('branch')
    return readiness.branch_tip(wt, branch) if wt and branch and Path(wt).is_dir() else None


def head_now(flow, event, sid):
    """The commit of the branch before the model of a decision starts: `head` of its record. None
    for an event whose fix is no commit."""
    if event not in (CHECKS_FAILED, CONFLICT):
        return None
    return tip_of(step_of(flows.load_flow(flow), sid))


def has_commit(wt, sha, tip):
    """True when the commit tip contains the commit sha."""
    return steps.git(wt, 'merge-base', '--is-ancestor', sha, tip)[0] == 0


# the four facts ------------------------------------------------------------------------------------

def fix_commit(flow, sid, event, head=None, end=ANY):
    """The commit of a complete fix in the worktree of story sid, or None. head: the commit of the
    branch when the decision started. end: `ANY`, else `end_head` of the decision: the tip must equal
    it, so None gives no commit. A story that is merged needs no fix: its merged commit."""
    if event not in (CHECKS_FAILED, CONFLICT):
        return None
    info = flows.load_flow(flow) or {}
    step, story = step_of(info, sid), conductrec.story(conductrec.read(flow), sid)
    if step.get('state') == 'done':
        return step.get('published_sha')
    conflict = flows.conflict_of(step).get('conflict_sha')
    old = head or (conflict if event == CONFLICT else (story['ci'] or {}).get('sha'))
    tip, wt = tip_of(step), step.get('worktree')
    if not old or tip in (None, old) or event == CONFLICT and tip == conflict:
        return None
    if end is not ANY and tip != end:
        return None
    if openmerge.merge_head(wt) or not has_commit(wt, old, tip):
        return None
    if event == CONFLICT:
        other = other_side(info, sid, story, conflict)
        if not other or not has_commit(wt, other, tip):
            return None
    files, untracked, _ = uncommitted.changed_files(wt)
    return tip if files is not None and set(files) <= set(untracked) else None


def pushed(info, step, tip):
    """True when the published commit and the head of the request are tip: the host shows the head
    of the branch on the remote."""
    wt, recorded = step.get('worktree'), (info.get('epic') or {}).get('remote')
    remote = remotes.git_remote(wt, recorded)[0]
    return step.get('published_sha') == tip and bool(remote) \
        and remotes.remote_sha(wt, remote, step.get('branch')) == tip


def merged_there(info, sid, tip):
    """True when the epic branch has tip."""
    branch = (info.get('epic') or {}).get('branch')
    return not epicstory.is_epic(sid) and bool(branch) and epicstory.git(
        info, 'merge-base', '--is-ancestor', tip, f'refs/heads/{branch}')[0] == 0


def open_stage(flow, sid, event, head=None, end=ANY):
    """The first stage of story sid that is not complete after a fix of the event: FIX, RAN, CI or
    MERGE. head and end: see `fix_commit`."""
    tip = fix_commit(flow, sid, event, head, end)
    if tip is None:
        return FIX
    info = flows.load_flow(flow) or {}
    step = step_of(info, sid)
    if merged_there(info, sid, tip):
        return MERGE
    if not pushed(info, step, tip):
        return RAN
    return MERGE if conductci.merge_ci(flow, step) else CI


# the two commits of a conflict -----------------------------------------------------------------------

def other_side(info, sid, story, conflict):
    """The commit that a fix of the conflict must bring into the branch. The entry of an older
    conflict of the story does not count: the epic branch as it is now."""
    entry = story['progress'].get('conflict') or {}
    if epicstory.is_epic(sid):
        return entry.get('epic')
    return entry.get('epic') if entry.get('epic') and entry.get('story') == conflict \
        else epicstory.head_of(info)


def base_side(info):
    """The commit of the base that the epic branch must take: the one of the open merge, else the
    one on the remote."""
    wt, epic = epicstory.worktree_of(info), info.get('epic') or {}
    base, remote = info.get('base_branch') or epic.get('base'), epic.get('remote')
    if not (wt and base and remote and Path(wt).is_dir()):
        return None
    return openmerge.merge_head(wt) or remotes.remote_sha(wt, remote, base) or None


def save_conflict(flow, sid):
    """Write the entry `conflict` of the stage progress: the commit of the story that conflicts, and
    the commit of the epic branch. For the story `epic`: its own commit, and the commit of the base."""
    info = flows.load_flow(flow) or {}
    if epicstory.is_epic(sid):
        found = {'story': epicstory.head_of(info), 'epic': base_side(info)}
    else:
        found = {'story': flows.conflict_of(step_of(info, sid)).get('conflict_sha'),
                 'epic': epicstory.head_of(info)}
    story = conductrec.story(conductrec.read(flow), sid)
    if story['progress'].get('conflict') != found:
        conductrec.update_story(flow, sid,
                                progress=conductrec.stage_progress(story, conflict=found))

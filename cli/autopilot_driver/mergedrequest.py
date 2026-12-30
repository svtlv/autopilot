"""The final request of an epic that the host says is merged: the recorded one, or a newer one.

    take ──► `requests[<epic branch>]` ──► merged? ── no ──► nothing: the gate goes on
                                              │ yes
                                              ▼
    `check`: fetch its head, list each missing part (base, story, backlog item, design move)
                                              │ none
                                              ▼
                      the proof for the local head of the epic branch (`prhost.proof`)
                              │ fails                        │ passes
                          part: later work              `accept` saves the request
                              ▼
         a newer merged request (`prhost.newer_merged`)? ── yes ──► the result of its `check`
                              │ no
                              ▼
                       `report` writes one problem

Note: the gate and the publish of the pushed commits read the request before they merge the base or
open a request. So a merged request gets no base merge and no second request.

Rules:
- The request that `requests[<epic branch>]` records comes first. An open request of the branch
  takes its place (`prhost.find`): then nothing is merged here.
- Only when the recorded one lacks a part, the newest merged request of the branch into the base
  that opened after it counts. The owner opened and merged it before the gate recorded it.
- `accept` is the only write of a request, so `flow.json` never records one that lacks a part.
- A complete request needs a merged verdict of the CI record of its head (`accept`).
- A failed read is no answer: the caller counts it under its retry rule.
- A head that comes after the local head of the epic branch holds all of the local work. So the
  proof is for this head.
- The words of the parts hold ids, counts and fixed words only. The problem holds the file names.

Layer: it imports `backlog`, `cicommit`, `common`, `conductpush`, `designmove`, `epicready`,
`epicstory`, `flowdone`, `flows`, `gitlock`, `prhost`, `publishretry`, `remotes`, `retry` and
`steps`. `epicdirty` and `conductepic` import it.
"""
from pathlib import Path
from typing import NamedTuple

from . import (
    backlog, cicommit, common, conductpush, designmove, epicready, epicstory, flowdone, flows,
    gitlock, prhost, publishretry, retry, steps)
from .remotes import remote_host

EPIC = epicstory.EPIC_ID
MISSING = 'the merged final pull request does not have all of the epic'  # the start of the problem
CAUSE = 'merged-'  # the start of the cause of this problem; the merged head follows
OTHER_BASE = 'it is not merged into the original base branch'
DESIGN_MOVE = 'the move of the design to its completed folder'
LATER_WORK = 'later commits of the epic branch'


class Merged(NamedTuple):
    url: str
    head: str     # the merged head
    checked: str  # the head of the proof: the local head of the epic branch, or `head` after it
    parts: tuple  # the words of each missing part; () for a complete request
    files: tuple  # the files that the head does not have


def read_git(wt, *argv):
    """The output of git in wt; PrLookupError when it fails."""
    code, out = common.run_quiet(['git', *argv], cwd=wt, timeout=60, stderr=False)
    if code != 0:
        raise prhost.PrLookupError(f'{prhost.LOOKUP_FAILED}: git {argv[0]} failed in {wt}: run '
                                   'the same command again')
    return out.strip()


def committed(wt, revs, *paths):
    """True when a commit of the history of revs changed one of paths. `--full-history`: a file
    that a side branch added and removed counts too."""
    return bool(read_git(wt, 'log', '--full-history', '-1', '--no-show-signature', '--format=%H',
                         *revs, '--', *paths))


def has_file(wt, rev, path):
    return common.run_quiet(['git', 'cat-file', '-e', f'{rev}:{path}'], cwd=wt)[0] == 0


def lost_move(info, wt, head):
    """(old, new) when the head does not have the move of the design to its completed folder, else
    (). Also () for a design in another folder, and for one that no commit of the epic branch had."""
    found = designmove.places((info.get('design') or {}).get('path'))
    if not found or not committed(wt, [head, f"refs/heads/{info['epic']['branch']}"], *found):
        return ()
    old, new = found
    return () if has_file(wt, head, new) and not has_file(wt, head, old) else found


def look(flow, info):
    """`Merged` for the recorded final request when the host says that it is merged, else None. When
    it lacks a part, the result is the one of a newer merged request, if there is one.
    PrLookupError when the host or Git cannot tell."""
    epic, wt = info.get('epic') or {}, epicstory.worktree_of(info)
    branch = epic.get('branch')
    record = (info.get('requests') or {}).get(branch) or {}
    if not (record.get('url') and wt and Path(wt).is_dir()):
        return None
    url = conductpush.epic_remote(flow)[2]
    host, why = prhost.pr_tool(wt, url)
    if why:
        return None  # `design publish` says it
    request = prhost.find(flow, wt, host, branch, url)
    if not request or request['state'] != 'merged':
        return None
    found = check(flow, info, host, request)
    if found.parts:
        newer = prhost.newer_merged(flow, wt, host, branch, url, base_of(info), request['url'])
        if newer:
            return check(flow, info, host, newer)
    return found


def base_of(info):
    return info.get('base_branch') or info['epic'].get('base')


def check(flow, info, host, request):
    """`Merged` for a request of the epic branch that the host says is merged: each part that its head
    lacks, then the proof. It writes nothing. PrLookupError when the host or Git cannot tell."""
    epic, wt = info['epic'], epicstory.worktree_of(info)
    prhost.fetch_head(wt, host, epic.get('remote'), request)
    base, head = base_of(info), request['head']
    parts, files = [], []
    if request['base'] != base:
        parts.append(OTHER_BASE)
    merges = flowdone.done_merges(info)
    stories = [sid for sid, sha in merges.items()
               if not (sha and prhost.has_commit(wt, head, sha))]
    if stories:
        parts.append(f"the merge of these stories: {', '.join(stories)}")
    lost = [entry['file'] for entry in backlog.load_record(flow)['items'].values()
            if entry.get('file') and not committed(wt, [head], entry['file'])]
    if lost:
        parts.append(f'{len(lost)} backlog item(s)')
        files += lost
    if all(step.get('state') == 'done' for step in (info.get('steps') or {}).values()):
        move = lost_move(info, wt, head)
        if move:
            parts.append(DESIGN_MOVE)
            files += move
    local = epicstory.head_of(info)
    if not local:
        raise prhost.PrLookupError(f'{prhost.LOOKUP_FAILED}: cannot read the epic branch '
                                   f"{epic['branch']} in {wt}: run the same command again")
    checked = head if prhost.has_commit(wt, head, local) else local
    if not parts:
        proof, why = prhost.proof(wt, remote_host(request['url'], wt), request['url'], base,
                                  checked, merges, epic.get('remote'))
        if not proof:
            if prhost.temporary(why):
                raise prhost.PrLookupError(why)
            parts.append(LATER_WORK)
    return Merged(request['url'], head, checked, tuple(parts), tuple(files))


def accept(flow, found):
    """Take the complete merged request as the last publish of the epic: the request, the publish
    fields and an empty `epic.proof` in one write. None, or why not."""
    info = flows.load_flow(flow) or {}
    entry = cicommit.look(flow, EPIC, found.url, found.head, epicstory.worktree_of(info),
                          force=True)
    if epicready.judge(entry) != (epicready.READY, 'merged'):
        return (f'{prhost.LOOKUP_FAILED}: the checks of the host do not say that {found.url} is '
                'merged: run the same command again')
    with gitlock.git_lock(flow):
        info = flows.load_flow(flow) or {}
        if info.get('state') in flows.HELD_STATES:
            return f"the flow is {info['state']}: no write"
        why = steps.owner_problem(info)
        if why:
            return why
        with flows.edit_flow(flow) as fresh:
            branch = fresh['epic']['branch']
            waiting = [sid for sid, step in (fresh.get('steps') or {}).items()
                       if step.get('state') != 'done']
            fresh['epic'].update(pr=found.url, published_at=common.now(), proof={},
                                 published_all=not waiting, published_waiting=waiting)
            base = fresh.get('base_branch') or fresh['epic'].get('base')
            fresh.setdefault('requests', {})[branch] = prhost.request_entry(branch, base,
                                                                            found.url)
            fresh.pop('no_request', None)
    return None


def take(flow):
    """`look`, then `accept` for a complete request: (`Merged` or None, None), or (None, why) for a
    read that did not end."""
    try:
        found = look(flow, flows.load_flow(flow) or {})
        why = accept(flow, found) if found and not found.parts else None
    except (prhost.PrLookupError, common.LockTimeout, flows.FlowError) as exc:
        return None, str(exc)
    return (None, why) if why else (found, None)


def prove(flow, found):
    """Read the proof of the accepted request (`epicready.prove`) and save it: None, or why not."""
    kind, got = epicready.prove(flows.load_flow(flow) or {}, found.url, found.checked)
    if kind != epicready.READY:
        return got
    with flows.edit_flow(flow) as info:
        info['epic']['proof'] = got
    return None


def words(found):
    return '; '.join(found.parts)


def report(flow, found):
    """The one problem of a merged request that lacks a part: the problem of an older request is over.
    Its proof goes: so the next publish runs again, after a publish by hand and a new request."""
    cause = f'{CAUSE}{found.head}'
    retry.problem(
        flow, publishretry.STEP, EPIC, cause, f'{MISSING}: {words(found)}',
        names=found.files, skipped='the end of the flow with this request',
        action=f'run AP design publish --flow {flow}, open a new request of the epic branch on '
               f'the host, then answer `Try again`: {found.url}')
    for pid, old in retry.problems(flow).items():
        if (old['class'], old['subject']) == (publishretry.STEP, EPIC) and old['cause'] != cause \
                and old['cause'].startswith(CAUSE):
            retry.solved(flow, pid, 'a newer merged request took its place')
    with flows.edit_flow(flow) as info:
        info['epic']['proof'] = {}

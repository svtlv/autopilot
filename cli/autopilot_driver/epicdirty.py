"""The epic worktree with changes that are not committed (step `worktree` of `retry`).

`conductepic.base` calls `look` in each pass, before the base comes in and before a publish:

    look ──► finish a stopped publish (`publishwrites`)
      │
      ├─► clean, or an open merge ────────────────────────────────► None: the gate goes on
      │
      ▼ dirty
    record `epic.dirty` + one note ──► a look counts one try ──► WAIT
                                             └─ no try left ──► SPENT

After `SPENT`, the gate calls `from_pushed` (step `publish`):

    the recorded request is merged (`mergedrequest.take`) ──► no request: the gate takes it
       │ no
    the head of epic/<slug> on the remote, fetched
       ├─ has the merge of each done story ──► open or reuse a draft request ─┐
       └─ a story or its `merged_sha` is missing ──► no request ──────────────┤
                                                                              ▼
                                                        problem of the worktree, then the question

Note: only the finish of a stopped publish changes the epic worktree. It writes and commits the recorded
files. Nothing else here makes a commit, push or base merge. The merged work of the flow goes
before the request opens (`flowclean.tidy`), and this holds no request.

`flowend` calls `last_request` when nobody can go on with the epic step, also with a clean worktree: the
same request, under its own cause (`last-<cause>`), and then the flow ends.

Rules:
- A `git status` that fails is no clean worktree: it holds the gate like a dirty file.
- The driver keeps each other file: it makes no commit, stash or restore. An open merge is no such
  case: it goes to the fix cycle `merge-conflict` (`epicsync`).
- The record field `epic.dirty` of `conductor.json` holds the exact files and the stage of the
  gate that they hold. It is also the mark that the conductor waits.
- A look counts a try only after `worktree_retry_delay`. The cause is the one of the final
  publish (`publishretry.epic_cause`), so a restart keeps the count.
- A clean worktree renews the tries, solves the problem and then removes `epic.dirty`, so a kill
  between these steps repeats them.
- A merged recorded request comes before the pushed head, which the host can delete with the
  branch. A complete one writes no worktree problem. `last_request` saves its proof, and a proof
  that waits is a failed try. One that lacks a part gets its problem (`mergedrequest.report`).
- The request from the pushed commits is a draft. It is a normal request only when the host or
  the tool has no drafts (`prhost.no_drafts`). Its text comes from the pushed commit. The caller
  writes the list of the open problems into it (`flowend.settle`).
- When the last request does not open, one problem names the branch and the reason: no second one
  comes beside the problem of an earlier publish.
- It records `published_all` False, `published_waiting` None and an empty `epic.proof`, so the
  normal publish runs when the worktree is clean, and `flowdone.epic_published` stays False until
  then.

Layer: it imports `backlog`, `common`, `conductpr`, `conductprompt`, `conductpush`,
`conductrec`, `designmove`, `epicstory`, `flowclean`, `flowdone`, `flows`, `gitlock`,
`mergedrequest`, `openmerge`, `prhost`, `publishretry`, `publishwrites`, `remotes`, `retry` and
`steps`. `flowend`, `conductepicask` and `conductepic` import it.
"""
import functools
from pathlib import Path

from . import (
    backlog, common, conductpr, conductprompt, conductpush, conductrec, designmove, epicstory,
    flowclean, flowdone, flows, gitlock, mergedrequest, openmerge, prhost, publishretry,
    publishwrites, remotes, retry, steps)

STEP = 'worktree'  # the step of the retry rule, and the class of its problem
STAGE = 'base'  # the step of the gate that the files hold
WAIT, SPENT = 'wait', 'spent'
WAITING = 'the conductor waits for a clean epic worktree'  # the note: no file name is in it
DIRTY = 'the epic worktree has changes that are not committed'  # the problem, with a request
UNREAD = '`git status` fails in the epic worktree'  # the problem when nobody can read it
NONE_OPEN = ', and no final request is open'
NO_REQUEST = f'{DIRTY}{NONE_OPEN}'
OPENED = 'the conductor opened the epic pull request from the pushed commits'  # the two notes
NOT_OPENED = 'the conductor opened no epic pull request from the pushed commits'
LAST = 'last-'  # the start of the cause of the last request
LAST_WHAT = 'the final pull request of the pushed branch {} did not open'  # its problem
SKIPPED = 'the final pull request and the end of the flow'


def key(flow, info):
    """The entry of the retry rule for the dirty epic worktree."""
    return flow, STEP, epicstory.EPIC_ID, publishretry.epic_cause(info)


def saved(flow):
    """The record field `epic.dirty`, or None."""
    return ((conductrec.read(flow) or {}).get('epic') or {}).get('dirty')


def save(flow, dirty):
    """Set the record field `epic.dirty`; None removes it."""
    with conductrec.edit(flow) as rec:
        epic = {'pr': None, 'ask': None, **(rec.get('epic') or {}), 'dirty': dirty}
        if dirty is None:
            del epic['dirty']
        rec['epic'] = epic


def renew(flow, info):
    """New tries: the worktree is clean, or the answer is `Try again`."""
    retry.renew(*key(flow, info))


def finish_writes(flow, wt):
    """Finish a publish that a kill stopped (`publishwrites.finish`), under git_lock. When a
    check or the finish fails, or a file differs from the record, the files hold the gate."""
    if not publishwrites.saved(flows.load_flow(flow)):
        return
    try:
        with gitlock.git_lock(flow):
            info = flows.load_flow(flow) or {}
            if info.get('state') in flows.HELD_STATES or steps.owner_problem(info):
                return
            steps.require_checkout(wt, info['epic']['branch'])
            publishwrites.finish(flow, wt, steps.commit_paths)
    except (flows.FlowError, common.LockTimeout, OSError):
        pass  # the next pass tries it again


def look(flow, info):
    """None when no file holds the gate, else WAIT or SPENT."""
    wt = epicstory.worktree_of(info)
    if not wt or not Path(wt).is_dir() or openmerge.merge_head(wt):
        return None  # `epicsync` says what is wrong with the worktree, or gives the conflict
    finish_writes(flow, wt)
    try:
        files, unread = sorted(steps.dirty_files(wt)), None
    except steps.HeldWorktree as exc:  # nobody knows that it is clean: it holds the gate too
        files, unread = [], str(exc)
    old = saved(flow)
    if not files and not unread:
        if old:
            renew(flow, info)
            publishretry.solve(flow, epicstory.EPIC_ID, STEP, 'the epic worktree is clean')
            save(flow, None)
        return None
    found = {'files': files, 'stage': STAGE, **({'unread': True} if unread else {})}
    if old != found:
        save(flow, found)
    if not old:
        conductprompt.note(flow, WAITING, unread or
                           f'files with changes that are not committed: {len(files)}')
    view = retry.check(*key(flow, info))
    if view['state'] in ('new', 'ready'):
        view = retry.failed(*key(flow, info), f"try-{view['used'] + 1}")
    return SPENT if view['state'] == 'spent' else WAIT


# the final request from the pushed commits -----------------------------------------------------

def pushed_head(info):
    """(the commit of `epic/<slug>` on the remote, which Git fetched; None), or (None, why)."""
    epic = info['epic']
    wt, remote, branch = epic['worktree'], epic['remote'], epic['branch']
    sha, why = remotes.remote_read(wt, remote, branch)
    if sha is None:  # the server error line comes near the start: the conductor keeps the start
        return None, (f'cannot read the branches of {remote}: {prhost.error_line(why, 160)}: '
                      'check the network and the login')
    if not sha:
        return None, f'the epic branch {branch} is not on {remote}'
    code, out = remotes.fetch_pushed(wt, remote, branch)
    if code != 0:
        return None, f'git fetch of the epic branch failed: {prhost.error_line(out, 160)}'
    # the branch can move between the two reads: the stories and the text need the fetched commit
    code, sha = steps.git(wt, 'rev-parse', '--verify', 'FETCH_HEAD^{commit}')
    if code != 0:
        return None, 'cannot read the fetched commit of the epic branch'
    return sha, None


def pushed_request(flow, info):
    """One try of the request from the pushed commits, for `publishretry.attempt`: (its result,
    None), or (its result, the problem). A kill repeats it: the request that is open is used. A
    merged recorded request is the result `merged_request` (`mergedrequest.take`), with no new
    one."""
    found, problem = mergedrequest.take(flow)
    if problem:
        return {}, problem
    if found:
        return {'merged_request': found, 'pr': None}, None
    flowclean.tidy(flow, leave=True)  # it takes git_lock itself
    sha, problem = pushed_head(info)
    if problem:
        return {}, problem
    epic = info['epic']
    wt, branch = epic['worktree'], epic['branch']
    missing = [sid for sid, step in (info.get('steps') or {}).items() if step.get('state') == 'done'
               and not (step.get('merged_sha')
                        and prhost.has_commit(wt, sha, step['merged_sha']))]
    if missing:
        return {}, (f'the epic branch on the remote does not have the merge of these stories: '
                    f"{', '.join(missing)}")
    url = conductpush.epic_remote(flow)[2]
    why = prhost.pr_tool(wt, url)[1]
    if why:
        return {}, why
    base = info.get('base_branch') or epic.get('base')
    title, body = epic.get('title') or branch, conductpr.body(flow, info, sha)
    try:
        # `flow stop` ends only when no command holds git_lock and no create of the request runs
        with prhost.final_request(flow) as watch, gitlock.git_lock(flow):
            fresh = flows.load_flow(flow) or {}
            if fresh.get('state') in flows.HELD_STATES:
                return {}, f"the flow is {fresh['state']}: no remote write"
            why = steps.owner_problem(fresh)
            if why:
                return {}, why
            made = prhost.open_pr(wt, url, branch, base, title, body, True, strict=True, flow=flow,
                                  commit=sha, normal=True, final=True, watch=watch)
            if not made['pr']:
                return made, made['skipped']
            with flows.edit_flow(flow) as fresh:  # not the last state: the normal publish comes later
                fresh['epic'].update(pr=made['pr']['url'], published_at=common.now(), proof={},
                                     published_all=False, published_waiting=None)
                flowdone.opened_draft(fresh, made['pr'])
    except (prhost.BaseMismatch, prhost.PrLookupError, common.LockTimeout, flows.FlowError) as exc:
        return {}, str(exc)  # FlowError: also a create that a killed command left at work
    return {**made, 'sha': sha}, None


def left_out(flow, info, sha):
    """What the pushed commit sha (None: HEAD) does not have, beside the local files: each backlog
    item of the flow that did not land, and the move of the design to its completed folder."""
    items = [f"backlog item that did not land: {entry['file']}"
             for entry in backlog.load_record(flow)['items'].values()
             if entry.get('state') != 'merged' and entry.get('file')]
    found = designmove.places((info.get('design') or {}).get('path'))
    if found and epicstory.git(info, 'cat-file', '-e', f"{sha or 'HEAD'}:{found[0]}")[0] == 0:
        items.append(f'design move that did not land: {found[0]} to {found[1]}')
    return items


def report(flow, info, out):
    """The problem of the worktree with no try left. out: the result of `pushed_request`."""
    wt, opened = epicstory.worktree_of(info), bool(out.get('pr'))
    dirty = saved(flow) or {}
    files, unread = dirty.get('files') or [], dirty.get('unread')
    skipped = 'the last state of the final pull request and the end of the flow' if opened \
        else SKIPPED
    what = (UNREAD if unread else DIRTY) + ('' if opened else NONE_OPEN)
    fix = f'make `git status` work in {wt}' if unread else f'commit or remove the files in {wt}'
    retry.problem(*key(flow, info), what,
                  names=files + left_out(flow, info, out.get('sha')),
                  tries=retry.check(*key(flow, info))['tries'], skipped=skipped,
                  action=f'{fix}, then answer `Try again`. After the end of the flow: AP design publish '
                         f'--flow {flow}', dirty_files=len(files))


def from_pushed(flow, info):
    """No try of the worktree is left: the final request from the pushed commits, under the retry
    rule of a publish, then the problem of the worktree. A merged request with every part has no
    such problem. The `publishretry.Try` of the publish."""
    got = publishretry.attempt(
        flow, epicstory.EPIC_ID, publishretry.epic_cause(info),
        functools.partial(pushed_request, flow, info),
        functools.partial(conductpush.offline, flow, 'publish'), SKIPPED,
        **publishretry.epic_words(info))
    if got.kind == publishretry.DONE:
        conductpush.went_through(flow, epicstory.EPIC_ID)
    found = (got.out or {}).get('merged_request')
    if got.kind != publishretry.WAIT and not (found and not found.parts):
        report(flow, info, got.out or {})
    return got


def last_try(flow, info):
    """`pushed_request` of `last_request`: a complete merged request also needs its proof."""
    out, problem = pushed_request(flow, info)
    found = out.get('merged_request')
    if problem is None and found and not found.parts:
        problem = mergedrequest.prove(flow, found)
    return out, problem


def last_request(flow, info):
    """The flow ends with no result of the epic step: the final request from the pushed commits, once
    under the retry rule of a publish. True when that ended, also with no request: then a problem says
    why. False: a later pass tries it again, also for the proof of a merged request."""
    cause = f'{LAST}{publishretry.epic_cause(info)}'
    if retry.check(flow, publishretry.STEP, epicstory.EPIC_ID, cause)['state'] == 'done':
        return True  # a later write of the end waits: no second look at the host
    words = publishretry.epic_words(info, LAST_WHAT)
    if any(note['state'] == retry.OPEN and note['class'] == publishretry.STEP
           and note['subject'] == epicstory.EPIC_ID and note['cause'] == publishretry.epic_cause(info)
           for note in retry.problems(flow).values()):
        words['what'] = None  # the problem of the earlier publish says that no request is open
    got = publishretry.attempt(
        flow, epicstory.EPIC_ID, cause, functools.partial(last_try, flow, info),
        functools.partial(conductpush.offline, flow, 'publish'), 'the final pull request',
        own_only=True, **words)
    if got.kind == publishretry.WAIT:
        return False
    if got.kind == publishretry.DONE:
        conductpush.went_through(flow, epicstory.EPIC_ID)
        found = got.out.get('merged_request')
        if found is None:
            conductprompt.note(flow, OPENED, got.out['pr']['url'])
        elif found.parts:
            mergedrequest.report(flow, found)
    elif got.out is not None:  # else no call ran: the note is there
        conductprompt.note(flow, NOT_OPENED, got.problem)
    return True

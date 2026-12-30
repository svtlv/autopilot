"""The clean-up of one whole flow: each piece of merged work goes, with its worktree and branches.

    read the final request ─► end finished sessions ─► read and prove each tip      (no lock)
      ─► for each piece: git_lock ─► places.lock ─► flow.lock ─► is it still wanted? ─► remove it
      ─► save why the rest stays

`clean` is safe to run again, also after a kill. It takes each creation record (`creation`) and each
branch that a record of the flow names with no creation record: such a branch stays, and it is named.

    the final request    what goes, only with a merge proof (`removal`)
    none, or open        `done` stories, `done` side tasks and older runs
    merged               the epic or the run too, and all other merged work
    closed, not read     nothing

Rules:
- The commit count of the final report is saved first (`reportgit.save`), also for a held flow: a
  removed or merged branch cannot give it any more.
- Before the merge, the branch and the worktree of the final request stay (the epic, or the current
  run of a simple flow), and so does each story that is not `done`: a requeue needs it.
- An active epic keeps its branch also when its request is merged: its stories can still need it.
- A side task that is not `done` stays in each case: its subagent can work in it.
- With the publish choice `push` or `off`, the current run is the result of the flow
  (`creation.DELIVERABLE`). It stays, and this is no failure of the clean-up.
- A held flow, a flow that opens again and a flow that another one took over lose nothing. The state
  is read again under the locks: `flow.lock` keeps a requeue and a new question away from the
  removal. A flow whose state, `ends` count or final request is another one than at the start loses
  nothing more. A merged request is saved before the first removal, so a requeue that waited is
  refused after it (`flowreopen.FINAL_MERGE`).
- A refusal is a result, never an error. Call it with no lock: it ends sessions, and a resume can
  wait for `git_lock`.

`tidy` is the clean-up that the driver starts itself: before the final request opens, and at each end
of the flow. It stops nothing: a clean-up that is refused, blocked or failed changes no result, no
problem and no draft state. It does nothing after a stop answer of the user.

    before the request   `conductepic.open_request`, `epicdirty.pushed_request`, `publish`, and
                         `design publish` by hand (`flowcmd`)
    at an end            `flowend.settle` and `flowend.end` (the design stage), and by hand `publish`
                         (`cli`), `flow done` and `design publish` (`flowcmd`)
    the last end pass    `endpass.end_here` runs `flow cleanup --no-host`: no call of the host

After the end of the flow, the watchdog runs `flow cleanup` for a later merge, with no chat
(`cleanwatch`). Each clean-up of a `done` flow says if a later one can remove more (`can_go`): the
record `cleanup` of flow.json stays as long.

The reason code of each part that stays is in its creation record. `cleanup.keep` there says that no
try came at all: REQUEST, OPEN, DELIVERABLE, CLOSED, UNREAD, NO_HOST or BUSY. The list `unrecorded` of
flow.json has the work with no creation record: {kind, id, branch, folder, code}, and after a try also
`left` (the parts that stay) and `remote`. `cleanfacts` makes the clean-up part of the report from these
records. Before the epic branch goes, `attempt` saves if its last
conflict is resolved (`epicstory.keep_conflict`): nobody can ask the branch after it.

Layer: it imports `cleanup`, `cleanwatch`, `common`, `conductrec`, `creation`, `endpass`, `epicstory`,
`flowreopen`, `flows`, `gitlock`, `guard`, `layout`, `placeuse`, `prhost`, `remotes`, `removal`,
`reportgit`, `side` and `steps`. `publish`, `epicdirty`, `flowend`, `conductepic`, `flowcmd`,
`cleanfacts` and `cli` import it.
"""
import json
import os
from typing import NamedTuple, Optional

from . import (
    cleanup, cleanwatch, common, conductrec, creation, endpass, epicstory, flowreopen, guard, placeuse,
    prhost, removal, reportgit, side)
from .cleanwatch import recorded_final
from .creation import DELIVERABLE, EPIC, GONE, KEEP, REMOVED, RUN, SIDE, STORY
from .flows import DONE, HELD_STATES, FlowError, load_flow, require_flow
from .gitlock import clean_locks
from .layout import inside
from .remotes import git_remote
from .removal import BUSY, OTHER_OWNER, PARTS, UNREAD, Removal
from .steps import owner_problem

HELD, CHANGED = 'held', 'changed'  # the codes of a refusal of the whole flow, beside OTHER_OWNER
REQUEST, OPEN, CLOSED = 'request', 'open', 'closed'  # the codes of `keep`, beside the others
NO_HOST = 'no-host'  # of `keep` too: the last end pass makes no call of the host
NEEDS_HOST = 'it needs a read of the host, and the last end of the flow makes none'
MERGED = 'merged'
UNRECORDED = 'unrecorded'  # the field of flow.json
# the codes of a part that no later clean-up removes: nobody knows that the flow made it, or where its
# work goes
FOR_GOOD = (removal.NO_RECORD, creation.REUSED, OTHER_OWNER, removal.CHECKOUT, removal.NO_TARGET,
            removal.INTERRUPTED)
ORDER = (SIDE, STORY, RUN, EPIC)  # the work goes before the branch that holds its commits


class Work(NamedTuple):
    """One branch of the flow with its worktree. git_dir names the repository."""
    kind: str
    id: str
    repo: str
    git_dir: str
    branch: str
    folder: Optional[str]


# the final request ---------------------------------------------------------------------------

def read_final(info, host=True):
    """`recorded_final` with one read of the host: `state` (None with no request, `open`, `merged`,
    `closed`, or UNREAD), its `head` commit and `why` it is no merge proof (None: it is one). host
    False: no read, and the state NO_HOST for a request. The result keeps `host`."""
    found = dict(recorded_final(info), state=None, head=None, host=host,
                 why='the flow has no final pull request yet')
    if not found['url']:
        return found
    if not host:
        return dict(found, state=NO_HOST, why=NEEDS_HOST)
    remote, remote_url = git_remote(info['repo'], found['remote'])
    if not remote_url:
        return dict(found, state=UNREAD,
                    why=f'the remote {remote} of the pull request is gone: add it again')
    _, why = prhost.pr_tool(info['repo'], remote_url)
    if why:
        return dict(found, state=UNREAD, why=f"cannot ask for the state of {found['url']}: {why}")
    try:
        request, why = prhost.merged_request(info['repo'], remote, remote_url,
                                             {'url': found['url'], 'base': found['base']})
    except prhost.PrLookupError as exc:
        return dict(found, state=UNREAD, why=str(exc))
    return dict(found, state=request['state'], head=request['head'], why=why)


def is_over(info, final):
    """True when the final request is merged and no work of the flow needs its branch any more."""
    return final['state'] == MERGED and (
        info.get('state') == DONE or info.get('kind') != 'complex' and not run_after_publish(info))


def run_after_publish(info):
    """True when a run of the SIMPLE flow started after the run that it published: that one still
    needs the worktree and the branch."""
    published = (info.get('publish') or {}).get('session')
    if not published:
        return False
    metas = guard.session_metas()
    since = guard.age_key(published, metas.get(published))
    return any(meta.get('flow') == info['flow'] and meta.get('kind') == 'run'
               and guard.age_key(name, meta) > since for name, meta in metas.items())


def note_merge(info, final):
    """Save in info (flow.json, under its lock) that the final request of a `done` flow is merged:
    True for a new fact."""
    if final['state'] != MERGED or info.get('state') != DONE \
            or (info.get(flowreopen.FINAL_MERGE) or {}).get('url') == final['url']:
        return False
    info[flowreopen.FINAL_MERGE] = {'url': final['url'], 'head': final['head'], 't': common.now()}
    return True


# the work of the flow ------------------------------------------------------------------------

def final_branches(info):
    """The branches of the final request and of the current run: the clean-up keeps them until the
    merge. A simple flow can have a request that a kill left with no `publish` record."""
    names = {recorded_final(info)['branch'], (info.get('run') or {}).get('branch'),
             (info.get('epic') or {}).get('branch')}
    if info.get('kind') != 'complex':
        names |= {(info.get('final_create') or {}).get('branch'), *(info.get('requests') or {})}
    return names - {None}


def works(info, tasks):
    """The list of `Work` of the flow, the final branch last. tasks: `side.tasks_of`."""
    home, found = creation.repository(info['repo']), {}

    def add(kind, sid, branch, folder=None, repo=None, git_dir=home):
        if branch:
            repo = info['repo'] if git_dir == home else repo
            found.setdefault((git_dir, branch), Work(kind, sid, str(repo), git_dir, branch, folder))

    for entry in creation.entries(info):
        add(entry['kind'], entry['id'], entry['branch'], entry['folder'], entry['repo'],
            entry['git_dir'])
    for sid, task in tasks.items():
        work = task.get('work') or {}
        if work.get('kind') == 'worktree' and work.get('repo'):
            add(SIDE, sid, work.get('branch'), work.get('path'), work['repo'],
                creation.repository(work['repo']))
    epic, run = info.get('epic') or {}, info.get('run') or {}
    for sid, step in (info.get('steps') or {}).items():
        add(STORY, sid, step.get('branch'), step.get('worktree'))
    add(EPIC, creation.IDS[EPIC], epic.get('branch'), epic.get('worktree'))
    add(RUN, creation.IDS[RUN], run.get('branch'), run.get('path'))
    for name in (recorded_final(info)['branch'], (info.get('no_request') or {}).get('branch')):
        if name != info.get('base_branch'):  # a run in the main checkout; its start branch is older
            add(RUN, creation.IDS[RUN], name)
    last = final_branches(info)
    return sorted(found.values(), key=lambda work: (work.git_dir == home and work.branch in last,
                                                    ORDER.index(work.kind)))


def record_of(info, tasks, work):
    """The record that holds the marks of the clean-up of the work (`worktree_removed`, `cleaned`):
    of its story, side task, epic or current run, or None."""
    if work.kind == SIDE:
        return tasks.get(work.id)
    row = (info.get('steps') or {}).get(work.id) if work.kind == STORY else info.get(work.kind)
    return row if row and row.get('branch') == work.branch else None


def is_finished(info, tasks, work):
    """True when nothing of the work is left."""
    entry = creation.find(info, work.git_dir, work.branch)
    if entry:
        return all(creation.result(entry, part) in (REMOVED, GONE) for part in PARTS)
    return bool((record_of(info, tasks, work) or {}).get('cleaned'))


def deliverable(info):
    """(branch, mode) of the run that the publish choice `push` or `off` leaves as the result of a
    simple flow, or None. What the publish did (`no_request`) counts before the choice."""
    none = info.get('no_request') or {}
    mode = none.get('mode') or (info.get('publish_choice') or {}).get('mode')
    if info.get('kind') == 'complex' or recorded_final(info)['url'] or mode not in ('push', 'off'):
        return None
    return (info.get('run') or {}).get('branch') or none.get('branch'), mode


def kept_by(info, tasks, final, work):
    """(code, text) why the work stays, whatever its merge proof says, or None: the clean-up tries
    to remove it. With no call of the host, only a repository with no remote gets a try."""
    why = kept_by_state(info, tasks, final, work)
    if not why and not final['host'] and git_remote(work.repo)[0]:
        return NO_HOST, NEEDS_HOST
    return why


def kept_by_state(info, tasks, final, work):
    """`kept_by` for the state of the flow, of the work and of the final request."""
    if final['state'] in (CLOSED, UNREAD, NO_HOST):
        return final['state'], final['why']
    if work.kind == SIDE:
        state = (tasks.get(work.id) or {}).get('state')
        return None if state == 'done' else (
            OPEN, f"side task {work.id} is {state or 'not in the record'}: close it with side done")
    state = ((info.get('steps') or {}).get(work.id) or {}).get('state') or 'queued'
    if work.kind == STORY and state == 'done' or is_over(info, final):
        return None
    if work.kind == STORY:
        return OPEN, f'story {work.id} is {state}: a requeue needs its work'
    branch, mode = deliverable(info) or (None, None)
    if work.branch == branch:
        return DELIVERABLE, f'the publish choice {mode} leaves the branch as the result of the flow'
    if work.kind == RUN and work.branch not in final_branches(info):
        return None
    return REQUEST, final['why'] or f"the flow is {info.get('state') or 'active'}"


def can_go(info, tasks, final, work, why):
    """True when a later clean-up can remove something of the work with no new work in the flow. why:
    `kept_by`. A resource with uncertain ownership never can."""
    entry, code = creation.find(info, work.git_dir, work.branch), why and why[0]
    if not entry or code == DELIVERABLE \
            or entry['worktree_state'] != creation.MADE and not creation.is_removed(entry):
        return False
    if code == OPEN and work.kind == SIDE:
        return work.id in tasks  # `side done` can come
    if code in (OPEN, REQUEST) and not final['url']:
        return False  # only a requeue or a publish goes on with it, and each one makes a new record
    return any(creation.result(entry, part) not in FOR_GOOD for part in creation.made_parts(entry))


# the removal ---------------------------------------------------------------------------------

def refusal(info, start=None):
    """(code, text) why the flow of info loses nothing now, or None. start: its flow.json at the
    start of the clean-up."""
    def seen(one):
        return one.get('state') or 'active', one.get('ends') or 0, recorded_final(one)['url']

    flow, state, why = info['flow'], info.get('state') or 'active', owner_problem(info)
    if why:
        return OTHER_OWNER, why
    if state in HELD_STATES:
        return HELD, f'flow {flow} is {state}: it keeps its files until AP flow resume --flow {flow}'
    if flowreopen.MARK in info:
        return CHANGED, f'flow {flow} opens again now: it keeps its files'
    if start and seen(info) != seen(start):
        return CHANGED, f'flow {flow} changed during the clean-up: run flow cleanup again'
    return None


def read_job(flow, info, tasks, final, work):
    """The `Removal` of the work, with its tips read and proved. The caller holds no lock."""
    epic, run, over = info.get('epic') or {}, info.get('run') or {}, is_over(info, final)
    label = {EPIC: 'the epic', STORY: f'story {work.id}', SIDE: f'side task {work.id}'}.get(
        work.kind, 'the run' if work.branch in final_branches(info) else 'an older run')
    start = None
    if work.kind == SIDE:
        targets = cleanup.side_targets(info, tasks[work.id]['work'])
        start = cleanup.side_start(tasks[work.id]['work'])
    else:
        targets = {STORY: [epic.get('branch')], RUN: [run.get('branch')]}.get(work.kind, [])
        if work.kind != STORY or over:
            targets.append(final['base'])
    home = work.git_dir == creation.repository(info['repo'])
    job = Removal(flow, work.repo, work.branch, label, work.folder,
                  final['remote'] if home else None, targets,
                  (final['url'], final['head']) if home and over and not final['why'] else None, start)
    job.read()
    return job


def stays(work, code, text):
    """The result of work that stays with no try."""
    return {'kind': work.kind, 'id': work.id, 'removed': False, 'done': False,
            'worktree': work.folder, 'branch': work.branch, 'kept': [text], 'code': code}


def last_conflict(flow):
    """The commit of the last conflict of the epic, or None."""
    story = conductrec.story(conductrec.read(flow), epicstory.EPIC_ID)
    return (story['progress'].get('conflict') or {}).get('epic')


def attempt(flow, start, final, work, job):
    """The removal of one piece of work under the locks, when the flow still permits it:
    (refusal of the whole flow or None, result of the work or None)."""
    try:
        with clean_locks(flow) as held:
            stop = refusal(held, start)
            if stop:
                return stop, None
            if note_merge(held, final):
                creation.save(held)  # before the first removal
            why = kept_by(held, side.tasks_of(flow), final, work)
            if why:
                return None, stays(work, *why)
            if work.kind == EPIC and epicstory.keep_conflict(held, last_conflict(flow)):
                creation.save(held)
            out = job.run(held)
    except common.LockTimeout as exc:
        return None, stays(work, BUSY, f'another command holds a lock of the flow: {exc}')
    if out['kept'] and final['state'] == MERGED and final['why'] \
            and work.branch in final_branches(start):
        out['kept'] = [final['why'], *out['kept']]
    code = next((job.results[part] for part in PARTS
                 if job.results[part] not in (REMOVED, GONE)), None)
    return None, {'kind': work.kind, 'id': work.id, **out, 'code': code}


def clean(flow, host=True, keep=None):
    """Remove the merged work of the flow (see the top): {flow, refused, final, results}. host False:
    make no call of the host, so only work of a repository with no remote can go. keep: a branch of
    the repository of the flow that the caller publishes next; it gets no try.

    refused: (code, text) of a flow that loses nothing (more) now, or None. final: `read_final`, or
    None with a refusal at the start. results: one for each `Work` that is not finished, as
    `removal.remove_work` with `kind`, `id` and `code` (the reason of the first part that stays)."""
    start, tasks = require_flow(flow), side.tasks_of(flow)
    out = {'flow': flow, 'refused': refusal(start), 'final': None, 'results': []}
    if out['refused']:
        if out['refused'][0] == OTHER_OWNER:
            cleanwatch.drop(flow)
        return out
    out['final'] = final = read_final(start, host)
    published = (creation.repository(start['repo']), keep)
    left = [(work, kept_by(start, tasks, final, work)) for work in works(start, tasks)
            if (work.git_dir, work.branch) != published and not is_finished(start, tasks, work)]
    for work, why in left:
        if not why and creation.find(start, work.git_dir, work.branch):
            placeuse.end_finished(flow, work.folder)
    jobs = {}
    for work, why in left:
        try:
            jobs[work] = None if why else read_job(flow, start, tasks, final, work)
        except (FlowError, common.LockTimeout) as exc:
            jobs[work] = None
            out['results'].append(stays(work, BUSY, str(exc)))
    if any(jobs.values()):
        reportgit.save(flow)
    for work, why in left:
        if why:
            out['results'].append(stays(work, *why))
        elif jobs[work]:
            out['refused'], found = attempt(flow, start, final, work, jobs[work])
            if out['refused']:
                break
            out['results'].append(found)
    save(flow, start, final, out['results'], jobs)
    return out


def mark(flow, info, tasks, work, removed, done):
    """Set the marks of the clean-up in the record of the work: in info, or in side.json."""
    row = record_of(info, tasks, work)
    fields = {**({'worktree_removed': True} if removed else {}),
              **({'cleaned': common.now() if work.kind == SIDE else True} if done else {})}
    if not row or all(row.get(key) for key in fields):
        return
    if work.kind == SIDE:
        side.update_task(flow, work.id, **fields)
    else:
        row.update(fields)


def what_is_left(job):
    """The parts that stay after the try of job (`Removal`) and the remote with the branch; {} for no
    try. The creation record has this for all other work."""
    if not job or not job.results:
        return {}
    return {'left': [part for part in PARTS if job.results[part] not in (REMOVED, GONE)],
            'remote': job.remote}


def note(entry, fields):
    """Set the fields of the clean-up of a creation record, and remove the ones with no value."""
    kept = {name: value for name, value in {**(entry.get('cleanup') or {}), **fields}.items()
            if name not in fields or value}
    if kept or entry.get('cleanup'):
        entry['cleanup'] = kept


def save(flow, start, final, results, jobs):
    """Save the end of the clean-up. The marks of the records come from the creation records, so the
    next call completes them after a kill. The reasons of the work that stays are of this state of
    the flow: a flow that changed gets none. A `done` flow gets its record of a later look too. jobs:
    the `Removal` of each `Work` that had one."""
    seen = {(row['kind'], row['id'], row['branch']): row for row in results}
    held = {key: placeuse.workers(row['worktree'])[0] for key, row in seen.items()
            if row['code'] == removal.SESSION}
    try:
        with common.file_lock(common.flow_dir(flow) / 'flow.lock'):
            info, tasks = require_flow(flow), side.tasks_of(flow)
            old, current = json.dumps(info), not refusal(info, start)
            lost, later = [], False
            for work in works(info, tasks):
                entry = creation.find(info, work.git_dir, work.branch)
                key = work.kind, work.id, work.branch
                row = seen.get(key) or {}
                done = is_finished(info, tasks, work) or not entry and row.get('done')
                removed = creation.is_removed(entry) if entry else row.get('removed')
                mark(flow, info, tasks, work, done or removed, done)
                why = None if done else kept_by(info, tasks, final, work)
                if not current:
                    continue
                if entry:
                    busy = BUSY if row.get('code') == BUSY else None  # no try came to its end
                    note(entry, {KEEP: why[0] if why else busy, creation.SESSIONS: held.get(key)})
                    later = later or not done and can_go(info, tasks, final, work, why)
                elif not done:
                    lost.append({'kind': work.kind, 'id': work.id, 'branch': work.branch,
                                 'folder': work.folder, 'code': why[0] if why else row.get('code'),
                                 **what_is_left(jobs.get(work))})
            if current:
                note_merge(info, final)
                info.pop(UNRECORDED, None)
                if lost:
                    info[UNRECORDED] = lost
                cleanwatch.settle(info, later, final['state'] == CLOSED)
            if json.dumps(info) != old:
                creation.save(info)
    except common.LockTimeout:
        pass  # the next clean-up saves it: the creation records have each removal


# the clean-up that the driver starts itself ----------------------------------------------------

def tidy(flow, leave=False, keep=None):
    """`clean` before the final request opens and at each end of the flow (see the top). It never
    raises and never holds its caller: a failure is one line of the flow log. The caller holds no lock.
    leave: this process belongs to the driver alone (the conductor), so it first leaves a folder that
    the clean-up can remove. The folder of a person who runs a command stays (`removal.INSIDE`).
    keep: see `clean`; a publish needs its branch and worktree."""
    reportgit.save(flow)  # it never raises
    try:
        info = load_flow(flow)
        if info is None or info.get('state') in HELD_STATES or endpass.stop_answer(flow):
            return
        if leave:
            leave_folder(flow, info)
        clean(flow, keep=keep)
    except (Exception, SystemExit) as exc:  # the request and the end of the flow come all the same
        removal.log_once(flow, 'recovery', 'flow', 'the clean-up of the flow failed: its files stay',
                         f'{type(exc).__name__}: {common.one_line(exc)}')


def leave_folder(flow, info):
    """Go to the checkout of the flow when this process works in a worktree of the flow: Windows
    removes no folder that a process works in."""
    try:
        here = os.getcwd()
    except OSError:  # the folder is gone
        here = None
    if here is None or any(work.folder and inside(here, work.folder)
                           for work in works(info, side.tasks_of(flow))):
        os.chdir(info['repo'])


# `flow cleanup` ------------------------------------------------------------------------------

def clean_flow(flow, host=True):
    """`flow cleanup`: the clean-up of the flow for its owner. host: see `clean`.

    An epic gives {flow, pr, state, done, epic, stories, side}. A simple flow gives the result of its
    current run with `pr` and `state`. A flow with side tasks gets the key `side` (one result for each
    `done` task that was tried), and older runs come as `runs`. When the run part has nothing to
    remove or cannot say, such a flow still gets these results with the key `run_error`; a flow with
    none of them gets a FlowError. A held flow is a FlowError too."""
    out = clean(flow, host)
    rows, info = out['results'], require_flow(flow)
    if out['refused'] and not rows:
        raise FlowError(out['refused'][1])
    main = (info.get('run') or {}).get('branch')
    sides = [row for row in rows if row['kind'] == SIDE and row['code'] != OPEN]
    runs = [row for row in rows if row['kind'] == RUN and row['branch'] != main]
    more = {**({'side': sides} if side.tasks_of(flow) else {}), **({'runs': runs} if runs else {}),
            **({'refused': out['refused'][1]} if out['refused'] else {})}
    final = out['final']
    if info.get('kind') == 'complex':
        epic = next((row for row in rows if row['kind'] == EPIC), None)
        return {'flow': flow, 'pr': final['url'], 'state': final['state'],
                'done': not out['refused'] and all(row['done'] for row in rows), 'epic': epic,
                'stories': [row for row in rows if row['kind'] == STORY], **more}
    try:
        return {**run_result(info, final, next(
            (row for row in rows if row['kind'] == RUN and row['branch'] == main), None)), **more}
    except FlowError as exc:
        if not more:
            raise
        return {'flow': flow, **more, 'run_error': str(exc)}


def run_result(info, final, row):
    """The result of the current run of a simple flow. row: its result of `clean`, or None. FlowError
    when the flow has no run that the clean-up can remove."""
    flow, run, url = info['flow'], info.get('run') or {}, final['url']
    branch = run.get('branch')
    if not branch:
        raise FlowError(f'flow {flow} has no run worktree: there is nothing to remove')
    if row is None and run.get('cleaned'):
        return {'flow': flow, 'removed': True, 'done': True, 'already': True, 'branch': branch,
                'kept': []}
    if row and row['code'] == DELIVERABLE:
        return {'flow': flow, **row, 'done': True}  # nothing is left for the clean-up
    if not url or final['branch'] != branch:
        raise FlowError(f'flow {flow} has no pull request of {branch}: publish the run first')
    if final['state'] in (UNREAD, NO_HOST):
        raise FlowError(final['why'])
    return {'flow': flow, **(row or {}), 'pr': url, 'state': final['state']}

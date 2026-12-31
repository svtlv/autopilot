"""The one function that opens an ended flow again (Story 6): a requeue, `AP flow conduct`, a resume
and a new run use it.

    blocker ──► a reason: write nothing
       │ None
       ▼
    reopen: flow lock ─► conductor record lock ─► the stopped state and the dependencies again
        1  flow.json       `reopening` holds the story id; the story goes to `queued`;
                           `reopening_run` holds a new run of a SIMPLE flow
        2  retry.json      the entries of the marked stories, of `epic` and of the end pass go
        3  conductor.json  new allowances, no refusal, no question of the end, no mark of a
                           timer (`taken`) and no part that was given up; `running`. A new run of a
                           SIMPLE flow adds its stage `run` to the `trail`
        4  flow.json       `active`, `reopened`, no mark, no result and no record of a later
                           clean-up (`cleanwatch`). The record of the report model is `dropped`: the
                           next pass of the conductor removes it (`reportmodel.watch`). It is the
                           last write

Note: the last write opens the flow. `reopening` stays in flow.json until then. So the next call does
each write again after a kill. A story that is `queued` with no mark, in a flow and a record that are
not `done`, is a completed request: nothing is written.

`due` says when a conductor must open the flow first: the mark is there, or a story is `queued` and
the record or the flow is `done`. `AP flow conduct`, `flow recover` and the watchdog use it (the
watchdog for the mark only). `ended` says when a runner launch must open the flow first: the flow
is finished, or its record is `done`.

Rules:
- A held flow (`flows.HELD_STATES`, or a record `stopped`) never opens here: only `flow resume`
  (`flowresume`) opens it.
- A requeue refuses a story that cannot go to `queued`, and a story with a dependency that is
  `failed` or `blocked`: the conductor would wait for it with no end.
- A flow whose final request is `merged`, or cannot be read, does not open. Only `blocker` reads the
  host: no read of a request comes under a lock. Before the clean-up removes the last work of a flow,
  it saves the merge (`FINAL_MERGE`). So a requeue that waits for the flow lock is refused after it.
- The allowances come from the ids of the mark, not from the queued stories: `set_step` also queues
  the dependent stories, and their counts stay. `story_decision_starts` stays: it is a budget.
- A record leaves `done` only when a new run of a SIMPLE flow or a queued story gives the conductor
  work. So a plan session leaves it `done`: else the conductor closes the flow again when that
  session is lost. A flow with no record gets none, and it is never due.
- A new run of a SIMPLE flow becomes the run of its story: stage `run`, so the conductor watches it
  and publishes it. The plan of this run becomes the plan of the story, so the pull request has its
  title and its tasks. The stage `worktree` of a new story record never goes on. flow.json keeps
  the id of the run with the mark, so the call that ends a killed reopening has it too.

Layer: it imports `cicommit`, `cihost`, `cleanwatch`, `common`, `conductrec`, `epicstory`, `flowdone`, `flows`,
`layout`, `place`, `retry` and `simplestory`.
"""
import contextlib
from pathlib import Path

from . import (
    cicommit, cihost, cleanwatch, common, conductrec, epicstory, flowdone, flows, layout, place, retry,
    simplestory)

MARK = 'reopening'  # the field of flow.json: the story ids, from the first write to the last one
RUN = 'reopening_run'  # the field of flow.json next to it: the new run of a SIMPLE flow
HELD_UP = ('failed', 'blocked')  # the states of a dependency that a requeue cannot wait for
MERGE = 'merge-conflict'  # the event whose open cycle of the epic holds an open merge
MERGED = 'is merged: start a new flow for more work'  # the end of the reason of a merged request
# the field of flow.json with the merged final request that the clean-up saw: {url, head, t}
FINAL_MERGE = 'final_merge'


def blocker(flow, sid=None):
    """Why the flow cannot open again for the story sid (None: no story), or None. It writes nothing
    and takes no lock."""
    info = flows.load_flow(flow)
    if info is None:
        return f'unknown flow {flow}: it has no flow.json'
    why = _refusal(info, conductrec.read(flow), flows.step_id(sid))
    return why or final_request(info)


def due(flow, info):
    """True when a conductor must open the flow before it goes on: a reopening that a kill stopped,
    or a queued story of a flow or a record that is `done`. info: its flow.json. False for a stopped
    flow or record, and for a flow with no record."""
    if not info or info.get('state') in flows.HELD_STATES:
        return False
    rec = conductrec.read(flow)
    if rec is None or rec.get('state') == 'stopped':
        return False
    if MARK in info:
        return True
    queued = any((step.get('state') or 'queued') == 'queued'
                 for step in (info.get('steps') or {}).values())
    return queued and 'done' in (rec.get('state'), info.get('state'))


def ended(flow):
    """True when a new runner must open the flow first: the flow is finished, or its record is
    `done`."""
    info = flows.load_flow(flow)
    return bool(info) and (flowdone.flow_finished(info)
                           or (conductrec.read(flow) or {}).get('state') == 'done')


def drop_mark(flow, why):
    """End a reopening that must not finish: the record is `done` again (a kill can come after
    `reopen` wrote it), then the mark goes, with one note. No mark, no write: it can go while this
    waits for the lock, because the call that made it completes the reopening."""
    if MARK not in (flows.load_flow(flow) or {}):
        return
    with flows.edit_flow(flow) as info:
        if MARK not in info:
            return
        if conductrec.read(flow) is not None:
            conductrec.update(flow, state='done', step='done')  # first: a kill keeps the mark
            common.crash_point('reopen.dropped')
        for key in (MARK, RUN):
            info.pop(key, None)
        flowdone.note(flow, 'the flow does not open again', why)


def completed(info, rec, sid=None):
    """True when there is nothing to open: no mark, a flow that is not finished, a record that is
    not `done`, and the story sid (when there is one) is `queued`."""
    if MARK in info or flowdone.flow_finished(info) or (rec or {}).get('state') == 'done':
        return False
    step = (info.get('steps') or {}).get(sid) or {}
    return sid is None or (step.get('state') or 'queued') == 'queued'


def reopen(flow, sid=None, held=None, run=None, **fields):
    """Open the flow again for the story sid (None: no story, as for a resume or a new run). The
    caller calls `blocker` first. held: the path of `flow.lock` that the caller holds
    (`sessionlaunch.launch_lock`). run: the id of the new run session that starts; only a SIMPLE
    flow records it. fields: `reason`, `plan`, `session` and `pr` of `set_step`. The result has the
    form of `set_step`. FlowError: a refusal under the locks."""
    flows.require_flow(flow)  # no lock file in the folder of an unknown flow
    sid, folder = flows.step_id(sid), common.flow_dir(flow)
    lock = contextlib.nullcontext() if held else common.file_lock(folder / 'flow.lock')
    with lock, common.file_lock(folder / conductrec.LOCK):
        info, rec = flows.require_flow(flow), conductrec.read(flow)
        why = _refusal(info, rec, sid)
        if why:
            raise flows.FlowError(why)
        if completed(info, rec, sid):
            if sid and any(value is not None for value in fields.values()):  # record them
                flows.set_step(flow, sid, 'queued', held=info, **fields)
                _write(info)
            return {'flow': flow, 'step': sid, 'state': 'queued', 'from': 'queued', 'blocked': [],
                    'unblocked': [], 'ready': flows.ready_steps(info)}
        marked = list(info.get(MARK) or [])
        if sid and sid not in marked:
            marked.append(sid)
        info[MARK] = marked
        if run and simplestory.is_simple(info):
            info[RUN] = run
        change = flows.set_step(flow, sid, 'queued', held=info, **fields) if sid \
            else {'flow': flow}
        _write(info)
        common.crash_point('reopen.story')
        retry.drop_subjects(flow, {*marked, epicstory.EPIC_ID})
        retry.clear_step(flow, conductrec.RESTARTS)  # new tries of the end pass (`endpass`)
        common.crash_point('reopen.retry')
        if rec is not None:
            _write_record(info, rec, marked)
            common.crash_point('reopen.record')
        info.update(state='active', reopened=common.now())
        for key in (MARK, RUN, 'reported', 'result', cleanwatch.FIELD):
            info.pop(key, None)
        if info.get(flowdone.EXPLANATION):  # its text is of the work before
            info[flowdone.EXPLANATION]['state'] = flowdone.DROPPED
        _write(info)
        common.crash_point('reopen.flow')
        flowdone.note(flow, 'the flow is open again',
                      f'story {sid} is queued again' if sid else 'it has work again')
    return change


def _refusal(info, rec, sid):
    """The refusals that the records give: they are checked again under the locks."""
    flow = info['flow']
    if info.get('state') in flows.HELD_STATES:
        by = 'flow pause' if info['state'] in flows.PAUSE_STATES else 'flow stop'
        return (f"flow {flow} is {info['state']} ({by}): it does not open again until AP flow "
                f'resume --flow {flow}')
    if (rec or {}).get('state') == 'stopped':
        return f'the conductor of flow {flow} is stopped: the flow does not open again'
    if saw_merge(info):
        return f"the final pull request {cleanwatch.recorded_final(info)['url']} {MERGED}"
    if sid is None:
        return None
    steps = info.get('steps') or {}
    if sid not in steps:
        return f'flow {flow} has no step {sid}'
    state = steps[sid].get('state') or 'queued'
    if state != 'queued' and 'queued' not in flows.MOVES[state]:
        return f'step {sid} cannot go from {state} to queued'
    for dep in steps[sid].get('depends_on') or []:
        held_up = (steps.get(dep) or {}).get('state')
        if held_up in HELD_UP:
            return (f'step {sid} waits for step {dep}, which is {held_up}: queue that one first '
                    f'with {flows.requeue_command(flow, dep)}')
    return None


def saw_merge(info):
    """True when the clean-up saved that the recorded final request of the flow is merged."""
    url = cleanwatch.recorded_final(info)['url']
    return bool(url) and (info.get(FINAL_MERGE) or {}).get('url') == url


def final_request(info):
    """Why the recorded final request of the flow keeps it closed, or None. One read of the host, and
    none for a flow with no request. A reason that ends with MERGED is for good."""
    url = cleanwatch.recorded_final(info)['url']
    if not url:
        return None
    seen = cihost.read(url, info.get('repo'))
    if seen is None:
        return f'the driver cannot read the final pull request {url} now: try again later'
    if seen.state == 'merged':
        return f'the final pull request {url} {MERGED}'
    return None


def _write(info):
    """flow.json of the flow, under the flow lock that the caller holds."""
    info['updated'] = common.now()
    common.write_json(flows.flow_file(info['flow']), info)


def _write_record(info, rec, marked):
    """The record of the conductor, under its lock: new allowances for the marked stories and the
    final request, the end of its refusal and its question of the end, and the new run of a SIMPLE
    flow (`RUN` of info). `conductrec.edit` and `cicommit.reset` take that lock again, so this
    writes rec itself."""
    simple, run = simplestory.is_simple(info), info.get(RUN)
    head = None if simple else epicstory.head_of(info)
    for sid in marked:
        _renew(rec, sid, ((info.get('steps') or {}).get(sid) or {}).get('published_sha'))
    _renew(rec, epicstory.EPIC_ID, head)
    if head or rec.get('epic'):
        epic = {'pr': None, **(rec.get('epic') or {}), 'ask': None}
        rec['epic'] = {**epic, 'base_since': head} if head else epic
    if run:  # also a record with no story: the default stage `worktree` never goes on
        story = conductrec.story(rec, simplestory.SIMPLE_ID)
        rec['stories'][simplestory.SIMPLE_ID] = dict(story, stage='run', run_session=run,
                                                     published=None, ask=None, **_plan_of(run))
        # also from the stage `run`: the bus then knows that the story started again. A repeat after
        # a kill adds it once more, which changes nothing
        conductrec.add_trail(rec, simplestory.SIMPLE_ID, 'run')
    if run or any((step.get('state') or 'queued') == 'queued'
                  for step in (info.get('steps') or {}).values()):
        rec.update(state='running', stage='stories', step=None if simple else 'stories')
    fresh = {*marked, epicstory.EPIC_ID, *([simplestory.SIMPLE_ID] if run else ())}
    taken = {name: keys for name, keys in (rec.get('taken') or {}).items() if name not in fresh}
    rec.update(refused=None, restarts=0, restart_mark=None, taken=taken, given_up=None,
               updated=common.now())
    common.write_json(conductrec.path(info['flow']), rec)


def _plan_of(run):
    """The plan fields of the story record from the session.json of the run session run; {} when it
    names no plan."""
    meta = common.read_json(common.state_root() / 'sessions' / run / 'session.json', {}) or {}
    repo, target = meta.get('repo'), meta.get('target')
    if not (repo and target):
        return {}
    rel = layout.repo_relative(repo, target)
    return {'plan_file': rel, 'title': place.plan_heading(Path(repo) / rel), 'goal': None}


def _renew(rec, sid, sha):
    """In rec: new fix cycles and a new allowance for the story sid, and a new CI record of its
    commit sha when it has one."""
    if sid in rec['stories']:
        story = conductrec.story(rec, sid)
        fix = dict(story['fix'])
        for event, entry in fix.items():
            # an open merge of the epic keeps its cycle
            if not (epicstory.is_epic(sid) and event == MERGE and not entry.get('exhausted')):
                fix[event] = dict(entry, base=len(entry.get('refs') or ()), exhausted=False,
                                  grant=None)
        rec['stories'][sid] = dict(story, fix=fix, allowance={})
    old = conductrec.commit(rec, sha)
    if old:
        rec['commits'][sha] = cicommit.new_record(old['url'], old)

"""The one function that opens an ended flow again (Story 6): a requeue, `AP flow conduct`, a resume
and a new run use it.

    blocker ──► a reason: write nothing
       │ None
       ▼
    reopen: flow lock ─► conductor record lock ─► the stopped state and the dependencies again
        1  flow.json       `reopening` holds the story id; the story goes to `queued`
        2  retry.json      the entries of the marked stories and of `epic` go
        3  conductor.json  new allowances, no refusal, no question of the end; `running`
        4  flow.json       `active`, `reopened`, no mark and no result (the last write)

Note: the last write opens the flow. `reopening` stays in flow.json until then. So the next call does
each write again after a kill. A story that is `queued` with no mark, in a flow and a record that are
not `done`, is a completed request: nothing is written.

Rules:
- A stopped flow (state `stopping` or `stopped`, or a record `stopped`) never opens.
- A requeue refuses a story that cannot go to `queued`, and a story with a dependency that is
  `failed` or `blocked`: the conductor would wait for it with no end.
- A flow whose final request is `merged`, or cannot be read, does not open. Only `blocker` reads the
  host: no read of a request comes under a lock.
- The allowances come from the ids of the mark, not from the queued stories: `set_step` also queues
  the dependent stories, and their counts stay. `story_decision_starts` stays: it is a budget.
- A record leaves `done` only when a SIMPLE flow or a queued story gives the conductor work. A flow
  with no record gets none.

Layer: it imports `cicommit`, `cihost`, `common`, `conductrec`, `epicstory`, `flowdone`, `flows`,
`retry` and `simplestory`.
"""
import contextlib

from . import cicommit, cihost, common, conductrec, epicstory, flowdone, flows, retry, simplestory

MARK = 'reopening'  # the field of flow.json: the story ids, from the first write to the last one
HELD_UP = ('failed', 'blocked')  # the states of a dependency that a requeue cannot wait for
MERGE = 'merge-conflict'  # the event whose open cycle of the epic holds an open merge


def blocker(flow, sid=None):
    """Why the flow cannot open again for the story sid (None: no story), or None. It writes nothing
    and takes no lock."""
    info = flows.load_flow(flow)
    if info is None:
        return f'unknown flow {flow}: it has no flow.json'
    why = _refusal(info, conductrec.read(flow), flows.step_id(sid))
    return why or _final_request(info)


def completed(info, rec, sid=None):
    """True when there is nothing to open: no mark, a flow and a record that are not `done`, and the
    story sid (when there is one) is `queued`."""
    if MARK in info or info.get('state') == flows.DONE or (rec or {}).get('state') == 'done':
        return False
    step = (info.get('steps') or {}).get(sid) or {}
    return sid is None or (step.get('state') or 'queued') == 'queued'


def reopen(flow, sid=None, held=None, **fields):
    """Open the flow again for the story sid (None: no story, as for a resume or a new run). The
    caller calls `blocker` first. held: the path of `flow.lock` that the caller holds
    (`sessions.launch_lock`). fields: `reason`, `plan`, `session` and `pr` of `set_step`. The
    result has the form of `set_step`. FlowError: a refusal under the locks."""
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
        change = flows.set_step(flow, sid, 'queued', held=info, **fields) if sid \
            else {'flow': flow}
        _write(info)
        common.crash_point('reopen.story')
        retry.drop_subjects(flow, {*marked, epicstory.EPIC_ID})
        common.crash_point('reopen.retry')
        if rec is not None:
            _write_record(info, rec, marked)
            common.crash_point('reopen.record')
        info.update(state='active', reopened=common.now())
        for key in (MARK, 'reported', 'result'):
            info.pop(key, None)
        _write(info)
        common.crash_point('reopen.flow')
        flowdone.note(flow, 'the flow is open again',
                      f'story {sid} is queued again' if sid else 'it has work again')
    return change


def _refusal(info, rec, sid):
    """The refusals that the records give: they are checked again under the locks."""
    flow = info['flow']
    if info.get('state') in flows.STOP_STATES:
        return f"flow {flow} is {info['state']} (flow stop): it does not open again"
    if (rec or {}).get('state') == 'stopped':
        return f'the conductor of flow {flow} is stopped: the flow does not open again'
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


def _final_request(info):
    """Why the recorded final request of the flow keeps it closed, or None. One read of the host."""
    url = (info.get('epic') or {}).get('pr') or (info.get('publish') or {}).get('pr')
    if not url:
        return None
    seen = cihost.read(url, info.get('repo'))
    if seen is None:
        return f'the driver cannot read the final pull request {url} now: try again later'
    if seen.state == 'merged':
        return f'the final pull request {url} is merged: start a new flow for more work'
    return None


def _write(info):
    """flow.json of the flow, under the flow lock that the caller holds."""
    info['updated'] = common.now()
    common.write_json(flows.flow_file(info['flow']), info)


def _write_record(info, rec, marked):
    """The record of the conductor, under its lock: new allowances for the marked stories and the
    final request, and the end of its refusal and its question of the end. `conductrec.edit` and
    `cicommit.reset` take that lock again, so this writes rec itself."""
    simple = simplestory.is_simple(info)
    head = None if simple else epicstory.head_of(info)
    for sid in marked:
        _renew(rec, sid, ((info.get('steps') or {}).get(sid) or {}).get('published_sha'))
    _renew(rec, epicstory.EPIC_ID, head)
    if head or rec.get('epic'):
        epic = {'pr': None, **(rec.get('epic') or {}), 'ask': None}
        rec['epic'] = {**epic, 'base_since': head} if head else epic
    if simple or any((step.get('state') or 'queued') == 'queued'
                     for step in (info.get('steps') or {}).values()):
        rec.update(state='running', stage='stories', step=None if simple else 'stories')
    rec.update(refused=None, restarts=0, restart_mark=None, updated=common.now())
    common.write_json(conductrec.path(info['flow']), rec)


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

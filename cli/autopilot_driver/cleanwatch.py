"""The look at the final request after the end of a flow: it finds a later merge with no chat, and then
the clean-up removes the rest of the merged work.

    the flow is `done` ─► the record `cleanup` in flow.json ─► each check of the watchdog
                                    ▲                               │ is the record due?
                                    │                               ▼
                                    │         the next read is saved ─► the child `AP flow cleanup`
                                    └── a later try can remove something ◄──┘
                                                 │ no
                                                 ▼
                                          the record goes

The record, in the write that makes the flow `done` (`begin`) and after each clean-up (`settle`):

    request, base, remote   the final request, its base and its remote. request: None for none
    t                       the end of the flow: the times count from it
    next                    the time of the next read
    sessions                the live sessions that hold merged work: the end of one makes the record due

Rules:
- The driver reads each `final_check_retry_delay` (1 hour) for `final_check_wait` (14 days), and then
  once a day, until nothing is left that a later try can remove (`flowclean.can_go`).
- A closed request removes nothing. Its reads end with `final_check_wait`.
- The pass saves the next read before it starts the child, so a child that fails never runs in each
  check. A look is no try of `retry`: this record alone has its time.
- The pass opens no flow and resumes nothing. The write that opens the flow removes the record: a
  requeue, a new run, a new question and `flow resume`. The clean-up asks again under its locks.
- The record is work for the watchdog. `flow cleanup` by hand writes a missing one, for an older flow.
- The child has the environment of the watchdog. With a login of the host that is only in a variable of
  a chat, each read fails and the work stays: `flow cleanup` by hand removes it.

Layer: it imports `common`, `creation`, `flows`, `hostenv`, `retry` and `watchdogjob`. `flowdone`,
`flowreopen`, `flowresume`, `flowclean` and `watchdog` import it.
"""
import contextlib

from . import common, creation, hostenv, retry, watchdogjob
from .flows import DONE, load_flow

FIELD = 'cleanup'  # of flow.json
STEP = 'final_check'  # of `[limits]`: its `wait` and its `retry_delay`
LATE_S = 24 * retry.HOUR  # from one read to the next after `final_check_wait`
KEY = 'clean-up'  # the key of a flow in a check result of the watchdog: `clean-up <flow>`
CHILD_TIMEOUT_S = 600  # of one `AP flow cleanup`
# the actions; the watchdog has the first two for a session
WAIT, ERROR, CHECKED = 'wait', 'error', 'clean-up'


# the record ----------------------------------------------------------------------------------

def recorded_final(info):
    """The final request as flow.json records it: {url, branch, base, remote}. url: None for none."""
    if info.get('kind') == 'complex':
        epic = info.get('epic') or {}
        return {'url': epic.get('pr'), 'branch': epic.get('branch'),
                'base': info.get('base_branch') or epic.get('base'), 'remote': epic.get('remote')}
    run, published = info.get('run') or {}, info.get('publish') or {}
    return {'url': published.get('pr'), 'branch': published.get('branch'),
            'base': published.get('base') or run.get('base') or info.get('base_branch'),
            'remote': published.get('remote')}


def pending(info):
    """The record of a `done` flow that still waits for its clean-up, or None. info: its flow.json."""
    record = info.get(FIELD) if isinstance(info, dict) and info.get('state') == DONE else None
    return record if isinstance(record, dict) else None


def lives(session):
    """True while a process of the session lives. The end of its work is not enough: a finished
    session can still hold its folder."""
    st = common.read_json(common.state_root() / 'sessions' / str(session) / 'state.json')
    return isinstance(st, dict) and (common.session_active(st) or bool(
        st.get('child_pid') and not common.owner_gone(st['child_pid'], st.get('child_token'))))


def _time(record, key):
    """A time of the record; 0 for a missing or damaged one."""
    value = record.get(key)
    return value if isinstance(value, (int, float)) else 0


def is_due(record, t):
    """True when the clean-up must look again: its time came, or a session that held work ended."""
    return t >= _time(record, 'next') or not all(map(lives, record.get('sessions') or ()))


def next_read(flow, start, t):
    """The time of the read after one at t. start: the end of the flow."""
    delay = retry.limit(STEP, 'retry_delay', flow)
    return t + (delay if not is_late(flow, start, t) else max(delay, LATE_S))


def is_late(flow, start, t):
    """True when `final_check_wait` is over at t."""
    return t - start >= retry.limit(STEP, 'wait', flow)


def _start(info):
    """The end of the flow, also for a flow of an older version with no record."""
    return _time(pending(info) or {}, 't') or info.get('done_at') or common.now()


def _put(info):
    """The record in info, with the request of now, and the start of the watchdog. A next read that is
    still to come keeps its time."""
    flow, t, start = info['flow'], common.now(), _start(info)
    final, old = recorded_final(info), _time(pending(info) or {}, 'next')
    held = {sid for entry in creation.entries(info)
            for sid in creation.result(entry, creation.SESSIONS) or ()}
    info[FIELD] = {'request': final['url'], 'base': final['base'], 'remote': final['remote'],
                   't': start, 'next': old if old > t else next_read(flow, start, t),
                   'sessions': sorted(filter(lives, held))}
    watchdogjob.session_start(common.flow_dir(flow))


def begin(info):
    """The flow becomes `done`, in info (flow.json, the caller holds its lock and writes it): the record,
    when the flow has a final request or something that it made and that is not removed."""
    info.pop(FIELD, None)  # of an earlier end
    if recorded_final(info)['url'] or any(map(creation.made_parts, creation.entries(info))):
        _put(info)


def settle(info, left, closed=False):
    """After a clean-up of a `done` flow, in info as in `begin`: the record stays or a missing one comes
    while a later try can remove something (left), else it goes. closed: the final request is closed
    with no merge."""
    if info.get('state') != DONE:
        return
    if left and not (closed and is_late(info['flow'], _start(info), common.now())):
        _put(info)
    else:
        info.pop(FIELD, None)


def drop(flow):
    """The flow removes nothing any more, because another flow owns its work: its record goes."""
    if pending(load_flow(flow)) is None:
        return
    with contextlib.suppress(common.LockTimeout), \
            common.file_lock(common.flow_dir(flow) / 'flow.lock'):
        info = load_flow(flow)
        if info.pop(FIELD, None) is not None:
            creation.save(info)


# the pass of the watchdog --------------------------------------------------------------------

def key(flow):
    return f'{KEY} {flow}'


def record_flows():
    """The flows of the state root with a record, by name."""
    return sorted(path.parent.name for path in (common.state_root() / 'flows').glob('*/flow.json')
                  if pending(common.read_json(path)) is not None)


def take(flow, t):
    """True when the record of the flow is due at t: then its next read is saved. None for no record."""
    record = pending(load_flow(flow))
    if record is None or not is_due(record, t):  # no lock in each check
        return None if record is None else False
    with common.file_lock(common.flow_dir(flow) / 'flow.lock', wait=0):
        info = load_flow(flow)
        record = pending(info)
        if record is None or not is_due(record, t):
            return None if record is None else False
        info[FIELD] = {**record, 'next': next_read(flow, _start(info), t),
                       'sessions': [sid for sid in record.get('sessions') or () if lives(sid)]}
        creation.save(info)
    return True


def clean_child(flow):
    """The exit code of `AP flow cleanup`; None after a timeout. The child goes on when the watchdog is
    killed, and it works in the state root, so in no folder that goes."""
    root = str(common.state_root())
    return common.run_quiet(
        [watchdogjob.console_python(), str(common.SCRIPT), 'flow', 'cleanup', '--flow', flow],
        timeout=CHILD_TIMEOUT_S, cwd=root, env=dict(hostenv.clean_env(), AUTOPILOT_STATE_DIR=root),
        label='cleanup')[0]


def check_flow(flow, t):
    """(action, reason, work) of the clean-up of one flow, after it did what it decided; None for a flow
    with no record."""
    try:
        due = take(flow, t)
    except common.LockTimeout:  # such as a clean-up by hand: the next check looks again
        return WAIT, 'another command works on the flow', True
    if not due:
        return due if due is None else (WAIT, 'its next look at the merged work comes later', True)
    code = clean_child(flow)
    if pending(load_flow(flow)) is None:
        return CHECKED, 'a later look has nothing to remove', False
    failed = '' if code == 0 else f' (exit code {code})'
    return CHECKED, f'some of its work stays: the next look comes later{failed}', True


def watch_pass(t):
    """One pass over the records: {`clean-up <flow>`: (action, reason, work)}."""
    out = {}
    for flow in record_flows():
        try:
            found = check_flow(flow, t)
        except (Exception, SystemExit) as exc:  # a damaged flow never stops the others
            found = ERROR, f'{type(exc).__name__}: {exc}', False
        if found:
            out[key(flow)] = found
    return out


def has_work(skip=()):
    """True when a flow waits for its clean-up: the watchdog stays alive for it. It changes nothing.
    skip: the keys whose last check failed."""
    return any(key(flow) not in skip for flow in record_flows())

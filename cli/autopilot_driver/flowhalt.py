"""The halt record of a flow: `halt` of flow.json says what holds a stopped or paused flow, and
which runner sessions `flow resume` continues. `flowcmd` writes it and `flowresume` reads it.

Layer: it imports `common`, `decidelaunch` and `flows`. `flowcmd`, `flowresume` and `takeover` import it.
"""
import time

from . import common
from .common import now
from .decidelaunch import is_model
from .flows import flow_sessions, HELD_STATES

RESUMING = 'resuming'  # of flow.json: the sessions of a `flow resume` that is not complete
# the states that a resume or a takeover waits for
WAIT_STATES = {'pausing': 'paused', 'stopping': 'stopped'}
STOP_NOTES = ('flow stop', 'flow stop after the current task')  # the lines of `flow stop`
RESUMED_NOTE = 'flow resume: the flow is open again'


def halt_sessions(info):
    """The runner sessions that `flow resume` continues: `halt.sessions` of flow.json. A flow that
    an older version stopped has no such list. It is then each runner session of the flow, with no
    decision model and no report model, that is `stopped` with an end time at or after the stop. A
    session that ended before the stop or with no end time is not one of them."""
    halt = info.get('halt') or {}
    if 'sessions' in halt:
        return list(halt['sessions'])
    since = stop_time(info)
    if since is None:
        return []
    found = []
    for s in flow_sessions(info['flow']):
        st = common.read_json(common.state_root() / 'sessions' / s['session'] / 'state.json',
                              {}) or {}
        ended = st.get('ended')
        if not is_model(s['kind']) and st.get('status') == 'stopped' \
                and isinstance(ended, (int, float)) and ended >= since:
            found.append(s['session'])
    return found


def stop_time(info):
    """When the stop of the flow came, or None with no stop: `stop.t` of flow.json. A second
    `flow stop` overwrites it, so the first line of `flow stop` in the log, since the last resume,
    wins."""
    t = (info.get('stop') or {}).get('t')
    if not isinstance(t, (int, float)):
        return None
    first = None
    for line in common.read_jsonl(common.flow_dir(info['flow']) / 'decisions.jsonl'):
        if line.get('text') == RESUMED_NOTE:
            first = None
        elif first is None and line.get('kind') == 'note' and line.get('text') in STOP_NOTES:
            try:  # the log has whole seconds of local time
                first = time.mktime(time.strptime(str(line.get('t')), '%Y-%m-%d %H:%M:%S'))
            except ValueError:
                pass
    return t if first is None else min(t, first)


def set_halt(info, kind, by, reason, sessions):
    """`halt` of flow.json, under the flow lock and before the new state: what holds the flow. A
    flow that is held already keeps the sessions of before (`halt_sessions`), so a stop after a
    pause or a second stop keeps them. The sessions of a resume that is not complete stay too."""
    halt = dict(info.get('halt') or {})
    before = halt_sessions(info) if info.get('state') in HELD_STATES else []
    halt.update(kind=kind, t=now(), by=by, reason=reason,
                sessions=list(dict.fromkeys([*before, *(info.get(RESUMING) or []), *sessions])))
    info['halt'] = halt


def halt_time(info):
    """When the newest stop or pause of the flow came; None for one of an older version."""
    return (info.get('halt') or {}).get('t')

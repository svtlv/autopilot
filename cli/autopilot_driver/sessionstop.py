"""The stop of an old session that must run no more, also after a kill of its supervisor.

A session without a live supervisor is no proof that its work ended: the runner can live, a killed
supervisor can leave a runner with no recorded pid (`spawning`), and a launch can register late.
`stop` covers each case:

    ended, with no runner left       nothing to do ──► ENDED
    its supervisor can still register (younger than `REGISTER_WAIT_S`) ──► REGISTERING: try again
    each other one                   the stop (`control.stop_session`), then the check that no runner
                                     of it lives ──► STOPPED

Note: an error of FAILED means that the session can still run. The caller starts no replacement then.

`conductheal.stop_old` stops the old sessions of a story with it, and `decidelost` the old models of a
decision whose record is lost.

Layer: it imports `common`, `control`, `decidelaunch`, `flows`, `guard` and `sessions`.
"""
import json
import time

from . import common, control, decidelaunch, flows, guard, sessions

FAILED = (SystemExit, flows.FlowError, common.LockTimeout, OSError)
ENDED, REGISTERING, STOPPED = 'ended', 'registering', 'stopped'


def folder_of(sid):
    return common.state_root() / 'sessions' / str(sid)


def state_of(sid):
    """The state of the session; {} also when nobody knows it, so `may_hold` says that it can."""
    return sessions.read_state(folder_of(sid)) or {}


def unfinished(st):
    """True when a session state may still hold work: its status is not an end, or its runner
    child lives (a runner can survive a supervisor that was killed)."""
    child = st.get('child_pid')
    return st.get('status') not in sessions.ENDED \
        or bool(child) and not common.owner_gone(child, st.get('child_token'))


def unrecorded(st):
    """True when the supervisor of a session died as it started the runner (`spawning`, no live
    supervisor): the runner may live with no recorded pid, also when a stop ended the session."""
    return bool(st.get('spawning')) and common.owner_gone(st.get('pid'), st.get('pid_token'))


def may_hold(st):
    """True when a session state may hold a runner: `unfinished`, or a runner of no recorded pid."""
    return unfinished(st) or unrecorded(st)


def refuse_live_child(folder, st):
    """FlowError while the runner child that state st records lives. The supervisor can save the
    pid of a new runner after a stop read the state: that stop did not kill this one."""
    child = st.get('child_pid')
    if child and not common.owner_gone(child, st.get('child_token')):
        raise flows.FlowError(f'the runner of the session {folder.name} still runs '
                              f'(process {child})')


def refuse_orphan(folder, st):
    """FlowError while the supervisor of a session died as it started the runner (`spawning`, no
    live supervisor): no pid is recorded, so a stop reports success with that runner alive.
    The orphan check refuses while a process runs the command of the session."""
    if unrecorded(st):
        meta = common.read_json(folder / 'session.json', {}) or {}
        control.refuse_unrecorded_runner(folder, decidelaunch.orphan_view(meta))


def known_state(folder):
    """The state of the session; FlowError while nobody knows it: it names no runner, so a stop
    reports success with that runner alive. One read: each check after it sees this same state."""
    st = sessions.read_state(folder)
    if st is None:
        raise flows.FlowError(f'the state of the session {folder.name} cannot be read: its runner '
                              f'can still run')
    return st


def registering(newest, st):
    """True when the supervisor of the session may still register: it has no pid and is younger
    than `REGISTER_WAIT_S` (the rule of `recover`). It would start a runner after a stop."""
    if st.get('status') != 'starting' or st.get('pid'):
        return False
    meta = common.read_json(folder_of(newest) / 'session.json', {}) or {}
    return common.now() - (meta.get('created') or 0) < sessions.REGISTER_WAIT_S


def stop(newest, why):
    """Stop the session `newest`, the last one of its resume chain: ENDED, REGISTERING or STOPPED
    (see the top). why: the reason in its log. An error of FAILED when a runner of it can live."""
    folder = folder_of(newest)
    st = known_state(folder)
    if not unfinished(st):
        # an earlier stop marks a session `stopped` and keeps `spawning`: its runner can live
        refuse_orphan(folder, st)
        return ENDED
    if registering(newest, st):
        return REGISTERING
    if st.get('status') == 'starting' and not st.get('pid'):
        # no supervisor now, and a late one starts nothing: it finds the stop first (`stop_here`
        # writes this only for a restart)
        common.atomic_write(folder / 'inbox' / f'{time.time_ns()}.json',
                            json.dumps({'stop': True}))
    refuse_orphan(folder, st)
    done = control.stop_session(folder, by='conductor', reason=why)
    # the supervisor can die while the stop runs, after the state above was read: it can
    # also save the pid of a runner that the stop did not see. An account switch can replace
    # the session during the stop: the stop then follows it, so check that one too
    after = guard.newest(newest)
    for one in dict.fromkeys([newest, after, (done or {}).get('session') or newest]):
        where = folder_of(one)
        latest = known_state(where)
        refuse_orphan(where, latest)
        refuse_live_child(where, latest)
    return STOPPED

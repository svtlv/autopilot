"""The stop of an old session that must run no more, also after a kill of its supervisor.

A session without a live supervisor is no proof that its work ended: the runner can live, a killed
supervisor can leave a runner with no recorded pid (`spawning`), and a launch can register late.
`stop` covers each case:

    ended, with no runner left       nothing to do ──► ENDED
    its supervisor can still register (younger than `REGISTER_WAIT_S`) ──► REGISTERING: try again
    each other one                   the stop (`control.stop_session`), then the check that no runner
                                     of it lives ──► STOPPED
    its state is lost, so no record names its processes: the process list has no supervisor and no
                                     runner of it ──► ENDED

A report model has one more step: before that check, each process whose command line holds the
identifier of its start is stopped (`end_report`). The identifier is a random UUID, so no other process
has it. A runner of a story has no such mark: the driver only refuses for it.

A report model whose `session.json` is lost has `stop_unnamed`: only the process list names its
processes, by `_supervise` with its session folder and by the identifier that the record of the flow
keeps. It never signals a saved pid, which can belong to another process now.

Note: an error of FAILED means that the session can still run. The caller starts no replacement then.
A lost state gives this error only while a process of the session can run, or while its `session.json`
is lost too: so a caller does not wait for ever for a session that is over.

`conductheal.stop_old` stops the old sessions of a story with it, `reportmodel` its report model, and
`decidelost` the old models of a decision whose record is lost. `placeuse.end_finished` ends a session whose result is saved, because
it holds a merged worktree.

Layer: it imports `common`, `control`, `decidelaunch`, `flows`, `guard`, `procinfo`,
`sessionlaunch` and `sessions`.
"""
import json
import time

from . import common, control, decidelaunch, flows, guard, procinfo, sessionlaunch, sessions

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


def end_report(meta):
    """Stop each process whose command line holds the identifier of this report model."""
    for pid, command in procinfo.process_list() or ():
        if control.runs_session(command, meta):
            common.kill_tree(pid)


def refuse_runner(folder):
    """FlowError while a process runs the command of the session. A report model is stopped first."""
    meta = common.read_json(folder / 'session.json', {}) or {}
    if decidelaunch.is_report(meta):
        end_report(meta)
    control.refuse_unrecorded_runner(folder, decidelaunch.orphan_view(meta))


def refuse_orphan(folder, st):
    """FlowError while the supervisor of a session died as it started the runner (`spawning`, no
    live supervisor): no pid is recorded, so a stop reports success with that runner alive.
    The orphan check refuses while a process runs the command of the session."""
    if unrecorded(st):
        refuse_runner(folder)


def supervisors(folder):
    """The pids of the processes whose command line has `_supervise` and the session folder, also one
    that has not registered. None when the processes cannot be read."""
    found = procinfo.process_list()
    if found is None:
        return None
    return [pid for pid, command in found if '_supervise' in command and folder.name in command]


def refuse_unknown(folder):
    """FlowError while a session whose state nobody knows can still run. The process list decides:
    its supervisor comes first, because that one could start a runner after the check of the
    runner. A young session can still get its supervisor."""
    meta = common.read_json(folder / 'session.json', {}) or {}
    unknown = f'the state of the session {folder.name} cannot be read'
    if not all(meta.get(key) for key in ('target', 'argv', 'repo')):
        raise flows.FlowError(f'{unknown}, and no record names its runner')
    if common.now() - (meta.get('created') or 0) < sessionlaunch.REGISTER_WAIT_S:
        raise flows.FlowError(f'{unknown}, and its supervisor may still register')
    if supervisors(folder) != []:
        raise flows.FlowError(f'{unknown}, and its supervisor can still run')
    refuse_runner(folder)


def stop_unnamed(folder, target):
    """The stop of a report model with no `session.json`, also not in the state mirror. target is the
    identifier of its start, or None. FlowError while a process of it can still run."""
    # the supervisor first: it can start a model
    for pid in supervisors(folder) or ():
        common.kill_tree(pid)
    if supervisors(folder) != []:
        raise flows.FlowError(f'the supervisor of the session {folder.name} can still run')
    if target:
        meta = {'kind': decidelaunch.REPORT, 'target': target}
        end_report(meta)
        control.refuse_unrecorded_runner(folder, meta)
    refuse_live_child(folder, sessions.read_state(folder) or {})


def registering(newest, st):
    """True when the supervisor of the session may still register: it has no pid and is younger
    than `REGISTER_WAIT_S` (the rule of `recover`). It would start a runner after a stop."""
    if st.get('status') != 'starting' or st.get('pid'):
        return False
    meta = common.read_json(folder_of(newest) / 'session.json', {}) or {}
    return common.now() - (meta.get('created') or 0) < sessionlaunch.REGISTER_WAIT_S


def stop(newest, why):
    """Stop the session `newest`, the last one of its resume chain: ENDED, REGISTERING or STOPPED
    (see the top). why: the reason in its log. An error of FAILED when a runner of it can live."""
    folder = folder_of(newest)
    st = sessions.read_state(folder)  # one read: each check after it sees this same state
    if st is None:
        refuse_unknown(folder)
        return ENDED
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
        latest = sessions.read_state(where)
        if latest is None:  # the next try asks the process list
            raise flows.FlowError(f'the state of the session {one} cannot be read after its stop')
        refuse_orphan(where, latest)
        refuse_live_child(where, latest)
    return STOPPED

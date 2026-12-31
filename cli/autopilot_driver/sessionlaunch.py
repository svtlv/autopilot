"""The start of the supervisor of a session (`sessions.launch_session` and `finish_launch` call it).

    launch_supervisor: flow lock ─► a supervisor registered already? ── yes: start nothing
                                       │ no
                                       ▼
                       the flow can start a runner? ── no: remove the session, give the reason
                                       │ yes
                                       ▼
                       an ended flow opens again ─► start_job ─► wait for the pid in state.json

Note: two commands can finish the launch of one session: the command of the user, and the conductor
after a kill. The second one waits for the flow lock and then finds the pid of the first one.

A report model (kind `report`) is no new work: its launch opens no flow. A published SIMPLE flow counts
as ended before its close, and the model starts there. In a `done` flow it does not start.

Layer: it imports `account`, `common`, `decidelaunch`, `flowreopen`, `flows`, `hostenv`, `jobs` and
`watchdogjob`.
"""
import contextlib
import os
import shutil
import sys
import time
from pathlib import Path

from . import account, common, decidelaunch, flowreopen, hostenv, jobs, watchdogjob
from .common import die, log_decision, read_json, SCRIPT, write_json
from .flows import DONE, FlowError, launch_problem, load_flow

# how long a launch of a flow session may hold the flow lock until its supervisor registers
REGISTER_WAIT_S = 60
# how long a launch with no flow waits for a supervisor that has a pid (popen, job-breakaway)
PLAIN_WAIT_S = 5


def register_lock(sdir):
    """The lock of a supervisor registration (its pid in state.json). The supervisor registers
    under it (SupervisorCore.register) and finish_launch reads and writes state.json under it,
    so a rerun after a kill never starts a second runner beside the orphan supervisor."""
    return common.file_lock(Path(sdir) / 'register.lock', wait=REGISTER_WAIT_S)


def launch_lock(flow):
    """The flow lock of a flow with flow.json (else nothing), for the launch of one runner.

    flow stop changes the state under this lock: so it either sees the registered session,
    or the launch sees the stop and starts nothing.
    """
    if load_flow(flow) is None:
        return contextlib.nullcontext()
    return common.file_lock(common.flow_dir(flow) / 'flow.lock')


def wait_for_registration(job, sdir, wait_s):
    """Wait until the supervisor leaves `starting` in state.json; (exited, state).

    A manager job has no pid yet, so asking the manager costs a process: it is asked about once
    a second. A job with a pid is polled at every step.
    """
    deadline = time.monotonic() + wait_s
    tick = 0
    while read_json(sdir / 'state.json', {}).get('status') == 'starting':
        tick += 1
        if (job.proc is not None or tick % 10 == 0) and job.poll() is not None:
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(0.1)
    exited = job.poll() is not None  # before the read: its last write is then visible
    return exited, read_json(sdir / 'state.json', {})


def launch_env(record, path_rule):
    """The environment of a supervisor and its runner under the account record.

    start_job uses it, and so does a check that must see what a run gets. path_rule: the PATH
    has no folder that ends with the chat session (path_mark).
    """
    env = account.env_for(record, hostenv.clean_env())
    if path_rule and 'PATH' in env:
        # the chat and the account that runs can have different config folders
        env['PATH'] = hostenv.without_session_folders(env['PATH'], os.environ, env)
    # the launcher may use the fallback root below .git when the home folder is read-only for
    # it; the supervisor (no sandbox) must then look at the same folder for flows and questions
    env['AUTOPILOT_STATE_DIR'] = str(common.state_root())
    return env


def start_job(sdir, repo, force=None):
    """Start `_supervise` as a user job (see jobs.py); the handle knows how it started."""
    argv = [sys.executable, str(SCRIPT), '_supervise', str(sdir)]
    # the supervisor and its runner run under the account that session.json records: it is passed
    # on purpose and not left to inheritance (a session with no record keeps the environment)
    meta = read_json(sdir / 'session.json', {}) or {}
    env = launch_env(meta.get('account'), meta.get('path_rule') is True)
    return jobs.launch_job(argv, repo, sdir / 'supervisor.log', sdir, env, force=force)


def note_launch_attempts(sdir, job):
    """One decision note for the manager methods that failed before this one worked."""
    if job.attempts:
        log_decision(sdir, kind='note', by='autopilot',
                     text=f'started the supervisor with the {job.method} method',
                     reason='; '.join(f'{method}: {reason}' for method, reason in job.attempts))


def drop_session(sdir, problem):
    """End the command for a launch that must not start: nothing started, no session to report."""
    moved = (read_json(sdir / 'session.json', {}).get('worktree') or {})
    common.on_removed(sdir)
    shutil.rmtree(sdir, ignore_errors=True)
    die(problem + (f"; the files of this run are in {moved['path']}" if moved.get('moved') else ''))


def open_ended(sdir, flow, held):
    """The launch of sdir opens an ended flow again, under the flow lock held."""
    run = sdir.name if (read_json(sdir / 'session.json', {}) or {}).get('kind') == 'run' else None
    try:
        flowreopen.reopen(flow, held=held, run=run)
    except FlowError as exc:  # a stop came between
        drop_session(sdir, str(exc))


def launch_supervisor(sdir, repo, flow):
    """Start the supervisor of sdir and wait until it has recorded its pid in state.json.

    The supervisor starts as a user job in a clean environment (jobs.py), outside the chat. A
    supervisor that exits before it has registered fails the launch. A job that died in a
    manager gets one more start with the plain `popen` method, under the same flow lock. A
    flow session, and every manager job (it has no pid until it registers), is checked again
    and registered under the flow lock; one that does not register in time is stopped, because
    flow stop could not see it. Returns the job handle. A launch in an ended flow opens it again
    (`flowreopen`); a flow that cannot open starts no runner. None, with nothing started, when
    another launch of the session registered its supervisor while this one waited for the lock.
    """
    guarded = load_flow(flow) is not None
    report = decidelaunch.is_report(read_json(sdir / 'session.json', {}) or {})
    # before the lock: no read of the final request comes under a lock
    refusal = flowreopen.blocker(flow) if not report and flowreopen.ended(flow) else None
    with launch_lock(flow) as held:
        st = read_json(sdir / 'state.json', {}) or {}
        if st.get('pid'):  # before the refusals: they remove the folder of the session
            return None
        if st.get('status') in ('failed', 'stopped'):  # the other launch failed, or a stop came
            die(f"the start of session {sdir.name} ended: {st.get('last_error') or st['status']}")
        problem = launch_problem(flow) or refusal
        if report and (load_flow(flow) or {}).get('state') == DONE:
            problem = f'flow {flow} is done: it needs no report model'
        if problem:
            drop_session(sdir, problem)
        # first: after a kill, the flow of an orphan supervisor is open
        if not report and flowreopen.ended(flow):  # read again: the flow can end while this waits for the lock
            open_ended(sdir, flow, held)
        job = start_job(sdir, repo)
        common.crash_point('proc.supervisor.started')  # the supervisor runs on: an orphan
        for retry in (True, False):
            watched = guarded or job.method in jobs.MANAGER_METHODS
            exited, state = wait_for_registration(
                job, sdir, REGISTER_WAIT_S if watched else PLAIN_WAIT_S)
            if not (exited and state.get('status') == 'starting' and retry
                    and job.method != 'popen'):
                break
            # the manager accepted the job and then lost it: no job or env file may stay
            job.stop()
            log_decision(sdir, kind='note', by='autopilot',
                         text=f'the {job.method} job ended before it registered: started the '
                              'supervisor again with the popen method',
                         reason=f"see {sdir / 'supervisor.log'}")
            job = start_job(sdir, repo, force='popen')
        if state.get('status') == 'starting' and (exited or watched):
            if exited:
                problem = 'the supervisor exited before it started the runner'
            else:
                job.stop()
                problem = f'the supervisor did not start in {REGISTER_WAIT_S}s and was stopped'
            problem += f"; see {sdir / 'supervisor.log'}"
            write_json(sdir / 'state.json', dict(state, status='failed', last_error=problem))
            die(problem)
        note_launch_attempts(sdir, job)
    watchdogjob.session_start(sdir)
    return job

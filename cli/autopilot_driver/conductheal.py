"""What the conductor repairs of a story after a kill (Story 11): the helpers of `conductstory`.

`conductstory` adopts the work that an earlier pass or a killed conductor left. Six facts of that
work need a repair before the conductor goes on with it:

- a session with a `session.json` and no registered supervisor (`finish_launch`);
- a plan file that the runner named outside the story worktree (`inside`);
- an open run-step journal of a run that is marked `running` (`open_run_journal`);
- an old session of a story that is queued again, which still runs (`stop_old`, `old_plans`, `old_runs`);
- an open run-step journal of a story that is queued again: its run is old work, so it ends
  with the run (`old_runs`, `drop_run_journal`);
- a plan session, or the design session, that lost its records: nobody can wait for its end (`gone`).

`completed_run` finds the done run that a story queued again goes on with.

Each helper takes plain values: no flow lock, no conductor object. It writes only notes. The
finders also take the id of the virtual story of a SIMPLE flow: its sessions have no `step`
(`simplestory.of_story`). Its run has no run-step journal, so `conductsimple` finds the work that a
kill left with `last_run` and `open_worktree_journal`.
"""
import contextlib
import io
from pathlib import Path
import sys

from . import (
    common, conductprompt, decide, flows, guard, journal, sessionlaunch, sessions, sessionstop,
    simplestory, worktree)

FAILED_STARTS = sessionstop.FAILED
state_of, may_hold = sessionstop.state_of, sessionstop.may_hold
GONE = 'gone'  # the status of a session with no record


def gone(flow, session):
    """GONE for a session that lost its `session.json` and its `state.json`, also in the state mirror,
    else None. Nobody can say what it did, so its caller takes it as ended with no result. An
    empty folder is no session: a stop makes one."""
    flows.flow_sessions(flow)  # first: it restores the session files that are missing
    folder = sessionstop.folder_of(session)
    return None if any((folder / name).exists() for name in ('session.json', 'state.json')) else GONE


def finish_launch(flow, wt, session, cli_args, kind='plan'):
    """None when the supervisor of the plan or run session runs or has ended, or when its launch
    is finished now; else the problem text. A kill between `session.json` and the supervisor
    leaves a session that no watchdog restarts (no supervisor registered it): the launch goes on
    with the same id. wt: the folder of the session. No supervisor starts on another branch
    (`other_branch`)."""
    st = state_of(session)
    if st.get('pid') or st.get('status') != 'starting':
        return None
    problem = other_branch(flow, session, wt)
    if problem:
        return problem
    out = io.StringIO()
    meta = common.read_json(conductprompt.session_folder(session) / 'session.json', {}) or {}
    try:
        with contextlib.redirect_stdout(out), decide.in_folder(wt):
            sessions.launch_reserved(session, kind, meta.get('target'), list(cli_args),
                                     meta.get('max_restarts'), flow)
    except FAILED_STARTS as exc:
        sys.stdout.write(out.getvalue())
        return conductprompt.problem_of(exc, out.getvalue())
    sys.stdout.write(out.getvalue())
    conductprompt.note(flow, f'the conductor finished the start of the {kind} session {session}',
                       'a kill stopped the launch before its supervisor registered')
    return None


def other_branch(flow, session, wt):
    """Why no supervisor starts for the session that has none, else None. In a rebuilt flow, the
    folder of a story session (the one of its meta, else wt) must still hold the branch of the
    story: the owner can switch it after a kill."""
    if state_of(session).get('pid'):
        return None
    meta = common.read_json(conductprompt.session_folder(session) / 'session.json', {}) or {}
    info = flows.load_flow(flow) or {}
    branch = ((info.get('steps') or {}).get(meta.get('step')) or {}).get('branch')
    folder = meta.get('repo') or wt
    if not (info.get('rebuilt') and branch and folder) \
            or not worktree.other_checkout(info['repo'], folder, branch):
        return None
    return (f'the folder {folder} is not the worktree of the branch {branch}: switch it back to '
            'the branch, or remove that folder')


def launched(flow, session):
    """True when the supervisor of the run session runs or has ended, or its launch is finished
    now. A kill between `session.json` and the supervisor leaves a session that no watchdog
    restarts: the limit rule of an older CLI made its replacement with no journal, and
    `flowreopen` records a new run of a SIMPLE flow before its supervisor starts. The command of
    the user can still start it:
    `sessionlaunch.launch_supervisor` waits for that launch and starts no second supervisor."""
    folder = conductprompt.session_folder(session)
    meta = common.read_json(folder / 'session.json', {}) or {}
    # a supervisor of a concurrent retry registers under this lock
    with sessionlaunch.register_lock(folder):
        st = state_of(session)
        if st.get('status') == 'failed' and not st.get('pid'):
            # the launch failed before its supervisor registered: no runner ran, so it is open again
            common.write_json(folder / 'state.json', dict(st, status='starting', last_error=None))
    info = flows.load_flow(flow) or {}
    problem = finish_launch(flow, meta.get('repo') or info.get('repo'), session,
                            meta.get('cli_args') or (), 'run')
    if problem:
        conductprompt.note(flow, f'the supervisor of the run session {session} did not start',
                           problem)
    return problem is None


def inside(wt, rel):
    """The path of the plan file that the runner named, relative to the worktree wt, or None when
    it is empty or leaves the worktree (an absolute path, `..` or a link out of it): the run adds
    its safety rules to the plan, so it never takes a file of another folder."""
    if not rel or not isinstance(rel, str):
        return None
    try:
        base = Path(wt).resolve()
        target = Path(wt) / rel
        try:
            full = target.resolve(strict=True)  # a link loop raises here on every Python version
        except FileNotFoundError:
            full = target.resolve()  # a file that does not exist yet: the plain resolve
        return full.relative_to(base).as_posix()
    except (ValueError, OSError, RuntimeError):  # RuntimeError: a link loop (Python 3.9 to 3.12)
        return None


def open_run_journal(flow, sid):
    """The record of the run-step journal of story sid when it is still open (a kill came
    before the journal ended: before or after `running` was marked), else None. The journal
    names the run that a start made, also one that no supervisor registered yet or one that a
    replacement (the limit rule of an older CLI) made. So the conductor finishes it before it
    adopts a run."""
    return next((rec for rec in journal.open_ops(journal.ops_dir(flow=flow), 'run-step')
                 if rec.get('key') == sid), None)


def open_worktree_journal(flow, plan):
    """The record of the new-worktree journal of the plan (its path in the flow repository) when
    it is still open, else None: a kill stopped the start of the run. The same start goes on at
    the first open step, so it makes no second worktree and no second run."""
    return next((rec for rec in journal.open_ops(journal.ops_dir(flow=flow), 'new-worktree')
                 if (rec.get('params') or {}).get('plan') == plan), None)


def last_run(flow, sid):
    """The newest run session of story sid, or None. A session whose supervisor ended before it
    registered did no work: a new start replaces it."""
    common.on_sessions(flow)  # first: it restores the session files that are missing
    metas = guard.session_metas()
    found = [name for name, meta in metas.items()
             if meta.get('flow') == flow and meta.get('kind') == 'run'
             and simplestory.of_story(meta, sid)
             and not (state_of(name).get('status') in sessions.ENDED
                      and not state_of(name).get('pid'))]
    return max(found, key=lambda name: guard.age_key(name, metas[name]), default=None)


def completed_run(flow, sid, story):
    """The newest run session of story sid when it ended `done` and holds the newest work of the
    story, else None. A plan session that is newer than the run, or a record that names no session
    (a requeue started new work already), shows that other work replaced the run."""
    plans = old_plans(flow, sid, story, True)  # first: it restores the session files that are missing
    if not (story['plan_session'] or story['run_session']):
        return None
    metas = guard.session_metas()

    def age(name):
        return guard.age_key(name, metas.get(name))
    run = max((name for name, meta in metas.items()
               if meta.get('flow') == flow and meta.get('kind') == 'run'
               and simplestory.of_story(meta, sid)), key=age, default=None)
    if run is None or state_of(run).get('status') != 'done' or any(age(p) > age(run) for p in plans):
        return None
    return run


def stop_old(flow, sid, session, why=None):
    """True when the old session of a story no longer runs: it ended with no runner, or it is
    stopped now (the newest of its resume chain, `sessionstop.stop`). why: the reason; default: the
    story is queued again. False when the stop failed, or a supervisor may still register: the
    caller keeps the session id and tries again, since the launcher refuses a new plan session for
    the same story text while the old one is active."""
    if not session:
        return True
    newest, name = guard.newest(session), simplestory.name_of(sid)

    def refused(text, reason):
        if not conductprompt.logged(flow, kind='note', text=text, session=newest):  # once
            conductprompt.note(flow, text, reason, session=newest)
        return False

    try:
        done = sessionstop.stop(newest, why or f'{name} is queued again: its old work is superseded')
    except FAILED_STARTS as exc:
        return refused(f'the conductor could not stop the session {newest} of {name}',
                       common.one_line(exc)[:300])
    if done == sessionstop.REGISTERING:
        return refused(f'the supervisor of the session {newest} of {name} may still register',
                       'the conductor waits before it stops the session')
    if done == sessionstop.STOPPED:
        conductprompt.note(flow, f'the conductor stopped the session {newest} of {name}',
                           why or 'the story is queued again: the new plan session replaces it')
    return True


def plan_sessions(flow, sid, superseded=()):
    """The ids of the plan sessions of story sid, oldest first: each first session of a chain
    (a resume has `restore_from`) of kind `plan` with no mode, and none whose chain has a
    session that `superseded` names."""
    found = flows.flow_sessions(flow)  # first: it restores the session files that are missing
    metas, gone = guard.session_metas(), set(superseded or ())
    out = []
    for s in found:
        meta = metas.get(s['session']) or {}
        if meta.get('kind') == 'plan' and not meta.get('mode') \
                and simplestory.of_story(meta, sid) and not meta.get('restore_from') \
                and not guard.chain(s['session'], metas) & gone:
            out.append(s['session'])
    return out


def old_plans(flow, sid, story, again):
    """The plan sessions that a story queued again leaves: the recorded one, and (a kill between
    the start of a plan session and its record) each plan session of the story that the record
    does not name yet. A first start (not again) keeps such a session: the plan adopts it."""
    found = plan_sessions(flow, sid, story['superseded']) if again else []
    return list(dict.fromkeys([*filter(None, [story['plan_session']]), *found]))


def old_runs(flow, sid):
    """The run sessions that a kill left unrecorded in the story record (`run_session`): the one
    that an open run-step journal of story sid reserved, and each run session of the story that
    still runs (the journal ended, and the kill came before the record was written). A
    queued-again story never keeps such a run. A run counts while its status is no end or its
    runner child lives: a killed supervisor does not make it old work that is gone. A run that
    an earlier stop ended and that a killed supervisor left `spawning` counts too: its runner can
    live with no recorded pid (`stop_old` checks that)."""
    rec = open_run_journal(flow, sid) or {}
    reserved = (((rec.get('done') or {}).get('reserve') or {}).get('data') or {}).get('session')
    found = flows.flow_sessions(flow)  # first: it restores the session files that are missing
    metas = guard.session_metas()
    live = [s['session'] for s in found
            if (metas.get(s['session']) or {}).get('kind') == 'run'
            and simplestory.of_story(metas.get(s['session']) or {}, sid)
            and may_hold(state_of(guard.newest(s['session'], metas)))]
    return list(dict.fromkeys(filter(None, [reserved, *live])))


def started_late(path, stopped):
    """The id of a run session that the journal at path names and that this pass did not stop
    (the set stopped), while it may still hold a runner; else None. A launch that passed its
    checks before the story was queued again can register after the scan of `old_runs`."""
    rec = common.read_json(path, {})
    rec = rec if isinstance(rec, dict) else {}
    reserved = (((rec.get('done') or {}).get('reserve') or {}).get('data') or {}).get('session')
    if reserved and reserved not in stopped \
            and may_hold(state_of(guard.newest(reserved))):
        return reserved
    return None


def drop_run_journal(flow, sid, stopped=()):
    """True when no run-step journal of story sid is open any more: it is deleted now, with its
    lock, after its run was stopped. Else the new plan would take the old run back, since the
    run step finishes an open journal first. False when the lock timed out, or when the journal
    names a run that this pass did not stop (`stopped`): a launch that registered after the scan
    holds the lock until its run is marked, so the check is made under the lock. The next pass
    finds that run (`old_runs`) and stops it."""
    folder = journal.ops_dir(flow=flow)
    path = folder / f'run-step-{sid}.json'
    try:
        with journal.op_lock(folder, 'run-step', sid):
            late = started_late(path, set(stopped))
            if late:
                conductprompt.note(flow, f'the run {late} of story {sid} started late',
                                   'the conductor stops it before it ends the run journal')
                return False
            common.on_removed(path)  # first the mirror: a deleted journal never comes back
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
            common.fsync_dir(folder)
    except FAILED_STARTS as exc:
        conductprompt.note(flow, f'the conductor could not end the run journal of story {sid}',
                           common.one_line(exc)[:300])
        return False
    return True

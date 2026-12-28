"""`flow resume`: the owner goes on with a paused or stopped flow. The flow keeps its ID, epic,
branches, worktrees, plans, sessions and decision log.

    settle ──► refusals: write nothing
                  │
                  ▼  the process lock of the conductor
    1  flow.json        `superseded` (the old answers) and `resuming` (the sessions of `halt`)
    2  conductor.json   the point before the stop, `running`, no old question, no old refusal
    3  decisions        their questions again (`decideask.reask`); retry: the restart entries
    4  questions        each open one counts its times from now
    5  the watchdog, then flow.json: `active` and `reopened`, no `stop`, `result` or `cleanup`
    6  sessions         `finish`: each session of the mark goes on one time (`control.resume_session`)
                  │  the lock is free
                  ▼
    the conductor starts (a pending flow gets none) ──► the mark `resuming` goes

Note: each write repeats without harm. A kill before step 5 leaves the flow held with the mark, and
the next `flow resume` does each step again. A kill after step 5 leaves an active flow with the
mark: the next `flow resume` does what is left, and a conductor that starts drops the mark too.

The sessions of step 6 (`halt_sessions` gives them):
- A session goes on when it is in the mark, is `stopped` or lost, is the newest one of its resume
  chain or has an open resume journal, has no owner stop mark, is no decision model, its story is not
  done, failed or blocked, and no batch of change requests owns its story (the batch resumes it).
  One run of a batch goes on here: a pause stopped it at a wait, so its task is not complete. The
  batch then sends its stop after the task to the new session.
- Before it: the folder of the session is a worktree of the flow repository and it is on the branch
  that the flow records for it (story, epic or run), else on the branch of its guard record. A removed
  worktree of the flow is made again from its branch (`steps.revive_worktree`).
- Each check of `control.check_work` stays. A refusal is reported, and it changes no file of the run
  folder. A session leaves the mark when it is handled; a busy one stays for the next call.
- The conductor calls `settle` on each pass while the flow has the mark: for a resume that a kill
  stopped and for a busy session. While a session is left, it runs no stage.
- The removed epic worktree is made again too (`revive_epic`).
- The output lists each worktree with uncommitted or untracked changes. Nothing is discarded.

Rules:
- Only `flow resume` opens a held flow (`flows.HELD_STATES`): `flowreopen` refuses one.
- A refusal writes nothing: a flow that is done, still pausing or stopping or not held, one with a
  merged final request, one with a lost integration branch and one whose epic another flow took
  over (`steps.owner_problem`). Only the check before the process lock reads the host and Git.
- The write of `active` holds git_lock and checks the owner again: a takeover holds it too. The
  steps before it hold no git_lock, because the queue sweep can take an operation lock.
- A stop or a pause that comes during a resume wins: the flow stays held. Before the flow opens,
  the resume fails. Later, it ends with no conductor.
- No refused change request and no stopped side task starts again: the output names them.

Layer: it imports `changeapply`, `changecheck`, `changes`, `cleanwatch`, `common`, `conductheal`, `conductlaunch`,
`conductprompt`, `conductrec`, `control`, `decide`, `decideask`, `decidelaunch`, `flowcmd`,
`flowhalt`, `flowreopen`, `flows`, `gitlock`, `guard`, `journal`, `qnudge`, `questions`, `rebuild`,
`retry`, `sessions`, `side`, `simplestory`, `steps`, `supervisor.pause`, `watch` and `watchdogjob`.
`cli` and `conductor` import it.
"""
import contextlib
import io
import os
from pathlib import Path

from . import (
    changeapply, changecheck, changes, cleanwatch, common, conductheal, conductlaunch, conductprompt,
    conductrec, control, decide, decideask, decidelaunch, flowcmd, flowreopen, flows, gitlock,
    guard, journal, qnudge, questions, rebuild, retry, sessions, side, simplestory, steps,
    watchdogjob)
from .flowhalt import halt_sessions, halt_time, RESUMED_NOTE, RESUMING
from .supervisor.pause import PAUSE_WAIT
from .watch import queue_lock

ENDED_STEPS = ('done', 'failed', 'blocked')  # a story in one of these states takes no runner
OLD_CONDUCTOR_S = 30  # the longest wait for an old conductor of a held flow: it ends at once
WAIT_STATES = {'pausing': 'paused', 'stopping': 'stopped'}  # the state that a resume waits for


def refusal(info):
    """Why the state of this flow.json keeps a resume away, or None. An active flow with the mark of
    a resume is accepted: its reopening is written."""
    flow, state = info['flow'], info.get('state') or 'active'
    if state == flows.DONE:
        return f'flow {flow} is done: its work is finished. Start a new flow for more work'
    if state in WAIT_STATES:
        return (f'flow {flow} is still {state}: a runner or a Git command works. Run AP flow '
                f'status --flow {flow}, and resume it when it is {WAIT_STATES[state]}')
    if state not in flows.HELD_STATES and RESUMING not in info:
        return f'flow {flow} is {state}: only a paused or stopped flow can resume'
    return None


def lost_branch(info):
    """Why the flow cannot go on without its integration branch, or None."""
    branch = (info.get('epic') or {}).get('branch')
    if not branch:
        return None
    code, _ = common.run_quiet(
        ['git', 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}'], cwd=info.get('repo'))
    if code == 0:
        return None
    return (f"the integration branch {branch} of flow {info['flow']} is gone: restore it, then "
            f"run AP flow resume --flow {info['flow']} again")


def resume_flow(flow):
    """`flow resume`. A refusal raises FlowError and writes nothing."""
    flows.require_flow(flow)
    flowcmd.settle_stop(flow)
    info = flows.require_flow(flow)
    why, held = refusal(info), info.get('state') in flows.HELD_STATES
    why = why or steps.owner_problem(info)
    if not why and held:  # before the lock: it reads the host
        why = flowreopen.final_request(info) or lost_branch(info)
    if why:
        raise flows.FlowError(why)
    with contextlib.ExitStack() as stack:
        try:  # no conductor starts in the middle; stale 0: a lock of an exited one is free
            stack.enter_context(common.file_lock(
                common.flow_dir(flow) / conductrec.PROCESS_LOCK,
                wait=OLD_CONDUCTOR_S if held else 0, stale=0))
        except common.LockTimeout:
            if held:  # an old conductor of the held flow still works: it ends soon
                raise flows.FlowError(f'the conductor of flow {flow} still works: run AP flow '
                                      f'resume --flow {flow} again in a moment') from None
            return report(flow, {'conductor': 'running'}, 'the conductor finishes the resume')
        try:
            info = flows.require_flow(flow)  # again: another resume can come first
            why = refusal(info) or steps.owner_problem(info)
            if why:
                raise flows.FlowError(why)
            if info.get('state') in flows.HELD_STATES:
                open_flow(flow)
        except flows.FlowError:
            flowcmd.settle_stop(flow)  # a stop or a pause can come during the resume
            raise
        done = finish(flow)
    if flows.load_flow(flow)['state'] in flows.HELD_STATES:  # it came while the sessions resumed
        return report(flow, {'conductor': 'none'}, 'a new stop or pause holds the flow: run AP '
                      f'flow resume --flow {flow} again to go on', done)
    restart_nudges(flow)
    started = start(flow)
    common.crash_point('resume.started')
    drop_mark(flow)
    return report(flow, started, 'the flow waits for its triage (flow kind)'
                  if started['conductor'] == 'none'
                  else 'the conductor goes on with the flow; flow next reports it', done)


def open_flow(flow):
    """Steps 1 to 5 of the module text, for a held flow under the process lock."""
    halted = halt_time(flows.require_flow(flow))
    mark(flow)
    common.crash_point('resume.marked')
    restore_record(flow)
    common.crash_point('resume.record')
    decideask.reask(flow)  # after steps 1 and 2: it reads `superseded` and the record
    retry.clear_step(flow, conductrec.RESTARTS)  # new tries of the end pass (`endpass`)
    common.crash_point('resume.decisions')
    restart_times(flow)
    common.crash_point('resume.times')
    watchdogjob.session_start(common.flow_dir(flow))  # it can end during a long pause
    common.crash_point('resume.watchdog')
    with gitlock.git_lock(flow):  # a takeover cannot come before the flow is `active`
        why = steps.owner_problem(flows.require_flow(flow))
        if why:
            raise flows.FlowError(why)
        with flows.edit_flow(flow) as info:
            if halt_time(info) != halted:
                raise flows.FlowError(f'flow {flow} got a new stop or pause during its resume: it '
                                      'stays held')
            info.update(state='active', reopened=common.now())
            for key in ('stop', 'result', 'reported', cleanwatch.FIELD):
                info.pop(key, None)
    common.crash_point('resume.opened')
    flowcmd.flow_note(flow, RESUMED_NOTE, 'the owner resumed it', by='user')


def mark(flow):
    """Step 1: the ids of the answers that count no more, and the sessions that stopped."""
    with queue_lock(flow):
        old = [q['qid'] for q in questions.sweep(flow) if conductrec.obsolete(q)]
        with flows.edit_flow(flow) as info:
            halted = halt_sessions(info)
            info['superseded'] = list(dict.fromkeys([*(info.get('superseded') or []), *old]))
            info[RESUMING] = list(dict.fromkeys([*(info.get(RESUMING) or []), *halted]))


def restore_record(flow):
    """Step 2: the record of the conductor, when the flow has one (or needs one for its stories)."""
    info = flows.require_flow(flow)
    if info.get('rebuilt'):  # a rebuild can have no record: its started stories need theirs
        rebuild.write_record(flow, info)
        info = flows.require_flow(flow)
    if conductrec.read(flow) is None \
            and not (info.get('kind') in flows.KINDS and info.get('steps')):
        return
    old = conductrec.superseded(flow)
    with conductrec.edit(flow) as rec:
        # a record that was done before the stop had no work, and it gets none
        done = 'done' in (rec.get('state'), (rec.get('halt_point') or {}).get('state'))
        restore_point(rec, info)
        drop_questions(rec, old)
        rec.update(state='done' if done else 'running', refused=None, restarts=0,
                   restart_mark=None, given_up=None, taken={}, stop_reason=None)


def restore_point(rec, info):
    """In rec: where the conductor and its stories were before the stop or the pause (`halt_point`).
    A story that went on after the point stays where it is. A record of an older version has no
    point: its step comes from the steps of the flow."""
    point = rec.get('halt_point')
    if not point:
        if info.get('steps') and rec.get('step') in ('stop', None):
            rec.update(step='stories', stage='stories')
        elif rec.get('step') == 'stop':
            rec['step'] = None
        return
    rec.update(stage=point.get('stage'), step=point.get('step'))
    order = conductrec.STORY_STAGES
    for sid, stage in (point.get('stories') or {}).items():
        story = conductrec.story(rec, sid)
        if order.index(stage) > order.index(story['stage']):
            rec['stories'][sid] = dict(story, stage=stage)


def drop_questions(rec, old):
    """In rec: forget each question in old (`superseded`), so the conductor asks it again."""
    if (rec.get('ask') or {}).get('qid') in old:
        rec['ask'] = None
    if rec.get('review_qid') in old:
        rec['review_qid'] = None
    epic = rec.get('epic') or {}
    if (epic.get('ask') or {}).get('qid') in old:
        rec['epic'] = dict(epic, ask=None)
    for sid, story in list((rec.get('stories') or {}).items()):
        changed = dict(story)
        if (changed.get('ask') or {}).get('qid') in old:
            changed['ask'] = None
        if (changed.get('revise') or {}).get('ask') in old:
            changed['revise'] = dict(changed['revise'], ask=None)
        rec['stories'][sid] = changed
    rec['handled'] = {key: value for key, value in (rec.get('handled') or {}).items()
                      if value not in old}


def restart_times(flow):
    """Step 4: the last deadline of each open question, and the timer of a shown one, count from
    now."""
    with queue_lock(flow):
        for q in flows.flow_questions(flow):
            if not flows.unanswered(q):
                continue
            q['resumed'] = common.now()
            if q.get('shown'):
                questions.show(q)  # it starts the timer and saves
            else:
                questions.save(q)


# step 6: the sessions --------------------------------------------------------------------------

def finish(flow):
    """Continue each session of the mark `resuming` one time: {resumed: [{session, new}],
    refused: [{session, reason}]}. A refused line with `new` has a session that its story does not
    record. A session leaves the mark when it is handled; one that another command moves now, or
    with a story to record, stays for the next call. A removed epic worktree is made again first. A held
    flow, or a flow with no mark: nothing. The working folder stays."""
    done = {'resumed': [], 'refused': []}
    revive_epic(flow)
    for session in list((flows.load_flow(flow) or {}).get(RESUMING) or ()):
        info = flows.load_flow(flow) or {}
        if info.get('state') in flows.HELD_STATES:  # a new stop or pause: it keeps the rest
            break
        sdir = common.state_root() / 'sessions' / session
        meta = common.read_json(sdir / 'session.json', {}) or {}
        busy = False
        if continues(flow, info, session, sdir, meta):
            line, busy = resume_one(flow, info, sdir, meta)
            done['refused' if 'reason' in line else 'resumed'].append(line)
            if not busy:  # the conductor tries a busy one on each pass: no note for each try
                flowcmd.flow_note(flow, f"flow resume: session {session} did not resume"
                                  if 'new' not in line else
                                  f"flow resume: session {session} goes on as {line['new']}",
                                  common.one_line(line['reason']) if 'reason' in line else None)
        if not busy:
            with flows.edit_flow(flow) as info:
                if session in (info.get(RESUMING) or ()):
                    info[RESUMING] = [s for s in info[RESUMING] if s != session]
    return done


def revive_epic(flow):
    """Make the removed epic worktree of an open flow with the mark again: no session resumes in
    it, but the merges and the epic gate need it."""
    info = flows.load_flow(flow) or {}
    epic = info.get('epic') or {}
    folder, branch = epic.get('worktree'), epic.get('branch')
    if RESUMING not in info or info.get('state') in flows.HELD_STATES \
            or not folder or not branch or os.path.isdir(folder):
        return
    try:
        steps.revive_worktree(flow, info['repo'], folder, branch, owned=True)
    except (flows.FlowError, common.LockTimeout, OSError) as exc:
        flowcmd.flow_note(flow, f'flow resume: the epic worktree {folder} is not made again',
                          common.one_line(exc))


def continues(flow, info, session, sdir, meta):
    """True when `finish` resumes the session of the mark (the rules at the top)."""
    if not meta or decidelaunch.is_decide(meta) or guard.owner_stopped(sdir):
        return False
    st = common.read_json(sdir / 'state.json', {}) or {}
    if st.get('status') != 'stopped' and not sessions.session_lost(st):
        return False
    if guard.newest(session) != session \
            and not control.reserved_by(journal.ops_dir(sdir=sdir)):
        return False
    sid = simplestory.story_of(info, meta)
    if sid is None:
        return True
    return not story_ended(flow, info, sid) \
        and (not changeapply.owns(flow, sid) or cut_in_task(flow, sid, st))


def cut_in_task(flow, sid, st):
    """True when a pause stopped the run of a batch at a wait, before the stop after its task."""
    phase = conductrec.change(conductrec.read(flow), sid)['phase']
    return phase == 'stopping' and st.get('stopped_after') == PAUSE_WAIT


def story_ended(flow, info, sid):
    """True when the story sid takes no runner any more: it is done, failed or blocked."""
    rec = conductrec.read(flow) or {}
    if sid in (rec.get('stories') or {}) and conductrec.story(rec, sid)['stage'] == 'ended':
        return True
    step = (info.get('steps') or {}).get(sid) or {}  # none for a virtual story
    return step.get('state') in ENDED_STEPS


def resume_one(flow, info, sdir, meta):
    """(line, busy) of the resume of one session: {session, new} or {session, reason}; both new and
    reason when the story does not record the new session."""
    try:
        why = folder_problem(flow, info, sdir, meta)
    except common.LockTimeout as exc:  # a Git command of the flow works
        return {'session': sdir.name, 'reason': common.one_line(exc)}, True
    if why:
        return {'session': sdir.name, 'reason': why}, False
    out, busy, raw = io.StringIO(), False, ''
    try:  # `resume_session` changes the folder of the process
        with contextlib.redirect_stdout(out), decide.in_folder(os.getcwd()):
            result = control.resume_session(sdir, meta)
        line = {'session': sdir.name, 'new': result.get('session')}
        if not result.get('step_error'):
            return line, False
        # the story has no record of the new session: an open journal means that a rerun writes it
        busy = bool(control.reserved_by(journal.ops_dir(sdir=sdir)))
        return dict(line, reason=common.one_line(result['step_error'])), busy
    except (common.LockTimeout, journal.OrphanRunning) as exc:  # another command works on it
        why, busy = common.one_line(exc), True
    except flows.FlowError as exc:  # `check_work`: the whole text has the way out
        why = str(exc)
    except (*conductheal.FAILED_STARTS, journal.JournalError, ValueError) as exc:
        # `problem_of` cuts the secrets out, so the check below reads the raw error too
        why, raw = conductprompt.problem_of(exc, out.getvalue()), str(exc)
    text = f'{out.getvalue()}\n{raw}\n{why}'
    if changecheck.may_hold_secret(text, meta.get('repo') or info['repo']):
        why = f'AP resume {sdir.name} shows the error'
    return {'session': sdir.name, 'reason': why}, busy


def recorded(info, folder):
    """(branch, the flow must own it) that the flow records for the folder, or (None, False): the
    worktree of a story, of the run of a SIMPLE flow or of the epic."""
    run, epic = info.get('run') or {}, info.get('epic') or {}
    places = [(s.get('worktree'), s.get('branch'), False) for s in (info.get('steps') or {}).values()]
    places += [(run.get('path'), run.get('branch'), False),
               (epic.get('worktree'), epic.get('branch'), True)]
    for path, branch, owned in places:
        if path and branch and os.path.normcase(os.path.realpath(path)) \
                == os.path.normcase(os.path.realpath(folder)):
            return branch, owned
    return None, False


def folder_problem(flow, info, sdir, meta):
    """Why the session must not start in its folder, or None. A removed worktree of the flow is
    made again first. A folder that is there gets no file before it passes each check. A folder
    that is gone and is no worktree of the flow is left to `control.check_work`. LockTimeout when
    a Git command of the flow works."""
    folder = meta.get('repo') or ''
    branch, owned = recorded(info, folder) if folder else (None, False)
    managed = branch and Path(folder).resolve() != Path(info['repo']).resolve()
    if managed and not os.path.isdir(folder):
        why = revive(flow, info, folder, branch, owned)
        if why:
            return why
    if not os.path.isdir(folder):
        return None
    if common.git_common_dir(folder) != common.git_common_dir(info['repo']):
        return f'its folder {folder} is not a worktree of the repository of the flow'
    if branch:
        found = guard.current_branch(folder)
        if found != branch:
            return f"its folder {folder} is on {found or 'no branch'}, not on {branch}"
    if not (branch and guard.run_folder(meta) == Path(folder)):
        why = guard.folder_problem(meta, guard.read(sdir) or guard.new_record(sdir, meta))
        if why:
            return why
    # last: it checks the owner of the branch and adds a config that a killed revive did not copy
    return revive(flow, info, folder, branch, owned) if managed else None


def revive(flow, info, folder, branch, owned):
    """`steps.revive_worktree`: None, or why it did not work. LockTimeout when a Git command of
    the flow works."""
    try:
        steps.revive_worktree(flow, info['repo'], folder, branch, owned)
    except common.LockTimeout:
        raise  # it is an OSError too: a refusal would take the session out of the mark
    except (flows.FlowError, OSError) as exc:
        return common.one_line(exc)
    return None


def changed_worktrees(info):
    """[{worktree, files}] of each worktree of the flow with uncommitted or untracked changes: the
    stories, the run of a SIMPLE flow and the epic."""
    run, epic = info.get('run') or {}, info.get('epic') or {}
    folders = [step.get('worktree') for step in (info.get('steps') or {}).values()]
    found = []
    for folder in dict.fromkeys(filter(None, [*folders, run.get('path'), epic.get('worktree')])):
        if not Path(folder).is_dir():
            continue
        try:
            files = steps.dirty_files(folder)
        except steps.HeldWorktree as exc:
            found.append({'worktree': folder, 'problem': common.one_line(exc)})
            continue
        if files:
            found.append({'worktree': folder, 'files': len(files)})
    return found


# the conductor and the report ------------------------------------------------------------------

def start(flow):
    """The conductor of the opened flow: {conductor: started | not started | none}. A pending flow
    gets none."""
    kind = (flows.load_flow(flow) or {}).get('kind')
    started = flowcmd.start_conductor(flow, kind, conductlaunch.RESUME)
    if started is None:
        return {'conductor': 'none'}
    if started.get('error'):  # the watchdog starts it
        return {'conductor': 'not started', 'error': started['error']}
    return {'conductor': 'started'}


def drop_mark(flow):
    """The resume of an open flow is complete: its mark goes. A held flow keeps it, and so does a
    flow with a session that is left (a busy one)."""
    info = flows.load_flow(flow) or {}
    if RESUMING not in info or info[RESUMING] or info.get('state') in flows.HELD_STATES:
        return
    with flows.edit_flow(flow) as info:
        if not info.get(RESUMING) and info.get('state') not in flows.HELD_STATES:
            info.pop(RESUMING, None)


def settle(flow):
    """One pass of a conductor over the mark: `finish`, then `drop_mark`. True when a busy session
    is left: the conductor waits for it, so no stage takes it as a stopped run."""
    finish(flow)  # before the drop: it reads the mark
    drop_mark(flow)
    info = flows.load_flow(flow) or {}
    return bool(info.get(RESUMING)) and info.get('state') not in flows.HELD_STATES


def restart_nudges(flow):
    """The reminder process of a shown question ends in a pause: start it again."""
    for q in flows.flow_questions(flow):
        if flows.unanswered(q) and q.get('shown') and qnudge.nudge_file(flow, q['qid']).is_file():
            qnudge.launch(flow, q['qid'])


def report(flow, conductor, next_text, done=None):
    """The output of `flow resume`, with what stays stopped. done: what `finish` did."""
    info = flows.load_flow(flow) or {}
    done = done or {'resumed': [], 'refused': []}
    refused = [{'change': view['change'], 'story': view['story'], 'reason': view['reason']}
               for view in changes.views(flow) if view['state'] == 'refused']
    stopped = [sid for sid, task in side.tasks_of(flow).items() if task.get('state') == 'stopped']
    return {'flow': flow, 'state': info.get('state'), **conductor,
            'resumed_sessions': done['resumed'], 'refused_sessions': done['refused'],
            'changed_worktrees': changed_worktrees(info), 'refused_changes': refused,
            'stopped_side_tasks': stopped, 'next': next_text}


def cmd_flow_resume(args):
    flows.run_flow_command(resume_flow, args.flow)

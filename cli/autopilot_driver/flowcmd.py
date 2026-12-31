"""The flow commands: flow start, kind, status, pause, stop, done and cleanup; design check, step
and publish.

`design step --state queued` of a flow with a conductor goes through `flowreopen` (`requeue`): it
opens an ended flow again and starts a conductor.
`flow status` adds the `epic_stage` of the epic gate (`epicstage.view`) to the status of the flow. It
goes on with the end of a flow whose conductor the watchdog gave up (`endpass.look`).
`design publish` by hand cleans up the merged work before it opens the final request, and once more when
it ended the flow. `flow done` cleans it up after the end (`flowclean.tidy`).
`flow kind` records the triage result of a pending flow once. A flow that gets its kind
(`flow kind`, `flow start --kind simple|complex`) gets its conductor (Stories 4 and 15), started
detached through `conductlaunch`. `flow stop` stops a whole flow: the flow becomes
`stopping`, so start_session refuses every new runner launch of it; the runner sessions stop (at
once, or after their current task) and the flow becomes `stopped` when no claim, no runner session
and no Git command of it is left (settle_stop).

`flow pause` holds an active flow the same way: it becomes `pausing`, and each runner session gets a
stop after its current task. The flow becomes `paused` when no runner session and no Git command of
it is left. A pause cancels no question and keeps each change request and side task. Only the owner
goes on with a paused or stopped flow (`flow resume`). Both record in `halt` of flow.json what holds
the flow: its kind, time, author, reason and the runner sessions that it ends, with no decision
model. A stop also records the decision model sessions that it stops (`halt.models`). `flow stop`
refuses a `done` flow, so `flow resume` cannot open completed work. `flow resume` is in
`flowresume`, and it writes the mark `resuming`: a stop or a pause keeps the sessions of a resume
that is not complete.
"""
import argparse
from pathlib import Path
import time

from . import common
from .common import log_decision, now, one_line
from . import (
    changeapply, changeresume, changes, chataccount, conductheal, conductlaunch, conductrec,
    design, endpass, epicstage, flowdone, flowreopen, gate, guard, journal, questions, reportgit,
    reportmodel, side, simplestory, steps, waiting, watchdogjob)
from .control import stop_session
from .decidelaunch import is_model
from .flowclean import clean_flow, tidy
from .flowhalt import halt_time, RESUMING, set_halt
from .flows import (
    DONE, edit_flow, FIRST_STAGE, flow_sessions, FlowError, KINDS, load_flow,
    new_flow_id, PENDING, require_flow, run_flow_command, set_step, start_flow, step_id)
from .gitlock import idle_git_lock
from .supervisor.pause import PAUSE
from .watch import queue_lock

def flow_note(flow, text, reason=None, by='autopilot'):
    log_decision(common.flow_dir(flow), kind='note', by=by, text=text, reason=reason)


def answered_kind(summary):
    """The flow kind that an answer to the triage question names."""
    return 'complex' if 'epic' in summary.lower() else 'simple'


def set_kind(flow, kind, reason=None):
    """Record the triage result of a pending flow (once): simple (one story) or complex (an epic)."""
    if kind not in KINDS:
        raise FlowError(f"bad kind {kind!r}: use {' or '.join(KINDS)}")
    if interrupted_start(flow, kind):  # a retry after a stop between the kind and the record
        conductor = start_conductor(flow, kind, 'flow-kind')
        out = {'flow': flow, 'kind': kind, 'stage': FIRST_STAGE[kind]}
        return dict(out, conductor=conductor) if conductor else out
    if kind == 'complex' and (load_flow(flow) or {}).get('kind') == PENDING:
        # only a pending flow gets the upgrade error: any other flow gets "already recorded"
        # below. The check runs before the flow lock, as it can start the version process
        refusal = gate.epic_refusal()
        if refusal:
            raise FlowError(refusal)
    with edit_flow(flow) as info:
        if info.get('kind') != PENDING:
            raise FlowError(f"flow {flow} is {info.get('kind')} already: triage records its "
                            'result once')
        info.update(kind=kind, stage=FIRST_STAGE[kind],
                    triage={'kind': kind, 'reason': reason, 't': now(),
                            't_iso': time.strftime('%Y-%m-%dT%H:%M:%S')})
    flow_note(flow, 'triage: ' + ('one story (simple)' if kind == 'simple' else 'an epic (complex)'),
              reason)
    out = {'flow': flow, 'kind': kind, 'stage': FIRST_STAGE[kind]}
    conductor = start_conductor(flow, kind, 'flow-kind')
    return dict(out, conductor=conductor) if conductor else out


def interrupted_start(flow, kind):
    """True for an active flow that has this kind already but no conductor record: the first
    `flow kind` stopped between its two writes (the kind, then the record). The watchdog looks
    only at flows with a record, so the same call starts the conductor now (it is a retry and it
    changes no kind). A flow of the worker path (autopilot 2.1.0) has the kind too and no record,
    but it has stories, claims or sessions: the retry starts no conductor there, as a second
    design would run beside the stories of the first."""
    info = load_flow(flow) or {}
    return (info.get('kind') == kind and kind in KINDS and (info.get('state') or 'active') == 'active'
            and conductrec.read(flow) is None and not info.get('steps')
            and not info.get('workers') and not flow_sessions(flow))


def note_conductor(flow, kind):
    """Write the record `conductor.json` of a flow that gets a conductor (a simple or complex kind);
    no change for a pending flow. start_conductor calls it again: the write is the same."""
    if kind in KINDS:
        conductrec.update(flow)


def start_conductor(flow, kind, by):
    """Start the conductor of a simple or complex flow (Stories 4 and 15); its start result, or
    None (a pending flow: no start and no change).

    The record `conductor.json` and the watchdog come first: a launch that fails, or a process
    that dies before its first record write, is a lost conductor that the watchdog starts again
    (`conductwatch`). So a failed launch is a flow log line and the key `error`, not a failed
    command: the kind of the flow is recorded already."""
    if kind not in KINDS:
        return None
    note_conductor(flow, kind)
    watchdogjob.session_start(common.flow_dir(flow))
    try:
        started = conductlaunch.start(flow, by)
    except Exception as exc:  # the watchdog starts it on its next check
        problem = f'{type(exc).__name__}: {one_line(exc)}'
        flow_note(flow, 'the conductor did not start: the watchdog starts it again', problem)
        return {'flow': flow, 'by': by, 'method': None, 'pid': None, 'error': problem}
    flow_note(flow, f"started the conductor ({started['method']})", simplestory.DRIVER_RUNS[kind])
    return started


def set_publish_choice(flow, mode, draft=False):
    """Record what the user chose in the chat for the publish of a single run: `publish` reads it
    from flow.json, so a worker that continues the flow after a kill keeps the choice."""
    with edit_flow(flow) as info:
        info['publish_choice'] = {'mode': mode, 'draft': draft}
    flow_note(flow, f'publish choice: mode {mode}' + (', draft' if draft else ''), by='user')
    return {'flow': flow, 'publish_choice': {'mode': mode, 'draft': draft}}


def live_steps(flow):
    """The story ids (None for a session without a story) of the live runner sessions."""
    return {step_id(s['step']) for s in flow_sessions(flow) if s['alive']}


def halt_ids(flow):
    """The ids of the live runner sessions of the flow, with no decision model and no report model:
    what a stop or a pause ends."""
    return [s['session'] for s in flow_sessions(flow) if s['alive'] and not is_model(s['kind'])]


def model_ids(flow):
    """The ids of the live decision and report models of the flow: what `flow stop` ends too."""
    return [s['session'] for s in flow_sessions(flow) if s['alive'] and is_model(s['kind'])]


def batch_runs(info):
    """The stopped runs that a batch of change requests holds and would resume itself. A stop of
    the flow ends the batch, so `flow resume` continues them. A pause keeps the batch, which
    resumes them: in `halt.sessions` they get the reviewer of now. Not a run that the user stopped
    or that a newer one replaced."""
    flow, rec, found = info['flow'], conductrec.read(info['flow']), []
    for sid in simplestory.story_ids(info):
        entry = conductrec.change(rec, sid)
        session = entry['session']
        if not entry['phase'] or not session:
            continue
        if entry['phase'] == 'stopping':  # the batch follows the chain of this stop
            session = guard.newest(session)
        if not changeresume.half_resumed(session) and (
                changeresume.replaced_by(flow, sid, session)
                or changeresume.user_stopped(session)):
            continue
        if conductheal.state_of(session).get('status') == 'stopped':
            found.append(session)
    return found


def pause_queued(sdir):
    """True when the pause of the session is queued, or a stop of it goes on: in its state.json or
    in its inbox. A queued stop after the task is not enough: that runner waits at a prompt."""
    st = common.read_json(sdir / 'state.json', {}) or {}
    if st.get('stop_after') == PAUSE or st.get('stopped_after'):
        return True
    inbox = (common.read_json(path) for path in sorted((sdir / 'inbox').glob('*.json')))
    return any(isinstance(msg, dict) and (msg.get('stop') or msg.get('pause')) for msg in inbox)


def send_pause(session):
    """`AP stop --after-task` with the pause mark and the sender `autopilot`; its result, or the
    error: the next `settle_stop` sends a missing one again."""
    try:
        return stop_session(common.state_root() / 'sessions' / session, after_task='pause',
                            by='autopilot', reason='flow pause')
    except (FlowError, OSError) as exc:
        return {'session': session, 'error': str(exc)}


def pause_targets(flow, halted):
    """The sessions that get the pause of the halt `halted`. A command that comes late gets none:
    another one can have ended this pause and resumed the flow. The list comes first: a state that
    is still `pausing` after it shows that each session is one of this pause."""
    live = halt_ids(flow)
    info = load_flow(flow) or {}
    return live if info.get('state') == 'pausing' and halt_time(info) == halted else []


def pause_flow(flow, by='user', reason=None):
    """`flow pause`: no new runner, story or side task; each runner finishes its current task, and
    `settle_stop` then makes the flow `paused`. Its questions, change requests, batches and side
    tasks stay. A flow that is not active is refused, and nothing is written."""
    require_flow(flow)
    # under the queue lock: a conductor pass that read `active` before expires no question
    with queue_lock(flow), edit_flow(flow) as info:
        state = info.get('state') or 'active'
        if state != 'active':
            raise FlowError(f'flow {flow} is {state}: only an active flow can pause')
        set_halt(info, 'pause', by, reason, [*halt_ids(flow), *batch_runs(info)])
        # before the new state too: a kill after that write leaves no point of an older halt
        conductrec.save_point(flow)
        info['state'] = 'pausing'
        halted = halt_time(info)
    common.crash_point('pause.written')
    conductrec.save_point(flow)
    flow_note(flow, 'flow pause', reason, by=by)
    sessions = [send_pause(session) for session in pause_targets(flow, halted)]
    settle_stop(flow)
    return {'flow': flow, 'sessions': sessions, 'state': (load_flow(flow) or {}).get('state'),
            'next': 'each runner finishes its current task; flow next reports when the flow is '
                    'paused'}


def settle_pause(flow):
    """Make a `pausing` flow `paused` when no live session of it is left and no command holds
    git_lock. A kill can come before the stop requests, so each live runner session with no queued
    pause gets its request again, and each one is in `halt.sessions`. It cancels no question, marks no
    side task and refuses no change. The claims of the flow end with it. Returns what changed."""
    halted = halt_time(load_flow(flow) or {})
    live, sent, ended = pause_targets(flow, halted), [], []
    for session in live:
        if not pause_queued(common.state_root() / 'sessions' / session):
            sent.append(send_pause(session))
    with idle_git_lock(flow) as idle:
        busy = not idle or bool(live_steps(flow)) or orphan_children(flow)
        with edit_flow(flow) as info:
            if info.get('state') != 'pausing' or halt_time(info) != halted:
                return None
            halt = info.setdefault('halt', {})
            halt['sessions'] = list(dict.fromkeys([*(halt.get('sessions') or []), *live]))
            if not busy:
                for label, w in (info.get('workers') or {}).items():
                    if w.get('state') == 'active':
                        w.update(state='stopped', ended=now())
                        ended.append(label)
                info['state'] = 'paused'
    if not busy:
        flow_note(flow, 'the flow is paused', 'flow pause: no runner session is left')
    return {'sent': sent, 'ended_claims': ended, 'state': 'pausing' if busy else 'paused'}


def orphan_children(flow):
    """True while a child of a killed publish is at work (a journal of a session, or of the flow for
    its final request, has the pid): the request would open in a held flow."""
    folders = [common.flow_dir(flow) / 'ops',
               *(common.state_root() / 'sessions' / s['session'] / 'ops'
                 for s in flow_sessions(flow))]
    return any(journal.running_children(folder) for folder in folders)


def settle_stop(flow):
    """End what a `stopping` flow has finished: claims whose runner stopped, then the flow. A
    `pausing` flow goes through `settle_pause`.

    A claim ends (`stopped`) when no live runner session of the flow is left, and its open
    questions are cancelled. The flow becomes `stopped` when no active claim and no live
    session is left and no command holds git_lock (a design command that passed its stop
    check can still change Git); its last open questions are cancelled then. The change requests
    come first (`refuse_changes`): no later call looks at a `stopped` flow, so a batch whose model
    may still write the plan keeps the flow `stopping`. Another command can end this stop and
    resume the flow meanwhile, so the state is read again under the locks, and the queue lock stays
    to the end. The questions are cancelled before the `stopped` write: after a kill between the
    two, the next call does both again. Returns what changed.
    """
    info = load_flow(flow)
    if info and info.get('state') == 'pausing':
        return settle_pause(flow)
    if not info or info.get('state') != 'stopping':
        return None
    halted = halt_time(info)
    # first: it stops a report model with a dead supervisor too, which is no live session
    owed = not reportmodel.halt(flow) or bool(live_steps(flow)) or refuse_changes(flow)
    ended, cancelled = [], []
    with queue_lock(flow):
        with idle_git_lock(flow) as idle:
            live = live_steps(flow)
            with edit_flow(flow) as info:
                if info.get('state') != 'stopping' or halt_time(info) != halted:
                    return None
                for label, w in (info.get('workers') or {}).items():
                    if w.get('state') == 'active' and not live:
                        w.update(state='stopped', ended=now())
                        ended.append(label)
                left = [k for k, w in (info.get('workers') or {}).items()
                        if w.get('state') == 'active']
                # a killed publish can leave its `gh pr create` at work with no lock held (its
                # journal has the pid): the request would open in a stopped flow
                orphans = idle and not left and not live and orphan_children(flow)
                done = idle and not left and not live and not orphans and not owed
        # after git_lock: a cancel can first settle an answer, which takes an operation lock
        for label in ended:
            why = f'flow stop: worker {label} stopped'
            cancelled += questions.cancel_held(flow, why, sender=label)
        if done:
            cancelled += questions.cancel_held(flow, 'flow stop: the flow stopped')
            # before `stopped`: a resume can come before `stop_flow` marks the side tasks
            side.mark_stopped(flow)
            with edit_flow(flow) as info:
                done = info.get('state') == 'stopping' and halt_time(info) == halted
                if done:
                    info['state'] = 'stopped'
                    info.setdefault('stop', {})['stopped'] = now()
                    flowdone.owe_line(info)
    if done:
        flow_note(flow, 'the flow stopped', 'flow stop: no worker and no runner session is left')
        reportgit.save(flow)  # for the final report: a later merge can erase the count
    return {'ended_claims': ended, 'cancelled': cancelled,
            'state': 'stopped' if done else 'stopping'}


def open_batch(flow):
    """True while a batch of change requests of the flow is in progress."""
    rec = conductrec.read(flow)
    return any(conductrec.change(rec, sid)['phase'] is not None
               for sid in simplestory.story_ids(load_flow(flow)))


def refuse_changes(flow):
    """The open change requests of a flow that stops, also when no conductor is left for them (the
    watchdog skips such a flow). A batch at work: a live conductor ends it in its own pass, and with
    no live one the pass of the router runs here, so no half edit stays in the plan. Else a simple
    flow refuses its changes. True while a batch is not at its end: call it again."""
    folder = common.flow_dir(flow)
    if open_batch(flow):
        if conductrec.alive(conductrec.read(flow)):
            return True
        try:  # the process lock: no conductor and no resume comes during the pass
            with common.file_lock(folder / conductrec.PROCESS_LOCK, wait=0, stale=0):
                info = load_flow(flow)
                if info.get('state') != 'stopping':  # a resume came: its change requests stay
                    return False
                return changeapply.route(argparse.Namespace(flow=flow),  # it reads only `flow`
                                         conductrec.read(flow), info)
        except common.LockTimeout:
            return True
        except (FlowError, ValueError) as exc:  # a damaged record: it never blocks the stop of the flow
            flow_note(flow, 'the change requests of the flow could not end', one_line(exc))
            return False
    with common.file_lock(folder / 'flow.lock'):  # as `changes.add`: no resume during the refusal
        info = load_flow(flow)
        if info.get('state') != 'stopping' or not simplestory.is_simple(info):
            return False
        reason, why = changes.refusal(info, None)
        for view in changes.pending(flow):
            changes.refuse(flow, view['id'], reason or 'flow-stopping', why,
                           story=simplestory.SIMPLE_ID)
    return False


def stop_flow(flow, after_task=False, by='user', reason=None):
    """`flow stop`: no new runner launch; stop the runner sessions, at once or after their task.

    At once: the open questions are cancelled, every live session stops and every active
    claim becomes `stopped`. After the task: the questions and claims stay, so the conductor can
    still answer what its runner needs to reach the task boundary; settle_stop ends each
    claim when its runner session stops. A paused flow can stop too: the owner turns the pause
    into a stop, and the sessions of the pause stay in `halt`. After a `flow resume`, this call
    stops no session, question, claim or side task: they are new work.
    """
    require_flow(flow)
    # under the queue lock, as `pause_flow`: a queue call that read the old state answers no
    # question after this write
    with queue_lock(flow), edit_flow(flow) as info:
        if info.get('state') == 'stopped':
            raise FlowError(f'flow {flow} is stopped already')
        if info.get('state') == DONE:
            raise FlowError(f'flow {flow} is done: its work is finished')
        set_halt(info, 'stop', by, reason, [*halt_ids(flow), *batch_runs(info)])
        # before the stop calls: a conductor can first read a stopped model after the resume, and
        # `decidelost.stopped` then gives it its retry
        info['halt']['models'] = list(dict.fromkeys(
            [*(info['halt'].get('models') or []), *model_ids(flow)]))
        conductrec.save_point(flow)  # before the new state too, as in `pause_flow`
        info['state'] = 'stopping'
        info['stop'] = {'after_task': bool(after_task), 'by': by, 'reason': reason, 't': now()}
        info.pop('reported', None)  # that report was of the pause, or of work before this stop
        reopened = info.get('reopened')  # `flow resume` writes a new one
        halted = halt_time(info)
    conductrec.save_point(flow)
    # a side task is no claim: the flow stop marks it, the chat stops it
    side.mark_stopped(flow, lambda: (load_flow(flow) or {}).get('reopened') == reopened)
    flow_note(flow, 'flow stop' + (' after the current task' if after_task else ''),
              reason, by=by)
    sessions = []
    for s in flow_sessions(flow):
        if (load_flow(flow) or {}).get('reopened') != reopened:
            break
        if not s['alive']:
            continue
        sdir = common.state_root() / 'sessions' / s['session']
        try:
            sessions.append(dict(stop_session(sdir, after_task=after_task, by=by,
                                              reason=reason or 'flow stop'), step=s['step']))
        except FlowError as exc:
            sessions.append({'session': s['session'], 'step': s['step'], 'error': str(exc)})
    cancelled, stopped = [], []
    if not after_task:
        with queue_lock(flow):  # a resume takes it too
            info = load_flow(flow) or {}
            # a resume asks its questions before it writes `reopened`: the state tells
            if info.get('state') == 'stopping' and halt_time(info) == halted:
                cancelled = questions.cancel_held(flow, 'flow stop: the flow stopped at once')
                with edit_flow(flow) as info:
                    for label, w in (info.get('workers') or {}).items():
                        if w.get('state') == 'active':
                            w.update(state='stopped', ended=now())
                            stopped.append(label)
    settled = settle_stop(flow) or {}
    return {'flow': flow, 'after_task': bool(after_task), 'sessions': sessions,
            'cancelled': cancelled + settled.get('cancelled', []),
            'stopped_claims': stopped + settled.get('ended_claims', []),
            'state': (load_flow(flow) or {}).get('state'),
            'next': 'the conductor stops its sessions; flow next reports when the flow is '
                    'stopped'}


def start_kind(args):
    """The kind that `flow start` records: the one of `--kind`, or None (triage). A terminal watch
    (`--watch`) with a plan file skips the triage: a plan file is one story."""
    if not (args.watch and args.plan):
        return args.kind
    if args.kind == 'complex':
        raise FlowError('--watch --plan starts one story: use it with no --kind, or with '
                        '--kind simple')
    return 'simple'


def begin_flow(args):
    """Start the flow of `flow start` and return its result.

    A request that cannot start raises FlowError, so a caller in the same process goes on. Only an
    open setup item ends the command, in the gate, before anything is made."""
    repo = common.git_root()
    if not repo:
        raise FlowError('not inside a git repository')
    task = one_line(args.task)
    if not task:
        raise FlowError('--task is empty')
    plan = Path(args.plan).resolve() if args.plan else None
    if plan and not plan.is_file():
        raise FlowError(f'--plan: no such file: {args.plan}')
    kind = start_kind(args)
    # a new flow is new work: before the first change, with the runner flags of the request
    cli_args = list(getattr(args, 'cli_args', ()))
    gate.require_ready(repo, cli_args)
    if kind == 'complex':  # before the flow is made: a refusal leaves no flow folder
        gate.require_epic()
    # `cli_args`: the conductor starts the design session with the runner flags of the request.
    # `conduct` is the launch intent, in the one write of flow.json: a stop before the
    # record leaves a flow that the watchdog gives a record and a conductor (`conductwatch`)
    intent = {'conduct': True} if kind in KINDS else {}
    # no chat runs a terminal watch: a wake line must never be typed into the shell of the user
    no_chat = dict.fromkeys(('owner', 'tab', 'agent')) if args.watch else {}
    flow = new_flow_id()
    if intent:  # the watchdog runs before the flow exists: a stop after the write is recovered
        watchdogjob.session_start(common.flow_dir(flow))
    info = start_flow(kind, task, repo, base_branch=args.base, plan=plan, flow=flow,
                      record={'cli_args': cli_args, **intent, **no_chat}, path_rule=True)
    note_conductor(info['flow'], info['kind'])
    # a switch before the first `flow next` is then a switch too
    if info['owner']:
        chataccount.record_chat(info['flow'], info['owner'])
    watchdogjob.session_start(common.flow_dir(info['flow']))  # it wakes an idle flow
    conductor = start_conductor(info['flow'], info['kind'], 'flow-start')
    return {'flow': info['flow'], 'kind': info['kind'], 'stage': info['stage'],
            'repo': info['repo'], 'base_branch': info['base_branch'],
            'state_root': info['state_root'],
            'flow_dir': str(common.flow_dir(info['flow'])),
            'baseline_files': len(info['baseline']),
            'env': f"AUTOPILOT_STATE_DIR={info['state_root']}",
            **({'conductor': conductor} if conductor else {})}


def cmd_flow_start(args):
    """`flow start` with no --watch (`termcmd` has the one with it)."""
    run_flow_command(begin_flow, args)


def cmd_flow_kind(args):
    run_flow_command(set_kind, args.flow, args.kind, args.reason)


def cmd_flow_publish_choice(args):
    run_flow_command(set_publish_choice, args.flow, args.mode, args.draft)


def cmd_flow_status(args):
    def current():
        settle_stop(args.flow)
        endpass.look(args.flow)
        out = waiting.status_view(args.flow)
        # the stage `final checks` of the epic gate and its reason (null before the gate starts)
        out['epic_stage'] = epicstage.view(epicstage.last(epicstage.entries(args.flow)))
        return out
    run_flow_command(current)


def cmd_flow_cleanup(args):
    run_flow_command(clean_flow, args.flow, host=not args.no_host)


def finish_flow(flow):
    """`flow done`: the end, then the clean-up of the merged work."""
    reportmodel.end_by_hand(flow)
    out = flowdone.done_by_hand(flow)
    tidy(flow)
    return out


def cmd_flow_done(args):
    run_flow_command(finish_flow, args.flow)


def publish_design(flow, **text):
    """`design publish` by hand. The clean-up takes `git_lock` itself, so it is outside the publish."""
    tidy(flow, keep=((load_flow(flow) or {}).get('epic') or {}).get('branch'))
    out = steps.publish_epic(flow, **text)
    # also an end with a story not done: only this clean-up records the later look at a new request
    if (load_flow(flow) or {}).get('state') == DONE:
        tidy(flow)
    return out


def cmd_design_publish(args):
    try:
        body = Path(args.body_file).read_text(encoding='utf-8') if args.body_file else None
    except OSError as exc:
        common.die(f'cannot read --body-file: {exc}')
    run_flow_command(publish_design, args.flow, body=body, title=args.title)


def cmd_flow_pause(args):
    run_flow_command(pause_flow, args.flow, args.by, args.reason)


def cmd_flow_stop(args):
    run_flow_command(stop_flow, args.flow, args.after_task, args.by, args.reason)


def cmd_design_check(args):
    """design check FILE."""
    design.cmd_design_check(args)


def cmd_design_step(args):
    fields = {'reason': args.reason, 'plan': args.plan, 'session': args.session, 'pr': args.pr}
    if args.state == 'queued' and conductrec.read(args.flow) is not None:
        run_flow_command(requeue, args.flow, args.step, **fields)
    else:
        run_flow_command(set_step, args.flow, args.step, args.state, **fields)


def requeue(flow, sid, **fields):
    """`design step --state queued` of a flow with a conductor: open the flow again for the story
    and start a conductor when no process goes on with it. A refusal writes nothing and keeps the
    open question of the epic step. The result of `set_step` with `conductor`: `started`,
    `running`, or `not started` (with `error`: the watchdog starts it)."""
    why = flowreopen.blocker(flow, sid)
    if why:
        raise FlowError(why)
    info, rec = load_flow(flow), conductrec.read(flow)  # before the writes of the reopening
    if not flowreopen.completed(info, rec, step_id(sid)):
        cancel_epic_question(flow, rec, 'a story is queued again')
    change = flowreopen.reopen(flow, sid, **fields)
    # not `conductrec.alive`: an old conductor can live after its last check
    if rec['state'] != 'done' and flowreopen.MARK not in info and conductrec.locked(flow):
        return dict(change, conductor='running')
    started = start_conductor(flow, info.get('kind'), conductlaunch.REQUEUE)
    if started is None:  # a flow with no kind has no conductor to start
        return dict(change, conductor='not started')
    if started.get('error'):
        return dict(change, conductor='not started', error=started['error'])
    return dict(change, conductor='started')


def cancel_epic_question(flow, rec, why):
    """Cancel the open question of the epic step before the flow opens again: its answer would act
    on the work that ended. rec: the conductor record from before the reopening."""
    asked = ((rec or {}).get('epic') or {}).get('ask')
    if asked:
        questions.cancel(flow, why, qid=asked.get('qid'))



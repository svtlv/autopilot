"""`flow resume`: the owner goes on with a paused or stopped flow. The flow keeps its ID, epic,
branches, worktrees, plans, sessions and decision log.

    settle ──► refusals: write nothing
                  │
                  ▼  the process lock of the conductor
    1  flow.json        `superseded` (the old answers) and `resuming` (the sessions of `halt`)
    2  conductor.json   the point before the stop, `running`, no old question, no old refusal
    3  decisions        their questions again (`decideask.reask`); retry: the restart entries
    4  questions        each open one counts its times from now
    5  the watchdog, then flow.json: `active` and `reopened`, no `stop` and no `result`
                  │  the lock is free
                  ▼
    the conductor starts (a pending flow gets none) ──► the mark `resuming` goes

Note: each write repeats without harm. A kill before step 5 leaves the flow held with the mark, and
the next `flow resume` does each step again. A kill after step 5 leaves an active flow with the
mark: the next `flow resume` does what is left, and a conductor that starts drops the mark too.

Rules:
- Only `flow resume` opens a held flow (`flows.HELD_STATES`): `flowreopen` refuses one.
- A refusal writes nothing: a flow that is done, still pausing or stopping or not held, one with a
  merged final request and one with a lost integration branch. Only the check before the process
  lock reads the host and Git.
- A stop or a pause that comes during a resume wins: the flow stays held, and the resume fails.
- No refused change request and no stopped side task starts again: the output names them.

Layer: it imports `changes`, `common`, `conductlaunch`, `conductrec`, `decideask`, `flowcmd`,
`flowreopen`, `flows`, `questions`, `retry`, `side`, `watch` and `watchdogjob`. `cli` and
`conductentry` import it.
"""
import contextlib

from . import (
    changes, common, conductlaunch, conductrec, decideask, flowcmd, flowreopen, flows, questions,
    retry, side, watchdogjob)
from .watch import queue_lock

MARK = flowcmd.RESUMING  # of flow.json: the sessions of a resume that is not complete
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
    if state not in flows.HELD_STATES and MARK not in info:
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
        info = flows.require_flow(flow)  # again: another resume can come first
        why = refusal(info)
        if why:
            raise flows.FlowError(why)
        if info.get('state') in flows.HELD_STATES:
            open_flow(flow)
    started = start(flow)
    common.crash_point('resume.started')
    drop_mark(flow)
    return report(flow, started, 'the flow waits for its triage (flow kind)'
                  if started['conductor'] == 'none'
                  else 'the conductor goes on with the flow; flow next reports it')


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
    with flows.edit_flow(flow) as info:
        if halt_time(info) != halted:
            raise flows.FlowError(f'flow {flow} got a new stop or pause during its resume: it '
                                  'stays held')
        info.update(state='active', reopened=common.now())
        for key in ('stop', 'result', 'reported'):
            info.pop(key, None)
    common.crash_point('resume.opened')
    flowcmd.flow_note(flow, 'flow resume: the flow is open again', 'the owner resumed it',
                      by='user')


def halt_time(info):
    """When the newest stop or pause of the flow came; None for one of an older version."""
    return (info.get('halt') or {}).get('t')


def mark(flow):
    """Step 1: the ids of the answers that count no more, and the sessions that stopped."""
    with queue_lock(flow):
        old = [q['qid'] for q in questions.sweep(flow) if conductrec.obsolete(q)]
        with flows.edit_flow(flow) as info:
            sessions = (info.get('halt') or {}).get('sessions') or []
            info['superseded'] = list(dict.fromkeys([*(info.get('superseded') or []), *old]))
            info[MARK] = list(dict.fromkeys([*(info.get(MARK) or []), *sessions]))


def restore_record(flow):
    """Step 2: the record of the conductor, when the flow has one (or needs one for its stories)."""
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
        stories = bool(info.get('steps'))
        if rec.get('step') == 'stop' or rec.get('step') is None and stories:
            rec.update(step='stories' if stories else None,
                       stage='stories' if stories else rec.get('stage'))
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
    """The resume of an open flow is complete: its mark goes. A held flow keeps it."""
    info = flows.load_flow(flow) or {}
    if MARK not in info or info.get('state') in flows.HELD_STATES:
        return
    with flows.edit_flow(flow) as info:
        if info.get('state') not in flows.HELD_STATES:
            info.pop(MARK, None)


def report(flow, conductor, next_text):
    """The output of `flow resume`, with what stays stopped."""
    info = flows.load_flow(flow) or {}
    refused = [{'change': view['change'], 'story': view['story'], 'reason': view['reason']}
               for view in changes.views(flow) if view['state'] == 'refused']
    stopped = [sid for sid, task in side.tasks_of(flow).items() if task.get('state') == 'stopped']
    return {'flow': flow, 'state': info.get('state'), **conductor, 'refused_changes': refused,
            'stopped_side_tasks': stopped, 'next': next_text}


def cmd_flow_resume(args):
    flows.run_flow_command(resume_flow, args.flow)

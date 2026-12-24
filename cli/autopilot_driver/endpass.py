"""The end pass: the end of a flow whose conductor the watchdog gave up (Story 8 of the retry epic).

    `refused` in conductor.json, in an active flow (`due`)
        │   each check of the watchdog, `flow next`, `flow status` and `flow recover` call `go_on`
        ▼
    a try is left? ── yes ──► the process `AP flow conduct --by end-pass` ──► the flow is `done`,
        │ no    ▲                    │ it ended before the flow did            `incomplete`
        │       └── after the delay ─┘
        ▼
    `last_end`: the open stories `blocked`, the problem, `done` and `incomplete`, with no host call

Note: the process has the process lock of the conductor, and it runs no stage. `begin` writes the field
`given_up` of the record, so each pass of the process does the end only (`conductgiveup.end`): it stops
the live sessions, makes the last writes on the host and closes the flow.

    a complex flow ──► `flowend.last_writes`: the open stories are `blocked`, and the final request opens
                       from the pushed commits when a story is merged. No commit, no base merge
    a SIMPLE flow ───► `simpleend.lost_writes`: the publish of its run, as its `publish_choice` says

Rules:
- The tries follow the retry rule of the step `conductor` (`retry`, the entry ENTRY). A start counts
  before the process starts. It failed when no process holds the lock after START_S.
- The problem of the lost conductor (`conductrec.count_restart`) stays open, because `refused` stays in
  the record: `conductrec.solve_restarts` and `flowend.solve_stale` leave it. So the result is
  `incomplete`. A requeue clears `refused`, and the next conductor that ends solves the problem.
- `AP flow conduct` of the owner continues the flow before its end (`take_back`). A process of the end
  pass that is at work then goes on as the conductor, and so it does after a requeue (`flowreopen`).
- A stopped flow is never due, so it gets no end and no request.
- `last_end` holds the process lock too. A session that it cannot stop holds the end: no flow is `done`
  while one of its sessions is live. The next look tries again.
- The texts hold ids and fixed words only.

Layer: it imports `common`, `conductlaunch`, `conductrec`, `epicstory`, `flowdone`, `flows`, `retry` and
`simplestory`. `conductentry`, `conductgiveup`, `simpleend`, `conductwatch`, `flowcmd`, `flowwatch`
and `recovertext` import it. It is below `watch` and `watchdog`, so it stops a session with the command
`AP stop`.
"""
import contextlib
import sys
import time

from . import (
    common, conductlaunch, conductrec, epicstory, flowdone, flows, retry, simplestory)

ENTRY = (conductrec.RESTARTS, 'flow', 'end')  # step, subject and cause of the tries (`retry`)
START_S = 60  # a younger start can still be on its way to the process lock
STOP_TIMEOUT_S = 120  # of one `AP stop`: longer than its own waits
WHY = 'nothing restarts its conductor, so its end pass ended it'  # why the flow is done
BLOCKED = 'the conductor of the flow stopped before this story ended'
FAILED = 'the end pass of the flow did not end it in {} tries, so the driver wrote its end with no ' \
         'call of the host'
# what `go_on` found or did
LIVE, STARTED, WAIT, HELD, ENDED = 'live', 'end pass started', 'wait', 'held', 'flow ended'


def due(flow, info):
    """True when the flow needs its end with no conductor: it is active and has work, and the watchdog
    gave its conductor up. info: its flow.json."""
    if not info or not conductrec.owns(flow, flowdone.flow_finished(info), info):
        return False
    return bool(conductrec.read(flow).get('refused'))


# the tries ---------------------------------------------------------------------------------------

def go_on(flow):
    """One look at the flow: None when it is not due, else (what was found or done, its text). Two
    callers at the same time count one start, and the second process finds the lock."""
    if not due(flow, flows.load_flow(flow)):
        return None
    view = retry.check(flow, *ENTRY)  # before the lock: a later try has another id
    if conductrec.locked(flow):
        return LIVE, 'its end pass is live'
    if view['state'] == 'trying':
        if common.now() - view['tries'][-1] < START_S:
            return LIVE, 'its end pass starts now'
        view = retry.failed(flow, *ENTRY, f"try-{view['used']}")
    if view['state'] == 'waiting':
        when = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(view['next']))
        return WAIT, f"its end pass failed {view['used']} times, the next try: {when}"
    if view['state'] == 'spent':
        return last_end(flow, view['tries'])
    return start(flow, f"try-{view['used'] + 1}")


def look(flow):
    """`go_on` for a command that shows the flow: an error never stops the command."""
    with contextlib.suppress(Exception, SystemExit):
        go_on(flow)


def start(flow, try_id):
    """Count the try, then start its process, detached."""
    retry.start(flow, *ENTRY, try_id)
    common.crash_point('endpass.counted')
    try:
        made = conductlaunch.start(flow, conductlaunch.END)
    except Exception as exc:  # the next look tries again after the delay
        retry.failed(flow, *ENTRY, try_id)
        return WAIT, f'its end pass did not start: {type(exc).__name__}: {common.one_line(exc)}'
    return STARTED, f"the end pass of its lost conductor started ({made.get('method')})"


# the process of the end pass ---------------------------------------------------------------------

def is_lost(given):
    """True for the field `given_up` that `begin` wrote."""
    return (given or {}).get('cause') == conductrec.RESTARTS


def begin(flow):
    """The process of the end pass has the process lock: the record gets `given_up`, so each pass does
    the end only. True then. False when the flow is not due any more: its conductor goes on. A part that
    the conductor gave up itself (`conductgiveup.give_up`) keeps its own field."""
    info = flows.load_flow(flow)
    if not due(flow, info):
        return False
    name_action(flow, info)
    subject = simplestory.SIMPLE_ID if simplestory.is_simple(info) \
        else epicstory.EPIC_ID if info.get('steps') else conductrec.DESIGN
    with conductrec.edit(flow) as rec:
        if rec.get('refused') and not rec.get('given_up'):
            rec['given_up'] = {'subject': subject, 'reason': rec['refused'],
                               'cause': conductrec.RESTARTS, 'action': None}
    common.crash_point('endpass.begun')
    return bool(rec.get('refused'))


def take_back(flow, info):
    """The owner goes on with a flow that is due: no refusal, no end pass, and new tries of both."""
    if due(flow, info):
        retry.clear_step(flow, ENTRY[0])
        with conductrec.edit(flow) as rec:
            given = rec.get('given_up')
            rec.update(refused=None, restarts=0, given_up=None if is_lost(given) else given)


# the problem and its action ----------------------------------------------------------------------

def next_command(flow, info):
    """What the owner does after the end of the flow, when the cause is corrected."""
    steps = info.get('steps') or {}
    for sid, step in steps.items():
        if step.get('state') != 'done' and not step.get('blocked_by'):
            return flows.requeue_command(flow, sid)
    if steps:
        return f'AP design publish --flow {flow}'
    run = simplestory.view(info)['session'] if simplestory.is_simple(info) else None
    if not run:
        return 'start a new flow for the task'
    state = common.read_json(common.state_root() / 'sessions' / run / 'state.json', {}) or {}
    return f"AP {'publish' if state.get('status') == 'done' else 'resume'} {run}"


def name_action(flow, info):
    """The problem of the lost conductor names what the owner does after the end: `AP flow conduct`
    does nothing in a `done` flow."""
    for pid, found in retry.problems(flow).items():
        if (found['class'], found['state']) == (conductrec.RESTARTS, retry.OPEN) \
                and found['cause'] != ENTRY[2]:
            retry.act(flow, pid, 'read the log of the conductor, correct the cause, then: '
                                 f'{next_command(flow, info)}')


# the end with no process and no host --------------------------------------------------------------

def last_end(flow, tries):
    """No try of the end pass is left: this process ends the flow. tries: their times."""
    lock = common.flow_dir(flow) / conductrec.PROCESS_LOCK
    try:
        with common.file_lock(lock, wait=0, stale=0):
            return end_here(flow, tries)
    except common.LockTimeout as exc:
        return LIVE, f'another command works on it: {exc}'


def end_here(flow, tries):
    """`last_end` under the process lock. Each step can run again after a kill."""
    if not due(flow, flows.load_flow(flow)):
        return None  # the owner took it back
    for session in flowdone.live_sessions(flow):
        stop_session(session)
    left = flowdone.live_sessions(flow)
    if left:
        return HELD, f"its end waits for its live sessions: {', '.join(left)}"
    block_stories(flow)
    info = flows.load_flow(flow)
    name_action(flow, info)
    retry.problem(flow, *ENTRY, FAILED.format(len(tries)), tries=tries,
                  skipped='the last writes on the host for the flow',
                  action=f'correct the cause, then: {next_command(flow, info)}')
    common.crash_point('endpass.problem')
    with flows.edit_flow(flow) as info:
        why = flowdone.close(info, WHY)
    if why:
        return HELD, f'its end waits: {why}'
    common.crash_point('endpass.closed')
    flowdone.end_record(flow)
    with contextlib.suppress(flows.FlowError):  # the claim that the dead conductor left
        flows.release(flow, conductrec.LABEL)
    return ENDED, WHY


def stop_session(session):
    """`AP stop` of one session of the flow. The caller looks at the sessions after it."""
    common.run_quiet([sys.executable, str(common.SCRIPT), 'stop', session, '--by', 'autopilot',
                      '--reason', 'the flow ends with no conductor'], timeout=STOP_TIMEOUT_S)


def block_stories(flow):
    """Each open story becomes `blocked`, and each story with no merge has its problem."""
    steps = flows.require_flow(flow).get('steps') or {}
    # a queued story comes last: the block of the story that it waits for blocks it too
    for sid in sorted(steps, key=lambda sid: (steps[sid].get('state') or 'queued') == 'queued'):
        step = flows.require_flow(flow)['steps'][sid]
        if (step.get('state') or 'queued') in flowdone.WORK_LEFT or flowdone.conflicted(step):
            flows.set_step(flow, sid, 'blocked', reason=f'{BLOCKED}; queue it again: '
                                                        f'{flows.requeue_command(flow, sid)}')
    named = {found['subject'] for found in retry.problems(flow).values()
             if found['state'] == retry.OPEN}
    info = flows.require_flow(flow)
    for sid, step in (info.get('steps') or {}).items():
        if step['state'] != 'done' and not step.get('blocked_by') and sid not in named:
            retry.problem(flow, conductrec.STORY, sid, ENTRY[2],
                          f"the story is {step['state']}: {step.get('reason') or BLOCKED}",
                          names=flows.dependents(info, sid),
                          skipped=f'story {sid} and the stories that wait for it',
                          action=flows.requeue_command(flow, sid))

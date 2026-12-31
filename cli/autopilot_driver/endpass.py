"""The end pass: the end of a flow whose conductor the watchdog gave up (Story 8 of the retry epic).

    `refused` in conductor.json, in an active flow (`due`)
        │   each check of the watchdog, `flow next`, `flow status`, `flow recover`,
        │   `status`, `bus who`, `bus say --to` and the text of `report` call `go_on`
        ▼
    a try is left? ── yes ──► the process `AP flow conduct --by end-pass` ──► the flow is `done`,
        │ no    ▲                    │ it ended before the flow did            `incomplete`
        │       └── after the delay ─┘
        ▼
    `last_end`: the open stories `blocked`, the problem, the clean-up of merged work, `done` and
                `incomplete`, with no host call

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
- A stop answer of the user wins over the end (`stop_on_answer`): the record `stopped`, then `flow stop`
  by a subprocess, and no call of the host. A design review that the user did not approve is a stop
  answer too. `conductor.json` does not name the questions of the decisions, so each question of the
  flow counts, but not one of a session prompt. A timer answer does not count.
- `last_end` holds the process lock too. A session that it cannot stop holds the end: no flow is `done`
  while one of its sessions is live. The next look tries again.
- No report model starts here. `last_end` stops one that the conductor left, and nobody takes its text:
  its record says `none`, and its input and its answer go (`end_report`). The process of the end pass
  does the same (`reportmodel.around`).
- The clean-up of `last_end` (`clean_up`) removes nothing that needs a read of the host, and the
  creation records say so (`flowclean.NO_HOST`). No result of it holds the end.
- The texts hold ids and fixed words only.

Layer: it imports `common`, `conductlaunch`, `conductrec`, `epicstory`, `flowdone`, `flows`, `retry` and
`simplestory`. `conductentry`, `conductgiveup`, `simpleend`, `conductwatch`, `flowcmd`, `flowclean`,
`flowwatch`, `recovertext`, `reportgroup`, `statustext` and `buscli` import it. It is below `watch` and
`watchdog`, so it stops a session with the command `AP stop`, and it cleans up with `AP flow cleanup`.
It is below `reportmodel` too, so the hidden command `_report_end` ends the report model.
"""
import contextlib
import sys
import time

from . import (
    common, conductlaunch, conductrec, epicstory, flowdone, flows, retry, simplestory)

ENTRY = (conductrec.RESTARTS, 'flow', 'end')  # step, subject and cause of the tries (`retry`)
START_S = 60  # a younger start can still be on its way to the process lock
STOP_TIMEOUT_S = 120  # of one `AP stop`: longer than its own waits
FLOW_STOP_TIMEOUT_S = 600  # of one `AP flow stop`: it stops the sessions one after another
CLEAN_TIMEOUT_S = 600  # of one `AP flow cleanup --no-host`
MODEL_RUNS = 3  # the exit code of `_report_end` while the report model of the flow can still run
WHY = 'nothing restarts its conductor, so its end pass ended it'  # why the flow is done
BLOCKED = 'the conductor of the flow stopped before this story ended'
FAILED = 'the end pass of the flow did not end it in {} tries, so the driver wrote its end with no ' \
         'call of the host'
# what `go_on` found or did
LIVE, STARTED, WAIT, HELD, ENDED = 'live', 'end pass started', 'wait', 'held', 'flow ended'
STOPPED = 'flow stopped'  # also the third result of `begin`


def due(flow, info):
    """True when the flow needs its end with no conductor: it is active and has work, and the watchdog
    gave its conductor up. info: its flow.json."""
    if not info or not conductrec.owns(flow, flowdone.flow_finished(info), info):
        return False
    return is_refused(conductrec.read(flow))


def is_refused(rec):
    """True for the record of a conductor that the watchdog gave up and nobody took back."""
    return bool(rec.get('refused'))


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
    the end only. True then. False when the flow is not due any more: its conductor goes on. STOPPED
    after a stop answer of the user: no conductor runs. A part that the conductor gave up itself
    (`conductgiveup.give_up`) keeps its own field."""
    info = flows.load_flow(flow)
    if not due(flow, info):
        return False
    if stop_on_answer(flow):
        return STOPPED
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
    """The owner goes on with a flow that is due: no refusal, no end pass, and new tries of both. The
    flow lock orders this and `end_here`: the one that comes first wins."""
    if not due(flow, info):
        return
    with common.file_lock(common.flow_dir(flow) / 'flow.lock'):
        if not due(flow, flows.load_flow(flow)):
            return
        retry.clear_step(flow, ENTRY[0])
        with conductrec.edit(flow) as rec:
            given = rec.get('given_up')
            rec.update(refused=None, restarts=0, given_up=None if is_lost(given) else given)


# the stop answer of the user ----------------------------------------------------------------------

def stop_answer(flow):
    """The stop reason when the user answered a question of the flow with a stop word, else None. A
    question of a session prompt has `session`: its answer went to that session. A superseded answer
    (`flow resume`) counts no more."""
    old = conductrec.superseded(flow)
    return next((f"the user answered the question {q['qid']} with a stop answer"
                 for q in flows.flow_questions(flow)
                 if not q.get('session') and q['qid'] not in old and stops_flow(q)), None)


def stops_flow(q):
    """True for a design-review question that the user did not answer with yes: the conductor stops
    the flow for it. Else `conductrec.user_stops`, but a question of a decision model stops the flow
    only with the words that the conductor takes for it. Else an answer that the conductor used as
    normal text stops the flow later."""
    if q.get('design_review') and conductrec.by_of(q) == 'user':
        return conductrec.summary_of(q) not in (None, conductrec.YES)
    if not conductrec.user_stops(q):
        return False
    model = str(q.get('from') or '').startswith('decision-')
    return not model or conductrec.summary_of(q).strip().lower() in conductrec.MODEL_STOPS


def stop_on_answer(flow):
    """Stop the flow for a stop answer of the user, with no `Conductor` and no call of the host. The
    record is `stopped` first, so nothing restarts it. The stop reason, or None for no stop answer."""
    why = stop_answer(flow)
    if why is None:
        return None
    conductrec.save_point(flow)
    conductrec.update(flow, state='stopped', step='stop', stop_reason=why)
    code, _ = common.run_quiet(
        [sys.executable, str(common.SCRIPT), 'flow', 'stop', '--flow', flow, '--by', 'autopilot',
         '--reason', why], timeout=FLOW_STOP_TIMEOUT_S)
    if code != 0:
        common.log_decision(common.flow_dir(flow), kind='note', by='autopilot',
                            text='the end pass could not stop the flow', reason=why)
    return why


def settle_stopped(flow):
    """Call it after a stop, with the process lock free. `flow stop` ran under that lock, so a batch of
    change requests waited for a conductor, and the flow stayed `stopping`. `flow status` settles it."""
    common.run_quiet([sys.executable, str(common.SCRIPT), 'flow', 'status', '--flow', flow],
                     timeout=FLOW_STOP_TIMEOUT_S)


# the problem and its action ----------------------------------------------------------------------

def next_command(flow, info):
    """What the owner does after the end of the flow, when the cause is corrected."""
    steps = info.get('steps') or {}
    for sid, step in steps.items():
        if step.get('state') != 'done' and not step.get('blocked_by'):
            return flows.requeue_command(flow, sid)
    if steps:
        return f'AP design publish --flow {flow}'
    return run_command(newest_run(info) if simplestory.is_simple(info) else None)


def session_state(session):
    return common.read_json(common.state_root() / 'sessions' / session / 'state.json', {}) or {}


def newest_run(info):
    """The newest run of a SIMPLE flow, also one that the conductor did not record. A run with no pid
    never started."""
    runs = [s['session'] for s in flows.flow_sessions(info['flow'])
            if s['kind'] == 'run' and session_state(s['session']).get('pid')]
    return runs[-1] if runs else simplestory.view(info)['session']


def run_command(run):
    """What the owner does with the run of a SIMPLE flow after its end. run: None for no run."""
    if not run:
        return 'start a new flow for the task'
    return f"AP {'publish' if session_state(run).get('status') == 'done' else 'resume'} {run}"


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
            found = end_here(flow, tries)
    except common.LockTimeout as exc:
        return LIVE, f'another command works on it: {exc}'
    if found and found[0] == STOPPED:
        settle_stopped(flow)
    return found


def end_here(flow, tries):
    """`last_end` under the process lock. Each step can run again after a kill. The owner can take the
    flow back, or queue a story again, while the sessions stop: then this ends nothing. A stop answer of
    the user stops the flow and gives (STOPPED, why)."""
    if not due(flow, flows.load_flow(flow)):
        return None  # the owner took it back
    stopped = stop_on_answer(flow)
    if stopped:
        return STOPPED, stopped
    for session in flowdone.live_sessions(flow):
        stop_session(session)
    left = flowdone.live_sessions(flow)
    if left:
        return HELD, f"its end waits for its live sessions: {', '.join(left)}"
    if not end_report(flow):
        return HELD, 'its end waits for its report model'
    if not (due(flow, flows.load_flow(flow)) and flowdone.block_open(flow, BLOCKED, is_refused)):
        return None
    flowdone.write_stories(flow)
    info = flows.load_flow(flow)
    name_action(flow, info)
    retry.problem(flow, *ENTRY, FAILED.format(len(tries)), tries=tries,
                  skipped='the last writes on the host for the flow',
                  action=f'correct the cause, then: {next_command(flow, info)}')
    common.crash_point('endpass.problem')
    stopped = stop_on_answer(flow)  # an answer can come while the sessions stop
    if not stopped:
        clean_up(flow, info['repo'])
        stopped = stop_on_answer(flow)  # or during the clean-up
    if stopped:
        return STOPPED, stopped
    with flows.edit_flow(flow) as info:
        if not is_refused(conductrec.read(flow) or {}):
            return None
        why = flowdone.close(info, WHY)
    if why:
        return HELD, f'its end waits: {why}'
    common.crash_point('endpass.closed')
    flowdone.end_record(flow)
    with contextlib.suppress(flows.FlowError):  # the claim that the dead conductor left
        flows.release(flow, conductrec.LABEL)
    return ENDED, WHY


def clean_up(flow, repo):
    """The clean-up of the merged work of the flow with no call of the host (`flowclean`). It runs in the
    checkout of the flow, so its process never works in a folder that goes."""
    common.run_quiet([sys.executable, str(common.SCRIPT), 'flow', 'cleanup', '--flow', flow,
                      '--no-host'], cwd=repo, timeout=CLEAN_TIMEOUT_S)


def end_report(flow):
    """No report model of the flow runs, its record has an end, and its files are gone
    (`reportmodel.halt`): True. False while the model can still run, also with a dead supervisor. No
    process starts for a flow that never had a model."""
    if not (flows.load_flow(flow) or {}).get(flowdone.EXPLANATION) \
            and not (common.flow_dir(flow) / flowdone.REPORT_INPUT).exists():
        return True
    code, _ = common.run_quiet([sys.executable, str(common.SCRIPT), '_report_end', flow],
                               timeout=STOP_TIMEOUT_S)
    return code == 0  # a crash and a time limit are no proof that the model ended


def stop_session(session):
    """`AP stop` of one session of the flow. The caller looks at the sessions after it."""
    common.run_quiet([sys.executable, str(common.SCRIPT), 'stop', session, '--by', 'autopilot',
                      '--reason', 'the flow ends with no conductor'], timeout=STOP_TIMEOUT_S)

"""The report step of the conductor (Story 5): one report model for each end of a flow, before `done`.

`step` is the last step before the last look at the final request, and before each other close of a
conductor. It is not in the end pass, in `flow stop` or in `flow done`.

    step ─► no record of this end ─► the input (`reportinput`) ─► the command (`reportlaunch`)
      │                                 │ no input or no command       │
      │                                 ▼                              ▼
      │                              `none`, a reason            the input file, then the record
      │                                 ▲                        `running` with the session id
      │                                 │                              │
      │                                 │ each other end               ▼
      └─► a record of this end ◄────────┴───────── the model ◄── `sessions.launch_reserved`
            │ `running`: False, look again later   │ exit code 0, a usable text
            ▼ else                                 ▼
          True: the flow can close  ◄── `saved` ◄── explanation.md

Note: `False` holds the end while the model runs. Each other result lets the flow end: a report with
no explanation is better than a flow that never ends.

The record is the field `explanation` of flow.json (`flowdone.EXPLANATION`):

    end          the number of the end that it belongs to: `ends` of flow.json plus one
    session      the reserved id, saved before the launch: a new conductor starts no second model
    state        `running`, `saved`, `none`, or `dropped` (new work opened the flow: `flowreopen`)
    reason       one word for `none`: a constant below, or one of `reportinput` and `reportlaunch`
    commit       what the text describes
    started, limit, ended, route
    start        the command and the identifier, only while the state is `running`
    corrections  the commits after `commit` at the time of the close: [{sha, subject}]

Two files hold text that is not clean: the input file (`flowdone.REPORT_INPUT`) and `answer.txt` of the
session. Each end of a model deletes both (`discard`). No mirror holds them.

    end of the model                    who deletes, after the final state is saved
    exit code 0                         `take`
    another exit code, the time limit   the supervisor, then `take`
    a lost supervisor, a failed launch  `take`
    flow stop, flow done, the end pass  `halt`
    new work opened the flow            `watch`
    a kill before the delete            `begin_conductor`, but never for a record that is `running`

Rules:
- One start for each end, and no retry. The record stays through `flow pause`, `flow stop` and `flow
  resume`, so the same end starts no second model.
- `watch` runs in each active pass, before each other step: a change that the gate sees can keep the
  flow away from `step`. It takes the result, or stops a model that is over its limit or has no
  supervisor. It starts nothing.
- A model without a supervisor can live. `sessionstop.stop` finds it by its identifier, also when the
  supervisor died before it saved the pid. When this stop fails until STOP_S after the limit, one note
  says so and the end goes on.
- The order of a good end is: the text, the record, the delete. After a kill, the next look does the
  rest again.
- A failure never raises: it gives `none`. A lock that is busy raises `LockTimeout`, as in each other
  step of the conductor.
- The report reads the saved text (`shown`) and the start (`start_rows`). It starts no model.

Layer: it imports `common`, `conductrec`, `decidecommand`, `decidelaunch`,
`decidetries`, `endpass`, `epicstage`, `epicstory`, `flowdone`, `flows`, `reportgit`, `reportinput`,
`reportlaunch`, `sessions`, `sessionstop` and `simplestory`. `flowend`, `simpleend`, `conductsimple`,
`conductepicask`, `conductepicend`, `conductor`, `flowcmd`, `report` and `cli` import it. `endpass` is
below it, so that one runs the hidden command `_report_end`.
"""
import contextlib
import io
import sys

from . import (
    common, conductrec, decidecommand, decidelaunch, decidetries, endpass, epicstage,
    epicstory, flowdone, flows, reportgit, reportinput, reportlaunch, sessions, sessionstop,
    simplestory)

FIELD, INPUT, DROPPED = flowdone.EXPLANATION, flowdone.REPORT_INPUT, flowdone.DROPPED
TEXT = 'explanation.md'  # in the flow folder: the clean text of the model
ANSWER_LIMIT = 64 * 1024  # bytes of the answer
RUNNING, SAVED, NONE = 'running', 'saved', 'none'  # the states beside DROPPED
# why there is no text; `reportinput` and `reportlaunch` have more of them
EMPTY, LARGE, EXIT, TIMEOUT, LOST, STOPPED, LAUNCH, ERROR = (
    'empty', 'too-large', 'exit', 'timeout', 'lost', 'stopped', 'launch', 'error')
NO_START = (LAUNCH, reportlaunch.MANAGED)  # the session has an id, but no model ran
EVENT = 'report-explanation'  # the start of the model in the table of the decision models
GRACE_S = 120  # the supervisor ends its model at the limit: the driver waits this much longer
STOP_S = 600  # after that: how long a model that cannot be stopped can hold the end
WHY = 'the report model of the flow is over'  # the reason in the log of the session
ROUTE = ('model', 'effort', 'source', 'fail')  # what the record keeps: no text of the router


def note(flow, text, reason):
    common.log_decision(common.flow_dir(flow), kind='note', by='autopilot', text=text, reason=reason)


# the record --------------------------------------------------------------------------------------

def record_of(info):
    """The record of the newest start, {} for none. info: flow.json, or None."""
    found = (info or {}).get(FIELD)
    return found if isinstance(found, dict) else {}


def read(flow):
    return record_of(flows.load_flow(flow))


def end_of(info):
    """The number of the end that comes next."""
    return (info.get('ends') or 0) + 1


def running(flow):
    """True while the record says that a model runs."""
    return read(flow).get('state') == RUNNING


def others(flow):
    """The live sessions of the flow, with no report model."""
    return [s['session'] for s in flows.flow_sessions(flow)
            if s['alive'] and not decidelaunch.is_report(s['kind'])]


def finish(flow, session, state, reason=None):
    """The model `session` is over: its final state, then no file of it. Only a record that is still
    `running` changes. No text stays when the record does not say `saved`."""
    with flows.edit_flow(flow) as info:
        rec = record_of(info)
        if (rec.get('session'), rec.get('state')) == (session, RUNNING):
            rec.update(state=state, reason=reason, ended=common.now())
            rec.pop('start', None)
        kept = (rec.get('session'), rec.get('state')) == (session, SAVED)
    common.crash_point('report.finished')
    if not kept:
        remove_text(flow)
    discard(flow, session)


# the files ---------------------------------------------------------------------------------------

def remove(path):
    with contextlib.suppress(OSError):
        path.unlink()


def discard(flow, session=None):
    """Delete the input file and `answer.txt`, which hold text that is not clean. A second call does
    nothing. session: the model, or None for the one of the record."""
    remove(common.flow_dir(flow) / INPUT)
    session = session or read(flow).get('session')
    if session:
        remove(sessionstop.folder_of(session) / reportlaunch.ANSWER)


def remove_text(flow):
    """Delete the explanation, first in the state mirror."""
    path = common.flow_dir(flow) / TEXT
    common.on_removed(path)
    remove(path)


def begin_conductor(flow):
    """A new conductor deletes what a kill left. The files of a record that is `running` stay: `take`
    needs them. The ones of a `dropped` record go in `watch`."""
    if read(flow).get('state') in (None, SAVED, NONE):
        discard(flow)


# the start ---------------------------------------------------------------------------------------

def step(flow):
    """The step before an end: True when it is over and the flow can close, False while the model runs
    or when the flow cannot end now. A record that is over gets the later corrections."""
    info = flows.load_flow(flow) or {}
    rec = record_of(info)
    if info.get('state') in flows.QUIET_STATES or rec.get('state') == DROPPED:
        return False  # the next pass sees what changed
    if rec.get('state') == RUNNING:
        if not take(flow, start=True):
            return False
        info = flows.load_flow(flow) or {}
        rec = record_of(info)
    if rec.get('end') != end_of(info) and not begin(flow, info):
        return False
    correct(flow)
    return True


def begin(flow, info):
    """The one start of this end. True when no model runs: the switch of the tests, a stop answer of the
    user, or `none` with its reason. False when it runs, when the flow changed meanwhile, or while a
    session of the flow lives: the close waits for that session, and then this comes again."""
    if not reportlaunch.enabled() or endpass.stop_answer(flow):
        return True
    if others(flow):
        return False  # not True: the session can end before the close, and then no model ran
    discard(flow)
    remove_text(flow)
    rec = {'end': end_of(info), 'session': None, 'state': NONE, 'reason': None, 'commit': None,
           'started': common.now(), 'limit': decidetries.wait(flow), 'route': None}
    text, found, reason = prepared(flow, info)
    if reason:
        rec.update(reason=reason)
    else:
        rec.update(session=sessions.new_session_id(decidelaunch.REPORT), state=RUNNING,
                   commit=text['commit'], route={key: found['route'].get(key) for key in ROUTE},
                   start={'command': found['command'], 'target': found['target']})
        common.atomic_write(common.flow_dir(flow) / INPUT, text['text'],
                            opener=reportlaunch.private)
        common.crash_point('report.input')
    rec['started'] = common.now()  # the input and the route take time
    if not record(flow, info, rec):
        discard(flow)
        return False
    if reason:
        return True
    common.crash_point('report.begun')
    if not simplestory.is_simple(info):
        epicstage.write(flow, epicstage.REPORT, epicstory.pr_of(info) or rec['session'],
                        ref=rec['session'], ever=True)
    return launch(flow, rec)


def prepared(flow, info):
    """(the input, the start, None), or (None, None, why no model starts). An error of the driver is a
    reason too: it holds no end. The note names its type only, since its text can hold a line of the
    repository."""
    try:
        reason = reportlaunch.no_host(info['repo'])
        if reason:  # before the input: no read of the diffs for a model that cannot start
            return None, None, reason
        text = reportinput.build(info)
        found = reportlaunch.new_start(flow, info['repo'], text['counts'])
    except reportinput.InputError as exc:
        return None, None, exc.reason
    except (Exception, SystemExit) as exc:
        note(flow, 'the report model of the flow did not start', type(exc).__name__)
        return None, None, ERROR
    return (None, None, found['reason']) if found.get('reason') else (text, found, None)


def record(flow, info, rec):
    """Save the new record, when the flow is still the one of info: active, with the same end, the same
    record, no work left and no live session. A launch and a requeue hold the flow lock too."""
    with flows.edit_flow(flow) as fresh:
        if fresh.get('state') in flows.QUIET_STATES or end_of(fresh) != rec['end'] \
                or fresh.get(FIELD) != info.get(FIELD) or others(flow) \
                or any((story.get('state') or 'queued') in flowdone.WORK_LEFT
                       for story in (fresh.get('steps') or {}).values()):
            return False
        fresh[FIELD] = rec
        if rec['state'] == RUNNING and not simplestory.is_simple(fresh):
            # else `flow_finished` is true for its request, and nobody restarts a lost conductor
            fresh.setdefault('reopened', common.now())
    return True


def launch(flow, rec):
    """Start the reserved session of the record. True when that failed, and the step is over. False when
    the model runs, when a lock is busy, or when a stop or a pause came first."""
    info = flows.load_flow(flow) or {}
    extra = {'command': rec['start']['command'], 'timeout_s': rec['limit'],
             'input': str(common.flow_dir(flow) / INPUT)}
    try:
        with decidecommand.in_folder(info['repo']), contextlib.redirect_stdout(io.StringIO()):
            sessions.launch_reserved(rec['session'], decidelaunch.REPORT, rec['start']['target'], [], 0,
                                     flow, extra)
    except common.LockTimeout:
        return False
    except (SystemExit, OSError, flows.FlowError):
        if (flows.load_flow(flow) or {}).get('state') in flows.QUIET_STATES:
            return False
        return over(flow, rec, NONE, LAUNCH)
    common.crash_point('report.launched')
    return False


# the end of the model ----------------------------------------------------------------------------

def take(flow, start=False):
    """One look at the model of a record that is `running`: True when its final state is saved. start:
    launch a session that a kill left with no supervisor."""
    info = flows.load_flow(flow) or {}
    rec = record_of(info)
    folder = sessionstop.folder_of(rec['session'])
    st = sessions.read_state(folder)
    late = common.now() > rec['started'] + rec['limit'] + GRACE_S
    if st is not None and st.get('status') in (None, 'starting') and not st.get('pid'):
        if late:
            return over(flow, rec, NONE, LAUNCH)
        return launch(flow, rec) if start else False
    if st is None or sessions.session_lost(st):
        return over(flow, rec, NONE, LOST)
    if st.get('status') not in sessions.ENDED:
        return over(flow, rec, NONE, TIMEOUT) if late else False
    if st['status'] != 'done':
        return over(flow, rec, NONE, STOPPED if st['status'] == 'stopped'
                    else failure(str(st.get('last_error') or '')))
    text, reason = answer_of(flow, info, folder)
    if reason:
        return over(flow, rec, NONE, reason)
    common.atomic_write(common.flow_dir(flow) / TEXT, text + '\n')
    common.crash_point('report.text')
    return over(flow, rec, SAVED)


def failure(error):
    """The reason word for the fixed error of a failed session (`supervisor/decision.py`)."""
    if error in (TIMEOUT, reportlaunch.MANAGED):
        return error
    return EXIT if error.startswith('exit code') else LAUNCH


def answer_of(flow, info, folder):
    """(the clean text, None), or (None, why there is none)."""
    try:
        with open(folder / reportlaunch.ANSWER, 'rb') as fh:
            data = fh.read(ANSWER_LIMIT + 1)
    except OSError:
        return None, EMPTY
    if len(data) > ANSWER_LIMIT:
        return None, LARGE
    try:
        text = reportinput.clean_answer(data.decode('utf-8', 'replace'), info)
    except Exception as exc:  # a text that is not clean never goes into a report
        note(flow, 'the driver could not clean the text of the report model', type(exc).__name__)
        return None, ERROR
    return (text, None) if text else (None, EMPTY)


def over(flow, rec, state, reason=None):
    """The model of the record is over: nothing of it runs, then its final state. False while it can
    still run."""
    if not stopped(flow, rec):
        return False
    finish(flow, rec['session'], state, reason)
    return True


def stopped(flow, rec):
    """True when no process of the model runs. It stops what is left, also with a dead supervisor. A
    model that cannot be stopped holds the end until STOP_S after its limit."""
    session = rec['session']
    folder = sessionstop.folder_of(session)
    common.on_missing(folder)  # a lost session.json comes back from the state mirror
    try:
        if not (folder / 'session.json').is_file():
            sessionstop.stop_unnamed(folder, (rec.get('start') or {}).get('target'))
            return True
        if sessionstop.stop(session, WHY) != sessionstop.REGISTERING:
            return True
        problem = 'its supervisor can still register'
    except sessionstop.FAILED as exc:
        problem = type(exc).__name__
    if common.now() <= rec['started'] + rec['limit'] + GRACE_S + STOP_S:
        return False
    note(flow, f'the driver cannot say if the report model {session} stopped', problem)
    return True


def correct(flow):
    """Record the first-parent commits after the one that the text describes. A failed read of Git
    keeps the old list."""
    info = flows.load_flow(flow) or {}
    rec, work = record_of(info), reportgit.work_of(info)
    if rec.get('state') != SAVED or not (work and work[0]):
        return
    try:
        after = reportinput.first_parents(info['repo'], rec['commit'], f'refs/heads/{work[0]}')
    except reportinput.InputError:
        return
    known = reportinput.known_of(info) if after else ()
    found = [{'sha': sha, 'subject': reportinput.redacted(subject, known)} for sha, subject in after]
    if found == (rec.get('corrections') or []):
        return
    with flows.edit_flow(flow) as fresh:
        if record_of(fresh).get('session') == rec['session']:
            fresh[FIELD]['corrections'] = found


# the callers that are no step --------------------------------------------------------------------

def watch(flow):
    """One look in each active pass of the conductor, before each other step (see the top)."""
    state = read(flow).get('state')
    if state == DROPPED:
        clear(flow)
    elif state == RUNNING:
        take(flow)


def clear(flow):
    """New work opened the flow: no model, no file, no text and then no record of the old end. False
    while the model can still run."""
    rec = read(flow)
    if rec.get('session') and not stopped(flow, rec):
        return False
    discard(flow)
    remove_text(flow)
    common.crash_point('report.cleared')
    with flows.edit_flow(flow) as info:
        if record_of(info).get('state') == DROPPED:
            info.pop(FIELD, None)
    return True


def halt(flow):
    """An end with no conductor that takes the text: `flow stop`, `flow done` and the end pass. The model
    stops, its record says `none`, and its files go. False while the model can still run. A text that is
    saved stays, and its record gets the later corrections."""
    rec = read(flow)
    if rec.get('state') == DROPPED:
        return clear(flow)
    if rec.get('state') == RUNNING:
        return over(flow, rec, NONE, STOPPED)
    discard(flow)
    correct(flow)
    return True


def around(flow, writes):
    """The step for an end that nobody can go on with (`conductgiveup.end`). writes(): the last writes on
    the host. They come before the start, so the user has the request while the model runs, and one
    time more before the close. No pass between them writes. In the end pass, the model stops first."""
    if endpass.is_refused(conductrec.read(flow) or {}):
        return halt(flow) and writes()
    if running(flow) and not step(flow):
        return False
    return writes() and step(flow)


def end_by_hand(flow):
    """`flow done`: the model stops, but only when nothing else refuses that end (`flowdone`)."""
    info = flows.load_flow(flow)
    if not info or info.get('state') in flows.HELD_STATES or others(flow) \
            or flows.queue_summary(flow)['open']:
        return
    if not halt(flow):
        raise flows.FlowError(f'flow {flow} cannot be done now: its report model still runs')


# what the report shows ---------------------------------------------------------------------------

def shown(flow, info):
    """The explanation in the report of this flow.json: {text, commit, corrections}. None for a flow that
    is not `done`, a record of another end, and an end with no text."""
    rec = record_of(info)
    if (info or {}).get('state') != flows.DONE or rec.get('end') != info.get('ends') \
            or rec.get('state') != SAVED:
        return None
    path = common.flow_dir(flow) / TEXT
    if not path.is_file():
        common.on_lost(path)
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, ValueError):
        return None
    return {'text': text, 'commit': rec['commit'], 'corrections': rec.get('corrections') or []}


def start_rows(info):
    """The start of the report model as a row of `decideroute.start_rows`, in a list. It is the work of no
    story. No row when no model started. reason: the class of a failed route."""
    rec = record_of(info)
    if not rec.get('session') or rec.get('reason') in NO_START:
        return []
    route = rec.get('route') or {}
    return [{'time': rec['started'], 'decision': None, 'event': EVENT, 'story': None,
             'session': rec['session'], 'host': reportlaunch.HOST,
             **{key: route.get(key) for key in ('model', 'effort', 'source')},
             'reason': route.get('fail'), 'reused': False}]


def cmd_report_end(args):
    """`_report_end FLOW`, for `endpass`: exit code `endpass.MODEL_RUNS` while the model can still run."""
    sys.exit(0 if halt(args.flow) else endpass.MODEL_RUNS)

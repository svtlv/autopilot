"""The decision model of a flow event: the start, the retry and the driver question (Story 10).

A caller starts a decision model for one event of a flow with `start`, then calls `advance` until
the decision is `settled`:

    start(flow, event, text, subject) ──► decisions/<id>/: job.md, decision.json, one session
    advance(ref) ──► running | lost (fix: AP resume <session>) | checking | settled
                       └─ the session ended: the strict read of result.json, the check of the
                          outcome against the real state (`decidecheck`): a state that is not
                          final yet (the CI of a fix runs) is `checking` until an advance finds
                          it final (one check each `ciwait.POLL_S`, until the end of `ci_wait`
                          of the commit: `decidecheck.time_left`); a failed check settles `gave-up` (no
                          question when `decidecheck.NO_QUESTION` has the reason); a missing, wrong
                          or `gave-up` result gets a retry with the same job bytes (`waiting` for
                          `decision_retry_delay`, then a new start), else `gave-up` with one
                          question; a session that the user stopped: no retry; a fix whose commit is
                          there (`conductprogress.fix_commit`): no retry, `gave-up` (`committed`)

The folder `<flow_dir>/decisions/<id>/` holds `job.md` (the driver writes it once), `out/result.json`
(the model) and `decision.json` (the driver: id, flow, event, story, subject, state, starts,
job_sha, file_sha, `head` and `end_head` (the branch before the model, and the tip that a model
made), for a conflict `story_sha` and `epic_head`, outcome, summary, qid, check,
driver_question, and `stale_questions` from before the cancel of the model questions of an ended
start until the queue takes it). Each pass cancels them again, and no new model starts and no driver
question comes before that. The id is `d<N>`, counted under the lock of the decisions folder
(`decidestore.next_id`: no id comes a second time). `ref` (`<flow>.d<N>`) names it outside the flow,
and it is the target and the `decision` of each session, so two flows of one repository never share a
target.

Rules:
- A flow in `flows.QUIET_STATES` gets no model. `start` checks it first and makes no record.
  `sessionlaunch.launch_supervisor` and `questions.add` reopen a done flow, so the check runs again
  right before each `launch_reserved` call and each `questions.add` call: a done flow then settles
  `gave-up` with no launch and no question. The window that stays is the time inside
  `launch_supervisor`; the flow lock of the launch covers it.
- While the owner holds the flow (`flows.HELD_STATES`), `launch` and `after_end` keep the decision
  open: no launch and no `gave-up`, and the pass after `flow resume` goes on. A failed check of a
  result then stays `asking` until that pass asks the driver question.
- The command and its rights, never wider than those of a ralphex agent, are in `decidecommand`. The
  read of the result opens a regular file only (no link, no FIFO) and reads at most
  `RESULT_BYTES + 1`.
- The model runs in the folder of the event (`folder_of`): the repository of the subject session,
  else the worktree of the story (for the story `epic`: the epic worktree, `epicstory`), else the
  flow repository; the first that is a Git root.
- A start launches a reserved session id that the record holds first, so a rerun after a kill starts
  no second session. A failed start counts as a start. No CLI, a secret in the job, the sandbox, no
  folder, a missing skill text (`no-skill`), review findings that are not available (`findings`) and
  the budget of the story settle at once, with no retry. The retry rule counts the tries and writes
  the `decision` problem (`decidetries`).
- A session that resumes an ended start (`AP resume` during the delay) takes the place of the
  retry: the decision follows it and keeps its result. So does a session that ended with no
  supervisor and gets one later (`decidetries.resumed`). A decision that ended resumes no session.
  Before that model starts, the resume saves the branch tip as the new `head` of the start
  (`decidetries.save_head`): a commit of the owner after the first end is no commit of the model.
- A start whose supervisor never registered gets the same id again, but not beside or after an
  `AP resume` of it. A resume that stopped before its supervisor registered is `lost`.
- `step` holds `control.no_resume` while it can end the decision or start a model. While a resume
  runs, `advance` gives `running`: a model may start, so no caller takes the decision as over.
- A caller that needs the result no more calls `advance` with `abandon`: the record keeps
  `abandoned`, so a `waiting` decision settles and no later pass starts its model. `AP resume` of
  it is refused, so `step` ends its lost session (`end_abandoned_lost`) and it settles.
- A record that cannot be read raises nothing. `advance` gives `unreadable`, and `decidelost` waits,
  asks the state mirror and then replaces the decision one time. The pointer `replaced.json` beside
  the record says which decision counts, and `advance` reads it first. The new record has
  `recovery` (the lost ref) and gets no driver question: its `gave-up` is the state `unrecovered`.
- The starts are counted for each story (`story_starts`, at most `story_decision_starts`): the
  `story` of the record, else the story of the session of its subject (`story_of`). The decisions of no story
  (the design stage, the flow) form one more group. A new path that starts a decision checks
  `starts_left` first.
- A `review-choice` decision that gave up while no start is left for its story gets no driver
  question: the conductor answers the prompt itself (`conductprompt.out_of_starts`).
- The model summary goes to the flow log only (by `decision-model`). The driver question has fixed
  text with ids only. `wake.deliver` gets one line only: the `⚠` line of a failed route
  (`decideroute.announce`; fixed text, the flow id, the event kind, the fail class).
- A job of 2.2.1 that names a file of the old plugin, which is gone, gets a new `job.md` and a new
  start (`legacy_repair`): in `step`, so in each `advance`, and in `flow recover` (`repair_flow`).
  The replaced start (`legacy-job`) counts in the budget of the story, not in `counted_starts`.
- Each start is routed (Story 9) in `new_start` (`decideroute.route_start`), and the command gets
  the flags of the route (`decidecommand.command_for`). The route is in the saved start record
  before any launch.
"""
import contextlib
import hashlib
import io
import re
from pathlib import Path

from . import (
    ciwait, common, conductprogress, control, decideask, decidebudget, decidecheck, decidecommand,
    decidejob, decidelaunch, decidelegacy, decidelost, decideroute, decidestore, decidetries, flows,
    guard, sessions)

DRIVER, OPTIONS = decideask.DRIVER, decideask.OPTIONS  # the driver question: its sender, its options
flow_quiet, flow_held = decideask.flow_quiet, decideask.flow_held
# the reason classes that end a decision at once: a retry cannot change them, or the user stopped
# the model (`AP stop`)
NO_RETRY = ('no-cli', 'secret', 'sandbox', 'no-folder', 'no-skill', 'findings', 'budget',
            'job-changed', 'interrupted', 'session-stopped')
SUBJECT_KEYS = ('session', 'prompt', 'file', 'story', 'pr', 'review')
ID_RE = re.compile(r'd([0-9]+)')

# the storage of the record (`decidestore`), by the names that the callers of this module use
DecisionError, REF_RE = decidestore.DecisionError, decidestore.REF_RE
ref_of, parse_ref = decidestore.ref_of, decidestore.parse_ref
ENDED, CLOSED, UNRECOVERED = decidestore.ENDED, decidelost.CLOSED, decidelost.UNRECOVERED
decisions_dir, folder, result_file = \
    decidestore.decisions_dir, decidestore.folder, decidestore.result_file
read_record, read_safe, save, record_lock, log = decidestore.read_record, \
    decidestore.read_safe, decidestore.save, decidestore.record_lock, decidestore.log
# a past decision by its ref, also when a new decision took its place (`decidelost`)
current, read_current, event_of = \
    decidelost.current, decidelost.read_current, decidelost.event_of


def subject_of(event, subject):
    """The subject of the event: each key that it needs, in one line, and the other known keys
    that the caller gives. DecisionError for an unknown event or a missing key."""
    spec = decidejob.EVENTS.get(event)
    if spec is None:
        raise DecisionError(f"unknown event {event!r}: use {', '.join(decidejob.EVENTS)}")
    out = {key: common.one_line((subject or {}).get(key)) for key in SUBJECT_KEYS}
    out['story'] = flows.step_id(out['story']) if out['story'] else out['story']
    missing = [key for key in spec.subject if not out[key]]
    if missing:
        raise DecisionError(f"the event {event} needs {', '.join('--' + k for k in missing)}")
    if out['session'] and not common.FLOW_ID_RE.fullmatch(out['session']):
        raise DecisionError('--session must be a session id')
    return {key: value for key, value in out.items() if value}


folder_of, in_folder = decidecommand.folder_of, decidecommand.in_folder


def new_record(flow, event, subject, timeout, recovery=None, grant=None):
    """The record of a new decision, with the next id of the flow (under the ids lock). recovery:
    the ref of the lost decision that it replaces. The first save has it: after a kill only this
    field says so."""
    root = common.make_dirs(decisions_dir(flow))
    with common.file_lock(root / 'ids.lock'):
        did = decidestore.next_id(flow)
        common.make_dirs(root / did)
        rec = {'id': did, 'ref': ref_of(flow, did), 'flow': flow, 'event': event,
               'story': subject.get('story'), 'subject': subject, 'state': 'starting',
               'created': common.now(), 'timeout_s': timeout, 'grant': grant,
               'job': str(root / did / 'job.md'), 'job_sha': None, 'folder': None, 'head': None,
               'end_head': None,
               'command': None, 'starts': [], 'outcome': None, 'summary': None, 'qid': None,
               'file_sha': None, 'check': None, 'problem': None, 'driver_question': None,
               **({'recovery': recovery} if recovery else {})}
        save(rec, decidebudget.story_of(rec, flows.load_flow(flow) or {}))
    return rec


def start(flow, event, text, subject, timeout=None, recovery=None, findings=None, grant=None):
    """Start a decision model for one event of the flow; the record (`view`), or None for a
    quiet flow (no record and no model). DecisionError for a wrong call. recovery: only
    `decidelost.recover` gives it. findings: the review findings that the job must hold, or None for
    an event that needs none (`decidejob.findings_of`). grant: the accepted retry that asked for it,
    {question, by, starts: the ones outside the budget of the story} (`fixtries`)."""
    info = flows.load_flow(flow)
    if info is None:
        raise DecisionError(f'unknown flow: {flow}')
    subject = subject_of(event, subject)
    try:
        timeout = None if timeout is None else int(timeout)
    except (TypeError, ValueError):
        timeout = 0
    if timeout is not None and timeout <= 0:  # None: `decision_wait` at each start
        raise DecisionError('the time limit must be a number of seconds over 0')
    if flow_quiet(flow):
        return None
    # a kill can leave the new decision of a recovery with no start: it gets its start now
    rec = recovery and decidelost.adopted(flow, recovery) \
        or new_record(flow, event, subject, timeout, recovery, grant)
    with record_lock(flow, rec['id']):
        first_start(rec, text, info, findings)
    return view(rec)


def first_start(rec, text, info, findings=None):
    """Write the job and launch the first start, or settle at once (see NO_RETRY)."""
    flow = rec['flow']
    if not decidebudget.has_start(rec, info):
        return give_up(rec, 'budget')
    workdir = folder_of(flow, rec['subject'], info)
    if workdir is None:
        return failed_start(rec, 'no-folder')
    rec['folder'] = workdir
    rec['file_sha'] = decidecheck.file_sha(rec)  # plan-change: the plan before the model
    rec['at_start'] = decidecheck.at_start(rec)  # the job holds it for a recovery (`decidelost`)
    job_path = Path(rec['job'])
    out = result_file(flow, rec['id'])
    try:
        raw = decidejob.safe_job(rec, text or '', str(out), (workdir, info.get('repo')),
                                 findings).encode('utf-8')
    except decidejob.JobError as exc:  # its reason class; for `secret`, the text is stored nowhere
        return failed_start(rec, exc.reason)
    common.atomic_write(job_path, raw)
    decideroute.save_event(rec, text)  # after the secret check: a retry composes its brief from it
    common.make_dirs(out.parent)
    command, problem = decidecommand.command_for(workdir, job_path, out.parent)
    head = conductprogress.head_now(flow, rec['event'], rec['story'])  # the state before the model
    rec.update(job_sha=hashlib.sha256(raw).hexdigest(), command=command, head=head,
               **decidecheck.conflict_facts(rec, info))
    if problem:
        return failed_start(rec, problem)
    new_start(rec)
    return None


def failed_start(rec, problem):
    """A start that never launched: it counts as a start, and the decision settles."""
    rec['starts'].append({'session': None, 'time': common.now(), 'end': common.now(),
                          'problem': problem})
    log(rec, kind='note', by='autopilot', text=f"the start of decision {rec['ref']} failed",
        reason=problem)
    return give_up(rec, problem)


def new_start(rec):
    """Route a start, reserve a session id in the record, then launch it: the one place that
    routes (Story 9). The order is a kill rule:

        1 route (the brief, a reuse or one agrouter call) and the command with its flags
        2 reserve the session id
        3 append the start record (route, `brief_sha`, `warned`) and keep the command
        4 save    a kill before this leaves no start: `step` settles `interrupted`
        5 the flow log entry and the `⚠` line of a failed route (a kill before it loses both;
          the start record still holds the reason)
        6 launch  it counts the try first; a kill after step 4: a rerun counts and launches this
                  id with the stored command
    """
    info = flows.load_flow(rec['flow']) or {}
    # the executor of the config now, not the one of the last start: a retry may have changed it
    route = decideroute.route_start(rec, info, decidecommand.executor_of(rec['folder']))
    command, problem = decidecommand.command_for(
        rec['folder'], Path(rec['job']), result_file(rec['flow'], rec['id']).parent, route)
    if problem:
        return failed_start(rec, problem)
    sid = sessions.new_session_id(decidelaunch.KIND)
    begun = {'session': sid, 'time': common.now(), 'end': None, 'problem': None,
             'head': conductprogress.head_now(rec['flow'], rec['event'], rec['story']),
             'timeout_s': rec.get('timeout_s') or decidetries.wait(rec['flow']),
             **decideroute.start_fields(route)}
    rec['starts'].append(begun)
    rec.update(command=command, state='starting')
    save(rec)  # first: a rerun after a kill launches this id and no second session
    log(rec, kind='note', by='autopilot',
        text=f"started decision {rec['ref']} ({rec['event']}) as session {sid}",
        reason=f"start {decidetries.counted_starts(rec)} of {1 + decidetries.retries(rec['flow'])}")
    decideroute.announce(rec, begun, info)
    if launch(rec):
        after_end(rec, 'launch')


def launch(rec):
    """Launch the reserved session of the newest start, in the folder of the event. A flow that
    became quiet gets no launch and settles with no question. A busy lock keeps the start open:
    the next advance launches the same id. True when the launch failed: the caller gives the
    start to `after_end`."""
    decidetries.count(rec)  # here: also after a kill that came after the save of the start
    begun = rec['starts'][-1]
    if flow_held(rec['flow']) and not rec.get('abandoned'):
        return None  # the start stays open: the pass after the resume launches it
    # read right before the launch: launch_supervisor reopens a done flow
    stop = 'abandoned' if rec.get('abandoned') else 'quiet' if flow_quiet(rec['flow']) else None
    if stop:
        begun.update(end=common.now(), problem=stop)
        return settle(rec, 'gave-up', stop)
    extra = {'command': rec['command'], 'decision': rec['ref'], 'job': rec['job'],
             'story': rec.get('story'), 'budget_story': decidebudget.launch_story(rec),
             'timeout_s': begun.get('timeout_s') or rec.get('timeout_s') or decidetries.DEFAULT_WAIT}
    # the one folder the model may write: also after a restore from the mirror, which brings
    # back the files only
    common.make_dirs(result_file(rec['flow'], rec['id']).parent)
    out = io.StringIO()
    try:
        with in_folder(rec['folder']), contextlib.redirect_stdout(out):
            sessions.launch_reserved(begun['session'], decidelaunch.KIND, rec['ref'],
                                     list(rec['command'].get('cli_args') or []), 0, rec['flow'],
                                     extra)
    except common.LockTimeout:
        return None
    except (SystemExit, OSError) as exc:
        detail = decidelaunch.error_of(out) if isinstance(exc, SystemExit) else type(exc).__name__
        begun.update(end=common.now(), problem='launch', detail=detail)
        save(rec)
        log(rec, kind='note', by='autopilot', text=f"the start of decision {rec['ref']} failed",
            reason=f'launch: {detail}')
        return True
    rec['state'] = 'running'
    save(rec)
    return None


def unregistered(st):
    """True for a state.json whose supervisor never registered."""
    return st.get('status') == 'starting' and not st.get('pid')


def advance(ref, abandon=False, source=None):
    """Move the decision one step on and return its view. It is idempotent: a settled decision
    stays as it is, a live session gives `running` and a lost one `lost` (fix: AP resume).
    abandon: nobody needs the result now; no new start and no driver question, also later. A lost
    session of such a decision ends, so the decision settles.

    A record that cannot be read gives `unreadable`, then the recovery of `decidelost`: the view of
    the decision that took its place, `closed` or `unrecovered`. source(): the event, subject and
    text of the open prompt, for a decision whose `job.md` is gone too."""
    flow, did = parse_ref(ref)
    data = decidelaunch.pointer(flow, did)
    abandon = abandon or bool(data.get('abandoned'))
    if data.get('state') == decidelaunch.REPLACED:
        return decidelost.with_question(advance(data['ref'], abandon, source), data)
    if data.get('state') in (CLOSED, UNRECOVERED):
        return decidelost.ended(flow, did, data)
    rec, why = (None, None) if data.get('state') == decidelaunch.PENDING else read_safe(flow, did)
    if rec and rec['state'] != 'settled':
        with record_lock(flow, did):
            # the first read does not make this one safe, and a recovery can come before the lock
            rec, why = (None, None) if decidelaunch.inactive(flow, did) else read_safe(flow, did)
            if rec:
                if abandon and not rec.get('abandoned'):
                    rec['abandoned'] = True
                    save(rec)
                step(rec)
    if rec:
        decidelost.readable(flow, did)
        return view(rec)
    return decidelost.failed_read(flow, did, why, abandon, source, start) \
        or advance(ref, abandon, source)  # with no lock held


def step(rec):
    state = rec.get('state')
    if state == 'settled' or legacy_repair(rec):
        return None
    if state == 'asking':  # a kill came between the settle and the question
        return decideask.ask(rec)
    if not rec.get('starts'):  # a kill stopped the first start before its launch
        return give_up(rec, 'interrupted')
    if rec.get('abandoned'):
        end_abandoned_lost(rec)
    # each step from here can end the decision or start a model: no `AP resume` runs beside it
    with control.no_resume(rec['starts'][-1]['session']) as free:
        if free:
            return follow(rec)
    rec.update(state='running', fix=None)  # not saved: a resume runs, so a model may start
    return None


def model_lost(begun, sid, st):
    """True when no model works for sid, the newest session of the start begun, and it has no end:
    a lost session, or a resume that stopped before its supervisor."""
    return sessions.session_lost(st) or sid != begun['session'] and unregistered(st)


def end_abandoned_lost(rec):
    """End the lost model of an abandoned decision: `AP resume` of it is refused
    (`decidelaunch.resume_refusal`), so no other command moves it. `follow` then settles the
    decision. A session that another command moves now stays for the next pass."""
    begun = rec['starts'][-1]
    sid = begun.get('session')
    if not sid or not model_lost(begun, guard.newest(sid),
                                 decidecheck.session_files(guard.newest(sid))[1]):
        return
    with contextlib.suppress(flows.FlowError, common.LockTimeout):
        control.end_replaced(sid, 'nobody needs the result of its decision')


def follow(rec):
    """The step of a decision with a start. The caller holds `control.no_resume` of it."""
    begun = rec['starts'][-1]
    if begun.get('problem'):  # the start ended, and its retry did not start
        if not decidetries.resumed(begun):
            return after_end(rec, begun['problem'])
        begun.update(problem=None, end=None)  # `AP resume` of the user: follow that session
        rec['state'] = 'running'
        if begun.pop('unlaunched', False):  # the same id runs again, so no new id shows below
            decidetries.reopen(rec)
            save(rec)  # now: after a kill, a second reopen would lose the time of a newer failure
    meta, st = decidecheck.session_files(begun['session'])
    sid = guard.newest(begun['session'])  # also a session that resumes it
    if sid == begun['session'] and (not meta or unregistered(st)):
        # a launch that a kill, a busy lock or an error stopped: the same id again
        return after_end(rec, 'launch') if launch(rec) else None
    if sid != (begun.get('newest') or begun['session']):
        decidetries.reopen(rec)
        begun.update(newest=sid, end=None)  # the end of this session records `end_head` again
        save(rec)  # now: after a kill, a second reopen would lose the time of a newer failure
    st = decidecheck.session_files(sid)[1]
    if st.get('status') in sessions.ENDED:
        return ended(rec, begun, sid, st)
    lost = model_lost(begun, sid, st)
    begun['newest'] = sid
    rec.update(state='lost' if lost else 'running', fix=f'AP resume {sid}' if lost else None)
    save(rec)
    return None


def legacy_due(rec):
    """True when the last start of the open decision rec is over and has a job of 2.2.1 that names
    a gone file (`decidelegacy`), or a kill stopped its repair. It writes nothing."""
    begun = (rec.get('starts') or [{}])[-1]
    marked = begun.get('problem') == decidelegacy.PROBLEM
    if not begun or rec.get('state') in ('settled', 'asking') \
            or not (marked or decidelegacy.stale(rec)) or flow_quiet(rec['flow']):
        return False
    # `AP resume` took its place: `step` follows it. Only when the new job is in place and its
    # hash is saved: a kill can come before the write of the job, or before that save
    if marked and decidetries.resumed(begun) and decidejob.same_job(rec) \
            and not decidelegacy.stale(rec):
        return False
    sid = begun.get('session')
    return marked or decidelegacy.replaceable(
        result_file(rec['flow'], rec['id']),
        *decidecheck.session_files(sid and guard.newest(sid)))


def legacy_repair(rec):
    """Start a decision of 2.2.1 again when `legacy_due`: end its lost session, mark its start,
    write the new job, then go on as after a failed start (`after_end`: the budget of the story, the
    new start). The caller holds `record_lock`. True when it did the step of the decision."""
    if not legacy_due(rec):
        return False
    begun = rec['starts'][-1]
    if begun.get('problem') != decidelegacy.PROBLEM:
        try:
            if begun.get('session'):
                control.end_replaced(begun['session'], decidelegacy.ENDED)
        except (flows.FlowError, common.LockTimeout):  # another command moves it now
            return False
        # read before the check below: `resumed` then sees each resume that comes after it
        newest = begun.get('session') and guard.newest(begun['session'])
        if not legacy_due(rec):  # the lost model left a result: `step` reads it
            return False
        begun.update(problem=decidelegacy.PROBLEM, end=begun.get('end') or common.now(),
                     newest=newest)
        rec['fix'] = None
        save(rec)  # before the new job: after a kill the mark says that the repair is open
        log(rec, kind='note', by='autopilot', reason=decidelegacy.PROBLEM,
            text=f"decision {rec['ref']} gets a new job: the old one names a plugin that is gone")
    info = flows.load_flow(rec['flow']) or {}
    sha, problem = decidelegacy.rewrite_job(rec, result_file(rec['flow'], rec['id']),
                                            (rec['folder'], info.get('repo')))
    if problem:
        give_up(rec, problem)
    else:
        rec['job_sha'] = sha
        save(rec)  # now: nothing below saves while a resume runs
        with control.no_resume(begun.get('session')) as free:
            if free and not decidetries.resumed(begun):  # else the next pass follows the resume
                after_end(rec, decidelegacy.PROBLEM)
    return True


def repair_flow(flow):
    """`legacy_repair` for each decision of the flow, before `flow recover` reads it. No error
    leaves it, and with no such decision it writes nothing. A busy lock: its owner repairs it."""
    if flow_quiet(flow):  # also an unknown flow: the caller gives the error
        return
    root = decisions_dir(flow)
    for did in sorted(d.name for d in root.iterdir()) if root.is_dir() else ():
        with contextlib.suppress(Exception, SystemExit):
            if ID_RE.fullmatch(did) and not decidelaunch.inactive(flow, did) \
                    and legacy_due(read_record(flow, did)):
                with record_lock(flow, did, wait=0, stale=0):
                    legacy_repair(read_record(flow, did))


def end_head(rec, begun):
    """`end_head` of the decision at the first end of the start begun, and at the first end after each
    resume of it: the tip of the branch when the model moved it, else the value before (`head` of the
    decision when there is none). So a commit that the owner makes later, also before a resume, is
    not the commit of a model."""
    tip = conductprogress.head_now(rec['flow'], rec['event'], rec['story'])
    if tip not in (None, begun.get('head') or rec.get('head')):
        return tip
    return rec.get('end_head') or rec.get('head')


def ended(rec, begun, sid, st):
    """The session of the newest start ended (st: its state.json): read and check its result, or
    retry."""
    if rec.get('state') == 'checking' and common.now() - (rec.get('checked') or 0) < ciwait.POLL_S:
        return None  # a check can be a lookup of the host: no more of them than in the CI wait
    status = st['status']
    if begun.get('end') is None:
        rec['end_head'] = end_head(rec, begun)
    # no supervisor yet: the resume that reserved sid can still start one
    begun.update(end=begun.get('end') or common.now(), status=status, newest=sid,
                 unlaunched=not st.get('pid'))
    result, problem = decidejob.read_result(result_file(rec['flow'], rec['id']))
    if result is None:
        if problem == 'no-result' and status != 'done':
            problem = decidelost.STOPPED if decidelost.stopped(rec['flow'], rec['id'], sid) \
                else f'session-{status}'
        return after_end(rec, problem)
    if rec.get('state') != 'checking':  # a check again logs the summary no second time
        summary = decidejob.summary_line(rec.get('folder'), result['summary'])
        log(rec, kind='note', by='decision-model', text=summary, reason=result['outcome'])
        rec['summary'] = summary
    if result['outcome'] == 'gave-up':
        return after_end(rec, 'gave-up')
    ok, why = decidecheck.check(rec, result)  # the real state, never the model text
    rec['check'] = 'ok' if ok else why
    if why in decidecheck.NOT_FINAL and decidecheck.time_left(rec) > 0:
        rec.update(state='checking', fix=None, checked=common.now())  # the CI of a fix runs
        save(rec)
        return None
    if not ok:
        return settle(rec, 'gave-up', why)
    rec['qid'] = result['qid']
    decideask.ask_again(rec)  # before the settle: a kill in between comes here again
    return settle(rec, result['outcome'])


def after_end(rec, problem):
    """A start ended with no usable result: the retry rule, the flow and the budget of the story
    decide about a new start with the same job bytes. Until its time the decision is `waiting` and
    its result file stays. No new start: the decision settles `gave-up`. The caller holds
    `control.no_resume` of the start, or the start is one that just failed to launch."""
    begun = rec['starts'][-1]
    begun['problem'] = problem
    if flow_held(rec['flow']) and not rec.get('abandoned'):
        save(rec)  # open: the pass after the resume comes here again (`follow`)
        return None
    if flow_quiet(rec['flow']) or rec.get('abandoned'):
        return settle(rec, 'gave-up', problem)
    if problem in NO_RETRY:
        return give_up(rec, problem)
    if conductprogress.fix_commit(rec['flow'], rec['story'], rec['event'], rec.get('head'),
                                  rec.get('end_head')):
        return settle(rec, 'gave-up', decidecheck.COMMITTED)
    state = decidetries.next_start(rec, problem)
    if state == 'spent':
        return give_up(rec, problem)
    if not decidebudget.has_start(rec):
        return give_up(rec, 'budget')
    if not decidejob.same_job(rec):
        return give_up(rec, 'job-changed')
    if state != 'waiting' or rec.get('state') != 'waiting' or rec.get('stale_questions'):
        # before the save: after a kill they would stay open for the whole delay
        rec['stale_questions'] = True
        save(rec)  # before the cancel: after a kill in it, `AP resume` is still refused
        stale = not decideask.drop_questions(rec, 'the decision model starts again')
        # no model starts while one stays open: it would block the questions after it
        if stale or state == 'waiting':
            rec.update(state='waiting', fix=None, stale_questions=stale)
            save(rec)
            return None
        rec.pop('stale_questions', None)
    else:
        return None
    result = result_file(rec['flow'], rec['id'])
    try:
        if result.exists():
            common.on_removed(result)
            result.unlink()
    except OSError:  # a result that stays would be read again: no retry
        return give_up(rec, problem)
    rec['summary'] = None
    new_start(rec)
    return None


def settle(rec, outcome, problem=None):
    """Record and log the outcome. `gave-up` cancels the model questions and adds the driver
    question (not in a quiet flow, nor for a `decidecheck.NO_QUESTION` problem). Each other
    outcome, and `committed`, solves the problem of an earlier decision of the event."""
    if outcome != 'gave-up' or problem == decidecheck.COMMITTED:
        decidetries.solve(rec)  # before the save: a settled decision moves no more
    rec.update(outcome=outcome, problem=problem, fix=None,
               state='asking' if outcome == 'gave-up' else 'settled')
    save(rec)
    log(rec, kind='decision', by='autopilot',
        text=f"decision {rec['ref']} ({rec['event']}) settled: {outcome}",
        reason=problem or f"the driver checked the {outcome} outcome")
    if outcome == 'gave-up':
        return decideask.ask(rec)
    return None


def give_up(rec, problem):
    """`gave-up` for a failure of the decision step itself (no new start), with its problem
    record. A failed check of a result is no such failure: `settle`."""
    decidetries.record(rec, problem)
    return settle(rec, 'gave-up', problem)


def view(rec):
    """The record with the session of its newest start. A decision that replaced a lost one and gave
    up has the state of that end (`decideask.recovery_end`) and no outcome: the caller handles the
    end, not `gave-up`."""
    begun = (rec.get('starts') or [{}])[-1]
    end = rec.get('state') == 'settled' and decideask.recovery_end(rec)
    return dict(rec, session=begun.get('newest') or begun.get('session'),
                **({'state': end, 'outcome': None} if end else {}))

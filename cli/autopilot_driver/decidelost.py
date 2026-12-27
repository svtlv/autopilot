"""A past decision whose record (`decisions/<id>/decision.json`) cannot be read: the wait, the restore
and the one recovery.

`decide.advance` reads the record two times: before the lock of the decision and inside it. A failed
read raises nothing, because it must not end the conductor. It comes here, with no lock held:

    read fails ──► the state of its tries (`retry`, step `record`, cause = the decision id)
                      │ new, ready ──► count one failed try, `read-<n>`
                      │ waiting    ──► count nothing: `record_retry_delay` is not over
                      │ trying     ──► that same try failed
                      │ spent      ──► count nothing; missing or damaged, and a valid copy in the
                      │                state mirror? ──► restore it, and `decide` reads it again
                      │                            else ──► recover
                      ▼
                   the view `unreadable`

Note: `unreadable` means "wait". The caller reads the decision again in its next pass, and the other
stories go on. A model of the decision can still run. The id of a try is its number, so a restart of
the conductor or a second caller counts no try two times. The mirror comes last, because its copy
can be older than a record that only one read could not get. A read that works removes the tries
(`readable`): only failures in a row count.

`recover` does its steps in this order, under the lock of the lost decision. The pointer
`replaced.json` (`decidelaunch.pointer`) keeps the result, so each step can run again after a kill:

    a decision has `recovery` = this one, and a start ──► pointer REPLACED: `advance` follows it
    pointer PENDING ──► no old session resumes any more
    stop the old models ─┬─ not possible: a try of `<id>:stop` ──► `unreadable`, then the end
                         └─ the record is back ──► pointer OLD: it counts again
    cancel their questions and the old driver question
    nobody needs it ──► the end `closed`
    the user gave a stop answer to one of them ──► the end `unrecovered` with that question
    the real state shows its work done ──► the end `closed`
    a lookup failed: a try of `<id>:lookup` ──► `unreadable`, then the end
    an answer waits in the inbox, or the flow is quiet ──► `unreadable`
    no source, or no decision start left ──► the end `unrecovered`
    the record is back ──► pointer OLD
    `decide.start` with `recovery` (a new decision, or the one that a kill left with no start)
                     ──► pointer REPLACED

Note: an end writes one problem (`decidetries.lost`), then the pointer. `closed` means "go on", and
`unrecovered` never guesses an answer. No old model runs at an end, but for a model that does not
stop: the view then has it in `session`, and nobody starts a new model while it lives. A folder with
no access takes no pointer: the view stays `unreadable`, and the owner gets a problem
(`decidetries.no_access`).

The source of the new decision is `job.md`, else the caller (`source`: a function that gives the event,
the subject and the event text of the open prompt). The review findings of a findings question come from
its plan session again (`decidejob.read_findings`). A decision that ends with no result after a
recovery is `unrecovered` too (`decideask.recovery_end`).

What a caller does with an end (most of them through `conductstop.unrecovered`):

    closed ──────► go on, and record nothing more
    unrecovered ─┬─ the user gave a stop answer (`stop_answer`) ──► the flow stops
                 ├─ a story of `steps` ──► block it. The other stories go on
                 └─ no other story can replace it ──► `asked`: one driver question (`ask`), then
                                       the path of a decision that gave up

Note: the pointer of the decision that the caller knows keeps the qid, so each later view has it as
`driver_question`. `Try the decision again` starts a model only after `old_ended`.

Layer: it imports `common`, `conductanswer`, `conductrec`, `control`, `decideask`, `decidebudget`,
`decidecheck`, `decidecommand`, `decidejob`, `decidelaunch`, `decidestore`, `decidetries`, `flows`,
`guard`, `mirror`, `retry`, `sessions`, `sessionstop` and `watch`. `decide` imports it and gives it
`start`, so no cycle exists. The callers of `decide` import it for `asked` and `old_ended`.
"""
from . import (
    common, conductanswer, conductrec, control, decideask, decidebudget, decidecheck, decidecommand,
    decidejob, decidelaunch, decidestore, decidetries, flows, guard, mirror, retry, sessions,
    sessionstop)
from .decidelaunch import CLOSED, OLD, PENDING, REPLACED, UNRECOVERED
from .watch import answer_lock

STEP = decidetries.READ_STEP  # the step of the retry rule
UNREADABLE = 'unreadable'
STOP, LOOKUP = 'stop', 'lookup'  # the two waits of a recovery, each with its own tries
STOPPED = 'recovery-stop'  # of a start whose model the recovery or `flow stop` stopped
WHAT = {None: 'the record of decision {} cannot be read',  # the log note of a failed try
        STOP: 'an old model or question of decision {} does not end',
        LOOKUP: 'the remote gives no answer about the work of decision {}'}
# why a recovery ended
NOT_NEEDED, WORK_DONE = 'nobody needs its result any more', 'the real state shows its work done'
NO_SOURCE, NO_START = 'its source is gone', 'no decision start is left for its story'
USER_STOP = 'the user gave a stop answer to its question'


def failed_read(flow, did, why, abandon=False, source=None, start=None):
    """The view of a decision whose record cannot be read now, or None when `decide.advance` must look
    again: the state mirror gave the record back, or a new decision took its place. why: the class
    of `read_safe`, or None for a recovery that goes on. The rest: see `recover`."""
    story = decidebudget.kept_starts(flow, did, flows.load_flow(flow) or {})[0]
    rec = {'id': did, 'ref': decidestore.ref_of(flow, did), 'flow': flow, 'event': None,
           'subject': {}, 'story': story}
    if not common.flow_dir(flow).is_dir():  # a flow that is gone gets no new folder for its tries
        return view(rec, UNREADABLE, why)
    if abandon:
        keep_abandoned(flow, did)
    if why:
        if count(rec, why)['state'] != 'spent':
            return view(rec, UNREADABLE, why)
        if why != decidestore.DENIED and mirror.restore_record(flow, did):
            return None
    try:
        found = recover(rec, abandon, source, start)
    except OSError as exc:  # a folder with no access: the next pass goes on at the same step
        if not isinstance(exc, common.LockTimeout):  # a busy lock is no problem of the owner
            decidetries.no_access(rec, type(exc).__name__)
        return view(rec, UNREADABLE, type(exc).__name__)
    decidetries.access(flow, did)
    return found


def readable(flow, did):
    """The record can be read: its earlier failed tries count no more. The problem comes first, so a
    kill between the two does not leave it open."""
    keys = retry.tried(flow, STEP, (did, f'{did}:{STOP}', f'{did}:{LOOKUP}'))
    if keys:
        decidetries.access(flow, did)
        retry.clear(flow, keys)


def keep_abandoned(flow, did):
    """Nobody needs the result of the decision, now and later: its record cannot keep that, so the
    pointer does. A later call with no `abandon` then starts no new decision."""
    if decidelaunch.pointer(flow, did).get('abandoned'):
        return
    try:
        with decidestore.record_lock(flow, did):
            data = decidelaunch.pointer(flow, did)
            decidestore.save_pointer(flow, did, {**data, 'state': data.get('state') or OLD,
                                                 'abandoned': True})
    except common.LockTimeout:
        raise  # as each step of `decide.advance` does: the caller calls again
    except OSError:  # a folder with no access: no recovery starts in it either
        pass


def key_of(rec, part=None):
    """(flow, step, subject, cause) of the tries of the read, or of one wait of the recovery."""
    return rec['flow'], STEP, rec['story'] or 'flow', f"{rec['id']}:{part}" if part else rec['id']


def count(rec, why=None, part=None):
    """Count the failed try of this pass (the diagram above) and give the view of its tries. Each
    counted try has one note in the flow log. why: the class of a failed read."""
    key, name = key_of(rec, part), part or 'read'
    tries = retry.check(*key)
    if tries['state'] in ('new', 'ready'):
        tries = retry.failed(*key, f"{name}-{tries['used'] + 1}")
        decidestore.log(rec, kind='note', by='autopilot', text=WHAT[part].format(rec['ref']),
                        reason=(f'{why}: ' if why else '')
                        + f"try {tries['used']} of {1 + tries['retries']}")
    elif tries['state'] == 'trying':
        tries = retry.failed(*key, f"{name}-{tries['used']}")
    return tries


def live_session(flow, did):
    """The newest session of the decision that can still run, or None."""
    return next((s['session'] for s in reversed(decidebudget.model_sessions(flow, did))
                 if sessionstop.may_hold(sessionstop.state_of(s['session']))), None)


def view(rec, state, why=None):
    """The view of a decision with no record: the keys of `decide.view` that a caller reads. An
    unknown value is None, {} or []. rec: its id, ref, flow, event, subject and story."""
    return {'state': state, 'problem': why, 'outcome': None, 'qid': None, 'driver_question': None,
            'abandoned': None, 'starts': [], 'session': live_session(rec['flow'], rec['id']),
            **{key: rec[key] for key in ('id', 'ref', 'flow', 'event', 'subject', 'story')}}


def ended(flow, did, data):
    """The view of a decision whose recovery ended with no new decision. data: its pointer."""
    found = view(decideask.lost_rec(flow, did, data), data['state'], data.get('problem'))
    return with_question(found, data)


def with_question(found, data):
    """The view found of a decision with the driver question that its pointer data keeps (`ask`). The
    caller knows only the lost decision, also when the new one gave no result."""
    return dict(found, driver_question=data['question']) \
        if found['state'] == UNRECOVERED and data.get('question') else found


def ask(ref):
    """The qid of the one driver question of the decision ref (the one that the caller knows), whose
    recovery gave no result: fixed text and the options of a decision that gave up. None: the flow is
    quiet, a timer used the question before, or the queue did not take it now. The text finds an earlier
    one again, and a question that is gone from the queue is asked again."""
    flow, did = decidestore.parse_ref(ref)
    with decidestore.record_lock(flow, did):
        data = decidelaunch.pointer(flow, did)
        if data.get('state') not in (REPLACED, UNRECOVERED):
            return None
        qid = decideask.add_lost(decideask.lost_rec(flow, did, data), live_session(flow, did))
        if qid and qid != data.get('question'):
            decidestore.save_pointer(flow, did, {**data, 'question': qid})
    return qid


def asked(ref, found):
    """For a caller that has no story to block: the view found (`unrecovered`) of the decision ref
    with its driver question, open or answered, or with none when a timer used it before
    (`decideask.used`): the caller ends the part then. None: the caller waits, because the question is
    not in the queue yet, or an old model still runs and the answer asks for a new one."""
    old = conductrec.superseded(found['flow'])

    def question(qid):
        return next((q for q in flows.flow_questions(found['flow'])
                     if qid and q['qid'] == qid and qid not in old), None)

    q = question(found.get('driver_question')) or question(ask(ref))
    if q is None:
        return dict(found, driver_question=None) if decideask.used(found) else None
    if not flows.unanswered(q) and not conductanswer.user_stops(q) \
            and not old_ended(found, 'a new decision takes its place'):
        return None
    return dict(found, driver_question=q['qid'])


def old_ended(found, why):
    """True when no old model of the decision of the view found runs. One that still runs gets one
    more stop: the owner can have freed it since the recovery ended."""
    sid = found.get('session') and guard.newest(found['session'])
    if not sid or not sessionstop.may_hold(sessionstop.state_of(sid)):
        return True
    try:
        return sessionstop.stop(sid, why) != sessionstop.REGISTERING
    except sessionstop.FAILED:
        return False


def current(ref):
    """The ref of the decision that counts for ref now: itself, or the one that took its place."""
    data = decidelaunch.pointer(*decidestore.parse_ref(ref))
    return current(data['ref']) if data.get('state') == REPLACED else ref


def read_current(ref):
    """The record of `current(ref)`, or None while it cannot be read or counts no more."""
    flow, did = decidestore.parse_ref(current(ref))
    return None if decidelaunch.inactive(flow, did) else decidestore.read_safe(flow, did)[0]


def replaces(flow, did):
    """The ref of the lost decision whose pointer names the decision did, or None."""
    root, ref = decidestore.decisions_dir(flow), decidestore.ref_of(flow, did)
    folders = root.iterdir() if root.is_dir() else ()
    return next((decidestore.ref_of(flow, one.name) for one in folders
                 if decidebudget.FOLDER_RE.fullmatch(one.name)
                 and decidelaunch.pointer(flow, one.name).get('ref') == ref), None)


def facts_of(flow, did):
    """The record of a past decision. While it cannot be read: its `event`, `subject` and `recovery`
    from the pointers and its `job.md`, each one None when no file has it. So a failed read never
    looks like a decision that does not exist."""
    rec = decidestore.read_safe(flow, did)[0]
    if rec:
        return rec
    data = decidelaunch.pointer(flow, did)
    kept = data if data.get('event') else decidestore.read_job(flow, did) or {}
    return {'event': kept.get('event'), 'subject': kept.get('subject'),
            'recovery': replaces(flow, did)}


def event_of(ref):
    """The event of a past decision (`facts_of`), else None."""
    return facts_of(*decidestore.parse_ref(ref))['event']


def stopped(flow, did, sid):
    """True when the recovery stopped the session sid, and the record came back after that, or `flow
    stop` stopped it (`halt.models`): the user did not stop its model, so the decision gets its
    retry."""
    halt = (flows.load_flow(flow) or {}).get('halt') or {}
    return sid in (decidelaunch.pointer(flow, did).get('stopped') or ()) \
        or sid in (halt.get('models') or ())


def stop_answer(rec):
    """The qid of a question of the lost decision that the user answered with a stop word, or None.
    The question stays open while the driver reads the record again, and nobody else reads that answer
    then. The answer to a question of a session prompt went to that session. A superseded answer
    (`flow resume`) counts no more."""
    old = conductrec.superseded(rec['flow'])
    return next((q['qid'] for q in decideask.questions_of(rec) if q['qid'] not in old
                 and not q.get('session') and conductanswer.user_stops(q)), None)


def put(rec, state, why=None, ref=None, **more):
    """Write the pointer of the lost decision. It keeps `abandoned` and `question`."""
    decidestore.save_pointer(rec['flow'], rec['id'], {
        **decidelaunch.pointer(rec['flow'], rec['id']), 'state': state, 'event': rec['event'],
        'subject': rec['subject'], 'story': rec['story'], 'ref': ref, 'problem': why,
        'stopped': rec['stopped'], 'time': common.now(), **more})


def end(rec, state, why, session=None):
    """End the recovery with no new decision: the problem first, then the pointer. So a kill between
    the two writes the same problem again, which adds no note. A stop answer of the user counts at
    each end `unrecovered`: its question is the driver question of the view."""
    qid = stop_answer(rec) if state == UNRECOVERED else None
    kept = {'question': qid} if qid else {}
    decidetries.lost(rec, state, why, session)
    put(rec, state, why, **kept)
    return with_question(view(rec, state, why), kept)


def adopted(flow, ref):
    """The record of the newest decision that replaced the decision ref: a kill can come between its
    first save and the pointer. None for no such decision."""
    root, found = decidestore.decisions_dir(flow), []
    for folder in root.iterdir() if root.is_dir() else ():
        if decidebudget.FOLDER_RE.fullmatch(folder.name):
            rec = decidestore.read_safe(flow, folder.name)[0]
            if rec and rec.get('recovery') == ref:
                found.append(rec)
    return max(found, key=lambda rec: int(rec['id'][1:]), default=None)


def finished(rec):
    """True when the newest model of the decision finished its work: its result says `fixed`, or its
    session is `done` and the result is lost. A model that was stopped (`end_models`) or that failed
    can leave a half edit."""
    flow, did = rec['flow'], rec['id']
    result = decidejob.read_result(decidestore.result_file(flow, did))[0]
    if result:
        return result['outcome'] == 'fixed'
    models = decidebudget.model_sessions(flow, did)
    return bool(models) and sessionstop.state_of(models[-1]['session']).get('status') == 'done'


def add_source(rec, data, source):
    """Fill rec with the event, the subject, the event text (None: no source) and the facts of the
    start: from `job.md`, else from the pointer data and the caller."""
    job = decidestore.read_job(rec['flow'], rec['id'])
    found = job or source and source() or {}
    rec.update(event=found.get('event') or data.get('event'),
               subject=found.get('subject') or data.get('subject') or {}, text=found.get('text'),
               at_start=(job or {}).get('state') or {}, stopped=list(data.get('stopped') or ()))
    rec['file_sha'] = rec['at_start'].get('plan')
    rec['folder'] = decidecommand.folder_of(rec['flow'], rec['subject'])


def end_models(rec):
    """True when no old model of the decision runs or can start. The pointer names each one that this
    stops, before the stop. The pointer is PENDING now, so `AP resume` starts no other one."""
    flow, did = rec['flow'], rec['id']
    found = [s['session'] for s in decidebudget.model_sessions(flow, did)]
    live = [sid for sid in dict.fromkeys(map(guard.newest, found))
            if sessionstop.may_hold(sessionstop.state_of(sid))]
    if not set(live) <= set(rec['stopped']):
        rec['stopped'] = list(dict.fromkeys([*rec['stopped'], *live]))
        put(rec, PENDING)
    try:
        for sid in live:
            if sessionstop.stop(sid, f"the record of decision {rec['ref']} is lost") \
                    == sessionstop.REGISTERING:
                return False
        for sid in found:  # a resume that read no pointer yet ends here: it holds this lock
            with control.no_resume(sid) as free:
                if not free:
                    return False
    except sessionstop.FAILED:
        return False
    return {s['session'] for s in decidebudget.model_sessions(flow, did)} <= {*found, *live}


def left_grant(rec):
    """The accepted retry of the lost decision (`fixtries`) with the starts that it did not use, or {}:
    the new decision of the recovery goes on with it."""
    flow, did = rec['flow'], rec['id']
    grant, used = decidebudget.kept_grant(flow, did), decidebudget.kept_starts(flow, did, {})[1]
    return grant and dict(grant, starts=max(0, (grant.get('starts') or 0) - used))


def answer_waits(rec):
    """True when the prompt of the event has an answer in the inbox, or it changes now: no model may
    answer it a second time. False for an event with no prompt."""
    if rec['event'] not in decidecheck.PROMPT_EVENTS:
        return False
    sdir = conductanswer.session_folder(rec['subject']['session'])
    try:
        with answer_lock(sdir, wait=conductanswer.LOCK_WAIT_S):
            st = common.read_json(sdir / 'state.json', {}) or {}
            waiting = st.get('waiting') or {}
            return sessions.prompt_unknown(st) \
                or str(waiting.get('id')) != str(rec['subject']['prompt']) \
                or conductanswer.prompt_state(sdir, waiting)[0] != 'open'
    except common.LockTimeout:
        return True


def recover(rec, abandon, source, start):
    """One pass of the recovery of a decision with no record (the second diagram above): its view, or
    None when `decide.advance` must look again. abandon: nobody needs the result. source: see the
    top. start: `decide.start`."""
    flow, did, ref = rec['flow'], rec['id'], rec['ref']
    with decidestore.record_lock(flow, did):
        data = decidelaunch.pointer(flow, did)
        if data.get('state') in (REPLACED, CLOSED, UNRECOVERED):
            return None  # another process ended it
        add_source(rec, data, source)
        new = adopted(flow, ref)
        # before each check: it can have used the last start of the story. One with no start used none:
        # each check comes first, and `start` takes it again
        if new and (new['starts'] or new['state'] != 'starting'):
            return put(rec, REPLACED, ref=new['ref'])
        if data.get('state') != PENDING:
            if decidestore.read_safe(flow, did)[0]:
                return None
            put(rec, PENDING)

        def wait(part):
            """A step was not possible: `unreadable`, and the end when its tries are spent."""
            if count(rec, part=part)['state'] != 'spent':
                return view(rec, UNREADABLE, part)
            return end(rec, UNRECOVERED, WHAT[part].format(ref),
                       live_session(flow, did) if part == STOP else None)

        def delayed(part):
            return retry.check(*key_of(rec, part))['state'] == 'waiting'

        if delayed(STOP):
            return view(rec, UNREADABLE, STOP)
        if not end_models(rec):
            return wait(STOP)
        if decidestore.read_safe(flow, did)[0]:  # before the cancel: its question can still count
            return put(rec, OLD)
        if not decideask.drop_lost(rec, 'the record of its decision is lost'):
            return wait(STOP)
        if abandon:
            return end(rec, CLOSED, NOT_NEEDED)
        if stop_answer(rec):
            return end(rec, UNRECOVERED, USER_STOP)
        if not rec['event']:
            return end(rec, UNRECOVERED, NO_SOURCE)
        if delayed(LOOKUP):
            return view(rec, UNREADABLE, LOOKUP)
        rec['finished'] = finished(rec)
        real = decidecheck.over(rec)
        if real == decidecheck.LOOKUP:
            return wait(LOOKUP)
        if real == decidecheck.DONE:
            return end(rec, CLOSED, WORK_DONE)
        if real == decidecheck.GONE:
            return end(rec, UNRECOVERED, NO_SOURCE)
        if answer_waits(rec):
            return view(rec, UNREADABLE, 'answer')
        if rec['text'] is None:
            return end(rec, UNRECOVERED, NO_SOURCE)
        grant = left_grant(rec)
        if not grant.get('starts') and not decidebudget.starts_left(flow, rec['story']):
            return end(rec, UNRECOVERED, NO_START)
        if decidestore.read_safe(flow, did)[0]:
            return put(rec, OLD)
        new = start(flow, rec['event'], rec['text'], rec['subject'], recovery=ref,
                    grant=grant or None,
                    findings=decidejob.read_findings(rec['event'], rec['subject'], rec['text']))
        if new is None:
            return view(rec, UNREADABLE, 'quiet')
        return put(rec, REPLACED, ref=new['ref'])

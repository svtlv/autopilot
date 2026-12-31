"""The questions of a decision of the decision model (Story 10): the one driver question of a decision
that gave up, the end of the questions that nobody reads any more, and the questions that a resume
asks again.

    gave-up ──► ask ──► drop_questions: cancel the open questions of its model
                          │ the queue took it
                          ├─ it replaced a lost decision (`recovery`) ──► no question: the end of the
                          │                         recovery (`recovery_end`) with its problem record
                          └─ else ──► one driver question (none for the cases of `ask`)
                                        ▼
                                     state `settled`

Note: the question has fixed text with ids only, never model or repository text. While the queue keeps
a model question, the state stays `asking`, and the next `decide.advance` tries again.

`drop_lost` ends the questions of a decision whose record is lost (`decidelost`): it needs the ref only.
`add_lost` adds the driver question of a decision whose recovery gave no result, for a caller with no
story to block (`decidelost.ask`).

The recommended option (`option`) of the driver question:

    the story is a story of `steps`      `Stop the story`: a timer blocks that story only
    no other story can go on, and a      `Try the decision again`: a timer takes it one time for each
    decision start is left               event and subject (`used`). After that, no question comes,
                                         and the caller ends that part (`conductgiveup`)
    no other story, and no start left    none: the reason says what no reply does
                                         (`decidebudget.no_option`), and `askdeadline` ends it

Note: a question that recommends a new try, or nothing, also takes a free reply.

`reask` (`flow resume`) asks again each question of a decision whose answer counts no more
(`conductrec.superseded`), when the conductor still follows the decision (`followed`):

    settled gave-up   its driver question           a new one, `driver_question` of the record
    settled asked     the question of its model     the same one from `decision-<ref>`, `qid` of the
                                                    record
    lost, the end     the question of its pointer   a new one, `question` of the pointer
    `unrecovered`

A prompt decision gets none: the resumed session asks a new prompt, and that one gets a new
decision. Also a story of `steps` gets none for a lost decision: the conductor blocks it.

Layer: it imports `conductrec`, `decidebudget`, `decidecheck`, `decidejob`, `decidelaunch`,
`decidestore`, `decidetries`, `epicstory`, `flows`, `questions` and `simplestory`. `decide` and
`decidelost` import it.
"""
from pathlib import Path

from . import (
    conductrec, decidebudget, decidecheck, decidejob, decidelaunch, decidestore, decidetries,
    epicstory, flows, qcontext, questions, simplestory)

DRIVER = 'driver'               # the sender of the driver question
QUESTION_KEY = decidejob.QUESTION_KEY  # its decision key: a critical question
OPTIONS = ['Stop the story', 'Try the decision again']
STOP, AGAIN = 1, 2              # their numbers, for the recommendation
FAILED = (questions.QuestionError, flows.FlowError, OSError)  # the queue did not take a cancel


def flow_quiet(flow):
    """True when the flow starts no model now: held by the owner, or done (or gone)."""
    info = flows.load_flow(flow)
    return info is None or info.get('state') in flows.QUIET_STATES


def flow_held(flow):
    """True while the owner holds the flow: stopping, stopped, pausing or paused. A decision then
    stays open: the resume goes on with it."""
    return (flows.load_flow(flow) or {}).get('state') in flows.HELD_STATES


def drop_questions(rec, why):
    """Cancel the open questions that the model of this decision added (`--from decision-<ref>`):
    no worker reads their answers. A retry asks again; a decision that gave up has the driver
    question. False when the queue did not take the cancel."""
    try:
        questions.cancel(rec['flow'], why, sender=f"decision-{rec['ref']}")
    except FAILED as exc:
        decidestore.log(rec, kind='note', by='autopilot',
                        text=f"the model questions of decision {rec['ref']} stay open",
                        reason=type(exc).__name__)
        return False
    return True


def questions_of(rec):
    """The questions of a decision whose record is lost: the ones of its model and its driver
    question. Only the text of that one names the decision."""
    named = f"decision {rec['ref']} ("  # as `question_text` has it: `d1` is no `d12`
    return [q for q in flows.flow_questions(rec['flow']) if q.get('from') == f"decision-{rec['ref']}"
            or q.get('from') == DRIVER and named in (q.get('question') or '')]


def drop_lost(rec, why):
    """`drop_questions`, and the same for the driver question of a decision whose record is lost.
    False when the queue did not take a cancel."""
    if not drop_questions(rec, why):
        return False
    try:
        for q in questions_of(rec):
            if flows.unanswered(q):
                questions.cancel(rec['flow'], why, qid=q['qid'])
    except FAILED:
        return False
    return True


def event_words(rec):
    sid = rec.get('story')  # the ref names the flow, so the virtual story needs no name
    story = epicstory.words(sid) if sid and sid != simplestory.SIMPLE_ID else ''
    return f"decision {rec['ref']} (event {rec.get('event') or 'unknown'}{story})"


def question_text(rec):
    """The fixed text of the driver question: the ids only, never model or repository text."""
    return (f'The decision model found no answer for {event_words(rec)}. '
            'Stop the story, or try the decision again?')


def lost_text(rec):
    """The fixed text of the driver question of a decision whose recovery gave no result."""
    return (f'The record of {event_words(rec)} is lost, and its recovery gave no result. '
            'Stop the story, or try the decision again?')


def asked_before(rec, text):
    """The qid of the driver question with this text in the queue, or None. A superseded question
    (`flow resume`) is none."""
    old = conductrec.superseded(rec['flow'])
    for q in flows.flow_questions(rec['flow']):
        if q.get('from') == DRIVER and q.get('question') == text and q['qid'] not in old:
            return q['qid']
    return None


def recovery_end(rec):
    """The end of a decision that replaced a lost one (`recovery`) and gave up: CLOSED when nobody
    needs its result, else UNRECOVERED. None for each other decision, and for a fix whose checks need
    the user or have no result yet, or whose commit is there with no result (`COMMITTED`): its caller
    goes on as for each other decision."""
    if not rec.get('recovery') or rec.get('outcome') != 'gave-up' \
            or rec.get('problem') in (*decidecheck.NEEDS_USER, *decidecheck.NOT_FINAL,
                                      decidecheck.COMMITTED):
        return None
    return decidelaunch.CLOSED if rec.get('abandoned') else decidelaunch.UNRECOVERED


def ask(rec):
    """Cancel the open questions of the model, add the one driver question of a decision that
    gave up (none for a `review-choice` with no start left, and none for a decision that replaced a
    lost one: `recovery_end`), then settle it. While the queue keeps a model question, or the owner
    holds the flow, the state stays `asking` and a later pass tries again."""
    if not drop_questions(rec, 'the decision model gave up'):
        return None
    qid, end = None, recovery_end(rec)
    if not end and not rec.get('abandoned') and flow_held(rec['flow']):
        return None  # the question comes after the resume: a held flow takes none
    if end:  # the problem names the lost decision and its story: its caller knows that id only
        flow, did = decidestore.parse_ref(rec['recovery'])
        story = decidebudget.kept_starts(flow, did, flows.load_flow(flow) or {})[0]
        decidetries.lost(dict(rec, id=did, story=story), end,
                         f"the new decision {rec['ref']} gave no result: {rec.get('problem')}")
    else:
        qid = asked_before(rec, question_text(rec)) or add(rec)
    rec.update(driver_question=qid, state='settled')
    decidestore.save(rec)
    if qid:
        log_asked(rec, qid, 'the decision gave up')
    return None


def log_asked(rec, qid, why):
    decidestore.log(rec, kind='note', by='autopilot', reason=why,
                    text=f"asked the driver question {qid} for decision {rec['ref']}")


def option(rec):
    """The number of the recommended option of the driver question of the decision, or None (the
    table at the top)."""
    if decidebudget.timed(rec):
        return STOP
    story = decidebudget.story_of(rec, flows.load_flow(rec['flow']) or {})
    return AGAIN if decidebudget.starts_left(rec['flow'], story) else None


def used(rec):
    """True when a timer took `Try the decision again` before for the event and the subject of the
    decision, and no other story can go on: the driver asks no second question."""
    if decidebudget.timed(rec):
        return False
    story = decidebudget.story_of(rec, flows.load_flow(rec['flow']) or {})
    return conductrec.is_taken(conductrec.read(rec['flow']), story,
                               conductrec.decision_key(rec.get('event'), rec.get('subject')))


def add(rec):
    """The qid of a new driver question of the decision, or None when it gets none."""
    if rec.get('abandoned') or decidejob.draft_review(rec['event'], rec['subject']) \
            or rec.get('problem') in decidecheck.NO_QUESTION or used(rec) \
            or rec['event'] == 'review-choice' and not decidebudget.has_start(rec) \
            or flow_quiet(rec['flow']):  # right before: questions.add reopens
        return None
    number = option(rec)
    return put(rec, question_text(rec), 'the decision model did not settle the event; the flow '
               'decision log has the reason'
               + (f'. {decidebudget.BLOCKS_ONLY}' if number == STOP else ''), number)


def lost_rec(flow, did, data):
    """What the pointer data keeps of the lost decision."""
    return {'id': did, 'ref': decidestore.ref_of(flow, did), 'flow': flow,
            'event': data.get('event'), 'subject': data.get('subject') or {},
            'story': data.get('story')}


def add_lost(rec, session=None):
    """The qid of the driver question of the lost decision rec (its flow, ref, event and story), or
    None: the flow is quiet, the queue did not take it, or it is `used`. A kill can come before the
    caller keeps the qid, so the text finds the question again. session: an old model that still
    runs."""
    text = lost_text(rec)
    qid = asked_before(rec, text)
    if qid or used(rec) or flow_quiet(rec['flow']):  # right before: questions.add reopens
        return qid
    qid = put(rec, text, 'the flow decision log has the reason' + (
        f'. An old model of it still runs. To end it, run AP stop {session}' if session else ''),
              option(rec), lost=True)
    if qid:
        log_asked(rec, qid, 'the recovery of its record gave no result')
    return qid


def put(rec, text, reason, number, lost=False):
    """Add one driver question of the decision to the queue; its qid, or None for an error. number: its
    recommended option (`option`). Only a question that recommends the stop answer takes no free
    text. lost: rec is what the pointer keeps of a lost decision."""
    reason = reason if number else decidebudget.no_option(reason)
    try:
        return questions.add(rec['flow'], DRIVER, text, reason, QUESTION_KEY, options=OPTIONS,
                             kind='choice' if number == STOP else 'question', recommend=number,
                             context=qcontext.of_decision(rec, OPTIONS, number, lost))['qid']
    except (questions.QuestionError, flows.FlowError) as exc:
        decidestore.log(rec, kind='note', by='autopilot',
                        text=f"no driver question for decision {rec['ref']}",
                        reason=type(exc).__name__)
        return None


# the questions that a resume asks again --------------------------------------------------------

def followed(info, rec):
    """The refs of the decisions that the conductor follows in the record rec, for each story that did
    not end (info: flow.json): the newest one of each cycle. A prompt decision is none of them: the
    resumed session asks a new prompt, and that prompt gets a new decision."""
    check = rec.get('check') or {}
    refs = [check.get('decision')] if check.get('verdict') != 'ready' else []
    steps = info.get('steps') or {}

    def ended(sid):
        step = steps.get(sid) or {}
        return not epicstory.is_epic(sid) and (
            conductrec.story(rec, sid)['stage'] == 'ended' or step.get('state') in ('done', 'failed')
            or step.get('state') == 'blocked' and not step.get('conflicts'))

    for sid in rec.get('stories') or {}:
        if ended(sid):
            continue
        story = conductrec.story(rec, sid)
        if story['stage'] == 'run':
            refs += ((story['failed'].get(story['run_session']) or {}).get('refs') or [])[-1:]
        for entry in story['fix'].values():
            newest = (entry.get('refs') or [None])[-1]
            if not (entry.get('exhausted') or entry.get('grant') or entry.get('taken') == newest):
                refs.append(newest)
        refs.append((story['revise'] or {}).get('ref'))
    for sid in rec.get('changes') or {}:
        if ended(sid):
            continue
        change = conductrec.change(rec, sid)
        refs += [change['refs'].get(cid) for cid in change['batch'] if cid not in change['done']]
    return [ref for ref in dict.fromkeys(refs) if ref]


def reask(flow):
    """`flow resume`: ask again each question of a followed decision whose answer counts no more (the
    table at the top), with a new id. It runs while the flow is held, so it adds each question with no
    quiet check. A rerun finds the new question and adds no second one. The new ids."""
    old, rec = conductrec.superseded(flow), conductrec.read(flow)
    if not old or rec is None:
        return []
    info = flows.load_flow(flow) or {}
    found = (reask_one(ref, old) for ref in followed(info, rec))
    return [qid for qid in found if qid]


def reask_one(ref, old):
    """The new question of the decision ref, or None when it needs none. old: the superseded ids."""
    flow, did = decidestore.parse_ref(ref)
    with decidestore.record_lock(flow, did):
        data = decidelaunch.pointer(flow, did)
        if data.get('question') in old:
            return reask_lost(flow, did, data)
        if data.get('state') != decidelaunch.REPLACED:
            rec = None if decidelaunch.inactive(flow, did) else decidestore.read_safe(flow, did)[0]
            return reask_record(rec, old) if rec and rec.get('state') == 'settled' else None
    return reask_one(data['ref'], old)  # with no lock of the lost one held


def reask_lost(flow, did, data):
    """The new driver question of the lost decision did (data: its pointer), for a part that no other
    story can replace. A story of `steps` gets none: the conductor blocks it."""
    rec = lost_rec(flow, did, data)
    if str(rec['story']) in ((flows.load_flow(flow) or {}).get('steps') or {}):
        return None
    qid = asked_before(rec, lost_text(rec))
    if not qid:
        if used(rec):
            return None
        qid = put(rec, lost_text(rec), 'the flow decision log has the reason', option(rec),
                  lost=True)
        if not qid:
            return None
        log_asked(rec, qid, 'the flow is resumed')
    decidestore.save_pointer(flow, did, {**data, 'question': qid})
    return qid


def reask_record(rec, old):
    """The new question of a settled decision with a record: see `reask`."""
    if rec['event'] in decidecheck.PROMPT_EVENTS or rec.get('abandoned'):
        return None
    outcome = rec.get('outcome')
    if outcome == 'asked' and rec.get('qid') in old:
        return reask_model(rec, old)
    if outcome != 'gave-up' or rec.get('driver_question') not in old or recovery_end(rec):
        return None
    qid = asked_before(rec, question_text(rec))
    if not qid:
        if used(rec):
            return None
        number = option(rec)
        qid = put(rec, question_text(rec), 'the decision model did not settle the event; the flow '
                  'decision log has the reason'
                  + (f'. {decidebudget.BLOCKS_ONLY}' if number == STOP else ''), number)
        if not qid:
            return None
        log_asked(rec, qid, 'the flow is resumed')
    rec['driver_question'] = qid
    decidestore.save(rec)
    return qid


def ask_again(rec):
    """The question of a result that is read only now, after a stop cancelled it and `flow resume`
    went on: the same question with a new id (`reask_model`)."""
    old = conductrec.superseded(rec['flow'])
    if rec.get('qid') in old and not rec.get('abandoned'):
        reask_model(rec, old)


def reask_model(rec, old):
    """The question of the model again: the same text and options, from the same sender, with a new
    id, which becomes `qid` of the decision. A question of a session prompt gets none."""
    flow, sender = rec['flow'], f"decision-{rec['ref']}"
    queue = flows.flow_questions(flow)
    q = next((q for q in queue if q['qid'] == rec['qid']), None)
    if q is None or q.get('session') or q.get('design_review'):
        return None
    qid = next((n['qid'] for n in queue if n['qid'] not in old and n.get('from') == sender
                and n.get('question') == q['question']), None)
    if not qid:
        advice = q.get('recommend') or {}
        number = advice.get('choice')
        text = None if number else advice.get('text')
        details = q.get('details_file')
        try:
            qid = questions.add(
                flow, sender, q['question'], q['reason'], q['decision'],
                options=q.get('options') or None, kind=q['kind'], recommend=number,
                recommend_text=text, context=q.get('context'),
                details_file=details if details and Path(details).is_file() else None)['qid']
        except (questions.QuestionError, flows.FlowError) as exc:
            decidestore.log(rec, kind='note', by='autopilot', reason=type(exc).__name__,
                            text=f"no new question for decision {rec['ref']}")
            return None
        log_asked(rec, qid, 'the flow is resumed')
    rec['qid'] = qid
    decidestore.save(rec)
    return qid

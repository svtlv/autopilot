"""The questions of a decision of the decision model (Story 10): the one driver question of a decision
that gave up, and the end of the questions that nobody reads any more.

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

Layer: it imports `decidebudget`, `decidecheck`, `decidejob`, `decidelaunch`, `decidestore`,
`decidetries`, `epicstory`, `flows`, `questions` and `simplestory`. `decide` and `decidelost` import it.
"""
from . import (
    decidebudget, decidecheck, decidejob, decidelaunch, decidestore, decidetries, epicstory, flows,
    questions, simplestory)

DRIVER = 'driver'               # the sender of the driver question
QUESTION_KEY = decidejob.QUESTION_KEY  # its decision key: a critical question
OPTIONS = ['Stop the story', 'Try the decision again']
FAILED = (questions.QuestionError, flows.FlowError, OSError)  # the queue did not take a cancel


def flow_quiet(flow):
    """True when the flow starts no model now: stopping, stopped or done (or gone)."""
    info = flows.load_flow(flow)
    return info is None or info.get('state') in flows.QUIET_STATES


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


def drop_lost(rec, why):
    """`drop_questions`, and the same for the driver question of a decision whose record is lost: only
    the text of that question names the decision. False when the queue did not take a cancel."""
    if not drop_questions(rec, why):
        return False
    named = f"decision {rec['ref']} ("  # as `question_text` has it: `d1` is no `d12`
    try:
        for q in flows.flow_questions(rec['flow']):
            if q.get('from') == DRIVER and named in (q.get('question') or '') \
                    and flows.unanswered(q):
                questions.cancel(rec['flow'], why, qid=q['qid'])
    except FAILED:
        return False
    return True


def question_text(rec):
    """The fixed text of the driver question: the ids only, never model or repository text."""
    sid = rec.get('story')  # the ref names the flow, so the virtual story needs no name
    story = epicstory.words(sid) if sid and sid != simplestory.SIMPLE_ID else ''
    return (f"The decision model found no answer for decision {rec['ref']} "
            f"(event {rec['event']}{story}). Stop the story, or try the decision again?")


def asked_before(rec):
    """The qid of the driver question of this decision in the queue, or None."""
    text = question_text(rec)
    for q in flows.flow_questions(rec['flow']):
        if q.get('from') == DRIVER and q.get('question') == text:
            return q['qid']
    return None


def recovery_end(rec):
    """The end of a decision that replaced a lost one (`recovery`) and gave up: CLOSED when nobody
    needs its result, else UNRECOVERED. None for each other decision, and for a fix whose checks need
    the user or have no result yet: its caller goes on as for each other decision."""
    if not rec.get('recovery') or rec.get('outcome') != 'gave-up' \
            or rec.get('problem') in decidecheck.NEEDS_USER + decidecheck.NOT_FINAL:
        return None
    return decidelaunch.CLOSED if rec.get('abandoned') else decidelaunch.UNRECOVERED


def ask(rec):
    """Cancel the open questions of the model, add the one driver question of a decision that
    gave up (none for a `review-choice` with no start left, and none for a decision that replaced a
    lost one: `recovery_end`), then settle it. While the queue keeps a model question, the state stays
    `asking` and the next pass tries again."""
    if not drop_questions(rec, 'the decision model gave up'):
        return None
    qid, end = None, recovery_end(rec)
    if end:  # the problem names the lost decision: its caller knows that id only
        decidetries.lost(dict(rec, id=decidestore.parse_ref(rec['recovery'])[1]), end,
                         f"the new decision {rec['ref']} gave no result: {rec.get('problem')}")
    else:
        qid = asked_before(rec) or add(rec)
    rec.update(driver_question=qid, state='settled')
    decidestore.save(rec)
    if qid:
        decidestore.log(rec, kind='note', by='autopilot',
                        text=f"asked the driver question {qid} for decision {rec['ref']}",
                        reason='the decision gave up')
    return None


def add(rec):
    """The qid of a new driver question of the decision, or None when it gets none."""
    if rec.get('abandoned') or decidejob.draft_review(rec['event'], rec['subject']) \
            or rec.get('problem') in decidecheck.NO_QUESTION \
            or rec['event'] == 'review-choice' and not decidebudget.has_start(rec) \
            or flow_quiet(rec['flow']):  # right before: questions.add reopens
        return None
    timed = decidebudget.timed(rec)  # no timer when no other story can go on (Story 14)
    try:
        return questions.add(rec['flow'], DRIVER, question_text(rec),
                             'the decision model did not settle the event; the flow '
                             'decision log has the reason' + (
                                 f'. {decidebudget.BLOCKS_ONLY}' if timed else ''),
                             QUESTION_KEY, options=OPTIONS,
                             kind='choice' if timed else 'question',
                             recommend=1 if timed else None)['qid']
    except (questions.QuestionError, flows.FlowError) as exc:
        decidestore.log(rec, kind='note', by='autopilot',
                        text=f"no driver question for decision {rec['ref']}",
                        reason=type(exc).__name__)
        return None

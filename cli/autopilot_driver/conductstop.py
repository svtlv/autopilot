"""The stop of one story: a timer never stops the whole flow (Story 14).

A driver question of a story has `Stop the flow` as its recommendation. The timer takes it when no
reply comes. This module decides what a stop answer means. `stop_story` is the one stop path of the
conductor modules for an answer that stops:

    answer `by user`                        ──► `conductor.stop`: the whole flow stops
    the timer, another auto answer,         ──► a story of `steps`: `block` it. Only this story
    or a cancelled question                     ends (`blocked`), its dependents are blocked,
                                                and the other stories go on
                                        └─► the SIMPLE story, the epic story, the epic step, the
                                            design stage, a decision with no story: no other story
                                            can go on, so the question is asked again with no timer

Note: a question that can only stop the whole flow has no timer at all (`timer` gives None, and
`driver_question` then adds a question with no recommendation that takes free text). So the rule
above only reaches an old question, a cancel or a question of a story of `steps`.

A decision whose record is lost and whose recovery gave no result (`unrecovered`) has no question yet.
`unrecovered` sends it on: a story of `steps` is blocked with the words of `RECOVERY`, and each other
one gets its driver question first (`decidelost.asked`), then the path of a decision that gave up. So
`stop_story` never comes with no question for a story that no other story can replace. A stop answer
that the user gave before the end of the recovery is in the view, and it stops the flow for each story.

Rules:
- `block` stops the sessions of the story first (`conductheal.stop_old`), then writes the step
  `blocked` in `flow.json`. `flows.set_step` moves an active merge conflict to `saved_conflict` in
  the same write, so a kill never leaves a blocked step that `conductend.ended` counts as open, and
  a requeue finds the conflict again. A session that cannot be
  stopped yet leaves everything as it is: the next pass tries again. A story that already ended
  (`failed`, `done`) is no error.
- The next pass of `conductend` ends the stages of the blocked story (`mark_ended`): the open
  decision, the question and the cycles close in one write, so no later pass asks or stops it.
- The reason of the block names the question, says who ended it, and names the command that queues
  the story again (`AP design step <id> --flow <flow> --state queued`).
- `retry` reads the answer to the driver question of a decision that gave up: `Try the decision
  again`, or a free reply of the user, or (no other story can replace the story) a timer or a cancel.
- A driver question holds fixed text with ids only. Nothing goes through `wake.deliver`.

Layer: it imports `conductanswer`, `conductheal`, `conductprompt`, `conductrec`, `decidebudget`,
`decidelost`, `flows` and `simplestory`. `conductstory`, `conductfail`, `conductfix`, `fixtries`,
`conductend`, `conductepic`, `conductor`, `changerun` and `simpledecide` import it.
"""
from . import (
    conductanswer, conductheal, conductprompt, conductrec, decidebudget, decidelost, flows,
    simplestory)

BLOCKS_ONLY = decidebudget.BLOCKS_ONLY  # the last sentence of the reason of a timed question
RECOVERY = conductanswer.RECOVERY
NO_ANSWER = 'the question ended with no answer'
ENDINGS = {'auto': 'the timer took the stop answer',  # who ended it, else NO_ANSWER
           RECOVERY: 'the record of its decision is lost, and the recovery gave no result'}


def timer(flow, sid):
    """The recommendation of a driver question of story sid: 1 (the stop answer, which blocks this
    story only) for a story of `steps`; None (no timer, free text) for a story that no other story
    can replace."""
    return 1 if conductanswer.blockable(flow, sid) else None


def reason_of(flow, sid, reason):
    """The reason of a driver question of story sid: with the sentence that a timer blocks this
    story only, when the question has a timer."""
    return f'{reason}. {BLOCKS_ONLY}' if conductanswer.blockable(flow, sid) else reason


command = flows.requeue_command  # the command that queues the story again


def retry(flow, sid, q):
    """True when the answer to the driver question q of a decision of story sid that gave up asks
    for one more decision (see `conductanswer.goes_on`). A decision with no driver question (q
    None) is no retry."""
    return conductanswer.summary_of(q) == conductprompt.RETRY or conductanswer.goes_on(flow, sid, q)


def block(flow, sid, reason, by=None, cause=None):
    """Block story sid only. cause: the id of the question that blocks it, for its problem record
    (`block_cause` of the step). True when it is done, or when the story ended already; False while a
    session of the story could not be stopped (the caller goes on, and the next pass tries again)."""
    story = conductrec.story(conductrec.read(flow), sid)
    why = f'{reason}; {ENDINGS.get(by, NO_ANSWER)}, so only story {sid} is blocked'
    sessions = [*conductheal.old_plans(flow, sid, story, True), story['run_session'],
                *conductheal.old_runs(flow, sid)]
    if not all([conductheal.stop_old(flow, sid, s, why) for s in dict.fromkeys(sessions)]):
        return False
    try:
        flows.set_step(flow, sid, 'blocked', reason=f'{why}; queue it again: {command(flow, sid)}',
                       extra={'block_cause': cause})
    except flows.FlowError:  # the story ended before (failed or done): nothing to block
        return True
    conductprompt.note(flow, f'the conductor blocks story {sid} only, and the flow goes on', why)
    return True


def stop_story(conductor, sid, reason, q=None, reask=None, by=None):
    """The stop path of an answer that stops, for story sid (None: no story). reason: the stop
    reason. q: the answered or cancelled question; by: who answered, when q is not at hand.
    reask(): ask the question again with no timer (a story that no other story can replace); it
    gives None, or the result of the stop path for a quiet flow.

    The user stops the flow. Any other answer blocks the story of `steps`, or asks again. With no
    question to ask again (q or reask None), the flow stops. The result is None when the story is
    blocked, or the question is asked again; else the result of `conductor.stop`."""
    flow, by = conductor.flow, by or conductanswer.by_of(q)
    if by != 'user':
        if conductanswer.blockable(flow, sid):
            block(flow, sid, reason, by, (q or {}).get('qid'))
            return None
        if q is not None and reask is not None:
            return reask()
    return conductor.stop(reason)


def unrecovered(conductor, sid, ref, found, reason, gave_up):
    """The end `unrecovered` of the decision ref of story sid (None: no story). found: its view;
    reason: the stop reason; gave_up(view): the path of a decision that gave up, for a story that no
    other story can replace. It reads the answer to the driver question of the view. The result of
    the stop path, or None: the story is blocked, or the caller waits."""
    q = conductprompt.find_question(conductor.flow, found.get('driver_question'))
    if conductanswer.blockable(conductor.flow, sid) and not conductanswer.user_stops(q):
        return stop_story(conductor, sid, reason, by=RECOVERY)
    found = decidelost.asked(ref, found)
    return gave_up(found) if found else None


def reopen(flow, q, about=''):
    """The qid of a new driver question with the text, the options and the reason of q, and with no
    timer. The old one was answered by the timer (or cancelled) and has no user reply. None for a
    quiet flow. about: the end of the note text."""
    reason = (q.get('reason') or '').replace(f'. {BLOCKS_ONLY}', '')
    return conductprompt.driver_question(flow, q['question'], q.get('options') or [], reason,
                                         about=about, recommend=None)


def reask_story(conductor, sid, asked, q):
    """Ask the driver question of the story record again with no timer, and keep the new qid in the
    record (`asked`: the field `ask`). None, or the result for a quiet flow."""
    flow = conductor.flow
    qid = reopen(flow, q, f' of {simplestory.name_of(sid)}')
    if qid is None:
        return conductor.result('quiet', reason='the flow is quiet')
    conductrec.update_story(flow, sid, ask=dict(asked, qid=qid))
    return None

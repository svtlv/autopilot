"""The end of one story or part whose question stops it: a timer never stops the whole flow (Story 14).

This module decides what a stop answer means. `stop_story` is the one stop path of the conductor
modules for an answer that stops, and for a question that ended with no answer:

    answer `by user`                        ──► `conductor.stop`: the whole flow stops
    the timer, another auto answer,         ──► a story of `steps`: `block` it. Only this story
    or a question with no answer                ends (`blocked`), its dependents are blocked,
                                                and the other stories go on
                                        └─► the SIMPLE story, the epic story, the epic step, the
                                            design stage, a decision with no story: no other story
                                            can go on, so the flow ends `done` with the result
                                            `incomplete` (`conductgiveup`)

Note: a question of a story of `steps` recommends the stop answer, so its timer blocks that story
only (`timer`). Each other question recommends the option that goes on, or no option (the SIMPLE
story: `conductstory.recommended`). A timer takes that option one time for each subject and question
(`taken` of the record). After a new failure the driver asks no second question and ends the part.
An answer of the user clears the mark.

The question of a stopped run (`conductstory.RUN_STOPPED`) is the one exception: it has no
recommended option and no timer, and it waits for an answer.

A decision whose record is lost and whose recovery gave no result (`unrecovered`) has no question yet.
`unrecovered` sends it on: a story of `steps` is blocked with the words of `RECOVERY`, and each other
one gets its driver question first (`decidelost.asked`), then the path of a decision that gave up. A
stop answer that the user gave before the end of the recovery is in the view, and it stops the flow
for each story.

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
  the story again (`AP design step <id> --flow <flow> --state queued`). A block with its own action of
  the owner (a stopped run, a prompt with no safe answer) writes the problem of the story itself,
  before the step. `flowdone.write_story` finds it and writes no second one.
- `retry` reads the answer to the driver question of a decision that gave up: `Try the decision
  again`, or a free reply of the user. It keeps the mark of a timer.
- A driver question holds fixed text with ids only. Nothing goes through `wake.deliver`.

Layer: it imports `conductanswer`, `conductgiveup`, `conductheal`, `conductprompt`, `conductrec`,
`decidebudget`, `decidelost`, `flows` and `retry`. `conductstory`, `conductfail`, `conductfix`,
`conductend`, `conductepic`, `conductover`, `conductor`, `changerun` and `simpledecide` import it.
"""
from . import (
    conductanswer, conductgiveup, conductheal, conductprompt, conductrec, decidebudget, decidelost,
    flows)
from .retry import problem as write_problem

BLOCKS_ONLY = decidebudget.BLOCKS_ONLY  # the last sentence of the reason of a timed question
RECOVERY = conductanswer.RECOVERY
NO_ANSWER = 'the question ended with no answer'
ENDINGS = {'auto': 'the timer took the stop answer',  # who ended it, else NO_ANSWER
           RECOVERY: 'the record of its decision is lost, and the recovery gave no result'}


def timer(flow, sid):
    """The recommendation of a driver question of story sid: 1 (the stop answer, which blocks this
    story only) for a story of `steps`; None for a story that no other story can replace: its caller
    knows the option that goes on."""
    return 1 if conductanswer.blockable(flow, sid) else None


def reason_of(flow, sid, reason):
    """The reason of a driver question of story sid: with the sentence that a timer blocks this
    story only, when the question has a timer."""
    return f'{reason}. {BLOCKS_ONLY}' if conductanswer.blockable(flow, sid) else reason


command = flows.requeue_command  # the command that queues the story again


def retry(flow, sid, q, view):
    """True when the answer to the driver question q of the decision of story sid that gave up (its
    view) asks for one more decision: `Try the decision again`, or a free reply of the user. The
    record then keeps that a timer took it, before the new decision starts. A decision with no driver
    question (q None) is no retry."""
    if conductanswer.summary_of(q) != conductprompt.RETRY and not conductanswer.goes_on(q):
        return False
    conductrec.note_answer(flow, sid, conductrec.decision_key(view.get('event'),
                                                              view.get('subject')),
                           conductanswer.by_of(q))
    return True


def block(flow, sid, reason, by=None, cause=None, action=None):
    """Block story sid only. cause: the id of the question that blocks it, for its problem record
    (`block_cause` of the step). action: the action of the owner, when it is more than the requeue. True
    when it is done, or when the story ended already; False while a session of the story could not be
    stopped (the caller goes on, and the next pass tries again)."""
    story = conductrec.story(conductrec.read(flow), sid)
    why = f'{reason}; {ENDINGS.get(by, NO_ANSWER)}, so only story {sid} is blocked'
    sessions = [*conductheal.old_plans(flow, sid, story, True), story['run_session'],
                *conductheal.old_runs(flow, sid)]
    if not all([conductheal.stop_old(flow, sid, s, why) for s in dict.fromkeys(sessions)]):
        return False
    info = flows.load_flow(flow) or {}
    if action and 'blocked' in flows.MOVES[info['steps'][str(sid)].get('state') or 'queued']:
        write_problem(flow, conductrec.STORY, str(sid), cause or 'blocked',
                      f'the story is blocked: {why}',
                      names=flows.dependents(flows.step_list(info), str(sid)), action=action,
                      skipped=f'story {sid} and the stories that wait for it')
    try:
        flows.set_step(flow, sid, 'blocked', reason=f'{why}; queue it again: {command(flow, sid)}',
                       extra={'block_cause': cause})
    except flows.FlowError:  # the story ended before (failed or done): nothing to block
        return True
    conductprompt.note(flow, f'the conductor blocks story {sid} only, and the flow goes on', why)
    return True


def stop_story(conductor, sid, reason, q=None, by=None, action=None):
    """The stop path of an answer that stops, for story sid (None: the design stage). reason: the stop
    reason. q: the question that was answered, that ended with no answer or that the decision did not
    get (None); by: who answered, when q does not say it. action: the action of the owner, when the
    subject has its own one.

    Only the user stops the flow: the result of `conductor.stop`. Else the result is None: the story of
    `steps` is blocked, or the next pass ends the flow (`conductgiveup.give_up`)."""
    flow, by = conductor.flow, by or conductanswer.by_of(q)
    if by == 'user':
        return conductor.stop(reason)
    cause = (q or {}).get('qid')
    if conductanswer.blockable(flow, sid):
        block(flow, sid, reason, by, cause, action)
        return None
    return conductgiveup.give_up(conductor, sid, f'{reason}; {ENDINGS.get(by, NO_ANSWER)}', cause,
                                 action)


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

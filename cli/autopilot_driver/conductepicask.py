"""The questions of the epic step (`conductepic`), and the close of the flow at its gate.

    ask_epic ──► a timer took the option of this question before? ── yes ──► `give_up`, no question
         │ no
         ▼
    one driver question, its id in the record field `epic.ask`
         │
    wait_epic ──► `Try again`, or a free reply ──────► new tries and new cycles, the gate goes on
              ├─► `Finish with no pull request` ─────► `flowend.close`
              ├─► `Stop the flow` of the owner ──────► the stop path: no request opens
              └─► no answer ─────────────────────────► `give_up`: `flowend.end` in the next pass

Note: `give_up` writes only the record field `given_up`. So a kill after it changes nothing.

Rules:
- The questions are in the record field `epic` (`conductrec` has its fields). `conductasks.EPIC_ASKS`
  has their options and the option that each one recommends. `epic-user` recommends none: no option lets
  the flow go on with no owner.
- A timer takes the recommended option one time for each question (`taken` of the record). When the
  same thing fails again, the epic step has no result.
- A reply that is no option counts as `Try again`. It renews the tries and the cycles, and an answer of
  the owner also starts the wait of the head again.
- `closed` ends the flow at the `ready` of the gate. A live session holds it, with one note and no
  question. `read_proof` reads the proof of the request before that end.
- `read_merged` reads a merged request for the gate under the retry rule.
- The texts hold ids and fixed words only. None uses `wake.deliver`.

Layer: it imports `common`, `conductanswer`, `conductasks`, `conductci`, `conductend`, `conductfix`,
`conductgiveup`, `conductprompt`, `conductpush`, `conductrec`, `conductstop`, `epicdirty`,
`epicready`, `epicstory`, `flowdone`, `flowend`, `flows`, `mergedrequest`, `publishretry` and
`retry`. `conductepic`, `conductepicend` and `conductepicpush` import it.
"""
from . import (
    common, conductanswer, conductci, conductend, conductfix, conductgiveup, conductprompt,
    conductpush, conductrec, conductstop, epicdirty, epicready, epicstory, flowdone, flowend, flows,
    mergedrequest, publishretry, retry)
from .conductasks import (
    CI, EPIC_ASKS, EPIC_USER, FINISH, MERGE, MERGED_PARTS, MERGED_REASON, TRY_AGAIN, UNPROVED,
    UNPROVED_REASON, epic_text)

EPIC = epicstory.EPIC_ID
FINISHED = f'the answer to the question of the epic is `{FINISH}`'
CAN_MERGE = 'the final pull request can merge'

note = conductprompt.note


def epic_record(flow):
    """The record field `epic` ({pr, ask, synced, base_since, last_merge, refused}), with the first
    two fields. refused: the question of the last publish with no try left."""
    return {'pr': None, 'ask': None, **((conductrec.read(flow) or {}).get('epic') or {})}


def save_epic(flow, **fields):
    """Set fields of the record field `epic`."""
    with conductrec.edit(flow) as rec:
        rec.update(epic={'pr': None, 'ask': None, **(rec.get('epic') or {}), **fields},
                   state='running')


def ask_epic(conductor, why, parts=''):
    """Ask the driver question `why` of the epic step once; its id goes to the record. With no question
    when a timer took its option before: the epic step has no result. why `UNPROVED` and
    `MERGED_PARTS` ask `epic-user` with their own text; parts: the missing parts of the second one."""
    text, why = why, EPIC_USER if why in (UNPROVED, MERGED_PARTS) else why
    flow, (options, reason, recommend) = conductor.flow, EPIC_ASKS[why]
    reason = {UNPROVED: UNPROVED_REASON, MERGED_PARTS: MERGED_REASON}.get(text, reason)
    if conductrec.is_taken(conductrec.read(flow), EPIC, why):
        return conductgiveup.give_up(conductor, EPIC, f'{reason}; {conductgiveup.AGAIN}', why)
    with flows.edit_flow(flow) as info:
        # an active flow with its request counts as finished: nothing would wake the chat for the
        # question, and no watchdog would start a lost conductor that waits for the answer
        if info.get('state') not in flows.QUIET_STATES and flowdone.flow_finished(info):
            info['reopened'] = common.now()
    qid = conductprompt.driver_question(flow, epic_text(text, flow, parts), options, reason,
                                        about=' of the epic', recommend=recommend)
    if qid is None:
        return conductor.result('quiet', reason='the flow is quiet')
    save_epic(flow, ask={'qid': qid, 'why': why})
    return None


def wait_epic(conductor, asked):
    """Act on the answer to the question of the epic step. Each answer that is no option here runs
    the stop path. `Try again` of a fix limit or of `epic-user` first renews the cycles and starts the
    wait of the head again. It clears the question after that, so a kill between the two repeats the
    reset. The next attempt of a fix limit gets the answer as its grant (`fixtries`)."""
    flow, qid = conductor.flow, asked.get('qid')
    q = conductprompt.find_question(flow, qid)
    if q is not None and flows.unanswered(q):
        return None
    answer = conductprompt.chosen(q)
    if answer == FINISH:
        return flowend.close(flow, FINISHED) or None  # the answer stays: each pass tries it again
    if conductanswer.free_text(q, answer):  # a free reply counts as `Try again`
        answer = TRY_AGAIN
    if answer != TRY_AGAIN:  # only the user stops the flow; else it ends with no result
        return conductstop.stop_story(
            conductor, EPIC, f"the driver question {qid}: {answer or 'no answer'}", q)
    conductrec.note_answer(flow, EPIC, asked.get('why'), conductanswer.by_of(q))
    info = flows.load_flow(flow)
    why, head = asked.get('why'), epicstory.head_of(info)
    for cause in (publishretry.epic_cause(info), publishretry.sync_cause(info),
                  publishretry.proof_cause(head)):
        retry.renew(flow, publishretry.STEP, EPIC, cause)  # before the clear
    epicdirty.renew(flow, info)
    if why in (CI, MERGE, EPIC_USER):
        for event in (why,) if why != EPIC_USER else (MERGE, CI):
            conductfix.renew(flow, EPIC, event, q if why == event else None)
        conductci.reset(flow, EPIC, head, owner=conductanswer.by_of(q) == 'user')
    save_epic(flow, ask=None, base_since=head)
    note(flow, f'the answer to the driver question {qid} of the epic: {answer}',
         'the conductor goes on', question=qid)
    return None


def read_proof(flow, info, pr, head):
    """The last proof read of the request before the end (`epicready.prove`), as one try of the retry
    rule (`publishretry.attempt`): a failed read and an older head wait for the delay of a new try."""
    def call():
        kind, found = epicready.prove(info, pr, head)
        return (found, None) if kind == epicready.READY else (None, found)

    return publishretry.attempt(
        flow, EPIC, publishretry.proof_cause(head), call,
        lambda problem: conductpush.offline(flow, 'publish', problem), 'the end of the flow',
        own_only=True, what=None)


def read_merged(flow):
    """`mergedrequest.take` as one try of the retry rule of the base sync: `base` does not read the
    request while a fix cycle is due."""
    info = flows.load_flow(flow) or {}
    return publishretry.attempt(
        flow, EPIC, publishretry.sync_cause(info), lambda: mergedrequest.take(flow),
        lambda problem: conductpush.offline(flow, 'publish', problem), 'the end of the flow',
        own_only=True, **publishretry.epic_words(info, 'the read of the request of {} did not end'))


def closed(conductor, info, saved):
    """The final request can merge: True when the flow is `done` now, else None. The problems of the
    epic step are over (`flowend.close`), and its open question goes. saved: the record field
    `epic`."""
    flow, pr = conductor.flow, epicstory.pr_of(info)
    if saved.get('pr') != pr:
        save_epic(flow, pr=pr)
    if not flowend.close(flow, CAN_MERGE, over=(EPIC, flowend.DESIGN)):
        return wait_epic(conductor, saved['ask']) if saved['ask'] else None
    if saved['ask']:
        conductend.drop_ask(flow, saved, 'the flow is done')
        save_epic(flow, ask=None)
    return True

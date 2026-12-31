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
- `epic-no-pr` is asked only while flow.json records no final request (`ask_epic`).
- A publish by hand can run while the timer takes `Finish with no pull request` of `epic-no-pr`. So
  this close holds the lock of the final request, as each publish does (`prhost.final_request`), and
  it does not run when flow.json records a final request (whatever its time: an older driver asked
  with one), or a publish after the last try of the conductor did not end: a kill, an interrupt, an
  error after its create or a create with no answer (`stopped_since`). A journal that cannot be read,
  or has no valid time, holds it too. An answer of the user counts all the same.
- `closed` ends the flow at the `ready` of the gate. A live session holds it, with one note and no
  question. `read_proof` reads the proof of the request before that end.
- `read_merged` reads a merged request for the gate under the retry rule.
- The texts hold ids and fixed words only. None uses `wake.deliver`.

Layer: it imports `common`, `conductanswer`, `conductasks`, `conductci`, `conductend`, `conductfix`,
`conductgiveup`, `conductprompt`, `conductpush`, `conductrec`, `conductstop`, `epicdirty`,
`epicready`, `epicstory`, `flowdone`, `flowend`, `flows`, `journal`, `mergedrequest`, `prhost`,
`publishretry` and `retry`. `conductepic`, `conductepicend` and `conductepicpush` import it.
"""
from . import (
    common, conductanswer, conductasks, conductci, conductend, conductfix, conductgiveup, conductprompt,
    conductpush, conductrec, conductstop, epicdirty, epicready, epicstory, flowdone, flowend, flows,
    journal, mergedrequest, prhost, publishretry, retry)
from .conductasks import (
    CI, EPIC_ASKS, EPIC_NO_PR, EPIC_PUBLISH, EPIC_USER, FINISH, MERGE, MERGED_PARTS, MERGED_REASON,
    TRY_AGAIN, UNPROVED, UNPROVED_REASON, epic_text)

EPIC = epicstory.EPIC_ID
FINISHED = f'the answer to the question of the epic is `{FINISH}`'
CAN_MERGE = 'the final pull request can merge'

note = conductprompt.note


def epic_record(flow):
    """The record field `epic` ({pr, ask, synced, base_since, last_merge, refused, tried}), with the
    first two fields. refused: the question of the last publish with no try left; tried: the start
    of that publish; error: its problem, for the context of this question."""
    return {'pr': None, 'ask': None, **((conductrec.read(flow) or {}).get('epic') or {})}


def save_epic(flow, **fields):
    """Set fields of the record field `epic`."""
    with conductrec.edit(flow) as rec:
        rec.update(epic={'pr': None, 'ask': None, **(rec.get('epic') or {}), **fields},
                   state='running')


def ask_epic(conductor, why, parts='', error=None):
    """Ask the driver question `why` of the epic step once; its id goes to the record. With no question
    when a timer took its option before: the epic step has no result. why `UNPROVED` and
    `MERGED_PARTS` ask `epic-user` with their own text; parts: the missing parts of the second one.
    error: the error text for its context; None: the failed checks.
    `EPIC_NO_PR` becomes `EPIC_PUBLISH` when flow.json records a final request: it can be open, and
    the timer of `epic-no-pr` would finish the flow with no last look at it."""
    if why == EPIC_NO_PR and epicstory.pr_of(flows.load_flow(conductor.flow)):
        why = EPIC_PUBLISH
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
                                        about=' of the epic', recommend=recommend, why=text, sid=EPIC,
                                        error=error or conductasks.cause_of(why, flow, EPIC))
    if qid is None:
        return conductor.result('quiet', reason='the flow is quiet')
    save_epic(flow, ask={'qid': qid, 'why': why})
    return None


def final_lock(flow):
    """The operation lock of the final request, with no wait: LockTimeout while a publish runs."""
    return journal.op_lock(journal.ops_dir(flow=flow), prhost.FINAL_KIND, wait=0)


def stopped_since(flow, saved, q):
    """True when a publish of the final request that did not end (`journal.until_recorded`) began,
    or started a create, after the last publish of the conductor with no request began (`tried` of
    saved, the record field `epic`; with none, the time of the question q): the host can have a
    request that flow.json does not name. An older one does not count: a later publish of the
    conductor looked for its request, or it was refused and did not ask `epic-no-pr`
    (`prhost.open_pr`). True also for a journal that cannot be read or has no valid time: the next
    publish says why, or it looks the request up. The caller holds `final_lock`."""
    if not q:
        return False
    path = journal.path_of(journal.ops_dir(flow=flow), prhost.FINAL_KIND)
    record = common.read_json(path)
    data = record.get('data') if isinstance(record, dict) else None
    if not isinstance(data, dict):
        return path.exists()
    times = (record.get('started'), data.get('create_at', 0))
    if not all(isinstance(at, (int, float)) for at in times):
        return True
    return max(times) >= (saved.get('tried') or q['created'])


def stopped_publish(flow, saved, q):
    """`stopped_since` under its lock; False while a publish runs."""
    try:
        with final_lock(flow):
            return stopped_since(flow, saved, q)
    except common.LockTimeout:
        return False


def opened_by_hand(flow, info, saved):
    """The record field `epic` with no question `epic-no-pr` when flow.json records a final request,
    or a manual `design publish` did not end (`stopped_publish`): the gate goes on and finds the
    request, also one with no proof yet, and the publish gets new tries. `ask_epic` asks this
    question only with no recorded request, so a manual publish recorded it later, or an older
    driver asked with it. The timer of this question would finish the flow with no last look. An
    answer of the user stays. saved: the field now."""
    asked = saved['ask'] or {}
    if asked.get('why') != EPIC_NO_PR:
        return saved
    q = conductprompt.find_question(flow, asked.get('qid'))
    if not (epicstory.pr_of(info) or stopped_publish(flow, saved, q)):
        return saved
    conductend.drop_ask(flow, saved, 'a publish by hand ran')
    q = conductprompt.find_question(flow, asked.get('qid'))  # after it: an answer can come first
    if conductrec.by_of(q) == 'user':
        return saved
    retry.renew(flow, publishretry.STEP, EPIC, publishretry.epic_cause(info))  # before the clear
    save_epic(flow, ask=None)
    return epic_record(flow)


def finish(conductor, asked, q):
    """`Finish with no pull request`, the answer to the question q: True when the flow is `done` now,
    else None, and a later pass looks again. A timer answer of `epic-no-pr` closes only while no
    publish runs, with no recorded request and no stopped publish (see the top). The report model comes
    first."""
    flow = conductor.flow
    if not flowend.report(flow):
        return None
    if asked.get('why') != EPIC_NO_PR or conductrec.by_of(q) == 'user':
        return flowend.close(flow, FINISHED) or None
    try:
        with final_lock(flow):
            if epicstory.pr_of(flows.load_flow(flow)) or stopped_since(flow, epic_record(flow), q):
                return None  # the next pass ends the question (`opened_by_hand`)
            return flowend.close(flow, FINISHED) or None
    except common.LockTimeout:
        return None  # a publish runs now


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
        return finish(conductor, asked, q)  # the answer stays: each pass tries it again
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

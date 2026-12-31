"""The end of the epic gate (`conductepic`): the last look at the final request, then the flow is `done`.

The CI record keeps a `ready` result for a head, and the gate reads the host no more for it. A conflict
or a check that failed after that result can then stay with a flow that is `done`. So `ready` reads all
of it again before each end of the flow with an open final request:

    the report model (`reportmodel.step`) ── it runs ──► wait: the stored result stays
                 │ over, or none
                 ▼
    a new commit on the base or on epic/<slug>? ── yes, or no answer ──► the step `base` again
                 │ no                (`moved`)
                 ▼
    the proof of the request (`epicready.prove`) ── none ──► a new try, then `epic-user` (`unproved`)
                 │              └─ the branch moved since the checks: no problem, read the new head
                 ▼
    one new read of the conflict and the checks ── no answer ──► wait, and read again later
                 │ clean      (`epicready.last_read`)  └─ each other result ──► `not_ready` of the gate
                 ▼
    the news `ready to merge`, then the flow is `done` (`flowend`)

Note: each result that is not clean goes back to the gate, and a later pass makes the last look again.
The report model runs before the look, so nothing changes between the look and the end. It starts no
second time for this end: the record then names the later commits.

Rules:
- At the limit of the base merges, a base that moved gets one more merge for each end of the flow
  (`last_merge` of the record field `epic`: {end, due, head}). When the base did not move after all
  (the read gave no answer), the merge stays for a later move. After it, the last look does not read
  the base: the conflict state and the checks of the head decide.
- A read of the host with no answer is no failed try. The stored result is gone, so the normal reads of
  the gate count the failures, and the last one asks `epic-user`.
- While the question of the epic step is open, a look that is not clean changes nothing: the question
  waits for its answer.
- A merged request has no last look: nothing is left to merge.
- `ready to merge` comes only after a clean look, and only with no open problem of the flow.
- The driver does nothing with a change that comes after the last look. Until the final report, the chat
  corrects it. After the report, it belongs to the owner.
- `conductor.end_held` holds the time of an end that had to wait, in memory. So the passes in between
  read no host.

Layer: it imports `ciwait`, `common`, `conductasks`, `conductepicask`, `conductfix`, `conductprompt`,
`conductpush`, `conductrec`, `epicready`, `epicstage`, `epicstory`, `epicsync`, `flowend`, `flows`,
`publishretry`, `reportmodel` and `retry`. Only `conductepic` imports it.
"""
from . import (
    ciwait, common, conductepicask, conductfix, conductprompt, conductpush, conductrec, epicready,
    epicstage, epicstory, epicsync, flowend, flows, publishretry, reportmodel, retry)
from .conductasks import PROOF, UNPROVED
from .conductepicask import ask_epic, save_epic, wait_epic

EPIC = epicstory.EPIC_ID
MERGED = 'merged'  # the `why` of a merged request
PROBLEMS = 'problems'  # the ref of the news line of a request that can merge beside an open problem


def under_limit(flow, info, saved):
    """True while the merges of the base at the top of the epic branch are below their limit. saved: the
    record field `epic`."""
    limit = retry.base_limit(flow)
    return epicsync.base_merges(info, limit, saved.get('base_since')) < limit


def moved(conductor, info, saved, head):
    """True when the remote has a commit of the epic branch or of the base that the local epic branch
    does not have, or when it gives no answer. Then `synced` goes, so the next pass runs the step `base`:
    it takes the commit, or it applies its network rules. An open question of the epic step stays, and
    nothing changes."""
    flow, epic, fields = conductor.flow, info.get('epic') or {}, {'synced': None}
    found = epicstory.ahead(info, epic.get('branch'))
    if found is False:
        free, last = under_limit(flow, info, saved), saved.get('last_merge') or {}
        end = info.get('ends') or 0
        if not free and last.get('end') == end and not last.get('due'):
            return False  # this end used its one more merge
        if epicstory.ahead(info, info.get('base_branch') or epic.get('base')) is False:
            return False
        if not free:  # also for no answer: with no merge, `base` would not read the base
            fields['last_merge'] = {'end': end, 'due': True, 'head': head}
    if saved['ask']:
        conductor.end_held = ((epicstory.pr_of(info), head), common.now())
    else:
        conductor.end_held = None  # with it, `conductepic.gate` would wait before the step `base`
        save_epic(flow, **fields)
    return True


def branch_moved(info, head):
    """True when the epic branch has a commit after head, the one of the checks: in the epic worktree
    (a push from there moves the remote too, so `moved` cannot see it) or on the remote."""
    return epicstory.head_of(info) != head \
        or bool(epicstory.ahead(info, (info.get('epic') or {}).get('branch')))


def unproved(conductor, info, saved, head, got):
    """The request at the end of the flow has no proof (got: the try of
    `conductepicask.read_proof`): a try that waits changes nothing. With no try left, or for a
    request that does not agree, it gets its problem and the question `epic-user`. An open question
    of the epic step stays."""
    flow, pr = conductor.flow, epicstory.pr_of(info)
    if saved['ask']:
        return wait_epic(conductor, saved['ask'])
    if got.kind == publishretry.WAIT:
        epicstage.write(flow, epicstage.WAITING, f'{pr}: proof-read')
        return None
    why = got.problem
    retry.problem(flow, PROOF, EPIC, head, why, skipped='the end of the flow',
                  action=f'correct the request on the host: {pr}')
    conductprompt.note(flow, 'the driver cannot prove the epic pull request', why)
    epicstage.write(flow, epicstage.FINAL, f'{pr}: {UNPROVED}', ref=epicstage.USER)
    return ask_epic(conductor, UNPROVED)


def ready(conductor, info, saved, verdict, head, not_ready):
    """The final request can merge: True when the flow is `done` now, after a clean last look (see the
    top). verdict: the one of the gate for the head. not_ready: the function of the gate that acts on
    another verdict of the last look, and its result is the result here. A live session, a write that
    waits or a read with no answer keeps the flow open: the next look comes `ciwait.POLL_S` later. A
    blocked story keeps the request a draft, so the news is another line."""
    flow, pr = conductor.flow, epicstory.pr_of(info)
    key, held = (pr, head), conductor.end_held
    if held and held[0] == key and common.now() - held[1] < ciwait.POLL_S:
        return wait_epic(conductor, saved['ask']) if saved['ask'] else None
    if not reportmodel.step(flow):  # before the look: it can take as long as `decision_wait`
        return wait_epic(conductor, saved['ask']) if saved['ask'] else None
    looks = verdict['why'] != MERGED
    if looks and moved(conductor, info, saved, head):
        return wait_epic(conductor, saved['ask']) if saved['ask'] else None
    got = conductepicask.read_proof(flow, info, pr, head)
    if got.kind != publishretry.DONE:
        conductor.end_held = (key, common.now())  # else each pass reads the remote (`moved`)
        if looks and branch_moved(info, head):  # the request can have the new head: no problem
            return wait_epic(conductor, saved['ask']) if saved['ask'] else None
        return unproved(conductor, info, saved, head, got)
    conductpush.went_through(flow, EPIC)
    found = got.out
    if (info.get('epic') or {}).get('proof') != found:
        with flows.edit_flow(flow) as fresh:
            fresh['epic']['proof'] = found
        info = flows.load_flow(flow)
    if looks:
        verdict = epicready.last_read(flow, pr, epicstory.worktree_of(info), head, verdict['ci'])
        if verdict['kind'] != epicready.READY:
            if verdict['kind'] == epicready.WAIT:
                conductor.end_held = (key, common.now())
            return not_ready(conductor, info, saved, verdict, head)
    conductfix.solve(flow, EPIC, conductrec.story(conductrec.read(flow), EPIC),
                     conductepicask.CAN_MERGE)
    if any(found['subject'] != EPIC for found in flowend.blocking(flow, info)):
        epicstage.write(flow, epicstage.FINAL,
                        f"{pr}: {verdict['why']}, but problems of the flow are open", ref=PROBLEMS)
    else:
        epicstage.write(flow, epicstage.READY, f"{pr}: {verdict['why']}")
    done = conductepicask.closed(conductor, info, saved)
    conductor.end_held = None if done else (key, common.now())  # no host read in each pass
    return done

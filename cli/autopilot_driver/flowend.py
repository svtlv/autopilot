"""The one end of a flow (Story 8 of the retry epic): the open problems go into the final request, and
then the flow is `done`, `complete` or `incomplete`.

    solve the stale problems ──► is a problem open?
                                   ├─ no ───► the request is ready, with no marked part ──► `complete`
                                   └─ yes ──► a draft with the list (`finalpr`) ──────────► `incomplete`

Note: `settle` does the first two steps, and `flowdone.close` does the last one. A write on the host that
waits for its next try holds the end, and the next pass does each step again. After the last write,
`settle` runs the clean-up of the merged work (`flowclean.tidy`): it never holds the end.

These paths end a flow:

    the gate says `ready` ───────────────► close   (`conductepicask.closed`)
    no story is merged ──────────────────► close   (`conductepic.epic`): no request opens
    `Finish with no pull request` ───────► close   (`conductepicask.finish_flow`)
    nobody can go on with the epic step ─► end     `last_writes`, inside `conductgiveup.end`
    the end pass, with no conductor ─────► end     (`endpass`): as the line above
    the design stage has no result ──────► end     the clean-up only: there is no request
    a SIMPLE flow ───────────────────────► settle  (`conductsimple` and `simpleend`)

`last_writes` opens the request from the pushed commits (`epicdirty.last_request`), when a story is
merged and no request has the last state. It makes no commit, no push and no base merge.

Rules:
- The report model runs before each of these ends, but not in the end pass (`reportmodel`). `close` does
  not start it: its callers call `report` or `reportmodel.step` first, and `end` uses
  `reportmodel.around`. A flow
  with no merged story has no code changes, so it gets no model.
- A problem is stale when the work that it names is over (`over`): the design stage after the stories
  began, and the epic step when its request can merge. A live conductor makes this end, so a problem
  that says that no conductor runs is stale too. It stays open in the end pass (`refused`).
- A story that did not end is blocked first (`end_stories`), so the list of problems has it.
- Only the open problems decide the draft state. A missing approval is no problem.
- The driver never merges the final request. After the end of the flow, it only reads this request,
  for the clean-up (`cleanwatch`). It sets no commit status and makes no hold branch.
- A stop answer of the owner and `flow stop` never come here: they open no request.
- A live session holds `close`. `conductgiveup.end` stops each session before `last_writes`.
- The clean-up comes before the flow is `done`, so the last write of the flow can say what is left.

Layer: it imports `conductend`, `conductgiveup`, `conductprompt`, `conductpush`, `conductrec`,
`epicdirty`, `epicstory`, `finalpr`, `flowclean`, `flowdone`, `flows`, `publishretry`, `reportmodel`,
`retry` and `simplestory`.
`conductepicask`, `conductepicend`, `conductepic`, `conductsimple`, `simpleend` and `conductor` import it.
"""
import functools

from . import (
    conductend, conductgiveup, conductprompt, conductpush, conductrec, epicdirty, epicstory, finalpr,
    flowclean, flowdone, flows, publishretry, reportmodel, retry, simplestory)

EPIC, DESIGN = epicstory.EPIC_ID, conductrec.DESIGN
CLOSE_WAITS = 'the work of the epic ended: the flow is done when its live sessions end'
BLOCKED = 'the flow ended before this story did'  # the reason of `end_stories`


# the problems ------------------------------------------------------------------------------------

def solve_stale(flow, over):
    """Each open problem of the subjects `over` is solved, and each one that says that no conductor
    runs, but not in the end pass. A problem with the text of the request stays: `finalpr` solves it."""
    lost = bool((conductrec.read(flow) or {}).get('refused'))
    for pid, found in retry.problems(flow).items():
        if found['state'] != retry.OPEN or flowdone.about_request(found):
            continue
        if found['class'] == conductrec.RESTARTS:
            if not lost:
                retry.solved(flow, pid, 'a conductor ran the flow to its end')
        elif found['subject'] in over:
            retry.solved(flow, pid, 'its work ended')


def open_problems(flow, info, over=(DESIGN,), published=None):
    """The problems that the flow has now, after the stale ones are solved. published: see
    `flowdone.open_problems`."""
    solve_stale(flow, over)
    return flowdone.open_problems(info, published)


def blocking(flow, info):
    """The open problems that make the final request a draft while the gate goes on. The publish itself
    ends a problem of its own step and one of the network."""
    return [found for found in open_problems(flow, info) if not flowdone.about_request(found)
            and not (found['subject'] == EPIC
                     and found['class'] in (publishretry.STEP, conductpush.NETWORK))]


# the end -----------------------------------------------------------------------------------------

def settle(flow, over=(DESIGN,), published=None):
    """The final request of the flow gets the problems that its end leaves open: a draft with their list,
    or a ready one with no list (`finalpr.apply`). Then the merged work of the flow goes. over: see
    `solve_stale`; published: why the story of a SIMPLE flow ended. True when that ended, also with no
    request and with a clean-up that failed. False: a later pass tries again."""
    info = flows.load_flow(flow) or {}
    left, saved = open_problems(flow, info, over, published), info.get('publish') or {}
    url = saved.get('pr') if simplestory.is_simple(info) else epicstory.pr_of(info)
    if not conductend.enabled():
        return True
    # the reasons of a SIMPLE run that did not end are over with its problems
    if url and not finalpr.apply(flow, url, left,
                                 keep_draft=bool(saved.get('done') and saved.get('draft'))):
        return False
    flowclean.tidy(flow, leave=True)
    return True


def note_waits(flow, live):
    """One line in the flow log: the end waits for the live sessions `live`."""
    if not conductprompt.logged(flow, kind='note', text=CLOSE_WAITS):
        conductprompt.note(flow, CLOSE_WAITS, f"live sessions: {', '.join(live)}")


def report(flow):
    """`reportmodel.step` for a caller of `close`: True when the flow can close. A live session holds
    the model and the close, so the log says it here too."""
    if reportmodel.step(flow):
        return True
    live = reportmodel.others(flow)
    if live:
        note_waits(flow, live)
    return False


def close(flow, why, over=(DESIGN,)):
    """End a flow with stories: True when it is done now. False while a session lives, while a write on
    the host waits, or when a requeue or a stop came: the next pass tries again."""
    live = flowdone.live_sessions(flow)
    if live:  # no write of flow.json in each pass
        note_waits(flow, live)
        return False
    if not settle(flow, over):
        return False
    with flows.edit_flow(flow) as info:
        if not all(map(conductend.ended, (info.get('steps') or {}).values())):
            return False  # a requeue came between
        return flowdone.close(info, why) is None


# the end that nobody can go on with --------------------------------------------------------------

def end_stories(flow, given):
    """Each story that did not end is `blocked`, with its problem: True. Its sessions stopped before.
    False when a requeue removed the field `given_up` (given): the flow has work again."""
    if not flowdone.block_open(flow, BLOCKED, lambda rec: rec.get('given_up') == given):
        return False
    for sid, step in flows.require_flow(flow)['steps'].items():
        if step['state'] != 'done':
            conductend.mark_ended(flow, sid, conductrec.story(conductrec.read(flow), sid), step)
    flowdone.write_stories(flow)
    return True


def last_writes(flow, given):
    """The writes of an end with no result of the part given (the field `given_up`). True when they
    ended; False: a later pass tries again, or the flow has work again."""
    if not conductend.enabled():
        return True
    if not end_stories(flow, given):
        return False
    info = flows.load_flow(flow) or {}
    merged = any(step.get('state') == 'done' for step in info['steps'].values())
    if merged and not flowdone.epic_published(info) and not epicdirty.last_request(flow, info):
        return False
    return settle(flow, over=() if given['subject'] == DESIGN else (DESIGN,))


def last_clean(flow):
    """The end of the design stage: it has no story and no request, only side work can be merged. True."""
    if conductend.enabled():
        flowclean.tidy(flow, leave=True)
    return True


def end(conductor, given):
    """One pass of the end of a complex flow whose part `given` has no result (`conductgiveup.end`), with
    its final request when a story is merged, and with the explanation of its report. A design stage has
    no story yet: it writes nothing on the host."""
    flow = conductor.flow
    steps = (flows.load_flow(flow) or {}).get('steps')
    writes = functools.partial(last_writes, flow, given) if steps \
        else functools.partial(last_clean, flow)
    return conductgiveup.end(conductor, given, functools.partial(reportmodel.around, flow, writes))

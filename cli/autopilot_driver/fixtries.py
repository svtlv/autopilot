"""The attempts of one fix cycle in the retry rule (`retry`, step `fix`): the delay, the end with its
problem, and the attempt that an accepted retry adds.

One entry of `retry` for each cycle: the subject is the story id (or `epic`), the cause is
`<event>:<base>` (a new cycle moves `base`), and the id of a try is the ref of its decision:

    attempt ──► count ──► no good fix ──► fail ──► waiting (`fix_retry_delay`) ──► ready ──► attempt
                                            └────► spent ──► a grant? ── yes ──► one more attempt
                                                               │ no
                                                               ▼
                                              record (the problem), then the limit question
    the driver verified a fix ──► solve (the entry is done, its problems are solved)

Note: the view of the entry decides about the next attempt, not a count of the caller. A grant comes
from the answer to a question: a model question, `Try the decision again` or `Try again`.

| Answer of | No attempt left | No decision start left in the story budget |
|---|---|---|
| The owner (`user`) | one more attempt | the grant adds the starts of this one attempt |
| The timer (`auto`) | one more attempt, one time for each event of the story | no attempt |

Rules:
- An answer that is not by `user` counts as an answer of the timer.
- The pending grant ({question, by}) is in the cycle entry until the ref of its decision is saved. The
  decision record holds it too, with the starts that it adds. So a kill between the two starts the
  attempt of one question one time.
- `allowance` of the story record names the question that used the extra attempt of the timer. It
  counts only when a decision of that question exists. A new cycle keeps it, and a requeue of the
  owner clears it (`conductstart.begin`).
- A cycle of a version with no entry gives its earlier decisions as used attempts (`count`).

Layer: it imports `conductanswer`, `conductrec`, `conductstop`, `decidebudget`, `decidetries`,
`epicstory`, `flows` and `retry`. Only `conductfix` imports it.
"""
from . import (
    conductanswer, conductrec, conductstop, decidebudget, decidetries, epicstory, flows, retry)

STEP = 'fix'  # the step of the retry rule, and the class of its problem
OWNER, TIMER = 'user', 'auto'  # the authors of a grant


def attempts(flow):
    """The attempts (decisions) of one cycle now: the first one and `fix_retries` new ones."""
    return 1 + retry.limit(STEP, 'retries', flow)


def used(entry):
    """The attempts of this cycle so far."""
    return len(entry['refs']) - entry['base']


def key(flow, sid, event, entry):
    """(flow, step, subject, cause) of the retry entry of this cycle."""
    return flow, STEP, str(sid), f"{event}:{entry['base']}"


def count(flow, sid, event, entry, ref):
    """Count the attempt ref of this cycle, once. entry: the cycle before or after ref joined it."""
    retry.start(*key(flow, sid, event, entry), ref, earlier=entry['refs'][entry['base']:])


def fail(flow, sid, event, entry):
    """The newest attempt of the cycle gave no good fix. The state of the retry entry: `new` for a
    cycle with no attempt. The delay counts from the first call for this attempt."""
    at = key(flow, sid, event, entry)
    if not used(entry):
        return retry.check(*at)['state']
    count(flow, sid, event, entry, entry['refs'][-1])
    return retry.failed(*at, entry['refs'][-1])['state']


def reopen(flow, sid, event, entry):
    """The commit of the newest attempt goes through the stages: the attempt did not fail yet."""
    retry.reopen(*key(flow, sid, event, entry), entry['refs'][-1])


# the accepted retry ----------------------------------------------------------------------------

def grant_of(q):
    """The pending grant of the answered question q: its id and its author."""
    return {'question': q['qid'],
            'by': OWNER if conductanswer.by_of(q) == OWNER else TIMER}


def extra(grant, state):
    """True for an attempt that only the allowance of the timer permits."""
    return bool(grant) and grant['by'] == TIMER and state == 'spent'


def permit(flow, sid, event, entry, state):
    """(grant, why). grant: what the decision record of the next attempt holds, with the starts that
    it adds; None for an attempt that no answer asked for. why: the reason why no attempt can start,
    or None."""
    grant = entry['grant']
    owner = bool(grant) and grant['by'] == OWNER
    if state == 'spent' and not owner:
        old = conductrec.story(conductrec.read(flow), sid)['allowance'].get(event)
        if not grant or old and decidebudget.grant_used(flow, old):
            return None, f'the {used(entry)} fix attempts of this cycle are used'
    left = decidebudget.starts_left(flow, sid)
    if not left and not owner:
        return None, (f'the budget of {decidebudget.limit(flow)} decision starts of the story is '
                      'spent')
    return grant and dict(grant, starts=0 if left else 1 + decidetries.retries(flow)), None


# the end of a cycle ----------------------------------------------------------------------------

def record(flow, sid, event, entry):
    """The open problem of a cycle that ends with no attempt or no decision start left. The same
    problem again writes nothing."""
    at = key(flow, sid, event, entry)
    view = retry.check(*at)
    if view['state'] == 'spent':
        what = f'no fix attempt is left for the event {event}'
    elif not decidebudget.starts_left(flow, sid):
        what = f'no decision start is left for the event {event}'
    else:
        return  # a question with no answer: attempts are left
    epic = epicstory.is_epic(sid)
    _, step, subject, cause = at
    retry.problem(flow, step, subject, cause, what, names=[event], tries=view['tries'],
                  skipped='the end of the epic' if epic else f'the merge of story {sid}',
                  action=epicstory.pr_of(flows.load_flow(flow) or {}) if epic
                  else conductstop.command(flow, sid))


def solve(flow, sid, event, entry, why):
    """The driver verified that the cause of the event is gone: the entry of the cycle is done, and
    each open `fix` problem of this story and event is solved, also one of an earlier cycle."""
    retry.succeed(*key(flow, sid, event, entry))
    for pid, note in retry.problems(flow).items():
        if (note.get('class'), note.get('subject'), note.get('state')) == (
                STEP, str(sid), retry.OPEN) and note['cause'].rpartition(':')[0] == event:
            retry.solved(flow, pid, why)

"""A push of the user to `epic/<slug>` while a fix cycle of the epic is open (`conductepic`).

The user can correct the final request by hand: from a clone, or in the epic worktree. The checks of
that commit decide then, so no model starts for the old commit:

    the fix cycle wants an attempt (`conductfix.handle`)
          │
          ▼
    `user_pushed`? ── no ──► the attempt, as before
          │ yes
          ▼
    `take`: fetch ──► save and abort an open merge ──► fast-forward ──► new cycles, no field `ci`
          │                 (`epicsync.take_push`)                            │
          ├─ no network: the next pass looks again                            ▼
          └─ a refusal: the question `epic-publish`          the gate reads the checks of the commit

Note: the push is no fix of a model and nobody checked it. So the flow log gets one note, and no news
line `checks corrected` or `conflict corrected`.

| Event | The push counts when |
|---|---|
| `ci-failed` | the remote has a commit that the local branch does not have, or the remote has the local head and the head is new |
| `merge-conflict`, from a clone | the pushed commit has the local head and the base of the remote |
| `merge-conflict`, from the epic worktree | the conflict is solved and pushed (`epicstory.fixed`), and the head is new |

Rules:
- A head is new when it is no commit of the gate and no commit of a model (`known_heads`). The host can
  report a conflict that Git does not have: the head is known then, and a model looks at it as before.
- A failed read of the remote is no push.
- The stop answer of the user comes first: `conductfix` asks for a push only after an answer that
  accepts a retry.
- A kill after the fast-forward finds the new head on the remote, so the next pass goes on.

Layer: it imports `conductasks`, `conductend`, `conductepicask`, `conductfix`, `conductprompt`,
`conductpush`, `conductrec`, `epicstory` and `epicsync`. Only `conductepic` imports it.
"""
from . import (
    conductend, conductfix, conductprompt, conductpush, conductrec, epicstory, epicsync)
from .conductasks import EPIC_PUBLISH, MERGE
from .conductepicask import save_epic

EPIC = epicstory.EPIC_ID
PUSHED = 'the conductor takes the push of the user to the epic branch and reads its checks'
NOT_TAKEN = 'the conductor could not take the push of the user to the epic branch'


def known_heads(event, story):
    """The heads of the epic branch that are no push of the user: at the last checks, at the last
    conflict, and before and after the newest model of the event. None when nobody knows them: the
    record of the decision cannot be read, or no check of the gate names a commit for `ci-failed`."""
    rec, sha = conductfix.newest_record(story, event), (story['ci'] or {}).get('sha')
    if rec is None or not sha and event != MERGE:
        return None
    return {sha, rec.get('head'), rec.get('end_head'),
            (story['progress'].get('conflict') or {}).get('story')}


def user_pushed(event, story, info):
    """True when the user pushed a commit that ends the need for a fix of the event (see the table)."""
    look = epicstory.push_ends_conflict if event == MERGE else epicstory.new_push
    return look(info, known_heads(event, story))


def take(conductor, story, info, ask):
    """Take the push into the epic worktree, and start new cycles: None, or the result of ask. The
    record of the story comes last, so a kill repeats the step and writes no second note."""
    flow = conductor.flow
    try:
        if not epicsync.take_push(flow, info):
            return None
    except conductpush.REFUSALS as exc:
        problem = conductprompt.problem_of(exc, '')
        conductprompt.note(flow, NOT_TAKEN, problem)
        return ask(EPIC_PUBLISH, error=problem)
    head = epicstory.head_of(info)
    if not conductprompt.logged(flow, kind='note', text=PUSHED, reason=head):
        conductprompt.note(flow, PUSHED, head)
    save_epic(flow, synced=None)  # the next pass reads the base again
    conductrec.update_story(flow, EPIC, **conductend.renewed(story))  # also no field `ci`
    return None

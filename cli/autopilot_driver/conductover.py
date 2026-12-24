"""The end rule of the conductor (Story 12): when a story ended, and when the whole flow did.

`conductend` runs the end stages of a story with these functions and gives their names to its
callers.

    each story of flow.json: `ended`? ── no ──► a stage goes on
          │ yes: `mark_ended`, the stage `ended` once
          ▼
    all_ended ──► changes_open: a change request has work ──► the next pass comes here again
          │ no work is left
          ▼
    finish ──► the record `done`, the leases end (a story that is `queued` again: one more pass)

Note: `flow.json` says if a story ended. The record of the conductor follows it.

Rules:
- A `failed` or `blocked` story of `steps` has one problem record (`write_story`, class `story`),
  unless it waits for another story (`blocked_by`) or another path wrote an open problem for it
  after its newest requeue. `mark_ended` writes it. The epic gate and `finish` write it for a story
  that got none (`write_stories`). It is `solved` when the story merges (`solve_stories`).
- A story ended (`ended`) when it is `done`, `failed`, or `blocked` with no `conflicts`; one with
  `conflicts` waits for its `merge-conflict` decision. A story that a timer blocked has its conflict
  in `saved_conflict`, so it ended. `close` ends the stage of a `done` story that is still in an end
  stage (`merged`): it waits for its decision and tries the cleanup again.
- `AUTOPILOT_END_STAGES=off` (test only) keeps a story in `ran`, and a SIMPLE flow in `publish`.
  `enabled` honours it for a state root in a temp folder only: the variable of a user never stops a
  real flow.

Layer: it imports `changeapply`, `common`, `conductfix`, `conductprompt`, `conductrec`, `conductstop`,
`flowdone`, `flows`, `questions`, `retry` and `watchdogjob`. Only `conductend` imports it.
"""
import hashlib
import os

from . import (
    changeapply, common, conductfix, conductprompt, conductrec, conductstop, flowdone, flows,
    questions, retry, watchdogjob)

SWITCH, STORIES_RAN = 'AUTOPILOT_END_STAGES', 'the stories ran'  # SWITCH: test only; `off`
STAGES = ('ran', 'ci', 'merge')  # the stages of a story after its run
STOPPED = ('failed', 'blocked')  # the states of a story that ended with no merge
STORY = conductstop.STORY  # the class of the problem of such a story

note = conductprompt.note
conflicted = flowdone.conflicted  # its `merge-conflict` decision can still merge the story
live_sessions = flowdone.live_sessions


def ended(step):
    """True for a story that needs no stage any more: done, failed, or blocked with no conflict."""
    return step.get('state') in ('done', 'failed', 'blocked') and not conflicted(step)


def merged(story, step):
    """True for a story that is done in flow.json while its record is still in an end stage:
    `close` ends it."""
    return step.get('state') == 'done' and story['stage'] in STAGES and enabled()


def all_ended(info, rec=None):
    """True when every story of the flow ended in flow.json and none waits for `close`. rec: the
    conductor record. A finished flow has no pass over its stories, so it waits for none."""
    found = (info or {}).get('steps') or {}
    if not found or not all(ended(step) for step in found.values()):
        return False
    return flowdone.flow_finished(info) or not any(
        merged(conductrec.story(rec, sid), step) for sid, step in found.items())


def end_stage(flow, sid, story, step):
    """True when the story ended in flow.json; its stage becomes `ended` (once, with a note). A
    story that `close` ends is False."""
    if not ended(step) or merged(story, step):
        return False
    mark_ended(flow, sid, story, step)
    return True


def mark_ended(flow, sid, story, step):
    """The stage `ended`, once. A story with no merge leaves no fix model and no question behind (a
    stop that fails holds no end: the flow log has a note)."""
    if story['stage'] != 'ended':
        why = f"story {sid} is {step['state']}"
        if step['state'] == 'done':
            solve_stories(flow, (sid,))
        else:  # before the write that clears `ask`: the question is a cause of the record
            write_story(flow, sid, story, (flows.load_flow(flow) or {}).get('steps') or {})
        drop_ask(flow, story, why)
        if step['state'] == 'done':
            conductfix.solve(flow, sid, story, f'story {sid} is merged')
        else:
            conductfix.settled(flow, sid, story, why, stop=True)
        merge = {'sha': step.get('published_sha'), 'epic': step.get('merged_sha')}
        fields = {'progress': conductrec.stage_progress(story, merge=merge)} \
            if step['state'] == 'done' else {}
        # the open cycles close in the same write: no later pass asks or stops the story again
        conductrec.update_story(flow, sid, stage='ended', ask=None, resume=False,
                                fix=renewed(story)['fix'], **fields)
        note(flow, f"story {sid} is {step['state']}: the conductor ends its stages",
             'the state of the story in flow.json')


# the problem of a story with no merge ----------------------------------------------------------

def changed_at(step, states):
    """The time of the newest change of the step into one of the states, 0 for none."""
    return max((h.get('t') or 0 for h in step.get('history') or () if h.get('to') in states),
               default=0)


def cause_of(story, step):
    """The cause of the problem of a story, from the facts of its block: the question that blocked
    it, else its open question, its decision, its run or plan session, else a short hash of the
    time of the block."""
    found = (step.get('block_cause'), (story['ask'] or {}).get('qid'),
             (story['decision'] or '').rpartition('.')[2], story['run_session'],
             story['plan_session'])
    return next(filter(None, found), None) \
        or hashlib.sha256(str(changed_at(step, STOPPED)).encode()).hexdigest()[:16]


def write_story(flow, sid, story, steps):
    """The problem of the story sid of steps (flow.json) that is `failed` or `blocked`: the reason,
    the stories that wait for it and the command that queues it again. story: its record."""
    step = steps.get(sid) or {}
    if step.get('state') not in STOPPED or step.get('blocked_by'):
        return
    since = changed_at(step, ('queued',))  # the newest requeue: an older problem is of older work
    if any((note['subject'], note['state']) == (sid, retry.OPEN) and note.get('at', 0) >= since
           for note in retry.problems(flow).values()):
        return
    waiting = [other for other, found in steps.items() if sid in (found.get('blocked_by') or ())]
    retry.problem(flow, STORY, sid, cause_of(story, step),
                  f"the story is {step['state']}: {step.get('reason') or 'no reason is recorded'}",
                  names=waiting, skipped=f'story {sid} and the stories that wait for it',
                  action=flows.requeue_command(flow, sid))


def write_stories(flow):
    """`write_story` for each story of the flow, also for one with no story record."""
    rec, steps = conductrec.read(flow), (flows.load_flow(flow) or {}).get('steps') or {}
    for sid in sorted(steps):
        write_story(flow, sid, conductrec.story(rec, sid), steps)


def solve_stories(flow, merged_ids):
    """Each open problem of these merged stories is solved."""
    for pid, note in retry.problems(flow).items():
        if (note['class'], note['state']) == (STORY, retry.OPEN) and note['subject'] in merged_ids:
            retry.solved(flow, pid, 'the story is merged')


def changes_open(conductor, info):
    """True while a change request has work (Story 13), also a batch that could not end yet. Each
    late story becomes `ended` first, so its changes get their final line."""
    flow = conductor.flow
    stories = (conductrec.read(flow) or {}).get('stories') or {}
    for sid, step in sorted(((info or {}).get('steps') or {}).items()):
        if sid in stories and ended(step):
            mark_ended(flow, sid, conductrec.story({'stories': stories}, sid), step)
    return bool(changeapply.route(conductor, conductrec.read(flow), info))


def finish(conductor, info):
    """The end rule: every story ended, so the record is `done` and the process ends. Each late
    story becomes `ended` first, then the note comes: a kill never writes the note twice. None
    while a change request still has work, or a requeue came after the pass: the next pass comes
    here again."""
    flow = conductor.flow
    if changes_open(conductor, info):
        return None
    if not conductprompt.logged(flow, kind='note', text=STORIES_RAN):
        note(flow, STORIES_RAN, 'every story is done, failed or blocked in flow.json')
    with common.file_lock(common.flow_dir(flow) / 'flow.lock'):  # the lock of a requeue
        steps = (flows.load_flow(flow) or {}).get('steps') or {}
        if any((step.get('state') or 'queued') == 'queued' for step in steps.values()):
            return None
        write_stories(flow)
        conductrec.update(flow, state='done', step='done')
    conductor.leases.end_all()
    conductor.leases.release()
    return conductor.result('done')


def enabled(root=None):
    """False only when the test-only switch is `off` and the state root lies in a temp folder."""
    return os.environ.get(SWITCH) != 'off' \
        or not watchdogjob.in_temp(root if root is not None else common.state_root())


def renewed(story):
    """The end-stage fields of a story whose work starts again: no CI record, and a new cycle of
    each event. The old decision refs stay, so the new cycle never takes an old decision as its
    own."""
    fix = {event: {'refs': list(entry.get('refs') or ()), 'base': len(entry.get('refs') or ())}
           for event, entry in story['fix'].items()}
    return {'ci': None, 'fix': fix}


def recovered(story):
    """The end-stage fields of a story with a new commit: as `renewed`, but the cycles and their used
    attempts stay while the commit of an attempt goes through the stages (`taken`)."""
    return {'ci': None, 'fix': story['fix']} if conductfix.recovering(story) else renewed(story)


def drop_ask(flow, story, why):
    """Cancel the open driver question of the story: nobody needs its answer now."""
    q = conductprompt.find_question(flow, (story['ask'] or {}).get('qid'))
    if q is not None and flows.unanswered(q):
        questions.cancel(flow, why, qid=q['qid'])

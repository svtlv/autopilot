"""The end of a story and of the epic in the conductor (Story 12): the end rule and the end stages.

`conductstory` calls this module for each story that its run finished, and after each pass. The
end stages need no worker, no chat and no model of their own:

    run done: `ran` ──► publish ──► `ci`: poll ──► `merge`: design merge ──► `done` in flow.json
                          │              │  │                  │                     │
      no request (no gh   │       failed │  │ other            │ conflict            ▼
      or glab): no wait   └─► `merge`    ▼  ▼                  ▼           close: the decision
                              `ci-failed`  question      `merge-conflict`  ended, the cleanup
                              decisions    `ci-other`    decisions         again ──► `ended`

    after the pass ──► all_ended ──► the epic gate (`conductepic`) ──► flow `done` ──► finish
                                      │
                                      └─ a story failed or is blocked: no request, finish

Note: a pass does one step of each story. The epic gate runs when each story ended.

Rules:
- A story ended (`ended`) when it is `done`, `failed`, or `blocked` with no `conflicts`; one with
  `conflicts` waits for its `merge-conflict` decision. A story that a timer blocked has its conflict
  in `saved_conflict`, so it ended. A `done` story still in an end stage (`merged`) was merged by
  that decision, and its live session keeps the worktree open: `close` waits for the decision,
  tries the cleanup again and ends the stage.
- A kill never does a step twice: `publish_run` and `merge_step` are journaled, each pass reads
  `flow.json` again, and a `done` story merges no more. Stage and CI record: one write.
- Nothing is published over an open merge of the story worktree. A merge of the integration branch
  stays: the story gets its conflict (`conflicts`, `conflict_sha`) and the stage `merge`, where a
  `merge-conflict` attempt finishes it (`openmerge.settle_worktree`). Another merge is saved and
  aborted first.
- The merge takes the published commit, and only after the checks of that commit passed, or the
  repository is known to have no checks. A story with another commit (a hand-pushed fix), or with a
  publish that did not end (`conductpush.behind`), goes back to `ran`. The checks belong to the
  commit and request of the CI record (`sha`, `url`): `design merge` refuses another one, so
  `recheck` waits for new checks. A failure of an older commit needs no fix (`conductci.stale`). A
  conflict that a push repaired (`conductci.merge_ci`) goes to `recheck` too, and its `none` needs
  a clean merge state (strict). A conflict that the user merged on the host (`in_epic`), or that
  the `merge-conflict` decision resolved, keeps its path: no new checks first.
- Each end stage writes what the driver verified into `progress` of the story record: `publish`,
  `tests` (`conductci`), `conflict` and `merge`. A new cycle keeps it.
- A fix model that ended with no result can have made its commit (`conductfix.TAKEN`). The story
  goes to `ran` with that commit and the same cycle (`go_on`): publish, checks, merge. Until the
  cause comes back, a new publish and a new CI wait keep the cycle (`recovered`).
- A newer run of the story replaces the work: the story goes back to the stage `run`. It, a requeue
  and an end with no merge stop the fix model and cancel the open question (`release`).
- With no network, a refused publish or merge asks nothing: a later pass tries it again. Else it, a
  CI result that is no pass and no failure, and the end of a fix cycle get one driver question
  (`ask`, fixed text and ids only). `Try again` resets the cause first and clears the question after
  it. Each other answer runs the stop path: the user stops the flow, and the timer (or a cancel)
  blocks that story only (`conductstop`). The question of the epic step that can only stop the flow
  (`epic-publish`) has no timer: it waits for the user and takes free text.
- The end of the epic is `conductepic` (the gate: the base into `epic/<slug>`, the final request,
  and `done` only when that request can merge). Its questions are in the record field `epic`
  ({pr, ask}), not in `ask`. The virtual story `epic` uses `renewed`, `drop_ask` and `changes_open`
  of this module.
- A change request that still has work (`changeapply.route`, Story 13) holds `epic` and `finish`: no
  epic step and no final pull request start. A batch owns its story (`changeapply.owns`):
  `conductstory` runs no stage of it, so no publish, CI wait or merge (`ran`, `ci`, `merge`).
- A story merge waits while the merge of the base into the integration branch is not complete
  (`openmerge.base_first`): no merge, no new fix attempt and no question. Before a fix attempt, the
  newest saved work of an open merge comes back into the story worktree (`openmerge.story_work`).
- Nothing runs in a quiet or finished flow, and nothing goes through `wake.deliver`.
- `AUTOPILOT_END_STAGES=off` (test only) keeps a story in `ran`, and a SIMPLE flow in `publish`.
  `enabled` honours it for a state root in a temp folder only: the variable of a user never stops a
  real flow.

Layer: it imports `changeapply`, `ciwait`, `common`, `conductanswer`, `conductasks`, `conductci`,
`conductfix`, `conductprogress`, `conductprompt`, `conductpush`, `conductrec`, `conductstop`,
`decide`, `epicmerge`, `flowdone`, `flows`, `openmerge`, `questions` and `watchdogjob`.
`conductstart`, `conductstory`, `conductepic` and `conductsimple` import it.
"""
import functools
import os

from . import (
    changeapply, ciwait, common, conductanswer, conductci, conductfix, conductprogress,
    conductprompt, conductpush, conductrec, conductstop, decide, epicmerge, flowdone, flows,
    openmerge, questions, watchdogjob)
from .conductasks import ASKS, STOP_FLOW, TRY_AGAIN, WHYS, ask_text  # the texts of the questions

SWITCH, STORIES_RAN = 'AUTOPILOT_END_STAGES', 'the stories ran'  # SWITCH: test only; `off`
STAGES = ('ran', 'ci', 'merge')  # the stages of a story after its run
CI, MERGE = conductfix.CI, conductfix.MERGE  # the events, and the `why` of their limit question
BASE_FIRST = 'the story merges wait for the merge of the base into the epic branch'  # a note

note = conductprompt.note


# the end rule --------------------------------------------------------------------------------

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
    while a change request still has work: the next pass comes here again."""
    flow = conductor.flow
    if changes_open(conductor, info):
        return None
    if not conductprompt.logged(flow, kind='note', text=STORIES_RAN):
        note(flow, STORIES_RAN, 'every story is done, failed or blocked in flow.json')
    conductrec.update(flow, state='done', step='done')
    conductor.leases.end_all()
    conductor.leases.release()
    return conductor.result('done')


# the end stages ------------------------------------------------------------------------------

def enabled(root=None):
    """False only when the test-only switch is `off` and the state root lies in a temp folder."""
    return os.environ.get(SWITCH) != 'off' \
        or not watchdogjob.in_temp(root if root is not None else common.state_root())


def owns(story):
    """True when `visit` runs the story: it has a driver question of this module, or it has no
    question and its run is over. A question of another module stays with that module."""
    if not enabled():
        return False
    asked = story['ask']
    return asked.get('why') in WHYS if asked else story['stage'] in STAGES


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


def visit(conductor, sid, step, story, rec, info):
    """One step of a story that `owns` names; None, or the result of the stop path. It reads
    flow.json again: a publish or a merge of another story in this pass can take minutes."""
    flow = conductor.flow
    info = flows.load_flow(flow) or info
    step = (info.get('steps') or {}).get(sid) or step
    if decide.flow_quiet(flow) or flowdone.flow_finished(info):
        return None
    if merged(story, step):
        return close(flow, sid, step, story)
    if ended(step) or follow_run(flow, sid, story):
        return None  # the next pass ends its stages, or follows the newer run
    if story['ask']:
        return wait_ask(conductor, sid, story)
    stage = {'ran': publish_stage, 'ci': ci_stage, 'merge': merge_stage}[story['stage']]
    return stage(conductor, sid, step, story, info)


def release(flow, sid, story, why):
    """Story sid leaves its end stages with no merge: its fix model is stopped, and its open
    questions are cancelled. False when the model could not be stopped."""
    drop_ask(flow, story, why)
    return conductfix.settled(flow, sid, story, why, stop=True)


def follow_run(flow, sid, story):
    """True when a newer run of the story replaced the one of the record (`design merge` takes the
    newest run only): the story goes back to the stage `run` with it, with no question and with
    new end-stage fields. A fix model that cannot be stopped holds it until the next pass."""
    newest = epicmerge.last_run(flow, sid)[0]
    if newest in (None, story['run_session']):
        return False
    why = f'the run {newest} replaced the work of story {sid}'
    if not release(flow, sid, story, why):
        return True
    conductrec.update_story(flow, sid, stage='run', run_session=newest, ask=None,
                            **renewed(story))
    note(flow, f'the conductor follows the run {newest} of story {sid}',
         f"it started after the run {story['run_session']}")
    return True


def step_of(flow, sid):
    """The story of flow.json now."""
    return ((flows.load_flow(flow) or {}).get('steps') or {}).get(sid) or {}


# the publish ---------------------------------------------------------------------------------

def publish_stage(conductor, sid, step, story, info):
    """The stage `ran`: publish the run once, then wait for its checks, or merge when there is
    nothing to wait for. A merge of the integration branch that is open in the worktree ends first."""
    flow, session = conductor.flow, story['run_session']
    try:
        kept = openmerge.settle_worktree(flow, sid, step.get('worktree'))
    except openmerge.FAILURES as exc:
        return refused(conductor, sid, 'publish', conductprompt.problem_of(exc, ''))
    if kept:
        flows.record_step(flow, sid, **kept)
        conductrec.update_story(flow, sid, stage='merge')
        note(flow, f'the publish of story {sid} waits for the open merge in its worktree',
             'a fix attempt finishes the merge first')
        return None
    if conductpush.published(flow, sid, step, session) and not conductpush.unpublished(step):
        problem = conductpush.fast_forward(flow, sid, step)
        if problem:
            return refused(conductor, sid, 'publish', problem)
    if not conductpush.published(flow, sid, step, session) or conductpush.unpublished(step):
        out, problem = conductpush.publish_story(flow, sid, session, step.get('worktree'))
        step = step_of(flow, sid)
        if not problem and not conductpush.published(flow, sid, step, session):
            problem = common.one_line(out.get('skipped')) or 'the publish recorded no request'
        if problem:
            return refused(conductor, sid, 'publish', problem)
        note(flow, f'the conductor published story {sid}', step.get('pr') or out.get('skipped'))
    pr, sha = step.get('pr'), step.get('published_sha')
    progress = conductrec.stage_progress(story, publish={'sha': sha, 'pr': pr})
    why = conductci.no_wait(pr, step.get('worktree'))
    if why:  # ci=None: no old request for the merge to compare
        conductrec.update_story(flow, sid, stage='merge', ci=None, progress=progress)
        note(flow, f'story {sid} goes on with no CI wait', why)
    else:
        conductrec.update_story(flow, sid, stage='ci', progress=progress,
                                ci=conductci.wait_for(story, pr, sha))
        note(flow, f'the conductor waits for the checks of story {sid}', step['pr'])
    return None


# the checks ----------------------------------------------------------------------------------

def ci_stage(conductor, sid, step, story, info):
    """The stage `ci`: at most one lookup in a pass, then the result of the checks."""
    flow = conductor.flow
    if step.get('pr'):  # a later publish can have a new request: it gets its own wait
        story = conductci.begin(flow, sid, step['pr'], step.get('published_sha'))
    url = story['ci']['url']
    result = conductci.poll(flow, sid, story, step.get('worktree'), strict=conflicted(step))
    if result is None:
        return other_head(flow, sid, step, story)
    if result in ciwait.MERGEABLE:  # a commit that a fix attempt left passed: its cycle is over
        return to_merge(flow, sid, step, story, f'the result of its checks: {result}',
                        **conductfix.over(flow, sid, story))
    if result != 'failed':
        return ask(conductor, sid, 'ci-other', result)
    if conductci.stale(story['ci'], step.get('published_sha')) and conductfix.idle(story):
        return recheck(flow, sid)  # the failure is of an older commit: no fix
    story = conductrec.story(conductrec.read(flow), sid)  # with the count of the failed checks
    out = fix(conductor, sid, story, CI, {'session': story['run_session'], 'pr': url,
                                          'checks': story['ci'].get('checks')})
    if out not in (conductfix.FIXED, conductfix.USER, conductfix.LATER):
        return out
    # a new CI record goes into the same write as the stage: a kill never leaves the stage `ci`
    # with a fix that counts for later checks. It has the commit and request that the check read
    step, (sha, pr) = step_of(flow, sid), conductfix.checked(flow, sid, story)
    ci = conductci.new(pr or step.get('pr') or url, sha)
    if out == conductfix.FIXED:
        return to_merge(flow, sid, step, story, 'its checks pass now', ci=ci,
                        progress=conductrec.stage_progress(story, **conductfix.tested(story)),
                        **conductfix.over(flow, sid, story))
    if out == conductfix.LATER:  # slow checks, or no network: the same cycle goes on
        conductrec.update_story(flow, sid, ci=ci)
        note(flow, f'the conductor waits for the checks of story {sid} again',
             'the checks of the fix have no result yet')
        return None
    # the checks of the fix need the user: the next read of them asks `ci-other`
    conductrec.update_story(flow, sid, **dict(renewed(story), ci=ci))
    return None


def other_head(flow, sid, step, story):
    """The checks have no result. When the lookup of this pass found another head of the request, a
    commit that somebody pushed goes to `ran`. A commit that somebody published during the wait gets
    its own CI record: the old one never has a result now. The fix cycles and their attempts stay.
    An older head only waits. story: as before the lookup, so the remote is read once for each
    lookup."""
    fresh = conductrec.story(conductrec.read(flow), sid)
    if fresh['ci'] == story['ci'] or not conductci.other_head(fresh['ci']):
        return None
    if conductpush.behind(flow, sid, step, story['run_session']):
        return publish_again(flow, sid, fresh)
    url, sha = step.get('pr') or fresh['ci']['url'], step.get('published_sha')
    if conductci.stale(fresh['ci'], sha):
        conductrec.update_story(flow, sid, ci=conductci.wait_for(fresh, url, sha))
        note(flow, f'story {sid} has a new commit: its checks start again',
             'a publish came during the wait for the checks')
    return None


def to_merge(flow, sid, step, story, why, **fields):
    """The stage `merge` (fields: more fields of the same write), or `ran` for a story `behind`."""
    if conductpush.behind(flow, sid, step, story['run_session']):
        return publish_again(flow, sid, story)
    conductrec.update_story(flow, sid, stage='merge', **fields)
    note(flow, f'story {sid} can merge', why)
    return None


def publish_again(flow, sid, story):
    """Back to the stage `ran`, with new end-stage fields (`recovered`)."""
    conductrec.update_story(flow, sid, stage='ran', **recovered(story))
    note(flow, f'story {sid} has a commit that is not published: the conductor publishes it',
         'the merge takes the published commit and its request, so its checks must run first')


def go_on(flow, sid, event):
    """The commit of the newest fix attempt goes through the stages from `ran`, in the same cycle: one
    write, so a kill repeats the step or finds it done."""
    story = conductrec.story(conductrec.read(flow), sid)
    conductrec.update_story(flow, sid, stage='ran', ci=None,
                            fix=conductfix.with_taken(story, event))


def prepare(flow, sid, event):
    """Before a new fix attempt: the saved work of an open merge comes back, and the progress gets the
    two commits of the conflict (`conductprogress.fix_commit` compares with them)."""
    work = openmerge.story_work(flow, sid)
    if event == MERGE:
        conductprogress.save_conflict(flow, sid)
    return work


def fix(conductor, sid, story, event, facts, gone=None):
    """One step of the fix cycle of the event (`conductfix.handle`): FIXED, USER, LATER, None while
    it waits or after its commit is taken (`go_on`), or the result of the stop path. gone: True when
    the user ended the cause."""
    subject = {'story': sid, **({'pr': facts['pr']} if event == CI else {})}
    out = conductfix.handle(
        conductor, sid, story, event, subject,
        functools.partial(conductfix.event_text, event, conductor.flow, sid, facts),
        functools.partial(ask, conductor, sid), gone,
        functools.partial(prepare, conductor.flow, sid, event))
    if out == conductfix.TAKEN:
        return go_on(conductor.flow, sid, event)
    return None if out == conductfix.WAIT else out


# the merge -----------------------------------------------------------------------------------

def recheck(flow, sid, why='old checks do not count'):
    """A publish came after the checks: back to the stage `ci` for the new commit. The stage, the
    new CI record and the fix cycles (`recovered`) are one write, so a kill repeats it or finds it
    done."""
    step, story = step_of(flow, sid), conductrec.story(conductrec.read(flow), sid)
    if not step.get('pr'):  # a publish that a kill stopped before its request ends first
        return publish_again(flow, sid, story)
    new = conductci.wait_for(story, step['pr'], step.get('published_sha'))
    conductrec.update_story(flow, sid, stage='ci', **dict(recovered(story), ci=new))
    note(flow, f'story {sid} has a new commit: its checks start again', why)


def merge_now(conductor, sid, ci=None):
    """`design merge` of the published commit: MERGE when it stopped on a conflict, else the result
    of the stage (a refusal asks). ci: the CI record whose commit and request passed its checks."""
    flow, ci = conductor.flow, ci or {}
    out, problem = conductpush.merge_story(flow, sid, ci.get('sha'), ci.get('url'))
    if out.get('changed'):
        return recheck(flow, sid)
    if out.get('waits'):
        return base_goes_first(flow)
    if problem:
        return refused(conductor, sid, 'merge', problem)
    if not out.get('merged'):
        note(flow, f'the merge of story {sid} stopped on a conflict',
             f"{len(out.get('conflicts') or ())} conflict file(s)")
        conductprogress.save_conflict(flow, sid)
        return MERGE
    ready = ', '.join(out.get('ready') or ())
    note(flow, f'the conductor merged story {sid}',
         f'the next pass starts the ready stories: {ready}' if ready else 'no other story is ready')
    return None  # the next pass closes it


def base_goes_first(flow):
    """The story merges wait for the merge of the base: one note, and a later pass tries again."""
    if not conductprompt.logged(flow, kind='note', text=BASE_FIRST):
        note(flow, BASE_FIRST, 'a fix attempt of the epic goes on with it')


def merge_stage(conductor, sid, step, story, info):
    """The stage `merge`: merge the published commit. A conflict goes to the fix cycle until its
    decision settles. A conflict that the user resolved and published, or merged on the host, merges
    with no decision. The commit of a used attempt (`taken`) merges first too: only a new conflict
    starts the next attempt. The story can be `behind`: a push while a question waits, or a publish
    of a fix that did not end. A merge that a kill stopped (`merging`) goes on with its own commit.
    With a merge of the integration branch open in the story worktree, an attempt finishes it
    first."""
    flow, entry = conductor.flow, conductfix.entry_of(story, MERGE)
    if openmerge.base_first(flow, info):  # `design merge` of a fix model is refused too
        return base_goes_first(flow)
    on_host = functools.partial(conductpush.in_epic, flow, step.get('published_sha'))
    held = step.get('state') != 'merging' and conflicted(step) \
        and openmerge.open_base(info, sid, step.get('worktree'))
    if (not conductfix.used(entry) or conductfix.is_taken(entry)) and not entry['exhausted'] \
            and not held:
        hit = conflicted(step) and step.get('conflict_sha') == step.get('published_sha')
        # `design merge` starts with the commit that conflicted only when the epic has it
        there = hit and (step.get('state') == 'merging' or on_host())
        if not there and step.get('state') != 'merging' \
                and conductpush.behind(flow, sid, step, story['run_session']):
            return publish_again(flow, sid, story)
        if there or not hit:
            found, ci = (True, None) if there else conductci.merge_ci(step, story, on_host)
            if not found:  # a push repaired the conflict: the checks of the new commit come first
                return recheck(flow, sid, 'the push that repaired the conflict has no checks yet')
            out = merge_now(conductor, sid, ci)
            if out != MERGE:
                return out
            step = step_of(flow, sid)
    epic = info.get('epic') or {}
    out = fix(conductor, sid, story, MERGE, {
        'session': story['run_session'], 'branch': epic.get('branch'),
        'worktree': epic.get('worktree'), 'conflicts': step.get('conflicts')}, on_host)
    if out == conductfix.FIXED:  # the model merged it: the next pass closes it. Else the epic on
        # the remote has the commit: the user merged it there, or `design merge` stopped after it
        out = merge_now(conductor, sid) if step_of(flow, sid).get('state') != 'done' else None
    return None if out == MERGE else out


def close(flow, sid, step, story):
    """The end of a merged story: its decision model ended, its open question is cancelled, and the
    cleanup gets one more try."""
    why = f'story {sid} is merged'
    if not conductfix.settled(flow, sid, story, why):
        return None  # the next pass looks again
    if not step.get('cleaned') or conductpush.open_op(flow, 'merge', sid):
        out, problem = conductpush.merge_story(flow, sid)
        kept = problem or '; '.join((out.get('cleanup') or {}).get('kept') or ())
        if kept:
            note(flow, f'the cleanup of story {sid} is not complete', kept)
    mark_ended(flow, sid, story, step)
    return None


# the driver questions of the end stages ------------------------------------------------------

def refused(conductor, sid, why, problem):
    """A refused publish or merge: its problem goes to the flow log, and the story asks. With no
    network it asks nothing, and the next pass tries again."""
    if conductpush.offline(conductor.flow, f'{why} of story {sid}', problem):
        return None
    note(conductor.flow, f'the conductor could not {why} story {sid}', problem)
    return ask(conductor, sid, why)


def ask(conductor, sid, why, result=None):
    """Ask the driver question `why` of the story once (an open one with the same text is reused).
    result: the class of `ci-other`."""
    flow = conductor.flow
    qid = conductprompt.driver_question(
        flow, ask_text(why, flow, sid, result), [STOP_FLOW, TRY_AGAIN],
        conductstop.reason_of(flow, sid, ASKS[why]), about=f' of story {sid}',
        recommend=conductstop.timer(flow, sid))
    if qid is None:
        return conductor.result('quiet', reason='the flow is quiet')
    conductrec.update_story(flow, sid, ask={'qid': qid, 'why': why, 'session': None})
    return None


def drop_ask(flow, story, why):
    """Cancel the open driver question of the story: nobody needs its answer now."""
    q = conductprompt.find_question(flow, (story['ask'] or {}).get('qid'))
    if q is not None and flows.unanswered(q):
        questions.cancel(flow, why, qid=q['qid'])


def wait_ask(conductor, sid, story):
    """Act on the answer to the driver question of the story. `Try again` resets the cause first (a
    new fix cycle, a new read of the checks) and clears the question after it, so a kill between
    the two repeats the reset. Each other answer runs the stop path (`conductstop.stop_story`): the
    user stops the flow, and the timer blocks this story only."""
    flow, asked = conductor.flow, story['ask']
    q = conductprompt.find_question(flow, asked.get('qid'))
    if q is not None and flows.unanswered(q):
        return None
    answer, why = conductprompt.chosen(q), asked.get('why')
    if conductanswer.free_text(q, answer):  # a question with no timer: a free reply is `Try again`
        answer = TRY_AGAIN
    if answer != TRY_AGAIN:
        return conductstop.stop_story(
            conductor, sid, f"the driver question {asked.get('qid')}: {answer or 'no answer'}", q,
            functools.partial(conductstop.reask_story, conductor, sid, asked, q))
    if why in (CI, MERGE):
        conductfix.renew(flow, sid, why, q)
    if why in (CI, 'ci-other'):  # the user can have pushed a fix
        conductci.reset(flow, sid, step_of(flow, sid).get('published_sha'))
    conductrec.update_story(flow, sid, ask=None)
    note(flow, f"the answer to the driver question {asked.get('qid')} of story {sid}: {answer}",
         'the conductor goes on', question=asked.get('qid'))
    return None

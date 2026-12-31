"""The end of a story and of the epic in the conductor (Story 12): the end rule and the end stages.

`conductstory` calls this module for each story that its run finished, and after each pass. The
end stages need no worker, no chat and no model of their own:

    run done: `ran` ──► publish ──► `ci`: poll ──► `merge`: design merge ──► `done` in flow.json
                          │              │  │         │        │                     │
      the remote has no   │       failed │  │ no      │ no     │ conflict            ▼
      host: no checks     └─► `merge`    ▼  ▼ proof   │ proof  ▼           close: the decision
                              `ci-failed`   problem,  ▼     `merge-conflict`  ended, the cleanup
                              decisions     `blocked` `ci`  decisions         again ──► `ended`
                                                       ▲       │ `fixed`: a published resolution
                                                       └───────┘

    after the pass ──► all_ended ──► last_look ──► the epic gate (`conductepic`) ──► flow `done`
                                        │                  │
                                        │                  └─ no story is merged: no request
                                        └─ a story merged, or a look has no result yet: next pass

Note: a pass does one step of each story. The last look and the epic gate run when each story ended.

Rules (the end rule has its own in `conductover`):
- The `merge-conflict` decision publishes a resolution and merges nothing. Its commit is a new one:
  it gets its own CI record, its checks and its proof, then the conductor merges it (`resolution`).
- After a publish to another request, a `ci-failed` decision that goes on ends first: no check of
  the old or the new request merges or blocks a story that its model still works on. Its end
  `unrecovered` blocks the story. The stop answer of the user to its question comes before the result
  of the new request (`stop_answer`), and checks that pass cancel the question.
- A kill never does a step twice: `publish_run` and `merge_step` are journaled, each pass reads
  `flow.json` again, and a `done` story merges no more. Stage and CI record: one write.
- Nothing is published over an open merge of the story worktree. A merge of the integration branch
  stays: the story gets its conflict (`conflicts`, `conflict_sha`) and the stage `merge`, where a
  `merge-conflict` attempt finishes it (`openmerge.settle_worktree`). Another merge is saved and
  aborted first.
- The merge takes the published commit, and only with a proof (`proof_of`): the CI record of this
  commit and request permits the merge (`commits[sha]`), the epic on the host has the commit, the
  remote has no host, or a kill stopped this merge. Else `recheck` waits for the checks. A failure of
  an older commit needs no fix (`conductci.stale`). A story that had a conflict reads its checks
  strict. A story with another commit (a hand-pushed fix), or with a publish that did not end
  (`conductpush.behind`), goes back to `ran`.
- Each end stage writes what the driver verified into `progress` of the story record: `publish`,
  `conflict` and `merge`. The result of the checks is in the CI record of the commit. A new cycle
  keeps both.
- A fix model that ended with no result can have made its commit (`conductfix.TAKEN`). The story
  goes to `ran` with that commit and the same cycle (`go_on`): publish, checks, merge. Until the
  cause comes back, a new publish and a new CI wait keep the cycle (`recovered`).
- A story with no proof (`no_proof`) asks nothing: a required check got no runner, did not end or was
  skipped, nobody can read the checks, the request was closed, or no fix attempt is left. The driver
  writes a problem with the action of the owner, and blocks this story only, with the commit in the
  step field `no_proof`. A conflict of the story is saved (`saved_conflict`). The request stays open.
- `last_look` reads the checks of each such commit one more time when no other work is left. Checks
  that permit the merge now merge the story, and the next pass starts its dependents. The mark in
  `flow.json` comes after the stored result, and the merge after the mark, so a kill loses no read
  and no merge.
- A newer run of the story replaces the work: the story goes back to the stage `run`. It, a requeue
  and an end with no merge stop the fix model and cancel the open question (`release`).
- A publish follows the retry rule (`publishretry`): a temporary error gets new tries, and only the
  last one asks. A closed request asks nothing: the story gets no proof.
- With no network, a refused publish or merge asks nothing: a later pass tries it again. Else it, and
  the end of the `merge-conflict` cycle, get one driver question (`ask`, fixed text and ids only).
  `Try again` resets the cause first and clears the question after it. Each other answer runs the
  stop path: the user stops the flow, and the timer (or a cancel) blocks that story only
  (`conductstop`). An open question `ci-failed` or `ci-other` of an older driver is still handled.
- The end of the epic is `conductepic` (the gate: the base into `epic/<slug>`, the final request and
  its checks) and `flowend`, also when a story failed or is blocked. The questions of the epic step
  are in the record field `epic` ({pr, ask}), not in `ask` (`conductepicask`). The virtual story
  `epic` uses `renewed`, `drop_ask` and `changes_open` of this module.
- A change request that still has work (`changeapply.route`, Story 13) holds `epic` and `finish`: no
  epic step and no final pull request start. A batch owns its story (`changeapply.owns`):
  `conductstory` runs no stage of it, so no publish, CI wait or merge (`ran`, `ci`, `merge`).
- A story merge waits while the merge of the base into the integration branch is not complete
  (`openmerge.base_first`): no merge, no new fix attempt and no question. Before a fix attempt, the
  newest saved work of an open merge comes back into the story worktree (`openmerge.story_work`).
- Nothing runs in a quiet or finished flow, and nothing goes through `wake.deliver`.

Layer: it imports `changeapply`, `ciwait`, `common`, `conductanswer`, `conductasks`, `conductci`,
`conductfix`, `conductover`, `conductprogress`, `conductprompt`, `conductpush`, `conductrec`,
`conductstop`, `decide`, `epicmerge`, `flowdone`, `flows`, `openmerge`, `publishretry` and `retry`.
`conductstart`, `conductstory`, `flowend`, `conductepicask`, `conductepicpush`, `conductepic`,
`conductsimple` and `simpleend` import it.
"""
import functools

from . import (
    changeapply, ciwait, common, conductanswer, conductasks, conductci, conductfix, conductprogress,
    conductprompt, conductpush, conductrec, conductstop, decide, epicmerge, flowdone, flows,
    openmerge, publishretry, retry)
from .conductasks import (  # the fixed texts and the problem of a missing proof
    ASKS, CI_OTHER, PROOF, REFUSED, STOP_FLOW, TRY_AGAIN, WHYS, WITH_NO_PROOF, ask_text, proof_key,
    solve_problems, write_problem)
from .conductover import (  # the end rule; the callers of this module use its names here
    STAGES, SWITCH, all_ended, changes_open, conflicted, drop_ask, enabled, end_stage, ended,
    finish, live_sessions, mark_ended, merged, recovered, renewed, solve_stories, stop_answer)

CI, MERGE = conductfix.CI, conductfix.MERGE  # the events, and the `why` of their limit question
BASE_FIRST = 'the story merges wait for the merge of the base into the epic branch'  # a note

note = conductprompt.note


# the end stages ------------------------------------------------------------------------------

def owns(story):
    """True when `visit` runs the story: it has a driver question of this module, or it has no
    question and its run is over. A question of another module stays with that module."""
    if not enabled():
        return False
    asked = story['ask']
    return asked.get('why') in WHYS if asked else story['stage'] in STAGES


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


step_of = publishretry.step_of


# the publish ---------------------------------------------------------------------------------

def publish_stage(conductor, sid, step, story, info):
    """The stage `ran`: one try of the publish, then the wait for its checks (`publishretry`). A
    merge of the integration branch that is open in the worktree ends first."""
    flow = conductor.flow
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
    kind, problem = publishretry.story_stage(flow, sid, step, story)
    if kind == publishretry.CLOSED:
        return no_proof(flow, sid, 'closed')
    return refused(conductor, sid, 'publish', problem) if kind == publishretry.REFUSED else None


# the checks ----------------------------------------------------------------------------------

def ci_stage(conductor, sid, step, story, info):
    """The stage `ci`: at most one read of the host in a pass, then the result of the commit."""
    flow, began = conductor.flow, common.now()
    cycle = conductfix.entry_of(story, CI)
    ref = conductfix.unsaved(flow, CI, {'story': sid, 'pr': (story['ci'] or {}).get('url')}, cycle)
    if ref:  # a kill came before its ref was saved: its model can work, so no result counts now
        conductfix.keep(flow, sid, CI, cycle, ref)
        return None
    kept = (story['ci'] or {}).get('url')
    if kept and kept != step.get('pr') and conductfix.is_open(story, CI):
        # a publish replaced the request while a `ci-failed` decision goes on: its model can work,
        # so no check of either request counts, and only the decision goes on until its end
        view = decide.advance(conductfix.entry_of(story, CI)['refs'][-1])
        if view.get('state') not in decide.ENDED:
            return None
        if view['state'] == decide.UNRECOVERED and not conductfix.idle(story):
            # its record is lost, and its model can still run: the story gets no merge
            return ci_fix(conductor, sid, story, kept, story['ci'])
    # a later publish can have a new request: it gets its own field `ci`
    story = conductci.begin(flow, sid, step.get('pr') or kept, step.get('published_sha'))
    entry = conductci.poll(flow, sid, story, step, strict=conflicted(step))
    old, step = step, step_of(flow, sid)
    if (step.get('state'), step.get('pr')) != (old.get('state'), old.get('pr')):
        return None  # the story or its request changed during the read: the next pass looks again
    result, url = entry['result'], story['ci']['url']
    fresh = result or (entry['polled'] or 0) >= began and not entry['offline']
    pushed = fresh and entry['cause'] == ciwait.OTHER_HEAD \
        and conductpush.behind(flow, sid, step, story['run_session'])
    if pushed or result != 'failed':  # a new request: `fix` does not see the question any more
        over = pushed or result in ciwait.MERGEABLE
        q = stop_answer(flow, story, f'the checks of story {sid} need no fix now' if over else None)
        if q:
            return conductstop.stop_story(conductor, sid, f'{CI} decision stopped', q)
    if pushed:
        return publish_again(flow, sid, story)  # a push of the user: no wait until `ci_wait` ends
    if result in ciwait.MERGEABLE:
        # a commit that a fix attempt left passed: its cycle is over
        return to_merge(flow, sid, step, story, f'the result of its checks: {result}',
                        **conductfix.over(flow, sid, story))
    if conductci.stale(story['ci'], step.get('published_sha')) \
            and (result != 'failed' or conductfix.idle(story)):
        # the wait is of an older commit: no fix, and no block. The used attempts stay
        return recheck(flow, sid, fix=story['fix'])
    if fresh and result != 'failed' and entry['merge'] == 'conflict' \
            and entry['cause'] != ciwait.OTHER_HEAD:
        files = conductpush.epic_conflicts(flow, step.get('published_sha'))
        if files:  # the host runs no checks for this request: no wait for them
            problem = conductpush.take_epic(flow, sid)  # the fix model merges the local branch
            return refused(conductor, sid, 'merge', problem) if problem \
                else conflict_found(flow, sid, step, files)
    if result is None:
        return None
    if result != 'failed':
        return no_proof(flow, sid, proof_key(entry, url), entry)
    out = ci_fix(conductor, sid, story, url, entry)
    if out not in (conductfix.FIXED, conductfix.USER, conductfix.LATER):
        return out
    # a new field `ci` goes into the same write as the stage: a kill never leaves the stage `ci`
    # with a fix that counts for later checks. It has the commit and request that the check read
    step, found = step_of(flow, sid), conductfix.checked(flow, sid, story)
    if found is None:  # the record of the decision cannot be read: no commit is verified
        return None
    sha, pr = found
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
    # the checks of the fix need the user: the next read of them blocks the story
    conductrec.update_story(flow, sid, **dict(renewed(story), ci=ci))
    return None


def ci_fix(conductor, sid, story, url, entry):
    """One step of the `ci-failed` cycle for the request url with the CI record entry (`fix`)."""
    flow = conductor.flow
    return fix(conductor, sid, story, CI,
               {'session': story['run_session'], 'pr': url, 'checks': entry},
               lambda event: no_proof(flow, sid, 'failed', entry,
                                      tries=conductfix.times(flow, sid, event)),
               functools.partial(conductpush.new_on_remote, flow, sid))  # a push of the user


def conflict_found(flow, sid, step, files):
    """The published commit conflicts with the integration branch: block the story as a stopped
    `design merge` does, then the stage `merge`. A kill between the writes does both again. None."""
    try:
        flows.set_step(flow, sid, 'blocked',
                       reason=f"merge conflict with the integration branch: {', '.join(files[:5])}",
                       extra={'conflicts': files, 'conflict_sha': step.get('published_sha')})
    except flows.FlowError:  # the story ended meanwhile: the next pass looks again
        return None
    conductprogress.save_conflict(flow, sid)
    conductrec.update_story(flow, sid, stage='merge')
    note(flow, f'the request of story {sid} has a conflict: no wait for its checks',
         f'{len(files)} conflict file(s)')
    return None


def no_proof(flow, sid, key, entry=None, tries=()):
    """No check result permits the merge of the published commit of the story: write the problem with
    the action of the owner, then block this story only. It asks no question, and the request stays
    open. key: the reason in `WITH_NO_PROOF`; entry: the CI record of the commit, for the names of the
    checks; tries: the time of each fix attempt. None."""
    step = step_of(flow, sid)
    sha = step.get('published_sha')
    # the record of the commit keeps that the story had a conflict: the block saves `conflicts`
    conductci.renew(flow, sid, step.get('pr'), sha, strict=conflicted(step))
    block(flow, sid, step, key, entry, tries, no_proof=sha)
    return None


def block(flow, sid, step, key, entry=None, tries=(), **extra):
    """The problem of the story for the reason key, then the step `blocked`. A kill between the two
    writes the problem no second time. extra: more fields of the step."""
    what, action, _ = WITH_NO_PROOF[key]
    write_problem(flow, sid, step.get('published_sha'), step.get('pr'), key, entry, tries,
                  f'the merge of story {sid}')
    try:
        flows.set_step(flow, sid, 'blocked', extra=extra,
                       reason=f'{what}. The action: {action}. To do the story again: '
                              f'{conductstop.command(flow, sid)}')
    except flows.FlowError:  # the story ended meanwhile (merged or failed): nothing to block
        return
    note(flow, f'the conductor blocks story {sid} only, and the flow goes on', what)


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


def fix(conductor, sid, story, event, facts, spent, gone=None):
    """One step of the fix cycle of the event (`conductfix.handle`): FIXED, USER, LATER, None while
    it waits or after its commit is taken (`go_on`), or the result of the stop path. spent(event):
    what comes when no attempt is left; gone: True when the user ended the cause. CLOSED (its record
    is lost, but its work is done) ends here: a merged story goes on, and a new commit gets its checks
    before a merge (`recheck`), as the commit of a used attempt (`taken`)."""
    subject = {'story': sid, **({'pr': facts['pr']} if event == CI else {})}
    out = conductfix.handle(
        conductor, sid, story, event, subject,
        functools.partial(conductfix.event_text, event, conductor.flow, sid, facts),
        spent, gone,
        functools.partial(prepare, conductor.flow, sid, event))
    if out == conductfix.TAKEN:
        return go_on(conductor.flow, sid, event)
    if out == conductfix.CLOSED and step_of(conductor.flow, sid).get('state') != 'done':
        return recheck(conductor.flow, sid, fix=conductfix.with_taken(story, event))
    return None if out in (conductfix.WAIT, conductfix.CLOSED) else out


# the merge -----------------------------------------------------------------------------------

def recheck(flow, sid, **fields):
    """The published commit has no proof for its merge: back to the stage `ci`. The stage, the new
    field `ci` and the fix cycles (`recovered`) are one write, so a kill repeats it or finds it done.
    The wait of a commit that has a CI record goes on, with its old start. fields: more fields of the
    same write."""
    step, story = step_of(flow, sid), conductrec.story(conductrec.read(flow), sid)
    if not step.get('pr'):  # a publish that a kill stopped before its request ends first
        return publish_again(flow, sid, story)
    ci = conductci.renew(flow, sid, step['pr'], step.get('published_sha'),
                         strict=conflicted(step))
    conductrec.update_story(flow, sid, stage='ci', **{**recovered(story), 'ci': ci, **fields})
    note(flow, f'story {sid} waits for the checks of its published commit',
         'the merge takes only a commit whose checks permit it')


def proof_of(flow, step):
    """{sha, url} of the published commit when `design merge` can take it now, or None. The checks of
    this commit and request permit it, or it needs no checks: a kill stopped its merge, its remote
    has no host, or the epic on the host has it already (then the request does not matter)."""
    sha = step.get('published_sha')
    if conductci.merge_ci(flow, step):
        return {'sha': sha, 'url': step.get('pr')}
    goes_on = step.get('state') == 'merging' and step.get('merging_sha') == sha
    free = sha and (goes_on or conductpush.no_host(flow) or conductpush.in_epic(flow, sha))
    return {'sha': sha, 'url': None} if free else None


def merge_now(conductor, sid):
    """`design merge` of the published commit, or `recheck` when nothing proves its checks: MERGE
    when it stopped on a conflict, else the result of the stage (a refusal asks)."""
    flow = conductor.flow
    proof = proof_of(flow, step_of(flow, sid))
    if proof is None:
        return recheck(flow, sid)
    out, problem = conductpush.merge_story(flow, sid, proof['sha'], proof['url'])
    if out.get('changed'):
        return recheck(flow, sid)
    if out.get('waits'):
        return base_goes_first(flow)
    if problem:
        return refused(conductor, sid, 'merge', problem)
    return None if merge_note(flow, sid, out) else MERGE  # the next pass closes a merged story


def merge_note(flow, sid, out):
    """The note about a `design merge` that ended. True when it merged the story, False when it
    stopped on a conflict."""
    if not out.get('merged'):
        note(flow, f'the merge of story {sid} stopped on a conflict',
             f"{len(out.get('conflicts') or ())} conflict file(s)")
        conductprogress.save_conflict(flow, sid)
        return False
    ready = ', '.join(out.get('ready') or ())
    note(flow, f'the conductor merged story {sid}',
         f'the next pass starts the ready stories: {ready}' if ready else 'no other story is ready')
    return True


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
            and not held and not conductfix.unsaved(flow, MERGE, {'story': sid}, entry):
        hit = conflicted(step) and step.get('conflict_sha') == step.get('published_sha')
        # `design merge` starts with the commit that conflicted only when the epic has it
        there = hit and (step.get('state') == 'merging' or on_host())
        if not there and step.get('state') != 'merging' \
                and conductpush.behind(flow, sid, step, story['run_session']):
            return publish_again(flow, sid, story)
        if there or not hit:
            out = merge_now(conductor, sid)
            if out != MERGE:
                return out
            step = step_of(flow, sid)
    out = fix(conductor, sid, story, MERGE, {
        'session': story['run_session'], 'branch': (info.get('epic') or {}).get('branch'),
        'conflicts': step.get('conflicts')}, functools.partial(ask, conductor, sid), on_host)
    if out == conductfix.FIXED:
        out = resolution(conductor, sid)
    return None if out == MERGE else out


def resolution(conductor, sid):
    """The conflict of the story has its fix: a published resolution, whose checks come first
    (`recheck`), or a commit that needs none (`proof_of`): the user merged it on the host. The fix
    cycle ends before the merge: when the epic moved on, the new conflict gets its own cycle, also
    after a kill. A story that is `done` already is for `close`."""
    flow = conductor.flow
    if step_of(flow, sid).get('state') == 'done':
        return None
    story = conductrec.story(conductrec.read(flow), sid)
    conductrec.update_story(flow, sid, fix=renewed(story)['fix'])
    return merge_now(conductor, sid)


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


# the last look -------------------------------------------------------------------------------

def last_look(conductor, info):
    """Each story ended, and the epic gate comes next: read the checks of each story with no proof one
    more time, and merge a story whose checks permit it now. True when the gate must wait: a story
    merged, so the next pass starts its dependents, or a look has no result yet."""
    flow, steps = conductor.flow, info.get('steps') or {}
    if not enabled() or decide.flow_quiet(flow) or flowdone.flow_finished(info):
        return False
    solve_problems(flow, lambda sid: (steps.get(sid) or {}).get('state') == 'done',
                   'the story is merged')  # also of a merge that a kill stopped here
    solve_stories(flow, [sid for sid, step in steps.items() if step.get('state') == 'done'])
    waits = [late_merge(conductor, sid, step) for sid, step in steps.items()
             if step.get('state') == 'blocked' and step.get('no_proof')
             and step['no_proof'] == step.get('published_sha') and not changeapply.owns(flow, sid)]
    return any(waits)


def late_merge(conductor, sid, step):
    """The last look at one story with no proof. True: the epic gate waits for the next pass."""
    flow, sha = conductor.flow, step['no_proof']
    mark_ended(flow, sid, conductrec.story(conductrec.read(flow), sid), step)
    entry = conductci.last_read(flow, sid, step)
    if entry is None:
        return True  # no network, or the checks run again
    if entry['result'] not in ciwait.MERGEABLE:
        return False
    # the stage first: after a kill in the merge, or with a conflict, `merge_stage` goes on
    conductrec.update_story(flow, sid, stage='merge')
    out, problem = conductpush.merge_story(flow, sid, sha, step.get('pr'))
    if not problem and not out.get('changed'):
        if merge_note(flow, sid, out):
            retry.solved(flow, f'{PROOF}:{sid}:{sha}', 'the checks permit the merge now')
        return True
    if step_of(flow, sid).get('state') == 'merging':
        return True  # `merge_stage` tries it again, or asks
    conductrec.update_story(flow, sid, stage='ended')
    if out.get('changed') or conductpush.offline(flow, 'merge', problem, sid):
        return True
    note(flow, f'the conductor could not merge story {sid}', problem)
    block(flow, sid, step, REFUSED, tries=[entry['t'], common.now()])  # no `no_proof`: no new look
    return False


# the driver questions of the end stages ------------------------------------------------------

def refused(conductor, sid, why, problem):
    """A refused publish or merge: its problem goes to the flow log, and the story asks. With no
    network it asks nothing, and the next pass tries again."""
    if conductpush.offline(conductor.flow, why, problem, sid):
        return None
    note(conductor.flow, f'the conductor could not {why} story {sid}', problem)
    return ask(conductor, sid, why, problem)


def ask(conductor, sid, why, error=None):
    """Ask the driver question `why` of the story once (an open one with the same text is reused).
    error: the error text for its context; None: the failed checks or the conflict files."""
    flow = conductor.flow
    qid = conductprompt.driver_question(
        flow, ask_text(why, flow, sid), [STOP_FLOW, TRY_AGAIN],
        conductstop.reason_of(flow, sid, ASKS[why]), about=f' of story {sid}',
        recommend=conductstop.timer(flow, sid), why=why, sid=sid,
        error=error or conductasks.cause_of(why, flow, sid))
    if qid is None:
        return conductor.result('quiet', reason='the flow is quiet')
    conductrec.update_story(flow, sid, ask={'qid': qid, 'why': why, 'session': None})
    return None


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
    if conductanswer.free_text(q, answer):  # a free reply is `Try again`
        answer = TRY_AGAIN
    if answer != TRY_AGAIN:
        return conductstop.stop_story(
            conductor, sid, f"the driver question {asked.get('qid')}: {answer or 'no answer'}", q)
    if why == 'publish':
        retry.renew(flow, publishretry.STEP, sid, story['run_session'])
    if why in (CI, MERGE):
        conductfix.renew(flow, sid, why, q)
    if why in (CI, CI_OTHER):  # the user can have pushed a fix. A timer starts no new wait
        conductci.reset(flow, sid, step_of(flow, sid).get('published_sha'),
                        owner=conductanswer.by_of(q) == 'user')
    conductrec.update_story(flow, sid, ask=None)
    note(flow, f"the answer to the driver question {asked.get('qid')} of story {sid}: {answer}",
         'the conductor goes on', question=asked.get('qid'))
    return None

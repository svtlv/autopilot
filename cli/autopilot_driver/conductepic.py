"""The end of the epic in the conductor: the final pull request, and the gate before `done`
(Story 12, and Story 14 Part B).

`conductstory` calls `epic` when every story ended: it is merged, failed or blocked. With no merged
story, the flow ends with no request. Else the gate runs. Each pass of it reads the state again (the
remote only once for each `ciwait.POLL_S`, or at a new head of the branch: `epicready.sync_due`):

    a merged story ──► keep_open ──► dirty epic worktree? ──► wait (`epicdirty`), then the
                                           │                    request from the pushed commits
                                           ▼ clean
                                  merged request? ── yes ──► `merged`: end, or `epic-user`
                                           ▼ no
                                  sync: the base into epic/<slug>, pushed
                                           │ conflict ──► fix cycle `merge-conflict` (epic)
                                           ▼
                                  not published? ──► design publish (close=False)
                                           ▼
                                  read the final request (`epicready`)
        ready ──► the last look, then `done`       wait ──► nothing changes; read again later
        conflict ──► `merge-conflict`              failed ──► fix cycle `ci-failed` (epic)
        only the user can act, or no attempt left ──► one driver question (`conductepicask`)

Note: Git and the host are the state. A restart of the conductor reads them again: a merge that
exists is not made again, a push that exists is not repeated, a decision that exists is found
first, and an open question is reused. The last look is in `conductepicend`: each end of the flow
with an open final request comes after it, and a look that is not clean goes back to this gate.

Rules:
- Consent: the approval of the epic covers the merge of the base into `epic/<slug>` and the pushes
  to it (`epicsync`). No question asks for them. Never a rebase, a force push, a write to the base
  or a merge of the final request.
- Before the base comes in and before a publish, the gate reads the recorded final request
  (`mergedrequest.take`). A merged one gets no base merge and no new request (`merged`). When it
  lacks a part, a newer merged request of the branch counts. A request whose checks read `closed` is
  read the same way, because it can be merged without the head.
- The final request is the virtual story `epic` (`epicstory`): its record in `conductor.json` holds
  the `fix` cycles of the two events and the field `ci` ({url, t, sha}: the head of the branch that
  the gate waits for). The checks are in the CI record of this commit (`cicommit`), as for a story and
  for the check of a fix. So a new push has its own `ci_wait`, and no old result counts for it.
- A fix cycle that is open goes on first (`due`): while its decision goes on, and while the CI record
  says `failed`. After `LATER`, the gate reads the checks again. A cycle that ended with `FIXED` is
  renewed (`conductend.renewed`), so the next event starts a new cycle.
- Files that are not committed in the epic worktree hold the base merge and the publish. The
  conductor keeps them and looks again (step `worktree`, `epicdirty`). After the last try it opens
  the final request from the pushed commits (`epicdirty.from_pushed`), writes the open problems into
  it (`flowend.settle`) and asks `epic-publish`.
  While stories are left (`base_cycle`), it only asks. `Try again` gives new tries.
- Before an attempt of `merge-conflict`, the saved work of an earlier merge comes back into the epic
  worktree (`openmerge.epic_work`). While stories are left, `base_cycle` goes on with this cycle.
- A fix model that ended with no result can have made its commit (`conductfix.TAKEN`). The driver
  goes on with it in the same cycle: `land` pushes a merge that the model did not push, and the next
  sync pushes a fix of the checks. A new conflict or failed checks start the next attempt.
- A push of the user to `epic/<slug>` ends a fix cycle with no model (`conductepicpush`): the driver
  takes the commit, and the gate reads its checks. For `merge-conflict`, it must end the conflict.
- `wait` is no failure and no question: an unknown conflict state, checks that still run, a result
  of an older commit, a `none` read during a conflict, and a lost network. A sync or a publish that
  has no network for `network_wait` asks `epic-publish` (`conductpush.offline`).
- A result with no proof (`ciwait.NO_PROOF`) writes the problem of the final request, and then it
  asks `epic-user` (`no_proof`). At `ready`, the problem is solved.
- Each merge of the base makes a new head, whose checks start again. After `retry.base_limit` such
  merges at the top of the branch (`epicsync.base_merges`), the base comes in no more, and the
  driver judges the last head. A fix and `Try again` start this count again: they write the head
  into `base_since`. The last look can ask for one more merge (`last_merge`).
- The final publish and the base merge follow the retry rule (`publishretry`), each with its own
  count: a temporary error gets new tries, and only the last one asks. So the commits of a publish
  whose push failed are not pushed outside the rule. `Try again` of each question gives new tries.
- The flow is `done` only with a proof of the final request (`prhost.proof`): the publish saves it
  (`steps.publish_epic`), and the last look reads it again. A publish with no proof is a failed try, also
  when it has a request, and the last one asks `epic-user` with a text about the proof.
- No publish ends a flow with an open conductor record. The conductor passes `close=False` and closes the
  flow itself (`conductepicask.closed`, `flowend`). A manual `design publish` (`close=True`) only
  publishes (`flowdone.close_epic`): the gate still makes its last look and ends the flow. It ends the
  open question `epic-no-pr` (`conductepicask.opened_by_hand`), also when it did not end, so no
  timer finishes the flow without that look.
- While a problem of the flow is open, such as a blocked story, the request is a draft with the list of
  the problems (`flowend.blocking`). This draft is a success, and its checks are read as for a normal
  request. The driver never marks it ready before the last problem is solved.
- Before each try of the publish, the clean-up removes the merged work of the flow (`flowclean.tidy`).
  Only the epic branch and its worktree stay for the request. No result of it stops the publish.
- The conductor opens no new final request after a closed one, or after a merged one without the
  head of `epic/<slug>` (`prhost.existing_pr`): it asks `epic-user`.
- The news lines are notes with the key `epic_stage` (`epicstage`): `final checks`, `base merged
  into the epic branch`, `conflict corrected`, `checks corrected`, `ready to merge` and `waiting for
  the host`. `flow next`, `flow status`, `flow recover` and the report of a terminal read them. A line is
  written once for each change: a restart of the conductor repeats none (the ref of a fix is its
  decision, and the ref of a merge is its commit). A kill between a change and its line can lose it.
- No text holds repository text (only ids, the request, fixed words). None uses `wake.deliver`.

Layer: it imports `ciwait`, `common`, `conductasks`, `conductci`, `conductend`, `conductepicask`,
`conductepicend`, `conductepicpush`, `conductfix`, `conductpr`, `conductprogress`, `conductprompt`,
`conductpush`, `conductrec`, `epicdirty`, `epicready`, `epicstage`, `epicstory`, `epicsync`, `finalpr`,
`flowclean`, `flowdone`, `flowend`, `flows`, `mergedrequest`, `openmerge`, `publishretry` and `steps`.
Only `conductstory` imports it.
"""
import functools
from pathlib import Path

from . import (
    ciwait, common, conductci, conductend, conductepicask, conductepicend, conductepicpush,
    conductfix, conductpr, conductprogress, conductprompt, conductpush, conductrec, epicdirty,
    epicready, epicstage, epicstory, epicsync, finalpr, flowclean, flowdone, flowend, flows,
    mergedrequest, openmerge, publishretry, steps)
from .conductasks import (
    CI, EPIC_NO_PR, EPIC_PUBLISH, EPIC_USER, MERGE, MERGED_PARTS, UNPROVED, WITH_NO_PROOF, proof_key,
    write_problem)
from .conductepicask import ask_epic, epic_record, opened_by_hand, save_epic, wait_epic

EPIC = epicstory.EPIC_ID
GO = object()  # a step of the gate that holds nothing: the next step comes
NO_EPIC_PR = 'the conductor opens no epic pull request'  # the note of an epic with no merged story
NO_MERGE = 'no story is merged'
# the text of each news line of the gate (`epicstage` has the ids and the labels)
BASE_MERGED = epicstage.text(epicstage.BASE)
CONFLICT_FIXED = epicstage.text(epicstage.CONFLICT)
CHECKS_FIXED = epicstage.text(epicstage.CHECKS)
READY = epicstage.text(epicstage.READY)
WAITING = epicstage.text(epicstage.WAITING)
# the note of the limit of the base merges; the head is its reason
LAST_HEAD = 'the conductor merges the base into the epic branch no more and judges its last head'

note = conductprompt.note


def stage(flow, key, reason, ref=None, ever=False):
    """A news line of the gate (`epicstage.write`): a note with fixed text, ids and the key
    `epic_stage`. It is written once for each change: a line with the id and the ref of the last
    line is skipped, so a restart of the conductor repeats none. ever: once for the whole flow."""
    return epicstage.write(flow, key, reason, ref=ref, ever=ever)


# the end of the epic -------------------------------------------------------------------------

def epic(conductor, info):
    """The end of the epic when every story ended: True when the record can be `done`, else the
    result of the pass (None: a question waits, or the gate waits for the host). With no merged story
    there is nothing to publish: the flow ends with no request."""
    flow = conductor.flow
    if conductend.changes_open(conductor, info):
        return None  # no epic step and no final pull request before the change requests end
    if not conductend.enabled():
        return True
    info = flows.load_flow(flow) or info
    if info.get('state') == flows.DONE:
        return True
    if info.get('state') in flows.HELD_STATES:
        return None  # the next pass ends the conductor
    flowdone.write_stories(flow)  # each story with no merge has its problem before a publish
    if not any(step.get('state') == 'done' for step in (info.get('steps') or {}).values()):
        if not conductprompt.logged(flow, kind='note', text=NO_EPIC_PR):
            note(flow, NO_EPIC_PR, NO_MERGE)
        return flowend.close(flow, NO_MERGE) or None
    flowdone.keep_open(flow, info)
    saved = opened_by_hand(flow, info, epic_record(flow))
    asked = saved['ask']
    if asked:
        if asked.get('why') != EPIC_PUBLISH or not flowdone.epic_published(info):
            return wait_epic(conductor, asked)
        return checks(conductor, info, saved)  # the request can get ready alone
    return gate(conductor, info, saved)


def gate(conductor, info, saved):
    """One pass of the gate: a fix cycle that is open, the base, the request, then its checks."""
    flow = conductor.flow
    stage(flow, epicstage.FINAL,
          f"the epic branch {(info.get('epic') or {}).get('branch')} and its request", ever=True)
    end = conductor.end_held  # `merged` cleared `synced`: it reads the request after POLL_S only
    if end and common.now() - end[1] < ciwait.POLL_S and not saved.get('synced'):
        return None  # also no step of a fix cycle: each one would renew the hold
    for step in (open_cycle, base, request):
        out = step(conductor, flows.load_flow(flow) or info)
        if out is not GO:
            return out
    return checks(conductor, flows.load_flow(flow) or info, saved)


# the fix cycles of the epic ------------------------------------------------------------------

def due(rec, event):
    """True when the fix cycle of the event of the epic story must go on before anything else:
    it has an attempt, or its limit question is due. A cycle of `ci-failed` goes on while its
    decision is open, and while the last read of the gate says `failed`: after `LATER` the gate
    reads the checks first. rec: the conductor record."""
    story = conductrec.story(rec, EPIC)
    entry = conductfix.entry_of(story, event)
    if entry['exhausted'] or not conductfix.used(entry):
        return entry['exhausted']
    return event == MERGE or conductfix.is_open(story, event) or failed_now(rec, story['ci'])


def failed_now(rec, ci):
    """True when the checks of the head that the gate waits for failed, after the gate began to wait."""
    entry = conductrec.commit(rec, (ci or {}).get('sha')) or {}
    return entry.get('result') == 'failed' and (entry['polled'] or 0) >= ci['t']


def open_cycle(conductor, info):
    """GO, or the result of the step of the open fix cycle. A decision that a kill left with no ref
    counts too: its model can work in the epic worktree, so no other step comes before it."""
    rec = conductrec.read(conductor.flow)
    story = conductrec.story(rec, EPIC)
    for event in (MERGE, CI):
        if due(rec, event) or conductfix.unsaved(
                conductor.flow, event, epicstory.subject(event, info),
                conductfix.entry_of(story, event)):
            return cycle(conductor, event, info)
    return GO


def conflict_files(info, files=None):
    """The conflict files that the event text names: the given ones, else the unmerged files of an
    open merge in the epic worktree."""
    wt = epicstory.worktree_of(info)
    if files is None and wt and Path(wt).is_dir() and openmerge.merge_head(wt):
        files = epicsync.unmerged(wt)
    return list(files or ())


def base_cycle(conductor, info):
    """One step of the cycle `merge-conflict` while stories are left (a change or a requeue came
    after its start): their merges wait for it (`openmerge.base_first`). It asks no limit question:
    the story merges go on then, and the gate asks it later (`open_cycle`). A refused sync asks
    `epic-publish` here too: no story can merge before the user acts."""
    if not (conductend.enabled() and openmerge.base_first(conductor.flow, info)):
        return None
    asked = epic_record(conductor.flow)['ask']
    if asked and asked.get('why') == EPIC_PUBLISH:
        return wait_epic(conductor, asked)
    return cycle(conductor, MERGE, info, ask=lambda why, error=None:
                 ask_epic(conductor, why, error=error) if why == EPIC_PUBLISH else None)


def cycle(conductor, event, info, files=None, ask=None):
    """One step of the fix cycle of the event for the final request (`conductfix.handle` on the
    story `epic`): None while it waits or after its end, else the result of the stop path. ask: the
    question function, `ask_epic` by default. files: the conflict that the sync found now."""
    flow, rec = conductor.flow, conductrec.read(conductor.flow)
    ask = ask or functools.partial(ask_epic, conductor)
    story = conductrec.story(rec, EPIC)
    entry = conductfix.entry_of(story, MERGE)
    if event == MERGE and files is None and conductfix.is_taken(entry) \
            and not conductfix.unsaved(flow, MERGE, epicstory.subject(MERGE, info), entry):
        return land(conductor, info, story, ask)  # no newer model can work now
    facts = epicstory.facts(
        info, checks=conductrec.commit(rec, (story['ci'] or {}).get('sha')) if event == CI else None,
        conflicts=conflict_files(info, files) if event == MERGE else None)
    pushed = []

    def gone():
        if not pushed and conductepicpush.user_pushed(event, story, info):
            pushed.append(event)
        return bool(pushed)

    out = conductfix.handle(
        conductor, EPIC, story, event, epicstory.subject(event, info),
        functools.partial(conductfix.event_text, event, flow, EPIC, facts), ask, gone,
        prepare=functools.partial(prepare, flow) if event == MERGE else None)
    if out == conductfix.WAIT:
        return None
    if out == conductfix.FIXED and pushed:  # no decision made this commit, and nobody checked it
        return conductepicpush.take(conductor, story, info, ask)
    if out == conductfix.TAKEN:  # a new CI record: the sync pushes the commit, then its checks run
        ci = conductci.new(epicstory.pr_of(info), epicstory.head_of(info)) if event == CI \
            else story['ci']
        conductrec.update_story(flow, EPIC, ci=ci, fix=conductfix.with_taken(story, event))
        return None
    if out == conductfix.FIXED or out == conductfix.CLOSED and event == MERGE:
        return fixed(flow, event, story, info)
    if out == conductfix.CLOSED:  # nobody checked the new head: with no CI record the gate reads it
        conductrec.update_story(flow, EPIC, **conductend.renewed(story))
        note(flow, 'the conductor reads the checks of the epic again',
             'the record of its fix decision is lost')
        return None
    if out == conductfix.LATER:
        return later(flow, event, story, info)
    if out == conductfix.USER:  # the check of the fix read these checks a moment ago
        found = conductfix.checked(flow, EPIC, story)
        if found is None:
            return None  # the record of the decision cannot be read now
        sha, pr = found
        return no_proof(conductor, pr, sha, conductrec.commit(conductrec.read(flow), sha))
    return out  # the result of the stop path


def prepare(flow):
    """Before a new attempt of `merge-conflict`: the saved work of an open merge comes back, and the
    progress gets the two commits of the conflict."""
    work = openmerge.epic_work(flow)
    conductprogress.save_conflict(flow, EPIC)
    return work


def land(conductor, info, story, ask):
    """The committed merge of a used attempt: the sync pushes it, and the cycle is over. A base that
    moved and conflicts again starts the next attempt of the same cycle (`base`)."""
    out = base(conductor, info, ask)
    if out is not GO:
        return out
    return fixed(conductor.flow, MERGE, story, flows.load_flow(conductor.flow) or info)


def fixed(flow, event, story, info):
    """The fix of the event is done and checked: new cycles and a new field `ci` for the commit that
    was checked, in one write. The news line and the new count of the base merges come before it (the
    ref of the line is the decision), so a kill repeats the step and writes no second line. A decision
    whose record cannot be read has no verified commit: nothing changes, and the next pass looks
    again."""
    found = (epicstory.head_of(info), epicstory.pr_of(info)) if event == MERGE \
        else conductfix.checked(flow, EPIC, story)
    if found is None:
        return None
    sha, pr = found
    ref = conductfix.entry_of(story, event)['refs'][-1]
    conductfix.solve(flow, EPIC, story, f'decision {ref}', (event,))
    stage(flow, epicstage.CONFLICT if event == MERGE else epicstage.CHECKS, f'decision {ref}',
          ref=ref)
    save_epic(flow, base_since=sha)
    ci = conductci.new(pr, sha) if pr else None
    conductrec.update_story(flow, EPIC, **dict(conductend.renewed(story), ci=ci))
    return None


def later(flow, event, story, info):
    """The checks of a fix have no result yet (`conductfix.LATER`): the gate reads them again, with a
    new field `ci`. The conflict fix reads the remote again: a lost network waits, and a fix that
    the real state does not show starts the next attempt (a field `ci` that is newer than the
    model)."""
    pr = epicstory.pr_of(info)
    if event == MERGE:
        ok, why = epicstory.fixed(info)
        if ok:
            return fixed(flow, event, story, info)
        if why == 'lookup':
            return None
        sha = epicstory.head_of(info)
    else:
        found = conductfix.checked(flow, EPIC, story)
        if found is None:
            return None  # the record of the decision cannot be read now
        sha, pr = found
    conductrec.update_story(flow, EPIC, ci=conductci.new(pr, sha))
    return None


# the base ------------------------------------------------------------------------------------

def base(conductor, info, ask=None):
    """The base branch into `epic/<slug>`, pushed (`epicsync.sync`): GO when the branch has it.
    Files that are not committed hold this step and the publish (`epicdirty`). A conflict goes to
    the fix cycle `merge-conflict`, and a lost network waits (None). A temporary server error gets
    new tries (`publishretry`). The last one, or another refusal, asks the question `epic-publish`
    (ask: see `cycle`). After the limit of its merges the base stays out: the branch is only pushed.
    The last look can ask for one more merge (`last_merge`)."""
    flow = conductor.flow
    ask = ask or functools.partial(ask_epic, conductor)
    held = epicdirty.look(flow, info)  # before `sync_due`: each pass sees the files before a publish
    if held == epicdirty.WAIT:
        return None
    if held and not all(map(conductend.ended, (info.get('steps') or {}).values())):
        epicdirty.report(flow, info, {})  # `base_cycle`: no final request while stories are left
        return ask(EPIC_PUBLISH, error=epicdirty.DIRTY)
    if held:
        return from_pushed(conductor, info)
    saved = epic_record(flow)
    if not epicready.sync_due(saved.get('synced'), epicstory.head_of(info), common.now()):
        return GO  # the gate runs in each pass: the remote is read once for each POLL_S
    last = saved.get('last_merge') or {}
    takes = conductepicend.under_limit(flow, info, saved) or bool(last.get('due'))
    spent = {'last_merge': {'end': last['end'], 'due': False}} if last.get('due') else {}

    unclean = []

    def call():
        if all(map(conductend.ended, (info.get('steps') or {}).values())):
            found, problem = mergedrequest.take(flow)
            if problem:
                return {}, problem
            if found:
                return {'merged_request': found}, None
        try:
            out = epicsync.sync(flow, info, take_base=takes)
        except steps.HeldWorktree as exc:
            unclean.append(exc)
            return {}, conductprompt.problem_of(exc, '')
        except conductpush.REFUSALS as exc:
            return {}, conductprompt.problem_of(exc, '')
        return out, epicsync.OFFLINE if out['result'] == epicsync.OFFLINE else None

    def offline(problem):  # an unclean worktree: no try either, the next pass looks at it
        return bool(unclean) or problem == epicsync.OFFLINE \
            or conductpush.offline(flow, 'merge', problem, what=epicsync.WHAT)

    tried = publishretry.attempt(
        flow, EPIC, publishretry.sync_cause(info), call, offline,
        epicdirty.SKIPPED, own_only=True,
        **publishretry.epic_words(info, 'the merge of the base into {} did not end'))
    if tried.kind == publishretry.WAIT:
        return None
    if tried.kind == publishretry.SPENT:
        note(flow, 'the conductor could not bring the base into the epic branch', tried.problem)
        return ask(EPIC_PUBLISH, error=tried.problem)
    got = tried.out
    if 'merged_request' in got:
        return merged(conductor, got['merged_request'])
    if got['result'] == epicsync.CONFLICT:
        if spent:
            save_epic(flow, **spent)  # the open merge is the one more merge
        return cycle(conductor, MERGE, info, files=got['files'], ask=ask)
    if got['merged']:
        stage(flow, epicstage.BASE, f"{info['epic'].get('branch')}: {got['head']}",
              ref=got['head'])
    if spent and got['head'] == last.get('head'):  # also after a kill, a merge gives a new head
        spent = {'last_merge': None}  # the base did not move: a later move still gets the merge
    if not takes and not conductprompt.logged(flow, kind='note', text=LAST_HEAD,
                                              reason=got['head']):
        note(flow, LAST_HEAD, got['head'])
    with conductrec.edit(flow) as rec:  # no change of the state: only the time of this sync
        rec['epic'] = {'pr': None, 'ask': None, **(rec.get('epic') or {}),
                       'synced': {'head': got['head'], 't': common.now()}, **spent}
    return GO


def from_pushed(conductor, info):
    """The epic worktree stays dirty: the final request from the pushed commits, then the question
    of the epic step. None while the publish waits for a new try."""
    flow = conductor.flow
    got = epicdirty.from_pushed(flow, info)
    if got.kind == publishretry.WAIT:
        return None
    if got.out is None:  # no try was left, so none ran: the question of the last try
        return ask_epic(conductor, epic_record(flow).get('refused') or EPIC_PUBLISH, error=epicdirty.DIRTY)
    if 'merged_request' in got.out:
        return merged(conductor, got.out['merged_request'])
    if got.out.get('pr'):
        flowend.settle(flow)  # one try: the end of the flow writes the list of problems again
        note(flow, epicdirty.OPENED, got.out['pr']['url'])
    else:
        note(flow, epicdirty.NOT_OPENED, got.problem)
    why = EPIC_USER if got.out.get('request_state') else EPIC_PUBLISH  # closed or merged: the user
    save_epic(flow, refused=why)
    return ask_epic(conductor, why, error=got.problem or epicdirty.DIRTY)


# the final request ---------------------------------------------------------------------------

def request(conductor, info):
    """`AP design publish` with the text of `conductpr` and no close of the flow: GO when the pull
    request is open, else the result of the pass (the question, or None while it waits)."""
    why = open_request(conductor.flow, info)
    if isinstance(why, mergedrequest.Merged):
        return merged(conductor, why)
    if why:
        return None if why == publishretry.WAIT else ask_epic(
            conductor, why, error=epic_record(conductor.flow).get('error'))
    return GO if flowdone.epic_published(flows.load_flow(conductor.flow) or info) else None


def open_request(flow, info):
    """`AP design publish` with the text of `conductpr`, and `close=False`, under the retry rule
    (`publishretry`): None when the pull request is open (also one that exists), the
    `mergedrequest.Merged` of a merged one (no publish then), else the `why` of the question
    (`publishretry.WAIT`: none). While a problem of the flow is open, the request is a draft with
    the list of the problems, and this is a success. It is safe to run again after a kill."""
    if flowdone.epic_published(info):
        publishretry.solve(flow, EPIC)  # also after a publish by hand
        return None

    unclean, left, text = [], flowend.blocking(flow, info), conductpr.body(flow, info)
    if left:
        text = finalpr.with_part(text, finalpr.part(info, left))

    def call():
        found, problem = mergedrequest.take(flow)
        if problem:
            return {}, problem
        if found:
            return {'merged_request': found}, None
        flowclean.tidy(flow, leave=True)  # the merged work goes before the request opens
        try:
            out = steps.publish_epic(flow, body=text, close=False, draft=bool(left))
        except steps.HeldWorktree as exc:
            unclean.append(exc)
            return {}, conductprompt.problem_of(exc, '')
        except conductpush.REFUSALS as exc:
            return {}, conductprompt.problem_of(exc, '')  # {}: design publish was refused
        if out.get('proof_problem'):  # also with a request: the flow is not done with no proof
            return out, out['proof_problem']
        if out.get('pr') and (left or not out.get('draft')):  # else `gh pr ready` failed
            return out, None
        return out, common.one_line(out.get('skipped')) or 'the publish opened no pull request'

    def offline(problem):  # an unclean worktree: no try either, the next pass looks at it
        return bool(unclean) or conductpush.offline(flow, 'publish', problem)

    tried = common.now()  # a publish by hand after this start can end the question `epic-no-pr`
    got = publishretry.attempt(
        flow, EPIC, publishretry.epic_cause(info), call, offline, epicdirty.SKIPPED,
        **publishretry.epic_words(info))
    if got.kind == publishretry.WAIT:
        return publishretry.WAIT
    if got.kind == publishretry.SPENT:
        if got.out is None:  # no try was left, so none ran: the question of the last try
            return epic_record(flow).get('refused') or EPIC_PUBLISH
        if not got.out:
            why, said = EPIC_PUBLISH, 'the conductor could not publish the epic'
        elif got.out.get('proof_problem'):
            why, said = UNPROVED, 'the driver cannot prove the epic pull request'
        elif got.out.get('pr'):  # the request is there, so no timer finishes the flow without it
            why, said = EPIC_PUBLISH, 'the epic pull request stays a draft'
        else:  # a closed or merged request: only the user can act
            why = EPIC_USER if got.out.get('request_state') else EPIC_NO_PR
            said = 'the publish of the epic opened no pull request'
        note(flow, said, got.problem)
        save_epic(flow, refused=why, tried=tried, error=conductprompt.shortened(got.problem))
        return why
    conductpush.went_through(flow, EPIC)
    if 'merged_request' in got.out:
        return got.out['merged_request']
    pr, skipped = got.out['pr'], common.one_line(got.out.get('skipped'))
    note(flow, 'the conductor published the epic pull request',
         f"{pr['url']}: {skipped}" if skipped else pr['url'])
    return None


def checks(conductor, info, saved):
    """Read the final request for the head of its branch (`epicready.read`, at most one read of the
    host) and act: `ready` makes the last look and can end the flow, and `not_ready` acts on each other
    verdict."""
    flow = conductor.flow
    story = conductrec.story(conductrec.read(flow), EPIC)
    pr, head = epicstory.pr_of(info), epicstory.head_of(info)
    verdict = epicready.read(flow, pr, epicstory.worktree_of(info), head, story['ci'])
    if verdict['ci'] != story['ci']:
        conductrec.update_story(flow, EPIC, ci=verdict['ci'])
    if verdict['kind'] == epicready.READY:
        return conductepicend.ready(conductor, info, saved, verdict, head, not_ready)
    return not_ready(conductor, info, saved, verdict, head)


def not_ready(conductor, info, saved, verdict, head):
    """Act on a verdict for the head that is not `ready`: a conflict or failed checks go to their fix
    cycle, a wait changes nothing, and `user` asks. While the question of the epic step is open, each
    of them waits for its answer."""
    pr, kind = epicstory.pr_of(info), verdict['kind']
    if saved['ask']:
        return wait_epic(conductor, saved['ask'])
    if kind == epicready.WAIT:
        stage(conductor.flow, epicstage.WAITING, f"{pr}: {verdict['why']}")
        return None
    if kind == epicready.USER:
        return no_proof(conductor, pr, head, verdict['entry'])
    return cycle(conductor, MERGE if kind == epicready.CONFLICT else CI, info)


def no_proof(conductor, pr, sha, entry):
    """Nothing permits the merge of the final request pr at the commit sha, and no check failed: the
    problem with the action of the owner, the news line and the question `epic-user`. entry: the CI
    record of the commit. A kill between the steps writes nothing twice. A request that reads `closed`
    can be merged without the commit: `conductepicask.read_merged` looks first (`merged`)."""
    flow, key = conductor.flow, proof_key(entry, pr)
    if key == 'closed':
        tried = conductepicask.read_merged(flow)
        if tried.kind == publishretry.WAIT:
            return None
        if tried.kind == publishretry.SPENT:
            note(flow, 'the conductor could not read the final request', tried.problem)
            return ask_epic(conductor, EPIC_PUBLISH, error=tried.problem)
        if tried.out:
            return merged(conductor, tried.out)
    write_problem(flow, EPIC, sha, pr, key, entry, (), 'the end of the flow')
    stage(flow, epicstage.FINAL, f'{pr}: {key}', ref=epicstage.USER)
    return ask_epic(conductor, EPIC_USER, error=WITH_NO_PROOF[key][0])


def merged(conductor, found):
    """The recorded final request, or a newer one, is merged (`mergedrequest.take`). A complete one ends
    the flow at `ready`. One that lacks a part gets its problem and the question `epic-user`."""
    flow = conductor.flow
    save_epic(flow, synced=None)  # the next pass reads the request again
    if found.parts:
        mergedrequest.report(flow, found)
        stage(flow, epicstage.FINAL, f'{found.url}: {MERGED_PARTS}', ref=epicstage.USER)
        return ask_epic(conductor, MERGED_PARTS, mergedrequest.words(found))
    done = conductepicend.ready(conductor, flows.load_flow(flow), epic_record(flow),
                                {'why': conductepicend.MERGED}, found.checked, not_ready)
    if done is None:
        conductor.end_held = ((found.url, found.checked), common.now())
    return done

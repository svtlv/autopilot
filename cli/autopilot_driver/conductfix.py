"""The fix cycle of the end stages (Story 12): the decisions `ci-failed` and `merge-conflict`.

The end stages of a story call `handle` in each pass while the checks of its pull request failed,
or while a conflict stopped its merge:

    handle ──► is an attempt left in this cycle, or does an answer add one (`fixtries`)?
                  │ no ──► ask: the caller asks the limit question (`Stop the flow`, `Try again`),
                  │        or it blocks the story (`ci-failed` of a story: no question)
                  │                                    `Try again` ──► renew: a new cycle
                  ▼ yes, and `fix_retry_delay` is over
         ┌──► one decision model ──┬─► fixed: FIXED, the driver checked the fix. The caller waits
         │                         │      for the checks of a conflict fix, then it merges
         │                         ├─► asked: the queue question waits for its answer ──┐
         │                         ├─► gave-up: `Try the decision again` ───────────────┤
         │                         ├─► gave-up, but its commit is there: TAKEN. The     │
         │                         │      caller publishes, tests and merges that       │
         │                         │      commit. When the cause comes back ────────────┤
         │                         ├─► USER: only the user can change its checks        │
         │                         ├─► CLOSED: its record is lost, but its work is done │
         │                         ├─► its record is lost with no result: this story is │
         │                         │      blocked, or a driver question comes (epic) ───┤
         │                         ├─► LATER: its checks have no result yet. The caller │
         │                         │      reads them again, and then: they failed ──────┤
         │                         └─► a wrong `fixed`: the checks fail again, no merge ┤
         └──────────────────────────── the next attempt ◄───────────────────────────────┘

Note: one attempt is one decision model. A cycle has 1 + `fix_retries` attempts (`attempts`), and an
answer that accepts a retry can add one more. Each stop answer runs the stop path of the story: the
user stops the flow, a timer blocks this story only (`conductstop`). The retry of `decide` for a lost
result is inside one attempt and does not count. A fix that the driver checked and found wrong is a
used attempt: the next one starts with no question.

Rules:
- The story record keeps the cycle of each event in `fix` (`conductrec`): the decisions (`refs`),
  the attempts of the cycles before (`base`), the newest answer of the user (`answer`: [question,
  answer]; `answered`: a decision has it in its text), `exhausted` (the limit question is due) and
  `grant` (an accepted retry whose decision did not start yet).
  The attempts of this cycle are the refs after `base`.
- `fixtries` counts the attempts with the common rule and decides about the next one. An answer of
  the owner always gives one more attempt. An answer of the timer gives one more after the last
  attempt, one time for each event. `begin` writes the grant before the decision starts, and `handle`
  starts the attempt of a grant that a kill left open.
- The subject of an event never changes for a story (and its pull request). So `handle` looks first
  for a decision with an id above the last ref (`unsaved`): a kill between a start and the record
  write starts nothing twice. Its model can work, so this comes before `gone`. A new cycle never
  takes an old decision as its own. The final request of an epic can change, so `unsaved` also
  looks for the request of the CI record of the epic.
- `renew` is `Try again` of the limit question. The caller runs it before it clears the question.
  It can run twice with the same effect. The owner gets a new cycle, and the timer gets one more
  attempt of the same cycle, when its allowance is not used.
- The budget of the story (`story_decision_starts`) also ends the cycle: the same limit
  question. Only an answer of the owner adds the starts of one attempt to it.
- A question with no answer (it was cancelled) gives the limit question: no answer can be applied.
- A quiet flow starts nothing, and no decision moves on in it.
- `Try the decision again` first asks `gone`, and then it checks the real state again: the checks can
  pass now (slow checks, a fix of the user). Then the cause is gone, and no model starts.
- A decision that gave up can have its commit all the same: a time limit after the commit. So
  `gave_up` reads the real state (`conductprogress`) before it waits for the question, and also for
  a `fixed` that is not merged or has a new request. TAKEN cancels the question. The caller writes
  `taken` (`with_taken`: the ref of the used decision) in one write with the stage `ran`. The cycle
  and its attempts stay (`recovering`), and `handle` starts the next attempt only when the caller
  comes back with the same event. Failed checks of a fix, a stop of the user and a model that the
  user stopped (`AP stop`) are never TAKEN.
- A model repairs a failed check only. When the checks of a fix have no proof (`ciwait.NO_PROOF`: a
  job with no runner, the end of `ci_wait`, a host with no answer or a closed request), no attempt
  starts: USER. The caller reads the checks again and blocks the story, or asks for the epic.
- A check of a fix that has no result at the end of `ci_wait` asks no question
  (`decidecheck.NOT_FINAL`: a lost network). LATER gives the checks back to the CI wait of the caller,
  in the same cycle. A field `ci` that is newer than the start of the model shows that the caller read
  them again.
- The user can end the cause: `gone` of the caller (a push to the branch). The cycle asks it before
  each attempt, after an answer that accepts a retry, before a delayed retry of its model and before
  the limit question, and never while a model runs or a question waits. A stop answer comes first.
- The model of a conflict only makes and publishes the resolution. It never merges the story: FIXED
  says that the resolution is published (`decidecheck.resolved`), not that its checks pass.
- A story that needs no fix any more goes to `settled`: nobody answers the question of its open
  decision. The model of a merged story ends first. A story that a newer run, a requeue or an end
  with no merge took away stops its model: it would commit in the worktree of the new work. Its
  decision is abandoned (`decide.advance`): one that waits for a retry never starts it.
- `prepare` of the caller runs directly before the start of a new attempt: it puts the saved work of
  an open merge back (`openmerge`), and its result goes into the event text (`work_lines`).
- The event text holds the ids, the counts and the conflict files, for the model only. A driver
  question gets none of it. Nothing goes through `wake.deliver`.
- The final pull request of an epic is the virtual story `epic` (`epicstory`): the same cycle, the
  same `attempts`, the same checks of the real state (`decidecheck`) and the same limit question.
  Its model works in the epic worktree and pushes `epic/<slug>`: no rebase, no force push, no write
  to the base, and no `AP publish` (`epic_text`). The request of its `ci-failed` decisions is the
  final one (`request_of`), and `checked` gives the head of the branch. Its limit question has no
  timer (no other story can go on, `conductstop`).

Layer: it imports `conductanswer`, `conductheal`, `conductprogress`, `conductprompt`, `conductrec`,
`conductstop`, `decide`, `decidecheck`, `decidelost`, `decidetries`, `epicstory`, `fixtries`, `flows`,
`questions` and `retry`. Its callers are `conductend` and `conductepic`, which say what comes at the
limit (`ask`: their question, or the block of the story).
"""
from . import (
    conductanswer, conductheal, conductprogress, conductprompt, conductrec, conductstop, decide,
    decidecheck, decidelost, decidetries, epicstory, fixtries, flows, questions, retry)

CI, MERGE = 'ci-failed', 'merge-conflict'  # the events; also the `why` of their limit question
# the results of `handle` that are no stop
FIXED, WAIT, USER, LATER, TAKEN, CLOSED = 'fixed', 'wait', 'user', 'later', 'taken', 'closed'
ENTRY = {'refs': [], 'answered': False, 'answer': None, 'base': 0, 'exhausted': False,
         'taken': None, 'grant': None}
LIVE = ('starting', 'running', 'lost')  # the states of a decision whose model can still work
NO_MODEL = ('waiting', 'checking', 'asking')  # the open states of a decision with no live model
MAX_FILES = 20                 # the conflict files that the event text names
USER_STOP = 'session-stopped'  # the reason class of a model that `AP stop` ended

note = conductprompt.note
attempts, used = fixtries.attempts, fixtries.used


def entry_of(story, event):
    """The cycle entry of the event in the story record, with each field (a new copy)."""
    data = ((story or {}).get('fix') or {}).get(event)
    entry = {**ENTRY, **(data if isinstance(data, dict) else {})}
    return dict(entry, refs=list(entry['refs']))


def save(flow, sid, event, allowance=None, **fields):
    """Set fields of the cycle entry of the event in the story record sid (read again under the
    record lock); the new entry. allowance: the question that uses the extra attempt of the event,
    in the same write."""
    with conductrec.edit(flow) as rec:
        if not isinstance(rec.get('stories'), dict):
            rec['stories'] = {}
        story = conductrec.story(rec, sid)
        story['fix'] = {**story['fix'], event: dict(entry_of(story, event), **fields)}
        if allowance:
            story['allowance'] = {**story['allowance'], event: allowance}
        rec['stories'][sid] = story
    return entry_of(story, event)


def is_taken(entry):
    """True while the commit of the newest attempt of this cycle goes through the stages."""
    return bool(used(entry)) and entry['taken'] == entry['refs'][-1]


def with_taken(story, event):
    """The field `fix` of the story record after TAKEN: the newest decision of the event is used."""
    entry = entry_of(story, event)
    return {**story['fix'], event: dict(entry, taken=entry['refs'][-1])}


def over(flow, sid, story):
    """The checks of the published commit passed: the cycle `ci-failed` is over and its problem is
    solved. The field `fix` for the write of the caller: a later failure starts a new cycle, and an
    accepted retry that was not necessary goes. {} for a story with no such cycle."""
    if CI not in story['fix']:
        return {}
    solve(flow, sid, story, 'the published commit has no failed check', (CI,))
    refs = entry_of(story, CI)['refs']
    return {'fix': {**story['fix'], CI: dict(ENTRY, refs=refs, base=len(refs))}}


def solve(flow, sid, story, why, events=(CI, MERGE)):
    """The driver verified that the cause of the events is gone (`fixtries.solve`). It can run again
    after a kill."""
    for event in events:
        if event in story['fix']:
            fixtries.solve(flow, sid, event, entry_of(story, event), why)


def recovering(story):
    """True while the commit of an attempt goes through the stages: a new publish or a new CI wait
    keeps the cycles and their used attempts."""
    return any(is_taken(entry_of(story, event)) for event in story['fix'])


def times(flow, sid, event):
    """When each attempt of this cycle began, for the problem record of a story."""
    entry, found = entry_of(conductrec.story(conductrec.read(flow), sid), event), []
    for ref in entry['refs'][entry['base']:]:
        try:
            found.append(decide.read_record(*decide.parse_ref(ref))['created'])
        except decide.DecisionError:  # a lost record: the attempt has no time
            pass
    return found


def renew(flow, sid, event, q=None):
    """`Try again` of the limit question q: a new cycle of `attempts` decisions, with the grant of the
    owner for its first one. The refs stay, so the new cycle takes no old decision; the answer of the
    user stays for its first text. A timer gets no new cycle: its grant asks for one more attempt of
    this one. q None: a new cycle that no limit question asked for, with no grant."""
    entry = entry_of(conductrec.story(conductrec.read(flow), sid), event)
    grant = fixtries.grant_of(q) if q else None
    if grant and grant['by'] != fixtries.OWNER:
        return save(flow, sid, event, exhausted=False, grant=grant)
    return save(flow, sid, event, base=len(entry['refs']), exhausted=False, grant=grant)


def settled(flow, sid, story, why, stop=False):
    """Follow the newest decision of each event to its end and cancel its open question (why): no
    fix is needed any more, so it gets no new start. False while a decision model runs. A decision that a kill left with no
    ref in the record counts too. stop: stop a model that still runs, also while the record of
    its decision cannot be read; then False only when the stop failed or while that record cannot be
    read (the next call tries again), and a check of its fix is not waited for. A decision whose lost
    record has an end is over too."""
    done = True
    url = request_of(flow, sid, story)
    for event, subject in ((CI, {'story': sid, 'pr': url}), (MERGE, {'story': sid})):
        entry = entry_of(story, event)
        ref = unsaved(flow, event, subject, entry) or (entry['refs'] or [None])[-1]
        if ref is None:
            continue
        view = decide.advance(ref, abandon=True)
        if stop and view.get('state') in (*LIVE, decidelost.UNREADABLE) \
                and conductheal.stop_old(flow, sid, view['session'], why):
            view = decide.advance(ref)
        if view.get('state') not in decide.ENDED:
            # `unreadable` is not in NO_MODEL: nobody knows the end of that decision yet
            done = done and stop and view.get('state') in NO_MODEL
            continue
        if view['state'] == decide.UNRECOVERED and not decidelost.old_ended(view, why) and stop:
            done = False
        qid = view.get('qid' if view.get('outcome') == 'asked' else 'driver_question')
        q = conductprompt.find_question(flow, qid)
        if q is not None and flows.unanswered(q):
            questions.cancel(flow, why, qid=q['qid'])
    return done


def request_of(flow, sid, story):
    """The pull request that the `ci-failed` decisions of story sid name: the request of its CI
    record, or for the epic the final one of flow.json."""
    if epicstory.is_epic(sid):
        return epicstory.pr_of(flows.load_flow(flow))
    return (story['ci'] or {}).get('url')


def listed(files):
    """The lines of a file list, at most MAX_FILES files."""
    more = [f'- and {len(files) - MAX_FILES} more'] if len(files) > MAX_FILES else []
    return [*(f'- {conductprompt.short(f)}' for f in files[:MAX_FILES]), *more]


def place(flow, attempt):
    """`<attempt> of <attempts>`: an accepted retry can give more attempts than the limit."""
    return f'{attempt} of {max(attempt, attempts(flow))}'


def work_lines(work, target=None):
    """The lines about an open merge and its saved work (`openmerge.described`). target: the branch
    that the merge must bring in; an open merge can have an older commit of it."""
    lines = []
    if not work:
        return lines
    if work['open']:
        lines.append(f"A merge of the commit {work['open'][:12]} is open in this worktree. Its "
                     'staged files are finished work: continue this merge, and never abort it.')
        if work['files']:
            lines += [f"Its files with an open conflict ({len(work['files'])}):",
                      *listed(work['files'])]
        if target:
            lines.append(f'After its commit, merge {target} again when the branch does not have '
                         'the newest commit of it.')
    if work['back']:
        lines += ['The driver put the saved work of an earlier attempt back into the open merge '
                  f"({len(work['back'])} files):", *listed(work['back'])]
    if work['left']:
        lines += [f"The saved work of these files is not in the worktree ({len(work['left'])}):",
                  *listed(work['left'])]
    if work['folders']:
        lines += ['Read the saved work before you resolve a file. merge.json names each file and '
                  'its copy. The save folders:', *(f'- {folder}' for folder in work['folders'])]
    return lines


def epic_text(event, flow, facts, attempt, answer=None, work=None):
    """The event text of a fix attempt of the epic: its model works in the epic worktree and pushes
    the integration branch, with a normal push. It never rebases, never forces a push and never
    writes to the base (the consent of the epic covers the merge of the base into the branch)."""
    short = conductprompt.short
    branch, base, worktree = facts.get('branch'), facts.get('base'), facts.get('worktree')
    lines = [f'This is fix attempt {place(flow, attempt)} for the epic of flow {flow}.']
    if event == CI:
        checks = facts.get('checks') or {}
        count = f" ({checks['failed']} of {checks.get('total')} checks)" \
            if checks.get('failed') else ''
        lines += [f"The checks of the final pull request {facts['pr']} failed{count}.",
                  f'Find the cause, fix it in the epic worktree {worktree} (branch {branch}), run '
                  'the tests and commit.']
    else:
        files = facts.get('conflicts') or []
        lines += [f"The final pull request {facts['pr']} conflicts with its base branch {base}."
                  if facts.get('pr') else f'The base branch {base} cannot merge into {branch}.']
        if files:
            lines += [f'The conflict files ({len(files)}):', *listed(files)]
        lines.append(f'Work in the epic worktree {worktree} (branch {branch}). A merge of the base '
                     'can be open there: resolve it. Else fetch the base '
                     f"(git fetch {facts.get('remote')} {base}) and merge it (git merge "
                     'FETCH_HEAD). Resolve each file, run the tests and commit the merge.')
        lines += work_lines(work, base)
    lines.append(f"Push the branch with a normal push (git push {facts.get('remote')} {branch}). "
                 f'Never rebase, never force a push, and never write to the base branch {base}.')
    if answer:
        question, chosen = (short(t) for t in answer)
        lines += [f'The last decision asked: {question}', f'The answer: {chosen}',
                  'Apply this answer.']
    return '\n'.join(lines)


def event_text(event, flow, sid, facts, attempt, answer=None, work=None):
    """The event text of the job of one attempt. facts: `session` (the published run), then `pr`
    and `checks` ({failed, total}) for CI, or `branch` (the integration branch) and `conflicts` for
    MERGE. answer: [question, answer] of the user for this attempt. work: the open merge and the
    saved work of the worktree (`openmerge.described`). The epic has its own text (`epic_text`)."""
    if epicstory.is_epic(sid):
        return epic_text(event, flow, facts, attempt, answer, work)
    short = conductprompt.short
    lines = [f'This is fix attempt {place(flow, attempt)} for story {sid} of flow {flow}.']
    if event == CI:
        checks = facts.get('checks') or {}
        count = f" ({checks['failed']} of {checks.get('total')} checks)" \
            if checks.get('failed') else ''
        lines += [f"The checks of its pull request {facts['pr']} failed{count}.",
                  'Find the cause, fix it in the worktree of the story, run the tests and commit.']
    else:
        files = facts.get('conflicts') or []
        lines += [f"The merge of the story into {facts['branch']} stopped on a conflict. The "
                  f'conflict files ({len(files)}):', *listed(files)]
        lines.append(f"Merge {facts['branch']} into the story branch in the worktree of the story, "
                     'resolve each file, run the tests and commit.')
    lines += work_lines(work, facts['branch'] if event == MERGE else None)
    lines.append(f"Publish the new commit: AP publish {facts['session']} --step {sid}.")
    if event == MERGE:
        lines.append('Do not merge the story: the driver waits for the checks of this commit and '
                     'merges it.')
    if answer:
        question, chosen = (short(t) for t in answer)
        lines += [f'The last decision asked: {question}', f'The answer: {chosen}',
                  'Apply this answer.']
    return '\n'.join(lines)


def handle(conductor, sid, story, event, subject, text, ask, gone=None, prepare=None):
    """One step of the fix cycle of the event of story sid. subject: the subject of its decisions;
    text(attempt, answer, work): the event text of the next one; ask(event): what the caller does at
    the limit (a question, or the block of the story); gone(): True when the user ended the cause, so
    no attempt is necessary; prepare(): it gets the worktree ready before a new attempt starts, and
    its result is the work of the text. FIXED (the driver checked the fix, or the cause is gone),
    WAIT, USER (the checks of the fix need the user), LATER (they have no result yet), TAKEN (the
    attempt ended with no result, and its commit is there: the caller goes on with it), CLOSED (the
    record of the decision is lost, and the real state shows a new commit or a merge: nobody checked
    that commit), or the result of the stop path."""
    flow = conductor.flow
    entry = entry_of(story, event)
    if decide.flow_quiet(flow):
        return WAIT

    def attempt(**fields):
        state = fixtries.fail(flow, sid, event, entry)
        if state == 'waiting':  # `fix_retry_delay`
            return WAIT
        if gone and gone():
            return FIXED
        return begin(flow, sid, event, subject, text, ask, dict(entry, **fields), state, prepare)

    ref = unsaved(flow, event, subject, entry)
    if ref:  # a kill came before its ref was saved
        return keep(flow, sid, event, entry, ref)
    if entry['exhausted']:  # the limit question was not asked yet: a kill came first
        return ask(event) or WAIT
    # a new cycle: the outcome of the old one does not count. A grant: an accepted retry whose
    # decision did not start yet. Taken: its commit went through the stages, and the cause came back
    if not used(entry) or entry['grant'] or is_taken(entry):
        return attempt()
    ref = entry['refs'][-1]
    rec = decide.read_current(ref) if gone else None
    if rec and decidetries.due(rec) and gone():
        view = decide.advance(ref, abandon=True)  # the user ended the cause during the delay
        return FIXED if view.get('state') in decide.ENDED else WAIT  # WAIT: a resume runs
    view = decide.advance(ref)
    if view.get('state') == decide.CLOSED:
        return CLOSED
    if view.get('state') == decide.UNRECOVERED:
        return conductstop.unrecovered(
            conductor, sid, ref, view, f'{event} decision stopped',
            lambda found: replied(conductor, sid, event, entry, found, attempt, gone)) or WAIT
    if view.get('state') != 'settled':
        return WAIT
    if view.get('outcome') == 'fixed':
        return FIXED
    # given up as the cause ended, but a resume ran its model: its failure blocks nothing
    if gone and view.get('abandoned') and (view.get('outcome') == 'gave-up' or gone()):
        return attempt()
    if view.get('outcome') == 'asked':
        return asked(conductor, sid, event, entry, view, ask, attempt)
    if view.get('problem') in decidecheck.NOT_FINAL:
        return attempt() if read_after(story, view) else LATER
    return gave_up(conductor, sid, event, entry, view, attempt, gone)


def newest_record(story, event):
    """The record of the newest decision of the event, {} with no decision, or None while it cannot
    be read or counts no more. The decision that took the place of a lost one counts."""
    ref = (entry_of(story, event)['refs'] or [None])[-1]
    return decide.read_current(ref) if ref else {}


def tested(story):
    """The entries of the stage progress that the check of a fixed `ci-failed` decision proves:
    `publish`. The result of the checks is in the CI record of the commit."""
    rec = newest_record(story, CI)
    if not rec or not rec.get('sha'):
        return {}
    return {'publish': {'sha': rec['sha'], 'pr': rec.get('checked_pr')}}


def checked(flow, sid, story):
    """(commit, request) that the newest `ci-failed` decision read before it checked the fix, or
    the published ones now when no decision has them (the cause went away). A publish after the
    check is no part of it: the merge refuses another commit or another request. None when the
    record cannot be read now: its commit is not known, so the caller waits. The decision that took
    the place of a lost one counts (`decide.current`)."""
    rec = newest_record(story, CI)
    if rec is None:
        return None
    if rec.get('sha'):
        return rec['sha'], rec.get('checked_pr')
    info = flows.load_flow(flow) or {}
    step = epicstory.step_of(info) if epicstory.is_epic(sid) else \
        (info.get('steps') or {}).get(sid) or {}
    return step.get('published_sha'), step.get('pr')


def keep_sha(view):
    """Put the commit and the request that a check of the retry read (`sha`, `checked_pr` of the
    view) into the saved decision: `checked` reads them there, so a publish after the check is no
    part of the checked fix. False when the record cannot be read now, or counts no more (`checked`
    does not read it then, also when it is back): nothing is written."""
    ref = decide.current(view['ref'])
    flow, did = decide.parse_ref(ref)
    with decide.record_lock(flow, did):
        rec = decide.read_current(ref)
        if rec is None:
            return False
        rec.update({key: view.get(key) for key in ('sha', 'checked_pr')})
        decide.save(rec)
    return True


def idle(story):
    """True when no fix attempt of the `ci-failed` cycle can be open: it has no attempt yet, its
    limit is reached, or its commit goes through the stages (the last decision is settled then)."""
    entry = entry_of(story, CI)
    return not used(entry) or entry['exhausted'] or is_taken(entry)


def is_open(story, event):
    """True while the newest decision of the cycle goes on: its model, or the check of its fix. Also
    while its record cannot be read: `handle` then waits, or takes the end of its recovery."""
    rec = newest_record(story, event)
    return rec is None or rec.get('state', 'settled') != 'settled'


def read_after(story, view):
    """True when the field `ci` of the story is newer than the model of the decision: the caller
    read the checks of the fix."""
    return ((story['ci'] or {}).get('t') or 0) > decidecheck.started(view)


def unsaved(flow, event, subject, entry):
    """The ref of a decision of the event that is newer than each ref of the cycle entry, or None.
    A publish by hand can record another final request before the ref is saved. So `ci-failed` of
    the epic also looks for the request of its CI record, which the model can have started for."""
    last, also = entry['refs'][-1] if entry['refs'] else None, None
    if event == CI and epicstory.is_epic(subject['story']):
        url = (conductrec.story(conductrec.read(flow), subject['story'])['ci'] or {}).get('url')
        also = url and dict(subject, pr=url)
    return conductprompt.newest_decision(
        flow, event, subject, after=last and decide.parse_ref(last)[1], also=also)


def keep(flow, sid, event, entry, ref):
    """Count the attempt ref and put it into the record: WAIT."""
    fixtries.count(flow, sid, event, entry, ref)
    save(flow, sid, event, **dict(entry, refs=entry['refs'] + [ref],
                                  answered=bool(entry['answer']), grant=None))
    return WAIT


def begin(flow, sid, event, subject, text, ask, entry, state, prepare=None):
    """Start the next attempt and put its ref into the record; entry: the cycle with the changes of
    this step, state: the one of its retry entry. No attempt or no decision start left, and no answer
    that adds one: the limit question."""
    grant, why = fixtries.permit(flow, sid, event, entry, state)
    if why:
        return limit(flow, sid, event, entry, ask, why)
    if grant:  # before the start: after a kill, `handle` starts the attempt of this question
        save(flow, sid, event, **entry,
             allowance=grant['question'] if fixtries.extra(grant, state) else None)
    number = used(entry) + 1
    work = prepare() if prepare else None
    view = decide.start(flow, event, text(number, entry['answer'], work), subject, grant=grant)
    if view is None:
        return WAIT  # a quiet flow
    ref = view['ref']
    note(flow, f'decision {ref} handles the event {event} of story {sid}',
         f'fix attempt {place(flow, number)}' + (
             f", for the answer to the question {grant['question']}" if grant else ''), decision=ref)
    return keep(flow, sid, event, entry, ref)


def limit(flow, sid, event, entry, ask, reason):
    """The end of the cycle: its problem, then the record is `exhausted`, so a kill before the
    question (or the block) does it in the next pass."""
    if event == MERGE or epicstory.is_epic(sid):  # else the block of the story writes its problem
        fixtries.record(flow, sid, event, entry)
    save(flow, sid, event, **dict(entry, exhausted=True, grant=None))
    note(flow, f'no fix attempt is left for the event {event} of story {sid}', reason)
    return ask(event) or WAIT


def asked(conductor, sid, event, entry, view, ask, attempt):
    """The model asked the user: wait for the answer, then put it into the next attempt. A stop
    answer runs the stop path."""
    fixtries.fail(conductor.flow, sid, event, entry)  # the delay counts from here, not the answer
    q = conductprompt.find_question(conductor.flow, view.get('qid'))
    if q is not None and flows.unanswered(q):
        return WAIT
    answer = conductprompt.chosen(q)
    if not answer:
        return limit(conductor.flow, sid, event, entry, ask,
                     f"the question {view.get('qid')} of decision {view['ref']} has no answer")
    if answer.strip().lower() in conductprompt.STOPS:
        # only the user stops the flow
        return conductstop.stop_story(
            conductor, sid, f"the answer to the question {q['qid']} of decision {view['ref']}: "
            f'{answer}', q)
    return attempt(answer=[q.get('question') or '', answer], answered=False,
                   grant=fixtries.grant_of(q))


def takes(flow, sid, event, entry, view):
    """True when the commit of the decision that gave up is there: its open question is cancelled,
    and the caller goes on with that commit. The commit must be one of a model (`end_head`), unless
    the user answered the question. False also for a model that the user stopped."""
    if view.get('problem') == USER_STOP:
        return False
    q = conductprompt.find_question(flow, view.get('driver_question'))
    end = conductprogress.ANY if conductanswer.by_of(q) == 'user' else view.get('end_head')
    stage = conductprogress.open_stage(flow, sid, event, view.get('head'), end)
    if stage == conductprogress.FIX:
        return False
    why = f"the commit of decision {view['ref']} is there"
    if q is not None and flows.unanswered(q):
        questions.cancel(flow, why, qid=q['qid'])
    retry.solved(flow, decidetries.problem_id(view), why)
    fixtries.reopen(flow, sid, event, entry)
    note(flow, f"the conductor goes on with the commit of decision {view['ref']} of story {sid}",
         f'the model ended with no result; the first open stage is {stage}', decision=view['ref'])
    return True


def gave_up(conductor, sid, event, entry, view, attempt, gone=None):
    """The decision gave up. When its commit is there, the caller goes on with it (TAKEN), also when
    a timer answered the question. A fix that the driver found wrong has no question: the next attempt
    starts. Checks that need the user now: USER. Else its driver question decides (`replied`)."""
    flow, problem = conductor.flow, view.get('problem')
    if problem in decidecheck.NEEDS_USER:
        return USER
    if problem == decidecheck.FAILED:  # the checks of this commit failed: it is no fix
        return attempt()
    q = conductprompt.find_question(flow, view.get('driver_question'))
    if conductanswer.by_of(q) != 'user' and takes(flow, sid, event, entry, view):
        return TAKEN
    if problem in decidecheck.REFUTED or problem == decidecheck.COMMITTED:
        return attempt()
    return replied(conductor, sid, event, entry, view, attempt, gone)


def replied(conductor, sid, event, entry, view, attempt, gone=None):
    """Wait for the driver question of the view. `Try the decision again` is the next attempt, or
    FIXED when the cause is gone now (first `gone`, see `handle`), or TAKEN when the commit is there;
    each other answer runs the stop path (the user stops the flow, a timer blocks story sid only). A
    lost decision has no record for the checked commit: CLOSED, so the caller reads the real state."""
    flow = conductor.flow
    q = conductprompt.find_question(flow, view.get('driver_question'))
    state = fixtries.fail(flow, sid, event, entry)  # the delay counts from here, not the answer
    if q is not None and flows.unanswered(q):
        return WAIT
    if not conductstop.retry(flow, sid, q, view):
        return conductstop.stop_story(conductor, sid, f'{event} decision stopped', q)
    if state == 'waiting':  # no lookup of the host before the next attempt is due
        return WAIT
    if gone and gone():
        return FIXED
    view = dict(view)
    fixed, problem = decidecheck.check(view, {'outcome': 'fixed'})
    if fixed or problem in decidecheck.NEEDS_USER:
        if not keep_sha(view):  # WAIT: the next pass checks the real state again
            return CLOSED if view['state'] == decide.UNRECOVERED else WAIT
        return FIXED if fixed else USER
    return TAKEN if takes(flow, sid, event, entry, view) else attempt(grant=fixtries.grant_of(q))

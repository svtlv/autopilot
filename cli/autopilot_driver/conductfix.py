"""The fix cycle of the end stages (Story 12): the decisions `ci-failed` and `merge-conflict`.

The end stages of a story call `handle` in each pass while the checks of its pull request failed,
or while a conflict stopped its merge:

    handle ──► is an attempt left in this cycle?
                  │ no ──► ask: the limit question of the story (`Stop the flow`, `Try again`)
                  │                                    `Try again` ──► renew: a new cycle
                  ▼ yes
         ┌──► one decision model ──┬─► fixed: FIXED, the driver checked the fix
         │                         ├─► asked: the queue question waits for its answer ──┐
         │                         ├─► gave-up: `Try the decision again` ───────────────┤
         │                         ├─► gave-up, but its commit is there: TAKEN. The     │
         │                         │      caller publishes, tests and merges that       │
         │                         │      commit. When the cause comes back ────────────┤
         │                         ├─► USER: only the user can change its checks        │
         │                         ├─► LATER: its checks have no result yet. The caller │
         │                         │      reads them again, and then: they failed ──────┤
         │                         └─► a wrong `fixed`: the checks fail again, no merge ┤
         └──────────────────────────── the next attempt ◄───────────────────────────────┘

Note: one attempt is one decision model. A cycle has 1 + `fix_retries` attempts (`attempts`). Each
stop answer runs the stop path of the story: the user stops the flow, a timer blocks this story
only (`conductstop`). The retry of `decide` for a lost result is inside one attempt and does not
count. A fix that the driver checked and found wrong is a used attempt: the next one starts with
no question.

Rules:
- The story record keeps the cycle of each event in `fix` (`conductrec`): the decisions (`refs`),
  the attempts of the cycles before (`base`), the newest answer of the user (`answer`: [question,
  answer]; `answered`: a decision has it in its text) and `exhausted` (the limit question is due).
  The attempts of this cycle are the refs after `base`.
- The subject of an event never changes for a story (and its pull request). So a start looks first
  for a decision with an id above the last ref: a kill between a start and the record write starts
  nothing twice, and a new cycle never takes an old decision as its own.
- `renew` is `Try again` of the limit question. The caller runs it before it clears the question.
  It can run twice with the same effect.
- The budget of the story (`story_decision_starts`) also ends the cycle: the same limit
  question.
- A question with no answer (it was cancelled) gives the limit question: no answer can be applied.
- A quiet flow starts nothing, and no decision moves on in it.
- `Try the decision again` first checks the real state again: the checks can pass now (slow checks,
  a fix of the user). Then the cause is gone, and no model starts.
- A decision that gave up can have its commit all the same: a time limit after the commit. So
  `gave_up` reads the real state (`conductprogress`) before it waits for the question, and also for
  a `fixed` that is not merged or has a new request. TAKEN cancels the question. The caller writes
  `taken` (`with_taken`: the ref of the used decision) in one write with the stage `ran`. The cycle
  and its attempts stay (`recovering`), and `handle` starts the next attempt only when the caller
  comes back with the same event. Failed checks of a fix, a stop of the user and a model that the
  user stopped (`AP stop`) are never TAKEN.
- A model repairs a failed check only. When the checks of a fix wait for a manual job, or the user
  closed the request (`decidecheck.NEEDS_USER`), no attempt starts: USER, and the caller asks.
- Slow checks and a lost network ask no question (`decidecheck.NOT_FINAL`): its timer would stop the
  flow after a good fix. LATER gives the checks back to the CI wait of the caller, in the same
  cycle. A CI record that is newer than the start of the model shows that the caller read them again.
- The user can end the cause: `gone` of the caller. The cycle asks it before each attempt, before
  a delayed retry of its model and before the limit question, and never while a model runs or a
  question waits. A stop answer comes first.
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
  to the base, and no `AP publish` or `AP design merge` (`epic_text`). The request of its `ci-failed`
  decisions is the final one (`request_of`), and `checked` gives the head of the branch. Its limit
  question has no timer (no other story can go on, `conductstop`).

Layer: it imports `conductanswer`, `conductheal`, `conductprogress`, `conductprompt`, `conductrec`,
`conductstop`, `decide`, `decidebudget`, `decidecheck`, `decidetries`, `epicstory`, `flows`,
`questions` and `retry`. Its caller is `conductend`, which gives its own question function (`ask`).
"""
from . import (
    conductanswer, conductheal, conductprogress, conductprompt, conductrec, conductstop, decide,
    decidebudget, decidecheck, decidetries, epicstory, flows, questions, retry)

CI, MERGE = 'ci-failed', 'merge-conflict'  # the events; also the `why` of their limit question
# the results of `handle` that are no stop
FIXED, WAIT, USER, LATER, TAKEN = 'fixed', 'wait', 'user', 'later', 'taken'
ENTRY = {'refs': [], 'answered': False, 'answer': None, 'base': 0, 'exhausted': False,
         'taken': None}
LIVE = ('starting', 'running', 'lost')  # the states of a decision whose model can still work
MAX_FILES = 20                 # the conflict files that the event text names
USER_STOP = 'session-stopped'  # the reason class of a model that `AP stop` ended

note = conductprompt.note


def entry_of(story, event):
    """The cycle entry of the event in the story record, with each field (a new copy)."""
    data = ((story or {}).get('fix') or {}).get(event)
    entry = {**ENTRY, **(data if isinstance(data, dict) else {})}
    return dict(entry, refs=list(entry['refs']))


def save(flow, sid, event, **fields):
    """Set fields of the cycle entry of the event in the story record sid (read again under the
    record lock); the new entry."""
    with conductrec.edit(flow) as rec:
        if not isinstance(rec.get('stories'), dict):
            rec['stories'] = {}
        story = conductrec.story(rec, sid)
        story['fix'] = {**story['fix'], event: dict(entry_of(story, event), **fields)}
        rec['stories'][sid] = story
    return entry_of(story, event)


def attempts(flow):
    """The attempts (decisions) of one cycle now: the first one and `fix_retries` new ones."""
    return 1 + retry.limit('fix', 'retries', flow)


def used(entry):
    """The attempts of this cycle so far."""
    return len(entry['refs']) - entry['base']


def is_taken(entry):
    """True while the commit of the newest attempt of this cycle goes through the stages."""
    return bool(used(entry)) and entry['taken'] == entry['refs'][-1]


def with_taken(story, event):
    """The field `fix` of the story record after TAKEN: the newest decision of the event is used."""
    entry = entry_of(story, event)
    return {**story['fix'], event: dict(entry, taken=entry['refs'][-1])}


def over(story):
    """The field `fix` after the checks of a published commit passed: when an attempt of `ci-failed`
    made that commit, its cycle is over and a new one can start. {} when there is nothing to change."""
    entry = entry_of(story, CI)
    return {'fix': {**story['fix'], CI: dict(ENTRY, refs=entry['refs'], base=len(entry['refs']))}} \
        if is_taken(entry) else {}


def recovering(story):
    """True while the commit of an attempt goes through the stages: a new publish or a new CI wait
    keeps the cycles and their used attempts."""
    return any(is_taken(entry_of(story, event)) for event in story['fix'])


def renew(flow, sid, event):
    """`Try again` of the limit question: a new cycle of `attempts` decisions. The refs stay, so the
    new cycle takes no old decision; the answer of the user stays for its first text."""
    entry = entry_of(conductrec.story(conductrec.read(flow), sid), event)
    return save(flow, sid, event, base=len(entry['refs']), exhausted=False)


def settled(flow, sid, story, why, stop=False):
    """Follow the newest decision of each event to its end and cancel its open question (why): no
    fix is needed any more, so it gets no new start. False while a decision model runs. A decision that a kill left with no
    ref in the record counts too. stop: stop a model that still runs; then False only when the
    stop failed (the next call tries again), and a check of its fix is not waited for."""
    done = True
    url = request_of(flow, sid, story)
    for event, subject in ((CI, {'story': sid, 'pr': url}), (MERGE, {'story': sid})):
        last = (entry_of(story, event)['refs'] or [None])[-1]
        ref = conductprompt.newest_decision(
            flow, event, subject, after=last and decide.parse_ref(last)[1]) or last
        if ref is None:
            continue
        view = decide.advance(ref, abandon=True)
        if stop and view.get('state') in LIVE \
                and conductheal.stop_old(flow, sid, view['session'], why):
            view = decide.advance(ref)
        if view.get('state') != 'settled':
            done = done and stop and view.get('state') not in LIVE  # `checking`: no model runs
            continue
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
    lines = [f'This is fix attempt {attempt} of {attempts(flow)} for the epic of flow {flow}.']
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
    and `checks` ({failed, total}) for CI, or `branch`, `worktree` (of the integration branch) and
    `conflicts` for MERGE. answer: [question, answer] of the user for this attempt. work: the open
    merge and the saved work of the worktree (`openmerge.described`). The epic has its own text
    (`epic_text`)."""
    if epicstory.is_epic(sid):
        return epic_text(event, flow, facts, attempt, answer, work)
    short = conductprompt.short
    lines = [f'This is fix attempt {attempt} of {attempts(flow)} for story {sid} of flow {flow}.']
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
        lines.append(f"Then go to {facts['worktree']} and merge the story: AP design merge {sid} "
                     f'--flow {flow}.')
    if answer:
        question, chosen = (short(t) for t in answer)
        lines += [f'The last decision asked: {question}', f'The answer: {chosen}',
                  'Apply this answer.']
    return '\n'.join(lines)


def handle(conductor, sid, story, event, subject, text, ask, gone=None, prepare=None):
    """One step of the fix cycle of the event of story sid. subject: the subject of its decisions;
    text(attempt, answer, work): the event text of the next one; ask(event): the limit question of
    the story; gone(): True when the user ended the cause, so no attempt is necessary; prepare(): it
    gets the worktree ready before a new attempt starts, and its result is the work of the text.
    FIXED (the driver checked the fix, or the cause is gone), WAIT, USER (the checks of the fix need
    the user), LATER (they have no result yet), TAKEN (the attempt ended with no result, and its
    commit is there: the caller goes on with it), or the result of the stop path."""
    flow = conductor.flow
    entry = entry_of(story, event)
    if decide.flow_quiet(flow):
        return WAIT

    def attempt(**fields):
        if gone and gone():
            return FIXED
        return begin(flow, sid, event, subject, text, ask, dict(entry, **fields), prepare)

    if entry['exhausted']:  # the limit question was not asked yet: a kill came first
        return ask(event) or WAIT
    if not used(entry):  # a new cycle: the outcome of the old one does not count
        return attempt()
    ref = entry['refs'][-1]
    if is_taken(entry):  # its commit went through the stages, and the cause is there again
        return attempt()
    if gone and decidetries.due(decide.read_record(*decide.parse_ref(ref))) and gone():
        view = decide.advance(ref, abandon=True)  # the user ended the cause during the delay
        return FIXED if view.get('state') == 'settled' else WAIT  # WAIT: a resume runs
    view = decide.advance(ref)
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
    return gave_up(conductor, sid, event, view, attempt)


def newest_record(story, event):
    """The record of the newest decision of the event, or {}."""
    ref = (entry_of(story, event)['refs'] or [None])[-1]
    try:
        return decide.read_record(*decide.parse_ref(ref)) if ref else {}
    except decide.DecisionError:
        return {}


def tested(story):
    """The entries of the stage progress that the check of a fixed `ci-failed` decision proves:
    `publish`, and `tests` when the checks passed for the head that the host showed."""
    rec = newest_record(story, CI)
    if not rec.get('sha'):
        return {}
    return {'publish': {'sha': rec['sha'], 'pr': rec.get('checked_pr')},
            **({'tests': rec['tests']} if rec.get('tests') else {})}


def checked(flow, sid, story):
    """(commit, request) that the newest `ci-failed` decision read before it checked the fix, or
    the published ones now when no decision has them (the cause went away). A publish after the
    check is no part of it: the merge refuses another commit or another request."""
    rec = newest_record(story, CI)
    if rec.get('sha'):
        return rec['sha'], rec.get('checked_pr')
    info = flows.load_flow(flow) or {}
    step = epicstory.step_of(info) if epicstory.is_epic(sid) else \
        (info.get('steps') or {}).get(sid) or {}
    return step.get('published_sha'), step.get('pr')


def keep_sha(view):
    """Put the commit, the request and the proof that a check of the retry read (`sha`, `checked_pr`
    and `tests` of the view) into the saved decision: `checked` reads them there, so a publish after
    the check is no part of the checked fix."""
    flow, did = decide.parse_ref(view['ref'])
    with decide.record_lock(flow, did):
        rec = decide.read_record(flow, did)
        rec.update({key: view.get(key) for key in ('sha', 'checked_pr', 'tests')})
        decide.save(rec)


def idle(story):
    """True when no fix attempt of the `ci-failed` cycle can be open: it has no attempt yet, its
    limit is reached, or its commit goes through the stages (the last decision is settled then)."""
    entry = entry_of(story, CI)
    return not used(entry) or entry['exhausted'] or is_taken(entry)


def read_after(story, view):
    """True when the CI record of the story is newer than the model of the decision: its result
    belongs to the fix."""
    return ((story['ci'] or {}).get('t') or 0) > decidecheck.started(view)


def begin(flow, sid, event, subject, text, ask, entry, prepare=None):
    """Find or start the next attempt and put its ref into the record; entry: the cycle with the
    changes of this step. No attempt or no decision start left: the limit question."""
    total = attempts(flow)  # of now: a new limit applies, and the used attempts stay
    if used(entry) >= total:
        return limit(flow, sid, event, entry, ask,
                     f'the {total} fix attempts of this cycle are used')
    last = decide.parse_ref(entry['refs'][-1])[1] if entry['refs'] else None
    ref = conductprompt.newest_decision(flow, event, subject, after=last)
    if ref is None:
        if not decidebudget.starts_left(flow, sid):
            return limit(flow, sid, event, entry, ask, 'the budget of '
                         f'{decidebudget.limit(flow)} decision starts of the story is spent')
        number = used(entry) + 1
        work = prepare() if prepare else None
        view = decide.start(flow, event, text(number, entry['answer'], work), subject)
        if view is None:
            return WAIT  # a quiet flow
        ref = view['ref']
        note(flow, f'decision {ref} handles the event {event} of story {sid}',
             f'fix attempt {number} of {total}', decision=ref)
    save(flow, sid, event, **dict(entry, refs=entry['refs'] + [ref],
                                  answered=bool(entry['answer'])))
    return WAIT


def limit(flow, sid, event, entry, ask, reason):
    """The end of the cycle: the record is `exhausted` first, so a kill before the question asks
    it in the next pass."""
    save(flow, sid, event, **dict(entry, exhausted=True))
    note(flow, f'no fix attempt is left for the event {event} of story {sid}', reason)
    return ask(event) or WAIT


def asked(conductor, sid, event, entry, view, ask, attempt):
    """The model asked the user: wait for the answer, then put it into the next attempt. A stop
    answer runs the stop path."""
    q = conductprompt.find_question(conductor.flow, view.get('qid'))
    if q is not None and flows.unanswered(q):
        return WAIT
    answer = conductprompt.chosen(q)
    if not answer:
        return limit(conductor.flow, sid, event, entry, ask,
                     f"the question {view.get('qid')} of decision {view['ref']} has no answer")
    if answer.strip().lower() in conductprompt.STOPS:
        # the user stops the flow; a timer blocks this story only, or the limit question comes
        return conductstop.stop_story(
            conductor, sid, f"the answer to the question {q['qid']} of decision {view['ref']}: "
            f'{answer}', q, lambda: limit(conductor.flow, sid, event, entry, ask,
                                          f"the question {q['qid']} had no reply of the user"))
    return attempt(answer=[q.get('question') or '', answer], answered=False)


def takes(flow, sid, event, view):
    """True when the commit of the decision that gave up is there: its open question is cancelled,
    and the caller goes on with that commit. False also for a model that the user stopped."""
    if view.get('problem') == USER_STOP:
        return False
    stage = conductprogress.open_stage(flow, sid, event, view.get('head'))
    if stage == conductprogress.FIX:
        return False
    why = f"the commit of decision {view['ref']} is there"
    q = conductprompt.find_question(flow, view.get('driver_question'))
    if q is not None and flows.unanswered(q):
        questions.cancel(flow, why, qid=q['qid'])
    retry.solved(flow, decidetries.problem_id(view), why)
    note(flow, f"the conductor goes on with the commit of decision {view['ref']} of story {sid}",
         f'the model ended with no result; the first open stage is {stage}', decision=view['ref'])
    return True


def gave_up(conductor, sid, event, view, attempt):
    """The decision gave up. When its commit is there, the caller goes on with it (TAKEN), also when
    a timer answered the question. Else wait for its driver question. `Try the decision again` is
    the next attempt, or FIXED when the cause is gone now; each other answer runs the stop path (the
    user stops the flow, a timer blocks story sid only). A fix that the driver found wrong has no
    question: the next attempt starts. Checks that need the user now: USER."""
    flow, problem = conductor.flow, view.get('problem')
    if problem in decidecheck.NEEDS_USER:
        return USER
    if problem == decidecheck.FAILED:  # the checks of this commit failed: it is no fix
        return attempt()
    q = conductprompt.find_question(flow, view.get('driver_question'))
    if conductanswer.by_of(q) != 'user' and takes(flow, sid, event, view):
        return TAKEN
    if problem in decidecheck.REFUTED or problem == decidecheck.COMMITTED:
        return attempt()
    if q is not None and flows.unanswered(q):
        return WAIT
    if not conductstop.retry(flow, sid, q):
        return conductstop.stop_story(conductor, sid, f'{event} decision stopped', q)
    view = dict(view)
    fixed, problem = decidecheck.check(view, {'outcome': 'fixed'})
    if fixed:
        keep_sha(view)
        return FIXED
    if problem in decidecheck.NEEDS_USER:
        return USER
    return TAKEN if takes(flow, sid, event, view) else attempt()

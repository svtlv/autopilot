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
         │                         ├─► USER: only the user can change its checks        │
         │                         ├─► CLOSED: its record is lost, but its work is done │
         │                         ├─► its record is lost with no result: this story is │
         │                         │      blocked, or a driver question comes (epic) ───┤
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
- The event text holds the ids, the counts and the conflict files, for the model only. A driver
  question gets none of it. Nothing goes through `wake.deliver`.
- The final pull request of an epic is the virtual story `epic` (`epicstory`): the same cycle, the
  same `attempts`, the same checks of the real state (`decidecheck`) and the same limit question.
  Its model works in the epic worktree and pushes `epic/<slug>`: no rebase, no force push, no write
  to the base, and no `AP publish` or `AP design merge` (`epic_text`). The request of its `ci-failed`
  decisions is the final one (`request_of`), and `checked` gives the head of the branch. Its limit
  question has no timer (no other story can go on, `conductstop`).

Layer: it imports `conductheal`, `conductprompt`, `conductrec`, `conductstop`, `decide`,
`decidebudget`, `decidecheck`, `decidelost`, `decidetries`, `epicstory`, `flows`, `questions` and `retry`.
Its callers are `conductend` and `conductepic`, which give their own question function (`ask`).
"""
from . import (
    conductheal, conductprompt, conductrec, conductstop, decide, decidebudget, decidecheck,
    decidelost, decidetries, epicstory, flows, questions, retry)

CI, MERGE = 'ci-failed', 'merge-conflict'  # the events; also the `why` of their limit question
# the results of `handle` that are no stop
FIXED, WAIT, USER, LATER, CLOSED = 'fixed', 'wait', 'user', 'later', 'closed'
ENTRY = {'refs': [], 'answered': False, 'answer': None, 'base': 0, 'exhausted': False}
LIVE = ('starting', 'running', 'lost')  # the states of a decision whose model can still work
NO_MODEL = ('waiting', 'checking', 'asking')  # the open states of a decision with no live model
MAX_FILES = 20                 # the conflict files that the event text names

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


def renew(flow, sid, event):
    """`Try again` of the limit question: a new cycle of `attempts` decisions. The refs stay, so the
    new cycle takes no old decision; the answer of the user stays for its first text."""
    entry = entry_of(conductrec.story(conductrec.read(flow), sid), event)
    return save(flow, sid, event, base=len(entry['refs']), exhausted=False)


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
        last = (entry_of(story, event)['refs'] or [None])[-1]
        ref = conductprompt.newest_decision(
            flow, event, subject, after=last and decide.parse_ref(last)[1]) or last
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


def epic_text(event, flow, facts, attempt, answer=None):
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
            lines += [f'The conflict files ({len(files)}):',
                      *(f'- {short(f)}' for f in files[:MAX_FILES])]
            if len(files) > MAX_FILES:
                lines.append(f'- and {len(files) - MAX_FILES} more')
        lines.append(f'Work in the epic worktree {worktree} (branch {branch}). A merge of the base '
                     'can be open there: resolve it. Else fetch the base '
                     f"(git fetch {facts.get('remote')} {base}) and merge it (git merge "
                     'FETCH_HEAD). Resolve each file, run the tests and commit the merge.')
    lines.append(f"Push the branch with a normal push (git push {facts.get('remote')} {branch}). "
                 f'Never rebase, never force a push, and never write to the base branch {base}.')
    if answer:
        question, chosen = (short(t) for t in answer)
        lines += [f'The last decision asked: {question}', f'The answer: {chosen}',
                  'Apply this answer.']
    return '\n'.join(lines)


def event_text(event, flow, sid, facts, attempt, answer=None):
    """The event text of the job of one attempt. facts: `session` (the published run), then `pr`
    and `checks` ({failed, total}) for CI, or `branch`, `worktree` (of the integration branch) and
    `conflicts` for MERGE. answer: [question, answer] of the user for this attempt. The epic has its
    own text (`epic_text`)."""
    if epicstory.is_epic(sid):
        return epic_text(event, flow, facts, attempt, answer)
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
                  f'conflict files ({len(files)}):', *(f'- {short(f)}' for f in files[:MAX_FILES])]
        if len(files) > MAX_FILES:
            lines.append(f'- and {len(files) - MAX_FILES} more')
        lines.append(f"Merge {facts['branch']} into the story branch in the worktree of the story, "
                     'resolve each file, run the tests and commit.')
    lines.append(f"Publish the new commit: AP publish {facts['session']} --step {sid}.")
    if event == MERGE:
        lines.append(f"Then go to {facts['worktree']} and merge the story: AP design merge {sid} "
                     f'--flow {flow}.')
    if answer:
        question, chosen = (short(t) for t in answer)
        lines += [f'The last decision asked: {question}', f'The answer: {chosen}',
                  'Apply this answer.']
    return '\n'.join(lines)


def handle(conductor, sid, story, event, subject, text, ask, gone=None):
    """One step of the fix cycle of the event of story sid. subject: the subject of its decisions;
    text(attempt, answer): the event text of the next one; ask(event): the limit question of the
    story; gone(): True when the user ended the cause, so no attempt is necessary. FIXED (the driver
    checked the fix, or the cause is gone), WAIT, USER (the checks of the fix need the user), LATER
    (they have no result yet), CLOSED (the record of the decision is lost, and the real state shows a
    new commit or a merge: nobody checked that commit), or the result of the stop path."""
    flow = conductor.flow
    entry = entry_of(story, event)
    if decide.flow_quiet(flow):
        return WAIT

    def attempt(**fields):
        if gone and gone():
            return FIXED
        return begin(flow, sid, event, subject, text, ask, dict(entry, **fields))

    if entry['exhausted']:  # the limit question was not asked yet: a kill came first
        return ask(event) or WAIT
    if not used(entry):  # a new cycle: the outcome of the old one does not count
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
            lambda found: replied(conductor, sid, event, found, attempt)) or WAIT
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


def checked(flow, sid, story):
    """(commit, request) that the newest `ci-failed` decision read before it checked the fix, or
    the published ones now when no decision has them (the cause went away). A publish after the
    check is no part of it: the merge refuses another commit or another request. None when the
    record cannot be read now: its commit is not known, so the caller waits. The decision that took
    the place of a lost one counts (`decide.current`)."""
    ref = (entry_of(story, CI)['refs'] or [None])[-1]
    rec = decide.read_current(ref) if ref else {}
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
        rec['sha'], rec['checked_pr'] = view.get('sha'), view.get('checked_pr')
        decide.save(rec)
    return True


def idle(story):
    """True when no fix attempt of the `ci-failed` cycle can be open: it has no attempt yet, or its
    limit is reached (the last decision is settled then)."""
    entry = entry_of(story, CI)
    return not used(entry) or entry['exhausted']


def read_after(story, view):
    """True when the CI record of the story is newer than the model of the decision: its result
    belongs to the fix."""
    return ((story['ci'] or {}).get('t') or 0) > decidecheck.started(view)


def begin(flow, sid, event, subject, text, ask, entry):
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
        view = decide.start(flow, event, text(number, entry['answer']), subject)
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


def gave_up(conductor, sid, event, view, attempt):
    """The decision gave up. A fix that the driver found wrong has no question: the next attempt
    starts. Checks that need the user now: USER. Else its driver question decides (`replied`)."""
    if view.get('problem') in decidecheck.REFUTED:
        return attempt()
    if view.get('problem') in decidecheck.NEEDS_USER:
        return USER
    return replied(conductor, sid, event, view, attempt)


def replied(conductor, sid, event, view, attempt):
    """Wait for the driver question of the view. `Try the decision again` is the next attempt, or
    FIXED when the cause is gone now; each other answer runs the stop path (the user stops the flow,
    a timer blocks story sid only). A lost decision has no record for the checked commit: CLOSED, so
    the caller reads the real state."""
    q = conductprompt.find_question(conductor.flow, view.get('driver_question'))
    if q is not None and flows.unanswered(q):
        return WAIT
    if not conductstop.retry(conductor.flow, sid, q):
        return conductstop.stop_story(conductor, sid, f'{event} decision stopped', q)
    view = dict(view)
    fixed, problem = decidecheck.check(view, {'outcome': 'fixed'})
    if fixed and not keep_sha(view):  # WAIT: the next pass checks the real state again
        return CLOSED if view['state'] == decide.UNRECOVERED else WAIT
    if fixed:
        return FIXED
    return USER if problem in decidecheck.NEEDS_USER else attempt()

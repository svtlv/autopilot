"""The prompts of the design session and of a story plan session that the conductor runs.

`handle(flow, sid, waiting, rec, kind)` takes the open prompt of the session `sid` and does the
one thing that its kind needs. kind is `DESIGN` (Story 4: the design session) or `PLAN` (Story
11: the plan session of a story). The conductor record keeps what it did in `handled`, under the
key of the prompt (`handled_key`), so no prompt is asked twice, also after a kill:

    prompt                       DESIGN                     PLAN                     handled
    a review pick, a findings    posts the Story 3 default  a rule of the user       default,
    question                     at once                    (conductrules), else a   rule or
                                                            `review-choice` decision the ref
    document review              decision `design-prompt`   decision `plan-prompt`   ref or qid
    the draft, a change request  nothing: `changeapply.revise_draft` answers it      change
    of the user is open
    `Start the first story now?` nothing: the supervisor answers                     -
    `Continue with plan ...?`
    a login prompt               nothing: the user logs in                           -
    each other prompt            decision `design-prompt`   decision `plan-prompt`   the ref

The rules of the user answer a plan review prompt with no model. A document review uses the
queue when no review file is available or the decision gives up.

A prompt of a story run session goes to `ask_run`: one queue question (policy key `runtime`)
with the safe answer as its recommendation, no model. A prompt with no safe answer (free text) has no
recommendation. Its key is `recovery`, so the question has an end too (`askdeadline`). The prompt then
still waits, and nothing else ends it: `handle` and `ask_run` give the action `stop` with the prompt as
one cleaned line (`no_reply`).

A decision model answers a trivial prompt (`answered`: the conductor logs it with `trivial:
true`, and `flow next` shows a `⏩` line), adds the queue question of a critical one (`asked`:
nothing more to do) or gives up (`gave-up`: `decide` adds the driver question; `Try the decision
again` starts one new decision, `Stop the story` gives the caller the action `stop` with `by`: the
user stops the flow, and each other end blocks one story or ends the flow, see `conductstop`; a free
reply of the user counts as a retry). The record keeps a retry that a timer took, before the new
decision starts (`conductrec.note_answer`): `decide` then adds no second question.

A decision whose record is lost has two ends (`decidelost`). `closed`: the prompt is answered, so
nothing is left to do. `unrecovered`: a story of `steps` gets the action `stop` with `by: recovery`,
which blocks it only. Else the driver question comes, then the way of `gave-up`.

While a decision runs, the prompt holds no safety deadline: the conductor posts the message of
`AP extend --never` (`hold`). Else the supervisor would answer it with the fallback after 3 x the
runtime wait, while each start of the decision can run `decision_wait`, with retries after a delay.

A story whose decision starts are spent (`decidebudget.session_has_start`: Story 14) gets no model
for a new prompt. A review prompt takes the answer of `conductanswer.no_start` (the findings
question `All findings`, the reviewer pick its default), a plan draft keeps its queue question with
`accept` (`ask_draft`), and each other prompt gets one queue question with the safe answer as its
recommendation (`ask_run`, never a stop answer). A review prompt whose decision gave up with no
start left takes the same way, with no driver question (`out_of_starts`); a rule of the user comes
first.

A draft that has an open change request of the user (`draft_changes`) gets no queue question: the
router answers it `revise` in this pass or in the next one. The job of a question prompt names
the open changes (`event_text`), and they stay open.

The question of a draft has its explanation from `questions.add`. A draft that the user edits while its
question is open gets a new one in the next pass (`qexplain.refresh`).

Each step finds its earlier work first (the record, then the decisions of the prompt and the
answer in the inbox), so a kill between a start and the record write starts nothing twice.
`catch_up` advances the decisions of closed prompts of one kind: their outcome comes after the
prompt closed. The prompt that still waits in its session is not closed: the story stages run
more than one plan session at a time. A session whose state is lost shows no closed prompt.

A flow in `flows.QUIET_STATES` gets no model, no question and no answer. As the conductor exits
on such a flow, `unhold` gives a held prompt its safety deadline again: `flow stop --after-task`
keeps the session alive, and no process follows its decision now.

The conductor modules (`conductor`, `conductstory`, `conductfail`) share the helpers of this
module: `note`, `error_of`, `problem_of` and `driver_question` (the driver question of the
conductor, asked once: an open one with the same text is reused).

The helpers `session_folder`, `short`, `remember`, `logged`, `prompt_state`, `take_answer`, `chosen`,
`answer_of` and `log_trivial` live in `conductanswer`, and the kinds with `kind_of`, `handled_key`,
`subject_of`, `event_of`, `event_text`, `open_changes` and `review_tools` live in `promptkind`; the
other modules call them here.

Layer: it imports `answers`, `common`, `conductanswer`, `conductrec`, `conductrules`, `decide`,
`decidebudget`, `decidejob`, `decidelost`, `flows`, `ini`, `promptkind`, `qexplain`, `questions`, `retry`,
`supervisor/` and `watch`.
"""
import contextlib
import json

from . import (
    answers, common, conductanswer, conductrec, conductrules, decide, decidebudget, decidejob,
    decidelost, flows, ini, qcontext, qexplain, questions, retry)
from .promptkind import (  # noqa: F401  (the other modules read each name here)
    DESIGN, event_of, event_text, handled_key, Kind, kind_of, open_changes, PLAN, review_tools,
    subject_of)
from .supervisor.prompts import fallback_answer
from .watch import answer_lock, queue_lock

SENDER = decide.DRIVER          # the sender of the draft question: the conductor is the driver
STOP, RETRY = decide.OPTIONS    # the answers of the driver question of a decision that gave up
STOPS = conductrec.MODEL_STOPS  # the answers to a model question that stop the flow
DEFAULT = 'default'             # the handled value of a prompt that took the Story 3 default
RULE = 'rule'                   # the handled value of a prompt that a rule of the user answered
STOP_REASON = DESIGN.stop_reason
UNHOLD_LOCK_S = 30              # `unhold` runs once, as the conductor exits: it waits longer
UNHOLD_S = 300                  # the safety deadline of a held prompt of a stopping flow
ERROR_CHARS = 300               # the characters of the error of a failed start in a note
DRIVER_KEY = 'recovery'         # the decision key of a driver question of the conductor
RUN_REASON = ('the run of the story waits on a prompt of the runner; the conductor takes no '
              'decision on a run, and the recommendation is the safe answer')
RUN_STOPPED = 'the run waits on a prompt with no safe answer'  # the reason of its action `stop`
TEXT_REASON = ('the run of the story waits on a prompt of the runner; the conductor takes no '
               'decision on a run, and the prompt has no safe answer')
# the helpers of conductanswer, which the other modules call here
LOCK_WAIT_S, NO_START = conductanswer.LOCK_WAIT_S, conductanswer.NO_START
session_folder, short, remember = (
    conductanswer.session_folder, conductanswer.short, conductanswer.remember)
logged, prompt_state = conductanswer.logged, conductanswer.prompt_state
take_answer, answer_of = conductanswer.take_answer, conductanswer.answer_of
log_trivial, chosen = conductanswer.log_trivial, conductanswer.summary_of


def note(flow, text, reason=None, **extra):
    """A note of the conductor in the flow decision log."""
    common.log_decision(common.flow_dir(flow), kind='note', by='autopilot', text=text,
                        reason=reason, **extra)


def error_of(output):
    """The error text that `common.die` printed (its last JSON line), or the last line."""
    for line in reversed(output.strip().splitlines()):
        with contextlib.suppress(ValueError):
            data = json.loads(line)
            if isinstance(data, dict) and data.get('error'):
                return shortened(data['error'])
    lines = output.strip().splitlines()
    return shortened(lines[-1]) if lines else 'no error text'


def shortened(text):
    """text as one line of at most ERROR_CHARS. The secrets go first: a cut can end inside a
    quoted value, which then nothing finds."""
    return ini.scrub(common.one_line(text))[:ERROR_CHARS]


def problem_of(exc, output):
    """The problem of a failed start: the error that `common.die` printed (output), else the
    text of the exception."""
    return error_of(output) if isinstance(exc, SystemExit) \
        else shortened(exc) or type(exc).__name__


def driver_question(flow, text, options, reason, about='', recommend=1, never=False, *, why, sid=None,
                    session=None, error=None):
    """The qid of the open driver question of the conductor with this text, else of a new one
    (with a note; about ends its text). recommend: the number of the recommended option, or None: then
    its reason says what no reply does. Only a question that recommends its first option (a stop
    answer) takes no free text. never: the question has no end, so its reason says nothing about no
    reply. why, sid, session and error give its context (`qcontext.of_driver`): the key of the question,
    its story, its session and the error text. None in a quiet flow: questions.add reopens a done
    flow."""
    found = [q for q in flows.flow_questions(flow)
             if q.get('from') == conductrec.LABEL and q.get('question') == text
             and flows.unanswered(q)]
    if found:
        return found[0]['qid']
    if decide.flow_quiet(flow):
        return None
    reason = reason if recommend or never else decidebudget.no_option(reason)
    qid = questions.add(flow, conductrec.LABEL, text, reason, DRIVER_KEY, options=options,
                        kind='choice' if recommend == 1 else 'question',
                        recommend=recommend, never=never, context=qcontext.of_driver(
                            flow, why, sid, session, options, recommend, never, error))['qid']
    note(flow, f'asked the driver question {qid}{about}', reason, question=qid)
    return qid


def hold(sid, waiting):
    """Switch the safety deadline of the open prompt off while its decision runs: the message of
    `AP extend --never`, once. True when it is posted now."""
    sdir = session_folder(sid)
    try:
        with answer_lock(sdir, wait=LOCK_WAIT_S):
            state, now_waiting = prompt_state(sdir, waiting)
            if state != 'open' or now_waiting.get('deadline') is None \
                    or answers.extend_pending(sdir, now_waiting.get('id')):
                return False
            answers.post_extend(sdir, now_waiting, None, by='autopilot')
            return True
    except common.LockTimeout:
        return False  # the next pass holds it


def unhold(flow, sid, rec, kind=DESIGN):
    """Give the open prompt of the session sid a safety deadline again when the conductor
    held it for a decision (`hold`): the message of `AP extend` with UNHOLD_S. The conductor of a
    quiet flow follows no decision, and `flow stop --after-task` keeps the session alive: else
    the prompt waits for ever and the flow stays `stopping`. The supervisor answers it with the
    fallback when no answer comes first. True when it is posted now."""
    sdir = session_folder(sid)
    st = common.read_json(sdir / 'state.json', {}) or {}
    waiting = st.get('waiting') or {}
    ref = ((rec or {}).get('handled') or {}).get(handled_key(sid, waiting))
    if st.get('status') != 'waiting' or not decide.REF_RE.fullmatch(str(ref)):
        return False
    try:
        with answer_lock(sdir, wait=UNHOLD_LOCK_S):
            state, now_waiting = prompt_state(sdir, waiting)
            if state != 'open' or now_waiting.get('deadline') is not None \
                    or answers.extend_pending(sdir, now_waiting.get('id')):
                return False
            answers.post_extend(sdir, now_waiting, UNHOLD_S, by='autopilot')
    except common.LockTimeout:
        return False  # the conductor exits now: the prompt keeps no deadline
    common.log_decision(common.flow_dir(flow), kind='note', by='autopilot', session=sid,
                        prompt=waiting.get('id'), decision=ref,
                        text=f"the prompt {waiting.get('id')} of the {kind.name} session {sid} "
                             f'has a safety deadline again ({UNHOLD_S // 60} min)',
                        reason='the flow is stopping: the conductor follows no decision now')
    return True


def handle(flow, sid, waiting, rec, kind=DESIGN):
    """Handle the open prompt `waiting` of the session sid of this kind; a dict says what it did
    (`did`: quiet, login, supervisor, default, rule, no-start, draft, change, closed, busy,
    handled, decision, answered, asked, gave-up, retry or stop). `stop` asks the caller to run its
    stop path."""
    if decide.flow_quiet(flow):
        return {'did': 'quiet'}
    key = handled_key(sid, waiting)
    value = ((rec or {}).get('handled') or {}).get(key)
    ref = value if decide.REF_RE.fullmatch(str(value)) else None  # the decision of this prompt
    what = kind_of(waiting, kind)
    if what in ('login', 'supervisor'):
        return {'did': what, 'key': key}
    if (what == 'decision' and (ref or not value)) or (what == 'draft' and ref):
        return decision(flow, sid, waiting, rec, key, ref, kind)
    if what == 'review' and (ref or not value):  # not a rule, an answer of no start or a qid
        return review(flow, sid, waiting, rec, key, ref, kind)
    if value:
        if what == 'draft':
            qexplain.refresh(flow, value)  # the user can edit the draft while the question is open
        return no_reply(flow, key, value, kind.stop_reason) \
            or {'did': 'handled', 'key': key, 'value': value}
    if what == 'default':
        return take_answer(flow, sid, waiting, rec, key, fallback_answer(waiting), DEFAULT)
    if draft_changes(flow, sid, waiting, rec, kind):
        return {'did': 'change', 'key': key}
    if subject_of(sid, waiting).get('review') and not questions.prompt_question(
            flows.flow_questions(flow), sid, waiting):
        return decision(flow, sid, waiting, rec, key, None, kind)
    return ask_draft(flow, sid, waiting, rec, key, kind)


def review(flow, sid, waiting, rec, key, ref, kind):
    """A review pick or a findings question of a plan session: a rule of the user answers it
    with no model (logged `by autopilot` with the rule as the reason), else a decision of the
    event `review-choice` does. A decision that a kill left with no record goes on. With no start
    left for the story, no decision starts: `no_start` answers, else `decision` asks the queue."""
    if ref is None and find_decision(flow, sid, waiting, kind=kind) is None:
        answer = conductrules.review_answer(flow, waiting, *review_tools(sid))
        if answer:
            return take_answer(flow, sid, waiting, rec, key, answer, RULE)
        if not decidebudget.session_has_start(flow, sid):
            out = conductanswer.no_start(flow, sid, waiting, rec, key)
            if out:
                return out
    return decision(flow, sid, waiting, rec, key, ref, kind)


def draft_changes(flow, sid, waiting, rec, kind=DESIGN):
    """The open changes that this draft gets in place of its queue question. None for another
    prompt, a quiet flow and a draft that the user was asked about: that answer comes first."""
    if kind_of(waiting, kind) != 'draft' or decide.flow_quiet(flow) \
            or ((rec or {}).get('handled') or {}).get(handled_key(sid, waiting)) \
            or questions.prompt_question(flows.flow_questions(flow), sid, waiting):
        return []
    return open_changes(flow, sid, kind)


def ask_draft(flow, sid, waiting, rec, key, kind=DESIGN):
    """Add the queue question of the draft: the time of its policy key (`design` for an epic,
    `draft` for a story plan), the format problems as details (questions.add takes the problems
    file of the prompt), no model."""
    problems = waiting.get('problems_file')
    reason = kind.draft_reason + ('; the details list the format problems of the draft'
                                  if problems else '')
    if decide.flow_quiet(flow):  # right before: questions.add reopens a done flow
        return {'did': 'quiet', 'key': key}
    try:
        q = questions.add(flow, SENDER, kind.draft_question, reason, kind.draft_key,
                          kind='draft', recommend=1, session=sid, prompt=waiting.get('id'))
    except questions.QuestionError:  # the prompt closed before the add
        return {'did': 'closed', 'key': key}
    remember(flow, rec, key, q['qid'])
    return {'did': 'draft', 'key': key, 'qid': q['qid']}


def no_reply(flow, key, value, reason):
    """The action `stop` for an open prompt whose queue question value had no recommendation and ended
    with no answer: the prompt has no safe answer, so the caller ends its session. `prompt` is its text
    for the action of the owner. None for each other prompt."""
    q = find_question(flow, value)
    if q is None or q.get('state') != 'cancelled' or q.get('recommend'):
        return None
    return {'did': 'stop', 'key': key, 'qid': value, 'reason': reason, 'by': None,
            'prompt': retry.clean(q['question'])}


def ask_run(flow, sid, waiting, rec, reason=None):
    """Add the queue question of the open prompt of a run session (policy key `runtime`): the
    epic gives a run prompt no decision event, and the conductor takes no decision on it. The
    recommendation is the safe answer of the supervisor (`fallback_answer`: the default of a review
    prompt, the first option, `no`, `accept`). A text prompt has none: its policy key is
    `recovery`, and its reason says what no reply does. A login prompt waits for the user.
    `handled` keeps the qid, and `questions.add` gives one question for each session prompt, also
    after a kill. reason: why this question has no model (a prompt with no start left)."""
    if decide.flow_quiet(flow):  # right before: questions.add reopens a done flow
        return {'did': 'quiet'}
    key = handled_key(sid, waiting)
    if waiting.get('login'):
        return {'did': 'login', 'key': key}
    value = ((rec or {}).get('handled') or {}).get(key)
    if value and not decide.REF_RE.fullmatch(str(value)):  # a decision that gave up: ask now
        return no_reply(flow, key, value, RUN_STOPPED) or {'did': 'handled', 'key': key, 'value': value}
    safe, options = fallback_answer(waiting), waiting.get('options') or []
    recommend = None if not safe else (
        common.YESNO.index('no') + 1 if waiting.get('kind') == 'yesno'
        else options.index(safe[1]) + 1 if safe[1] in options else 1)
    reason = (reason or RUN_REASON) if safe else decidebudget.no_option(reason or TEXT_REASON)
    try:
        q = questions.add(flow, SENDER, short(answers.describe_prompt(waiting))
                          or f'The run session {sid} waits on a prompt', reason,
                          'runtime' if safe else DRIVER_KEY, recommend=recommend, session=sid,
                          prompt=waiting.get('id'))
    except questions.QuestionError:  # the prompt closed before the add
        return {'did': 'closed', 'key': key}
    remember(flow, rec, key, q['qid'])
    return {'did': 'asked', 'key': key, 'qid': q['qid']}


def number(did):
    found = decide.ID_RE.fullmatch(did or '')
    return int(found[1]) if found else 0


def newest_decision(flow, event, subject, after=None, also=None):
    """The ref of the newest decision of the flow with this event and subject and an id above
    after (a decision id `d<N>`), or None: a kill can come between a start and the record
    write. A decision that replaced a lost one (`recovery`) is found through the lost one only.
    also: a second subject that counts the same."""
    root, best = decide.decisions_dir(flow), None
    for folder in sorted(root.iterdir()) if root.is_dir() else ():
        n = number(folder.name)
        if not n or n <= number(after):
            continue
        rec = decidelost.facts_of(flow, folder.name)  # also of a record that cannot be read now
        if rec['event'] == event and not rec.get('recovery') \
                and rec['subject'] in (subject, also or subject) and (best is None or n > best[0]):
            best = (n, decide.ref_of(flow, folder.name))
    return best[1] if best else None


def find_decision(flow, sid, waiting, after=None, kind=DESIGN):
    """The ref of the newest decision of this prompt (its event) with an id above after."""
    return newest_decision(flow, event_of(waiting, kind), subject_of(sid, waiting), after)


def source_of(flow, sid, waiting, kind=DESIGN):
    """The event, the subject, the event text and the review findings (None: it needs none) of a
    decision of the open prompt."""
    state = common.read_json(session_folder(sid) / 'state.json', {}) or {}
    return {'event': event_of(waiting, kind), 'subject': subject_of(sid, waiting),
            'text': event_text(sid, waiting, kind, open_changes(flow, sid, kind)),
            'findings': decidejob.findings_of(waiting, state)}


def start(flow, sid, waiting, kind=DESIGN):
    """Hold the prompt, then start a decision for it; its ref, or None for a quiet flow."""
    hold(sid, waiting)
    view = decide.start(flow, **source_of(flow, sid, waiting, kind))
    return view['ref'] if view else None


def decision(flow, sid, waiting, rec, key, ref, kind=DESIGN):
    """The decision of a question prompt: find or start it, then follow it. With no decision and no
    start left for the story, none starts: `ask_no_start`."""
    if ref is None:
        ref = find_decision(flow, sid, waiting, kind=kind)
        if ref is None:
            with queue_lock(flow):  # the sweep binds the question of a session that resumed
                q = questions.prompt_question(questions.sweep(flow), sid, waiting)
            if q:  # a pause kept it: no second model for this prompt
                remember(flow, rec, key, q['qid'])
                return {'did': 'asked', 'key': key, 'qid': q['qid']}
        if ref is None and not decidebudget.session_has_start(flow, sid):
            return ask_no_start(flow, sid, waiting, rec, key, kind)
        ref = ref or start(flow, sid, waiting, kind)
        if ref is None:
            return {'did': 'quiet', 'key': key}
        remember(flow, rec, key, ref)
    return follow(flow, sid, waiting, rec, key, ref, kind)


def ask_no_start(flow, sid, waiting, rec, key, kind=DESIGN):
    """The queue question of a prompt that no model can answer, since no decision start is left for
    its story: a draft keeps its question with `accept` (`ask_draft`), each other prompt gets one
    with the safe answer as its recommendation (`ask_run`). It never recommends a stop answer."""
    if waiting.get('kind') == 'draft':
        return ask_draft(flow, sid, waiting, rec, key, kind)
    return ask_run(flow, sid, waiting, rec, conductanswer.no_start_reason(flow, sid))


def follow(flow, sid, waiting, rec, key, ref, kind=DESIGN):
    """Advance the decision of the open prompt one step and act on its outcome."""
    view = decide.advance(ref, source=lambda: source_of(flow, sid, waiting, kind))
    if view.get('state') == decide.CLOSED:
        return {'did': 'closed', 'key': key}  # its answer is there: nothing more to record
    if view.get('state') == decide.UNRECOVERED:
        return unrecovered(flow, sid, waiting, rec, key, ref, view, kind)
    if view.get('state') != 'settled':
        hold(sid, waiting)  # also after a retry of decide or a restart of the conductor
        return {'did': 'decision', 'key': key, 'ref': ref, 'state': view.get('state')}
    outcome = view.get('outcome')
    if outcome == 'answered':
        log_trivial(flow, view)
        return {'did': 'answered', 'key': key, 'ref': ref}
    if outcome == 'asked':
        if waiting.get('kind') == 'draft':
            remember(flow, rec, key, view['qid'])
        return {'did': 'asked', 'key': key, 'ref': ref, 'qid': view.get('qid')}
    if waiting.get('kind') == 'draft':
        return ask_draft(flow, sid, waiting, rec, key, kind)
    return gave_up(flow, sid, waiting, rec, key, view, kind)


def find_question(flow, qid):
    """The question qid of the flow, or None. A superseded one (`flow resume`) is cancelled, with no
    answer: nobody acts on it again."""
    q = next((q for q in flows.flow_questions(flow) if q.get('qid') == qid), None) if qid else None
    if q and qid in conductrec.superseded(flow):
        return dict(q, state='cancelled', answer=None, kept_answer=None)
    return q


def unrecovered(flow, sid, waiting, rec, key, ref, view, kind=DESIGN):
    """The record of the decision ref is lost, and its recovery gave no result: nobody guesses an
    answer. A stop answer that the user gave before stops the flow. A story of `steps` gets the action
    `stop` with no user, which blocks it only. Else one driver question comes, and then `gave_up`; a
    review prompt with no start left needs none."""
    story = view['story'] or decidebudget.session_story(flow, sid, flows.load_flow(flow) or {})
    qid = view['driver_question']
    by = 'user' if conductanswer.user_stops(find_question(flow, qid)) else conductanswer.RECOVERY
    if by == 'user' or conductanswer.blockable(flow, story):
        return {'did': 'stop', 'key': key, 'ref': ref, 'qid': qid, 'reason': kind.stop_reason,
                'by': by}
    if kind_of(waiting, kind) != 'review' or decidebudget.session_has_start(flow, sid):
        view = decidelost.asked(ref, view)
    if view is None:
        hold(sid, waiting)
        return {'did': 'decision', 'key': key, 'ref': ref, 'state': decide.UNRECOVERED}
    return gave_up(flow, sid, waiting, rec, key, view, kind)


def gave_up(flow, sid, waiting, rec, key, view, kind=DESIGN):
    """A decision that gave up: wait for the answer to its driver question, then start one new
    decision (`Try the decision again`) or give the caller `stop` (`Stop the story`, or no
    driver question that can be answered). The new ref goes into the record in one write, so a
    restart never starts a third decision. A review prompt with no start left for its story takes
    `out_of_starts` first: the cause is the budget of the story, or a retry that ran out of starts,
    and `decide.ask` added no driver question."""
    qid = view.get('driver_question')
    q = find_question(flow, qid)
    if kind_of(waiting, kind) == 'review' and not decidebudget.session_has_start(flow, sid):
        return out_of_starts(flow, sid, waiting, rec, key, q, kind)
    if q is not None and flows.unanswered(q):
        return {'did': 'gave-up', 'key': key, 'ref': view['ref'], 'qid': qid}
    by = conductanswer.by_of(q)
    if chosen(q) != RETRY and not conductanswer.goes_on(q):
        return {'did': 'stop', 'key': key, 'ref': view['ref'], 'qid': qid,
                'reason': kind.stop_reason, 'by': by}
    story = decidebudget.session_story(flow, sid, flows.load_flow(flow) or {})
    conductrec.note_answer(flow, story, conductrec.decision_key(
        event_of(waiting, kind), subject_of(sid, waiting)), by)
    newer = find_decision(flow, sid, waiting, after=view['id'], kind=kind)
    if newer is None:
        newer = start(flow, sid, waiting, kind)
        if newer is None:
            return {'did': 'quiet', 'key': key}
        common.log_decision(
            common.flow_dir(flow), kind='note', by='autopilot', decision=newer,
            text=f"decision {newer} replaces decision {view['ref']}",
            reason=f'the answer to the driver question {qid}: {RETRY}')
    remember(flow, rec, key, newer)
    return {'did': 'retry', 'key': key, 'ref': newer, 'old': view['ref']}


def out_of_starts(flow, sid, waiting, rec, key, q, kind=DESIGN):
    """A review prompt whose decision gave up while no start is left for its story: cancel the open
    driver question q (an older version asked it), then take the answer of `no_start`, else the
    queue question of `ask_no_start`. The prompt never gets the action `stop`."""
    if q is not None and flows.unanswered(q):
        questions.cancel(flow, 'no decision start is left for the story', qid=q['qid'])
    return conductanswer.no_start(flow, sid, waiting, rec, key) \
        or ask_no_start(flow, sid, waiting, rec, key, kind)


def catch_up(flow, rec, sid=None, waiting=None, kind=DESIGN):
    """Advance the decision of each handled prompt of this kind (its events) that is not open
    (`waiting` of the session sid, or a prompt that still waits in another session): log a
    trivial answer, and cancel the open driver question of a decision that gave up or is
    `unrecovered`, since its prompt is closed. The decision is abandoned: a closed prompt never opens
    again (its id is the seq of its own event), so no retry starts a model for it. The mark stays for
    good, so a prompt that nobody knows now waits for the next pass (`conductanswer.still_open`). A
    decision whose record cannot be read has the event of its `job.md`; with no known event it goes
    on too. The results, one dict for each decision that changed."""
    if decide.flow_quiet(flow):
        return []
    skip = handled_key(sid, waiting) if waiting else None
    events = {kind.event, kind.review_event} - {None}
    done = []
    for key, ref in sorted(((rec or {}).get('handled') or {}).items()):
        if key == skip or not decide.REF_RE.fullmatch(str(ref)) \
                or conductanswer.still_open(flow, key):
            continue
        if decide.event_of(ref) not in (*events, None):
            continue
        view = decide.advance(ref, abandon=True)
        if view.get('state') not in decide.ENDED:
            continue
        if view.get('outcome') == 'answered' \
                and not logged(flow, decision=view['ref'], trivial=True):
            log_trivial(flow, view)
            done.append({'did': 'answered', 'key': key, 'ref': ref})
        elif view.get('outcome') == 'asked' and decidejob.draft_review(view['event'], view['subject']):
            remember(flow, rec, key, view['qid'])
        else:  # `closed` has no question
            q = find_question(flow, view.get('driver_question'))
            if q is not None and flows.unanswered(q):
                questions.cancel(flow, 'the prompt of the decision is closed', qid=q['qid'])
                done.append({'did': 'cancelled', 'key': key, 'ref': ref, 'qid': q['qid']})
    return done

"""The answers that the conductor posts to an open prompt of a session with no model (Story 14).

`take_answer` posts one answer at once: the Story 3 default of a review pick or a findings question
(handled value `default`), the answer of a rule of the user (`rule`), or the answer of `no_start`
(`no-start`). The flow log has the answer once, `by autopilot`, and `remember` keeps the handled
value in the conductor record. The prompt state decides under the answer lock:

    open       post the answer, then log it and remember it
    pending    an answer sits in the inbox (a kill came after the post): log it and remember it
    closed     answered before: when the events of the session hold the answer of autopilot for
               this prompt and the log lacks it, write the missing line; post nothing

`no_start` answers a plan review prompt when no decision start is left for the story of its session
(`decidebudget.session_has_start`): the findings question takes `All findings`, the reviewer pick
takes its default (`conductrules.no_start_answer`). Its log line has `trivial: true`, so `flow next`
shows one `⏩` line (`flowwatch.not_asked`). The reason is fixed text with the story id, and it does
not start with `trivial:`: `qshow` and `termreport` read that prefix as the answer of a model. The
entry has no key `decision`, so `conductprompt.log_trivial` and `catch_up` never take it as the line
of a decision.

The small helpers that `conductprompt` re-exports (`session_folder`, `short`, `remember`, `logged`,
`prompt_state`, `LOCK_WAIT_S`) live here, since `take_answer` needs them and `conductprompt` has no
room (600 lines).

Layer: it imports `answers`, `common`, `conductrec`, `conductrules`, `decidebudget`, `flows` and
`watch`.
"""
from . import answers, common, conductrec, conductrules, decidebudget, flows
from .watch import answer_lock, answer_pending

LOCK_WAIT_S = 5                 # a busy answer lock: the next pass tries again
TEXT_CHARS = 300                # the characters of a question or an answer in a log line
NO_START = 'no-start'           # the handled value of a prompt that no start was left for


def session_folder(sid):
    return common.state_root() / 'sessions' / str(sid)


def short(text):
    return common.one_line(text)[:TEXT_CHARS]


def remember(flow, rec, key, value):
    """Write value for key in `handled` of the record, and in rec (the caller's copy)."""
    with conductrec.edit(flow) as saved:
        saved['handled'][key] = value
    if isinstance(rec, dict):
        rec.setdefault('handled', {})[key] = value


def logged(flow, **match):
    """True when the flow log has an entry with each key of match."""
    return any(all(entry.get(k) == v for k, v in match.items())
               for entry in common.read_jsonl(common.flow_dir(flow) / 'decisions.jsonl'))


def prompt_state(sdir, waiting):
    """`open`, `pending` (an answer sits in the inbox) or `closed` for the prompt in the session
    now. Hold the answer lock."""
    st = common.read_json(sdir / 'state.json', {}) or {}
    now_waiting = st.get('waiting') or {}
    if st.get('status') != 'waiting' or now_waiting.get('id') != waiting.get('id'):
        return 'closed', now_waiting
    return ('pending' if answer_pending(sdir, st) else 'open'), now_waiting


def answer_of(sid, prompt_id):
    """(question, answer summary, reason, by) of a prompt from the timeline of its session: its
    `waiting` event and the first answer event after it. None for each one that is not there."""
    question = summary = reason = by = None
    asked = False
    for event in common.read_jsonl(session_folder(sid) / 'events.jsonl'):
        if not asked:
            prompt = event.get('prompt') or {}
            if event.get('kind') == 'waiting' and str(prompt.get('id')) == str(prompt_id):
                question, asked = answers.describe_prompt(prompt), True
        elif event.get('kind') in ('answered', 'auto-answered'):
            summary, reason, by = event.get('summary'), event.get('reason'), event.get('by')
            break
    return question, summary, reason, by


def log_answer(flow, sid, waiting, summary, reason, trivial=False):
    """Log the answer of autopilot to the prompt once: `kind decision`, `by autopilot`, the text
    `<question> → <answer summary>`. trivial adds `trivial: true` (it is no key of the once check,
    so the check is the same for each value)."""
    entry = {'session': sid, 'prompt': waiting.get('id'), 'kind': 'decision', 'by': 'autopilot'}
    if not logged(flow, **entry):
        common.log_decision(common.flow_dir(flow), text=short(
            f'{answers.describe_prompt(waiting)} → {summary}'), reason=reason,
            **entry, **({'trivial': True} if trivial else {}))


def take_answer(flow, sid, waiting, rec, key, answer, value, trivial=False):
    """Post answer, (send, summary, reason), to the open prompt at once: the Story 3 default of
    a review pick or a findings question (value `default`), the answer of a rule of the user
    (value `rule`), or the answer of `no_start` (value `no-start`, trivial). The log has it once,
    `by autopilot`; did is the value. A prompt that closed before a kill wrote the log line gets
    the missing line from the events of the session."""
    send, summary, reason = answer
    sdir = session_folder(sid)
    try:
        with answer_lock(sdir, wait=LOCK_WAIT_S):
            state, _ = prompt_state(sdir, waiting)
            if state == 'open':
                answers.post_answer(sdir, waiting, send, summary, 'autopilot', reason)
    except common.LockTimeout:
        return {'did': 'busy', 'key': key}
    if state == 'closed':  # answered before: by this pass before a kill, or by another one
        _, sent, why, by = answer_of(sid, waiting.get('id'))
        if by == 'autopilot':
            log_answer(flow, sid, waiting, sent, why, trivial)
        return {'did': 'closed', 'key': key}
    log_answer(flow, sid, waiting, summary, reason, trivial)
    remember(flow, rec, key, value)
    return {'did': value, 'key': key, 'answer': summary}


def no_start_reason(flow, sid):
    """The fixed reason of an answer or a question for a prompt with no start left: the story id
    only, never text of the repository or of a model."""
    story = decidebudget.session_story(flow, sid, flows.load_flow(flow) or {})
    return (f'no decision start is left for story {story}' if story
            else 'no decision start is left for the decisions of the flow')


def no_start(flow, sid, waiting, rec, key):
    """Answer a plan review prompt of the session sid with no model, since no decision start is
    left for its story: `take_answer` with the value `no-start`. None when the prompt offers no
    such answer (`conductrules.no_start_answer`): the caller asks the queue."""
    answer = conductrules.no_start_answer(waiting, no_start_reason(flow, sid))
    return take_answer(flow, sid, waiting, rec, key, answer, NO_START, trivial=True) \
        if answer else None

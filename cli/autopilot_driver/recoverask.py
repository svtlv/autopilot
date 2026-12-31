"""The question of each `blocked` item of `flow recover`: a step that only the owner can do.

    a `blocked` item ─┬─ its question is open ────────────► no new one
                      ├─ its last answer is `Not now` ────► no new one
                      └─ else ──► `blocked-<n>.md` (the whole item) ──► a new question

Note: the driver writes the details and the context, so the chat only relays the question. The answer
`Done` gives no mark: when the next `flow recover` still finds the item, the owner gets a new question.

Rules:
- A side task gives no question: the chat asks its host about the subagent first (`recoverchat`).
- A quiet or held flow (`flows.QUIET_STATES`) gets no question. `questions.add` opens a done flow, so
  the state is read right before.
- `item` in the context of the question finds it again: the story, the session and the reason. A new
  reason is a new item.
- The recommended answer changes nothing, so a timer takes it and the other work goes on.
- The question text has no secret and no path of this computer. The details have the paths, since the
  commands of the step need them.
- A busy lock or a refused question gives no question now: the item stays in the output, and the next
  `flow recover` asks.

Layer: it imports `common`, `conductrec`, `flows`, `ini`, `qcontext`, `questions` and `simplestory`.
Only `recovertext` imports it.
"""
import hashlib
import re

from . import common, conductrec, flows, ini, qcontext, questions, simplestory

SENDER = conductrec.LABEL
FILE = 'blocked-{}.md'  # the details of one question (`mirror.NUMBERED`)
FILE_RE = re.compile(r'blocked-([0-9]+)\.md')
DECISION = 'recovery'
REASON = 'only the user can do this step'
OPTIONS = [qcontext.DONE, qcontext.NOT_NOW]
LOCK_S = 5  # the wait for another `flow recover`


def key_of(item):
    """The id of the item in the context of its question."""
    text = '\n'.join(str(item.get(name) or '') for name in ('step', 'session', 'why'))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def asks(item):
    """True for an item that needs a step of the owner."""
    return item['action'] == 'blocked' and not item.get('side')


def asked(flow, key):
    """The question that stops a new one for the item: an open one, or one with the last answer
    `Not now`. None else. An answer that `flow resume` made obsolete does not count."""
    old = conductrec.superseded(flow)
    found = [q for q in flows.flow_questions(flow)
             if (q.get('context') or {}).get('item') == key and q['qid'] not in old]
    waiting = next((q for q in found if flows.unanswered(q)), None)
    if waiting or not found:
        return waiting
    newest = max(found, key=lambda q: q['seq'])
    return newest if (newest.get('answer') or {}).get('summary') == qcontext.NOT_NOW else None


def details_text(flow, item):
    """The whole item for the owner, with no secret."""
    lines = [f'# A step for you in the flow {flow}', '',
             f"- Work: {item['story'] or 'the flow'} (stage {item['stage']})",
             *([f"- Session: {item['session']}"] if item.get('session') else []),
             f"- Reason: {item['why']}", '', '## The Step', '', item.get('user_step') or item['why'], '',
             '## After the Step', '',
             f'Answer `{qcontext.DONE}`. The next `AP flow recover --flow {flow}` then continues this '
             'work.', '']
    return ini.scrub('\n'.join(lines))


def new_file(flow):
    """The path of the details of a new question."""
    folder = common.flow_dir(flow)
    used = [int(m[1]) for m in map(FILE_RE.fullmatch, (p.name for p in folder.iterdir())) if m]
    return folder / FILE.format(max(used, default=0) + 1)


def ask(flow, item):
    """The qid of the question of the item: the one that it has, else a new one."""
    key = key_of(item)
    q = asked(flow, key)
    if q:
        return q['qid']
    info = flows.load_flow(flow) or {}
    if info.get('state') in flows.QUIET_STATES:
        return None
    path = new_file(flow)
    common.atomic_write(path, details_text(flow, item))
    name = simplestory.name_of(item['step']) if item['step'] is not None else 'the flow'
    why = (qcontext.error_line(info, item['why']) or 'A step waits for you').rstrip('.')
    return questions.add(flow, SENDER, f'{why}. Do the step in the details?', REASON, DECISION,
                         options=OPTIONS, recommend=2, details_file=str(path),
                         context=qcontext.blocked(name, key))['qid']


def ask_user(out):
    """Give each item of the plan out (`recover.plan`) that needs the owner its question, and put the
    id of the question into the item. Returns out."""
    flow, items = out.get('flow'), [i for i in out.get('items') or () if asks(i)]
    if not items or (flows.load_flow(flow) or {}).get('state') in flows.QUIET_STATES:
        return out
    try:
        with common.file_lock(common.flow_dir(flow) / 'recover.lock', wait=LOCK_S):
            for item in items:
                item['question'] = ask(flow, item)
    except (questions.QuestionError, flows.FlowError, common.LockTimeout, OSError) as exc:
        out['question_error'] = ini.scrub(common.one_line(exc))[:qcontext.ERROR_CHARS]
    return out

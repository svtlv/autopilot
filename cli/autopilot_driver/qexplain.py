"""The explanation in the text of a question, for the revision that the question asks about, with no
model.

The owner decides from the question text alone, so three questions hold a full explanation:

    question        source      explanation file        written by
    start           the epic    epic-explain.md         `begin` (`questions.add`)
    implement       the plan    plan-explain-<n>.md     `of_plan` (`simpledecide`)
    a draft         the draft   draft-explain-<n>.md    `begin`, also for a question of a decision
                                                        model

Note: each file is in the flow folder. In `plan-explain-<n>.md`, n is the round of the plan. In
`draft-explain-<n>.md`, n is the number of the question.

The field `explain` of the question has the source, its blob and the file (`qsource`). When the source
changes while the question is open, `refresh` finds it:

    the blob of the source ≠ `blob` ─┬─ a plan or a draft ──► the same question, a new explanation
                                     └─ an epic ────────────► nothing here: a yes approves one
                                                              revision, so `conductreview` cancels
                                                              the question and asks a new one

Note: `flow next` reports a question with a new explanation again, with the mark `CHANGED`. The timer of
the question does not change.

`question shown` calls `update`, then `save_seen` keeps the source as the owner sees it now: the epic or
its draft in `epic-seen.md`, and the plan in `plan-round-<n>.md`. The next explanation names what changed
since this copy. A blob is read before the text, so a change between the two reads gives a new
explanation in the next pass, never an old one with a new blob.

The first lines of a draft say that the text describes a draft, and the last line is a link to it. The
text of a plan draft has no part about the run: the driver looks for a place later. A missing part gives
a short fixed line. A draft is in no repository of the flow, so each link has its full path.

Layer: it imports `common`, `delivery`, `epicexplain`, `events`, `flows`, `qsource`, `simpleexplain`,
`simplestory` and `watch`.
"""
from pathlib import Path

from . import common, epicexplain, flows, simpleexplain, simplestory
from .delivery import edited_draft, save
from .events import DESIGN_MODES
from .qsource import read_source, source_of
from .watch import queue_lock

DRAFT = 'draft-explain-{}.md'  # one file for each draft question (`mirror.NUMBERED`)
INTRO = ('This text describes a draft. The session writes the file only after the answer `accept`, '
         'and no work starts before that.')
EDITED = ('This text describes the draft with your edit. The answer `accept` takes the draft with no '
          'edit. The answer `edited` takes your edit.')


# the draft ---------------------------------------------------------------------------------------

def draft_path(flow, n):
    """The explanation file of the draft question with the number n."""
    return common.flow_dir(flow) / DRAFT.format(n)


def meta_of(session):
    return common.read_dict(common.state_root() / 'sessions' / str(session) / 'session.json')


def is_epic(meta):
    """True when the session of this session.json writes an epic, not a plan."""
    return meta.get('mode') in DESIGN_MODES


def write_draft(flow, n, draft, session, edited=False):
    """Write the explanation of the draft file for the question with the number n; returns its path
    as text.

    draft: the file that the user sees. session: the id of the session that wrote it. edited: the user
    changed this file, so it differs from the draft that `accept` takes. The same draft and decision
    log give the same bytes, so a second write is safe. A draft that cannot be read still gives a short
    file that says so.
    """
    path, meta = Path(draft).absolute(), meta_of(session)
    kind = 'epic' if is_epic(meta) else 'plan'
    data = read_source(path)[0]
    if data is None:
        text = simpleexplain.NOT_READ.format(f'draft {path.as_posix()}', 'draft')
    else:
        title, rest = render(flow, path, data, meta, kind).split('\n', 1)
        intro = f'{INTRO}\n\n{EDITED}' if edited else INTRO
        text = f'{title}\n\n{intro}\n{rest}'
    target = draft_path(flow, n)
    common.atomic_write(target, text)
    return str(target)


def render(flow, path, data, meta, kind):
    """The full explanation of the draft, by its kind."""
    info = flows.load_flow(flow) or {}
    rel, name = path.as_posix(), f'{kind} draft'
    if kind == 'epic':
        return epicexplain.render(flow, path, rel, data, flows.max_active(info),
                                  epicexplain.seen_text(flow), name)
    return simpleexplain.render(flow, info, path, rel, data.decode('utf-8', errors='replace'),
                                story=simplestory.story_of(info, meta), name=name)


# the field `explain` of a question ---------------------------------------------------------------

def of_plan(flow, plan, n, place):
    """Write the explanation of the plan for its round n; returns `explain` of the implement question.
    place: the result of `place.implementation_place` that the options of the question come from, so a
    new explanation of the same question names the same places."""
    source = Path((flows.load_flow(flow) or {}).get('repo') or '.').absolute() / plan
    blob = read_source(source)[1]
    return {'source': str(source), 'blob': blob, 'round': n, 'place': place,
            'file': simpleexplain.write_explain(flow, plan, n, place)}


def begin(q, epic=None):
    """Give the new question q its explanation (hold the queue lock; the caller saves q). epic: the
    epic file of the start question. A question about no file gets none."""
    source = str(Path(epic).absolute()) if epic else source_of(q)
    if source and not q.get('explain'):
        blob = q['design_review']['blob'] if epic else read_source(source)[1]
        q['explain'] = write(q, source, blob)


def write(q, source, blob):
    """Write the explanation of the question q about the file source; returns its new `explain`."""
    old, flow = q.get('explain') or {}, q['flow']
    if q.get('design_review'):
        file = epicexplain.write_explain(flow, source)
    elif q['kind'] == 'draft':
        file = write_draft(flow, q['seq'], source, q.get('session'), edited_draft(q) is not None)
    else:
        file = simpleexplain.write_explain(flow, source, old['round'], old['place'],
                                           shown=bool(old.get('seen')))
    return {**old, 'source': source, 'blob': blob, 'file': file}


# a source that changed ---------------------------------------------------------------------------

def outdated(q):
    """(source, blob) of the file when the explanation of the question q does not describe it, else
    None. A file that nobody can read now gives None: an editor can remove it for a moment."""
    old, source = q.get('explain') or {}, source_of(q)
    blob = read_source(source)[1] if source else None
    if blob is None or not flows.unanswered(q):
        return None
    if (old.get('source'), old.get('blob')) == (source, blob) and Path(old['file']).is_file():
        return None
    review = q.get('design_review')
    return None if review and review['blob'] != blob else (source, blob)


def update(q):
    """Write the explanation of the open question q again when its source changed (hold the queue
    lock). True when it did. A draft question of an older version gets its first one."""
    new = outdated(q)
    if new:
        q['explain'] = write(q, *new)
        save(q)
    return bool(new)


def refresh(flow, qid):
    """`update` for a pass of the conductor. It takes the queue lock only when the source changed; a
    busy lock gives False, and the next pass tries again."""
    def find():
        return next((q for q in flows.flow_questions(flow) if q['qid'] == qid), None)
    q = find()
    if q is None or not outdated(q):
        return False
    try:
        with queue_lock(flow, wait=0):
            q = find()  # an answer can come before the lock
            return q is not None and update(q)
    except common.LockTimeout:
        return False


def save_seen(q):
    """The owner sees the explanation of the question q now (hold the queue lock): keep the source that
    it describes. A source that changed at this moment is not what the owner sees: nothing is kept."""
    explain = q.get('explain')
    data, blob = read_source(explain['source']) if explain else (None, None)
    if data is None or blob != explain['blob'] or blob == explain.get('seen'):
        return
    path = None
    if q.get('design_review') or (q['kind'] == 'draft' and is_epic(meta_of(q.get('session')))):
        path = common.flow_dir(q['flow']) / epicexplain.SEEN
    elif explain.get('round'):
        path = simpleexplain.round_path(q['flow'], explain['round'])
    if path:  # a plan draft has no copy: the next draft is a new question
        common.atomic_write(path, data.decode('utf-8', errors='replace'))
    q['explain'] = dict(explain, seen=blob)
    save(q)

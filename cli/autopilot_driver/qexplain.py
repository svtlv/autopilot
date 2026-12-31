"""The explanation of a draft for its queue question: `draft-explain-<n>.md`, with no model.

A draft question asks `Accept the epic draft?` or `Accept the plan draft?`. The owner decides from
the explanation alone, so it has the text that the finished file gets later:

    draft of an epic ─► epicexplain.render ───┐
                                              ├─► draft-explain-<n>.md in the flow folder
    draft of a plan ──► simpleexplain.render ─┘

Note: the kind of the session that wrote the draft selects the text. n is the number of the
question.

The first lines say that the text describes a draft, and the last line is a link to the draft. The
text of a plan draft has no part about the run: the driver looks for a place later. A missing part
gives a short fixed line. A draft is in no repository of the flow, so each link has its full path.

Layer: it imports `common`, `epicexplain`, `events`, `flows`, `simpleexplain` and `simplestory`.
"""
from pathlib import Path

from . import common, epicexplain, flows, simpleexplain, simplestory
from .events import DESIGN_MODES

DRAFT = 'draft-explain-{}.md'  # one file for each draft question (`mirror.NUMBERED`)
INTRO = ('This text describes a draft. The session writes the file only after the answer `accept`, '
         'and no work starts before that.')


def draft_path(flow, n):
    """The explanation file of the draft question with the number n."""
    return common.flow_dir(flow) / DRAFT.format(n)


def write_draft(flow, n, draft, session):
    """Write the explanation of the draft file for the question with the number n; returns its path
    as text.

    draft: the file that the user sees. session: the id of the session that wrote it. The same draft
    and decision log give the same bytes, so a second write is safe. A draft that cannot be read
    still gives a short file that says so.
    """
    path = Path(draft).absolute()
    meta = common.read_dict(common.state_root() / 'sessions' / str(session) / 'session.json')
    kind = 'epic' if meta.get('mode') in DESIGN_MODES else 'plan'
    try:
        data = path.read_bytes()
    except OSError:
        text = simpleexplain.NOT_READ.format(f'draft {path.as_posix()}', 'draft')
    else:
        title, rest = render(flow, path, data, meta, kind).split('\n', 1)
        text = f'{title}\n\n{INTRO}\n{rest}'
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

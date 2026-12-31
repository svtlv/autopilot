"""The source of a question: the file that it is about, its revision and its story.

Three questions ask about a file, and their text holds the explanation of this file:

    the start question ──────► the epic
    the implement question ──► the plan
    a draft question ────────► the draft that the user sees

Note: the field `explain` of the question names the file (`source`), its Git blob hash at the time of
the explanation (`blob`) and the explanation (`file`). `seen` is the blob that the owner saw last.

An explanation counts only for the revision that it describes. When the file has other bytes now,
`explanation` gives one fixed line in its place, until `qexplain` writes a new one.

Layer: it imports `common`, `design`, `epicexplain` and `flows`. `qshow`, `qexplain`, `questions` and
`conductreview` import it.
"""
from pathlib import Path

from .common import read_json
from .design import blob_hash, flow_design_rel
from .epicexplain import kept_text
from .flows import FlowError, story_label

CHANGED = ('The file of this question changed, so its old explanation is not shown. The driver writes '
           'a new one and gives you the question again. The file: {}')


class QuestionError(FlowError):
    """A queue command that cannot be done; the text says why and what to do."""


def design_review(flow, info, path, kind):
    """The {path, blob} a design-review question approves (question add --approve-design)."""
    if info.get('kind') != 'complex':
        raise QuestionError(f"flow {flow} is {info.get('kind')}: only a complex flow has an "
                            'epic to approve')
    if kind not in (None, 'yesno'):
        raise QuestionError('--approve-design asks a yes/no question: drop --kind or use yesno')
    path = Path(path)
    if not path.is_file():
        raise QuestionError(f'epic file not found: {path}')
    return {'path': flow_design_rel(path, info), 'blob': blob_hash(path.read_bytes())}


def question_story(info, session_dir):
    """The story a question is about: the step of its session."""
    step = (read_json(session_dir / 'session.json', {}) or {}).get('step') \
        if session_dir else None
    return story_label(info, step)


def read_source(path):
    """(bytes, blob) of the file, or (None, None) when it cannot be read."""
    try:
        data = Path(path).read_bytes()
    except (OSError, TypeError):
        return None, None
    return data, blob_hash(data)


def source_of(q):
    """The file that the question q is about, as text, or None. For a draft it is the file that the
    user sees and can edit, and with none, the draft of the runner."""
    if q.get('kind') == 'draft':  # a resumed session has new files
        return q.get('edited_file') or q.get('draft_file')
    return (q.get('explain') or {}).get('source')


def explanation(explain):
    """The text of the explanation for the question text: the full file, or one fixed line when the
    source has other bytes now. The question has an explanation (`explain`)."""
    text = kept_text(Path(explain['file']))
    if not text or read_source(explain['source'])[1] != explain['blob']:
        return CHANGED.format(explain['source'])
    return text.strip()

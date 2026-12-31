"""The source of a question: the file that it is about, its revision and its story.

Three questions ask about a file, and their text holds the explanation of this file:

    the start question ──────► the epic
    the implement question ──► the plan
    a draft question ────────► the draft that the user sees

Note: the field `explain` of the question names the file (`source`), its Git blob hash at the time of
the explanation (`blob`) and the explanation (`file`). `seen` is the blob that the owner saw last.

An explanation counts only for the revision that it describes. When the file has other bytes now,
`explanation` gives one fixed line in its place, until `qexplain` writes a new one. A file that nobody can
read now is no change: the explanation stays, and one line says so.

Layer: it imports `common`, `design`, `epicexplain` and `flows`. `qshow`, `qexplain`, `questions` and
`conductreview` import it.
"""
from pathlib import Path
import re

from .common import read_json
from .design import blob_hash, flow_design_rel
from .epicexplain import kept_text
from .flows import FlowError, story_label

CHANGED = ('The file of this question changed, so its old explanation is not shown. The driver writes '
           'a new one and gives you the question again. The file: {}')
GONE = ('The driver cannot read the file of this question now. The explanation below describes the last '
        'text that it read. The file: {}')
OLD_FILE_RE = re.compile(r'epic-explain\.md|plan-explain-[0-9]+\.md')  # the details files of an older version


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


def explanation(q):
    """The text of the explanation for the text of the question q, or '' for a question with none: the
    full file, or one fixed line when the source has other bytes now. A source that nobody can read now
    did not change, so the explanation stays, with one line about the file. A question of an older version
    (it has no `context`) has its explanation as the details file only."""
    explain, details = q.get('explain'), Path(q.get('details_file') or '')
    if not explain:
        old = not q.get('context') and OLD_FILE_RE.fullmatch(details.name)
        return (kept_text(details) or '').strip() if old else ''
    text, blob = kept_text(Path(explain['file'])), read_source(explain['source'])[1]
    if text and blob is None:
        return f"{GONE.format(explain['source'])}\n\n{text.strip()}"
    return text.strip() if text and blob == explain['blob'] else CHANGED.format(explain['source'])

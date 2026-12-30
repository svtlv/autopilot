"""The text helpers of the final report and of the status page: a value of a record as safe text on one
line, and tables.

    a value of a record ─► plain ─► cell   no control character, no markup, and a cut
                                └─► cut    the same for a free text: a link or a path stays whole

Note: titles, questions, reasons and names of checks come from the repository and from models. `plain`
takes out each character that can control a terminal, and `cell` escapes what Markdown reads as markup.
No command, action of the user, link or path is cut (`cell` with no limit, and `cut`).

Layer: it imports `cleanfacts`, `conductrec`, `epicexplain`, `epicstory` and `simplestory`. `termhead`,
`termreport`, `termwatch` and `statustext` import it.
"""
import re

from . import cleanfacts, conductrec, simplestory
from .epicexplain import short
from .epicstory import is_epic

TEXT_LIMIT = 160  # characters of a question, an answer, a reason or a title
TITLE_LIMIT = 80  # characters of the title of the report, and of a story in a table
VALUE_LIMIT = 40  # characters of a value in `cell`
MARKUP_RE = re.compile(r'([\\|\[\]<`])')  # the backslash too, else it cancels the next escape
ARROW = ' → '
EMPTY = '—'  # a cell of a table with no value


def safe(line):
    """line with a space for each character that can control a terminal. Its other spaces stay."""
    return ''.join(c if c.isprintable() else ' ' for c in line)


def plain(text):
    """text as one line that is safe in a terminal: no escape sequence and no control character."""
    return ' '.join(safe(str(text or '')).split())


def brief(text, limit=TEXT_LIMIT):
    return short(plain(text), limit)


def cell(value, limit=VALUE_LIMIT):
    """A value of a record as safe Markdown text on one line. limit None: no cut, for a command, an
    action of the user, a link, a path or a name."""
    text = plain(value) if limit is None else brief(value, limit)
    return MARKUP_RE.sub(r'\\\1', text)


def cut(value, limit=TEXT_LIMIT):
    """A free text as `cell`, but a link or a path at the place of the cut stays whole."""
    text = plain(value)
    if len(text) <= limit:
        return cell(text, None)
    start = text.rfind(' ', 0, limit - 3) + 1
    word = text[start:].split(' ', 1)[0]
    if '/' not in word and '\\' not in word:
        return cell(text, limit)
    end = start + len(word)
    return cell(text[:end], None) + ('...' if end < len(text) else '')


def joined(*parts):
    """The parts that have a text, as one line."""
    return ' · '.join(part for part in parts if part)


def count(n, noun):
    return f"{n} {noun}{'' if n == 1 else 's'}"


def clocks(times):
    """The times of the tries to the minute. A try with no time was made before the count."""
    return ', '.join(plain(t)[:16] for t in times if t)


def where(sid):
    """The story of a row of the report, the side task, or the other subject of a problem."""
    if sid is None:
        return 'No story'
    if sid.startswith(cleanfacts.SIDE_SUBJECT):
        return f'Side task {plain(sid[len(cleanfacts.SIDE_SUBJECT):])}'
    if is_epic(sid):
        return 'Epic'
    if sid == conductrec.DESIGN:
        return 'Design'
    if sid in ('flow', simplestory.SIMPLE_ID):
        return 'Flow'
    return f'Story {plain(sid)}'


def grid(header, rows):
    """A Markdown table, one line for each row. The cells are safe text."""
    lines = [header, ['---'] * len(header), *rows]
    return ['| ' + ' | '.join(value or EMPTY for value in line) + ' |' for line in lines]


def table(rows):
    """The rows with aligned columns, one line each. The last column is not padded."""
    widths = [max(len(row[n]) for row in rows) for n in range(len(rows[0]) - 1)]
    return ['  '.join([*(f'{value:<{width}}' for value, width in zip(row, widths)), row[-1]]).rstrip()
            for row in rows]

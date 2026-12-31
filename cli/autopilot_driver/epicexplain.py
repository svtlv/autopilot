"""The explanation of an epic for the design-review question: `epic-explain.md`.

The file is `<flow folder>/epic-explain.md`. The driver writes it with no model.

The owner decides from this text alone, so it holds each part of the epic for the owner in full:
the goal, the non-goals, today, the target architecture with its diagram, each story, the order
of the stories (waves and an ASCII graph with its **Note:**), the open questions with their
defaults, the decisions made without the user, and the risks and owner actions. A missing part
gives a short fixed line in its place, so the file is never empty. The fixed text is in ASD-STE100
style; the text from the epic stays as the epic has it.

    epic file ──┐
                ├─► write_explain ─► epic-explain.md ─► the text of the design-review question
    epic-seen.md┘   (the copy of the epic that the owner saw last)

Note: `questions.add` writes the file for each design-review question (`qexplain.begin`). With a copy in
`epic-seen.md`, the text also names what changed since that copy. `question shown` writes this copy.

Layer: it imports only `design`, `plancheck`, `ini`, `common` and `flows`.
"""
import difflib
import os
import re
from pathlib import Path

from . import common, design, flows, ini, plancheck
from .common import one_line, read_json, read_jsonl

FILE = 'epic-explain.md'
SEEN = 'epic-seen.md'  # the epic file as the owner saw it last
QUESTION = 'Start the stories of this epic?'
REASON = 'The epic passed design check. A yes starts the first stories.'
SENDER = 'driver'
GOAL_SENTENCES = 2
GOAL_LIMIT = 400  # characters of one goal sentence
TITLE_LIMIT = 60  # characters of a story title in the graph
CELL_LIMIT = 300  # characters of one cell of a table
CHANGED_LINES = 8  # changed lines of one part
CHANGED_CHARS = 240  # characters of one changed line
NOT_GIVEN = 'not given'  # the same words as in `data/design-format.md`
NO_PART = 'The epic gives no text for this part.'
NO_STORIES = 'The epic has no stories.'
HEAD_PART = 'The title and the text below it'
CHANGE_NOTE = ('Each block shows the first changed lines of one part. A line with `-` is the old '
               'text, and a line with `+` is the new text.')
# decision lines that are no choice (the same filter as the final report)
NOT_CHOICES = ('note', 'route', 'switch', 'wake', 'sending')
SENTENCE_RE = re.compile(r'(?<=[.!?])\s+(?=[A-Z`*\[(0-9"])')
PARTS = dict((*design.SECTIONS, design.RISKS))
DECIDED_BY = next(pattern for name, pattern, _hint in design.COLUMNS['Decision log']
                  if name == 'Decided by')
STORY_TABLE_RE = re.compile(re.escape(design.TABLE_START) + '.*?' + re.escape(design.TABLE_END),
                            re.DOTALL)


def resolve_epic(flow, epic_path, info=None):
    """The epic as a Path: a relative path is in the repository of the flow."""
    path = Path(epic_path)
    if path.is_absolute():
        return path
    info = info if info is not None else (flows.load_flow(flow) or {})
    return Path(info.get('repo') or '.') / path


def short(text, limit):
    """text on one line, cut at limit characters. limit None: no cut."""
    text = one_line(text)
    return text if limit is None or len(text) <= limit else text[:limit - 3].rstrip() + '...'


def cell(text, limit=CELL_LIMIT):
    """A table cell: one line, no bare pipe, a dash for no text. limit None: no cut."""
    return design.cell(short(text, limit)) or '—'


def goal_text(lines):
    """The first sentences of the Goal section, or None."""
    return first_sentences(design.section_body(lines, dict(design.SECTIONS)['Goal']))


def first_sentences(body):
    """The first sentences of a section body (its paragraph lines before a sub-heading), or None.

    Lists, tables and code blocks are left out: they are no sentences."""
    words = []
    for _number, line, fenced in design.scan(body):
        if fenced or line.lstrip().startswith(('|', '```', '~~~')) \
                or design.LIST_ITEM_RE.match(line):
            continue
        if line.lstrip().startswith('#'):
            break
        words.append(line.strip())
    sentences = [s for s in SENTENCE_RE.split(one_line(' '.join(words))) if s]
    return ' '.join(short(s, GOAL_LIMIT) for s in sentences[:GOAL_SENTENCES]) or None


def section_line(lines, pattern):
    """The line number (from 1) of the first heading whose plain title matches, or None."""
    return next((index + 1 for index, _level, title in design.headings(lines)
                 if re.match(pattern, design.plain_title(title))), None)


def link(rel, line, label):
    """A link to a line of a file, or only the label with no line."""
    where = f'{rel}:{line}'
    if re.search(r'[ ()]', where):
        where = f'<{where}>'
    return f'[{label}]({where})' if line else label


def count(number, word, words=None):
    return f'{number} {word}' if number == 1 else f"{number} {words or word + 's'}"


# the parts of the epic --------------------------------------------------------------------------

def whole(lines):
    """lines with no blank line at the ends, and with the end of a code block that has none: an
    open block hides all the text after it."""
    lines, fence = list(lines), None
    while lines and not lines[0].strip():
        del lines[0]
    while lines and not lines[-1].strip():
        del lines[-1]
    for line in lines:
        if fence is None:
            fence = plancheck.opens_fence(line)
        elif plancheck.closes_fence(line, fence):
            fence = None
    return [*lines, ' ' * fence[1] + fence[0]] if fence else lines


def moved(lines, level, under=2):
    """The text of a section whose heading has this level, for a place below a heading of the level
    under: each heading in it stays below that one."""
    lines = list(lines)
    for at, own, _words in design.headings(lines):
        lines[at] = '#' * min(6, max(under + 1, own - level + under)) + lines[at].lstrip('#')
    return whole(lines)


def part_spans(lines, parts=PARTS):
    """{name in parts: (index of its heading, end, level)} of the parts that the file has. The
    title is no part: `# Today's digest` is not the part Today."""
    heads = design.headings(lines)
    title = next((at for at, level, _words in heads if level == 1), None)
    spans = {}
    for name, pattern in parts.items():
        for at, level, words in heads:
            if at != title and re.match(pattern, design.plain_title(words)):
                end = next((i for i, lvl, _ in heads if i > at and lvl <= level), len(lines))
                spans[name] = (at, end, level)
                break
    return spans


def part_lines(lines, name, parts=PARTS):
    """The full text of one part, for a place below a `##` heading; [] when the file has none.

    A part inside it (`### Non-goals` of the Goal) has its own place, so it is not in the text."""
    spans = part_spans(lines, parts)
    if name not in spans:
        return []
    start, end, level = spans.pop(name)
    others = {n for at, stop, _level in spans.values() if start < at < end
              for n in range(at, stop)}
    return moved([lines[n] for n in range(start + 1, end) if n not in others], level)


def other_parts(lines, rel):
    """A link to each `##` part that the explanation does not hold, such as Security."""
    spans = part_spans(lines).values()
    return [link(rel, at + 1, one_line(words)) for at, level, words in design.headings(lines)
            if level == 2 and not any(start <= at < end for start, end, _level in spans)]


def filled(section, header, rows):
    """The lines of a table of the epic with all its columns. A missing column and an empty cell
    that the owner needs (`design.COLUMNS`) read `not given`."""
    columns, needed = list(header), set()
    for name, pattern, _hint in design.COLUMNS[section]:
        at = design.column_at(columns, pattern)
        if at is None:
            at = len(columns)
            columns.append(name)
        needed.add(at)
    out = [table_row(columns), '|---' * len(columns) + '|']
    for cells in rows:
        cells = cells[:len(header)] + [''] * (len(columns) - min(len(cells), len(header)))
        out.append(table_row(text or (NOT_GIVEN if n in needed else '')
                             for n, text in enumerate(cells)))
    return out


def table_row(cells):
    return '| ' + ' | '.join(cell(text, None) for text in cells) + ' |'


def table_part(lines, section, keep=lambda header, cells: True):
    """(the text of a part with tables, the number of its table rows). keep says which rows of a
    table stay; a table with no row left goes. The other text of the part stays."""
    out, block, number = [], [], 0
    for _n, line, fenced in [*design.scan(part_lines(lines, section)), (0, '', False)]:
        if not fenced and line.lstrip().startswith('|'):
            block.append(line)
            continue
        for header, rows in design.tables(block):  # one block is at most one table
            rows = [cells for cells in rows if keep(header, cells)]
            number += len(rows)
            block = filled(section, header, rows) if rows else []
        out += [*block, line]
        block = []
    return whole(out), number


# the stories and their order --------------------------------------------------------------------

def deps_text(step):
    deps = step['depends_on']
    if deps is None:
        return 'unknown'
    return ', '.join(deps) or 'none'


def story_lines(step, rel):
    """What the owner must know about one story, below its own heading."""
    head = link(rel, step['line'], f"{step['keyword']} {step['id']}")
    out = ['', f"### {head} — {one_line(step['title'])}", '', '**What it changes:**', '']
    out += whole(step['work'].split('\n')) or [NOT_GIVEN]
    for label, text in (('Why', step['why']), ('What you will see', step['owner_sees']),
                        ('Done when', step['done_when']), ('Depends on', deps_text(step))):
        out += ['', f'**{label}:** {one_line(text) or NOT_GIVEN}']
    return out


def wave_rows(steps, waves):
    titles = {s['id']: s['title'] for s in steps}
    rows = ['| Wave | Stories | Starts after |', '|---|---|---|']
    for number, layer in enumerate(waves, 1):
        after = 'the start of the epic' if number == 1 else f'wave {number - 1} is merged'
        rows.append(f'| {number} | ' + cell(', '.join(
            f'{sid} ({short(titles.get(sid), TITLE_LIMIT)})' for sid in layer), None)
            + f' | {after} |')
    placed = {sid for layer in waves for sid in layer}
    left = [s['id'] for s in steps if s['id'] not in placed]
    if left:
        rows.append('| none | ' + cell(', '.join(dict.fromkeys(left)), None)
                    + ' | never: a dependency cycle stops them |')
    return rows


def graph_lines(steps, waves):
    """One line per story, by wave: the story and, after the arrow, the stories it needs."""
    first = {}
    for step in steps:
        first.setdefault(step['id'], step)
    order = [(f'wave {n}', sid) for n, layer in enumerate(waves, 1) for sid in layer]
    placed = {sid for _, sid in order}
    order += [('no wave', sid) for sid in first if sid not in placed]
    width = max(len(name) for name, _ in order)
    out, last = [], None
    for name, sid in order:
        step = first[sid]
        label = (name if name != last else '').ljust(width)
        last = name
        head = f"{label}  ── [{sid}] {short(step['title'], TITLE_LIMIT)}"
        deps = step['depends_on'] or []
        out.append(head + (f"  ◀── {', '.join(deps)}" if deps else ''))
    return out


def order_lines(steps, waves, limit):
    """The order of the stories: the waves, the graph and what runs in parallel."""
    if not steps:
        return [NO_STORIES]
    together = 'one at a time' if limit == 1 else 'in parallel'
    return [*wave_rows(steps, waves), '', '```', *graph_lines(steps, waves), '```', '',
            '**Note:** each line is one story, in the order of its wave. The arrow points '
            'to the stories that the story needs. A story starts when these stories are '
            f'merged. The stories of one wave run {together}, at most '
            f"{count(limit, 'story', 'stories')} at the same time."]


# the decisions ----------------------------------------------------------------------------------

def not_of_user(header, cells):
    """True for a row of the Decision log that the user did not decide, also with no name."""
    at = design.column_at(header, DECIDED_BY)
    who = cells[at] if at is not None and at < len(cells) else ''
    return who.strip(' `*').lower() not in ('user', 'owner')


def flow_decisions(flow):
    """The choices of the flow and its design sessions that the user did not make."""
    return logged_choices(flow, lambda meta: meta.get('mode') in ('design', 'design-review'))


def logged_choices(flow, wanted, skip=NOT_CHOICES, own=lambda entry: True):
    """(time, what, by, why, others) of each line that is not of the user, oldest first, in the
    decision log of the flow and of each of its sessions whose session.json passes `wanted`.
    others: the options that the answer did not take, or None when the line has no options.
    own: says which lines of the flow log count.

    skip: the kinds of a line that is no choice. A note shows its text, as the question that it
    can name is only its subject."""
    logs = [common.flow_dir(flow) / 'decisions.jsonl']
    for entry in flows.flow_sessions(flow):
        sdir = common.state_root() / 'sessions' / entry['session']
        if wanted(read_json(sdir / 'session.json', {}) or {}):
            logs.append(sdir / 'decisions.jsonl')
    out = []
    for path in logs:
        for d in read_jsonl(path):
            if d.get('by', 'user') == 'user' or d.get('kind') in skip \
                    or (path is logs[0] and not own(d)):
                continue
            asked = d.get('question') if d.get('kind') != 'note' else None
            chosen = d.get('answer') if asked else None
            options = d.get('options') if asked and isinstance(d.get('options'), list) else []
            out.append((d.get('t') or '', ' → '.join(x for x in (asked or d.get('text'), chosen) if x)
                        or d.get('kind') or 'a decision', d.get('by'), d.get('reason'),
                        '; '.join(str(o) for o in options if o != chosen) or None))
    return sorted(out, key=lambda x: x[0])


def choice_rows(choices):
    """The table of the choices of `logged_choices`; [] for none."""
    head = ['Decision', *(name for name, _pattern, _hint in design.COLUMNS['Decision log'])]
    rows = [table_row([what, others or NOT_GIVEN, why or NOT_GIVEN, by])
            for _t, what, by, why, others in choices]
    return [table_row(head), '|---' * len(head) + '|', *rows] if rows else []


def decision_lines(lines, flow):
    """(the text about the decisions made without the user, their number)."""
    out, number = table_part(lines, 'Decision log', not_of_user)
    if not out:
        out = ['The epic names no decision made without the user.'
               if part_lines(lines, 'Decision log') else NO_PART]
    rows = choice_rows(flow_decisions(flow))
    if rows:
        out += ['', 'The flow made these decisions during the design:', '', *rows]
    return out, number + len(rows[2:])


# the changes since the text that the owner saw ---------------------------------------------------

def seen_text(flow):
    """The epic as the owner saw it last, or None."""
    return kept_text(common.flow_dir(flow) / SEEN)


def kept_text(path):
    """The text of a kept copy, or None. A lost copy comes back from the mirror first."""
    if not path.exists():
        common.on_lost(path)
    try:
        return path.read_bytes().decode('utf-8', errors='replace')
    except OSError:
        return None


def named_parts(text):
    """{key: (name, its lines with text)} of each heading of the epic, with no story table and no
    line of marks only (`|---|---|`).

    The key of a story or of a task of a plan is its id, and the key of another part is the path of
    its headings with no numbers. So a new title of a story is a change of this story, and a new
    number of a part is no change.
    No line has a secret: `excerpt` can cut the name of a secret and leave a part of its value."""
    lines = STORY_TABLE_RE.sub('', text.replace('\r\n', '\n'), count=1).split('\n')
    heads = design.headings(lines)
    title = next((head for head in heads if head[1] == 1), None)
    starts = [(0, 0, None), *(head for head in heads if head is not title)]
    out, path = {}, []
    for (start, level, name), end in zip(starts, [*(h[0] for h in starts[1:]), len(lines)]):
        story = design.STEP_RE.match(lines[start]) if name else None
        task = plancheck.TASK_HEADER_RE.match(lines[start]) if name else None
        words = f'### {story.group(2).lower()}' if story else f'### task {task.group(1).lower()}' \
            if task else design.plain_title(name or '')
        path = [step for step in path if step[0] < level] + [(level, words, name)]
        own = next((n for n, step in enumerate(path) if step[1].startswith('### ')), 0)
        key = tuple(words for _level, words, _name in path[own:])
        while key in out:  # a second heading with the same words
            key += ('',)
        first = start if story or task or not name else start + 1  # their title is a part too
        out[key] = (' › '.join(one_line(n) for _l, _w, n in path[own:] if n) or HEAD_PART,
                    [ini.scrub(line.rstrip()) for line in lines[first:end]
                     if line.strip(' \t|:-')])
    return out


def excerpt(line, at):
    """line, cut around the character at: the start of a long line can be equal in both texts."""
    start = max(0, min(at - CHANGED_CHARS // 3, len(line) - CHANGED_CHARS))
    end = start + CHANGED_CHARS
    return ('...' if start else '') + line[start:end] + ('...' if end < len(line) else '')


def changed_lines(old, new):
    """The changes from the lines old to the lines new: `- ` for an old line, `+ ` for a new one."""
    out = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        for n in range(max(b - a, d - c) if tag != 'equal' else 0):
            was, now = old[a:b][n:n + 1], new[c:d][n:n + 1]  # one line or none
            at = len(os.path.commonprefix([*was, *now])) if was and now else 0
            out += [f'- {excerpt(line, at)}' for line in was]
            out += [f'+ {excerpt(line, at)}' for line in now]
    return out


def change_lines(seen, text):
    """(the text about each part that differs from the epic seen, the number of these parts)."""
    before, after = named_parts(seen), named_parts(text)
    out, number = [], 0
    for key in [*after, *(key for key in before if key not in after)]:
        was, now = before.get(key), after.get(key)
        lines = changed_lines(was[1] if was else [], now[1] if now else [])
        if was and now and not lines:
            continue
        number += 1
        word = 'changed' if was and now else 'new' if now else 'removed'
        out += ['', f'**{(now or was)[0]}** ({word})']
        if lines:
            out += ['', '```diff', *lines[:CHANGED_LINES], '```']
        if len(lines) > CHANGED_LINES:
            out += ['', f"{count(len(lines) - CHANGED_LINES, 'more changed line')}."]
    return out, number


# the text ---------------------------------------------------------------------------------------

def render(flow, path, rel, data, limit, seen=None, name='epic'):
    """The text of the explanation of the epic file path (bytes data).

    limit: the number of stories of the flow that run at the same time. seen: the epic as the
    owner saw it last, or None. name: what the last link opens.
    """
    text = data.decode('utf-8', errors='replace')
    lines = text.replace('\r\n', '\n').split('\n')
    check = design.check_design(path, data, full=True)
    steps, _problems = design.parse_steps(text)
    title, waves = check['title'] or Path(rel).stem, check['waves']
    steps_line = section_line(lines, PARTS['Implementation steps'])
    questions, asked = table_part(lines, 'Open questions')
    decisions, decided = decision_lines(lines, flow)
    changes, changed = change_lines(seen, text) if seen is not None else ([], 0)
    verdict = ('ready' if check['verdict'] == 'ready'
               else f"{check['verdict']} ({count(len(check['problems']), 'problem')})")
    out = [f'# {one_line(title)}', '', '## Summary', '',
           f"- **{link(rel, steps_line, count(len(steps), 'story', 'stories'))}**, in "
           f"{count(len(waves), 'wave')}. At most {count(limit, 'story', 'stories')} "
           f'{"runs" if limit == 1 else "run"} at the same time.',
           f"- **Design check: {verdict}**." + (
               '' if check['verdict'] == 'ready' else ' The driver fixes the format first.'),
           f"- **{count(asked, 'open question')}**, settled in the plans of their stories.",
           f"- **{count(decided, 'decision')} made without the user**."]
    if changed:
        out += [f"- **{count(changed, 'part')} changed** since the text that you saw.", '',
                '## What changed since the text that you saw', '',
                CHANGE_NOTE, *changes]
    for part in ('Goal', 'Non-goals', 'Today', 'Target architecture'):
        out += ['', f'## {part}', '', *(part_lines(lines, part) or [NO_PART])]
    out += ['', '## The stories']
    for step in steps:
        out += story_lines(step, rel)
    out += [] if steps else ['', NO_STORIES]
    out += ['', '## The order of the stories', '', *order_lines(steps, waves, limit)]
    out += ['', '## Open questions', '', *(questions or [
        'The epic has no open question.' if part_lines(lines, 'Open questions') else NO_PART])]
    out += ['', '## Decisions made without the user', '', *decisions]
    out += ['', f'## {design.RISKS[0]}', '', *(part_lines(lines, design.RISKS[0]) or [NO_PART])]
    others = other_parts(lines, rel)
    if others:
        out += ['', f"The epic also has these parts, which are not in this text: "
                    f"{', '.join(others)}."]
    out += ['', f'[Read the full {name}](<{path.as_posix()}>).', '']
    return '\n'.join(map(ini.scrub, out))  # line by line: a value ends at the end of its line


def write_explain(flow, epic_path):
    """Write `<flow folder>/epic-explain.md` for the epic file; returns its path as text.

    epic_path is absolute or relative to the repository of the flow. The file is written with
    `common.atomic_write`: a kill leaves the old file or the new one, never a part. A missing or
    unreadable epic still gives a short file that says so.
    """
    info = flows.load_flow(flow) or {}
    path = resolve_epic(flow, epic_path, info)
    rel = design.flow_design_rel(path, info) if info.get('repo') else Path(path).as_posix()
    try:
        data = path.read_bytes()
    except OSError as exc:
        text = (f'# The epic {rel}\n\nThe driver cannot read the epic file: '
                f'{one_line(exc.strerror or exc)}. Read the epic file before the answer.\n')
    else:
        text = render(flow, path, rel, data, flows.max_active(info), seen_text(flow))
    target = common.flow_dir(flow, create=True) / FILE
    common.atomic_write(target, text)
    return str(target)


def design_question(flow, epic_rel):
    """The keyword arguments of `questions.add` for the design-review question of the epic.

    It is the same question as `question add --approve-design <epic> --decision design --recommend 1`
    (yes): `questions.add` writes the explanation. A relative epic path is in the repository of the
    flow.
    """
    return {'flow': flow, 'sender': SENDER, 'question': QUESTION, 'reason': REASON,
            'decision': 'design', 'recommend': 1,
            'approve_design': str(resolve_epic(flow, epic_rel))}

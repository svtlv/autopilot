"""The texts of a SIMPLE flow for the user (Story 15), with no model: the plan explanation, the
decide question and the pull request body.

The files are in the flow folder:

    plan-explain-<n>.md   the explanation of round n: one more for each `Revise the plan`
    plan-round-<n>.md     the plan of round n as the owner saw it last
    pr-body.md            the text of the pull request

    plan file ─► write_explain ─► decide_question ─► (the run) ─► pr_body ─► `publish`

Note: the driver writes the explanation before the question, and the body before the publish. Both
read the plan file at that time. A plan that changes while its question is open gets a new explanation
of the same round (`qexplain`).

The owner decides from the explanation alone, so it holds each part of the plan for the owner in
full: the Overview, the Context, the parts of `OWNER_RE`, each task with its files and its steps,
the tests, the run, the decisions made without the user, and the Post-Completion as the actions of
the owner. From round 2, and for a plan that changed after the owner saw it, it also names what changed
since the last explanation. It has a link to each other part of the plan. `qexplain` uses the same text
for the draft of a plan, with no part about the run.

The parts of a plan come from the grammar of the runner (`plancheck.parse_plan`) and from the form
of the planner: its `##` sections, the `**Files:**` block of each task and the `Files involved`
item. A missing part gives a short fixed line, so no file is ever empty. The fixed text is in
ASD-STE100 style; the text from the plan stays as the plan has it, with no secret (`ini.scrub`).

The caller gives the place: the result of `place.implementation_place`. So the explanation, the
question and the run use the same one.

Layer: it imports `common`, `conductpr`, `design`, `epicexplain`, `flows`, `ini`, `layout`, `place`,
`plancheck` and `simplestory`. Its callers are the passes of the conductor over a SIMPLE flow,
`qexplain` and `reportinput`.
"""
import re
from pathlib import Path

from . import common, conductpr, design, epicexplain, flows, ini, layout, plancheck, simplestory
from .common import one_line
from .epicexplain import cell, count, link
from .place import plan_heading, run_work

# one file of each for each round (`mirror.NUMBERED` has the same forms)
EXPLAIN = 'plan-explain-{}.md'
ROUND = 'plan-round-{}.md'
BODY = 'pr-body.md'
QUESTION = 'Implement the plan now?'
REVISE = 'Revise the plan'
STOP = 'Stop here'
END = '(autopilot)'  # the last line of the pull request text
BODY_HEAD = ('| Task | Title | State |', '|---|---|---|')
NO_PLAN = 'The plan file is not in the run folder: see the commits of the branch.'
NOT_READ = '# The {}\n\nThe driver cannot read the {} file. Read it before the answer.\n'
NO_PART = 'The plan gives no text for this part.'
NO_STEPS = 'The plan gives no steps for this task.'
BEFORE = 'the last explanation'
OVERVIEW = r'overview\b'
# the parts with their own place in the explanation, each with the pattern of its heading
PARTS = {'Overview': OVERVIEW, 'Context': r'context\b',
         'Validation commands': r'validation commands?\b',
         'Post-Completion': r'post[- ]?completion\b'}
# a `##` part that the owner also needs, when the plan has it
OWNER_RE = re.compile(r'(?:goals?|non[- ]?goals?|today|current state|after|target|risks?|decisions?'
                      r'|(?:open|settled) questions?)\b')
MOVES_SHOWN = 10  # files that move to a new worktree
# a log line that is no choice; the notes of the driver are in the table of a plan
NOT_CHOICES = tuple(kind for kind in epicexplain.NOT_CHOICES if kind != 'note')
FILES_RE = re.compile(r'(?i)^\s*(?:\*\*)?files(?::\*\*|\*\*:|:)(.*)$')
INVOLVED_RE = re.compile(r'(?i)^(\s*)(?:[-*+]\s+)?(?:\*\*)?files involved\b(.*)$')
ITEM_RE = re.compile(r'^\s*[-*+]\s+(.*)$')
# a name in backticks, or a note in parentheses: the names in a note are no files
PART_RE = re.compile(r'`([^`]+)`|\((?:[^()`]|`[^`]*`|\([^()]*\))*\)')
PATH_RE = re.compile(r'[/\\]|\.[A-Za-z0-9]{1,8}$')


# the parts of a plan ---------------------------------------------------------------------------

def read_text(path):
    """The text of the plan file, or None when it cannot be read."""
    try:
        return Path(path).read_bytes().decode('utf-8', errors='replace')
    except (OSError, TypeError):
        return None


def head_of(path):
    """(title, goal) of the plan file: its title with no "Plan:", and the first two sentences of
    its Overview. None for each one that is not there."""
    return plan_heading(path), epicexplain.first_sentences(overview(read_text(path) or ''))


def overview(text):
    return design.section_body(text.splitlines(), OVERVIEW)


def names_in(text, first=True):
    """The file names in the text of a file item: the names in backticks outside a note, else the
    plain names between commas. first: the first name in backticks always counts (`Makefile`);
    another one must look like a path, since an item can also name a function."""
    spans = [m.group(1).strip() for m in PART_RE.finditer(text) if m.group(1)]
    if spans:
        return [name for n, name in enumerate(spans) if (first and n == 0) or PATH_RE.search(name)]
    plain = [part.strip(' .') for part in PART_RE.sub('', text).split(',')]
    return [name for name in plain if PATH_RE.search(name) and not re.search(r'\s', name)]


def file_items(body):
    """[(change, file)] of the **Files:** block of a task: `- Modify: `a.py`, `b.py``. The block
    ends at the first step, at other text, or at a blank line after its items."""
    out, inside, seen = [], False, False
    for _number, line, fenced in plancheck.scan(body):
        head = None if fenced else FILES_RE.match(line)
        item = None if fenced or plancheck.CHECKBOX_RE.match(line) else ITEM_RE.match(line)
        if head:
            inside, seen, text = True, False, head.group(1)
        elif not inside or (not line.strip() and not seen):
            continue
        elif item:
            seen, text = True, item.group(1)
        else:
            inside = False
            continue
        change, colon, rest = text.partition(':')
        if not colon or '`' in change:
            change, rest = '', text
        out += [(change.strip(' *'), name) for name in names_in(rest)]
    return out


def involved(text):
    """The files of the `Files involved` item of the plan, with its deeper lines."""
    out, depth = [], None
    for _number, line, fenced in plancheck.scan(text.splitlines()):
        head = None if fenced else INVOLVED_RE.match(line)
        if head:
            depth, line = len(head.group(1)), head.group(2)
        elif depth is None or fenced:
            continue
        elif line.strip() and len(line) - len(line.lstrip()) <= depth:
            depth = None
            continue
        out += names_in(line, first=False)
    return list(dict.fromkeys(out))


def read_tasks(text):
    """The tasks of the plan as the runner reads them (`plancheck.parse_plan`: `id`, `title`,
    `line`, `boxes`, `done`), each one with its text (`body`, up to the line `end`), its `files`
    (`file_items`) and its test steps (`checks`)."""
    lines, tasks = text.splitlines(), plancheck.parse_plan(text)[0]
    ends = [task['line'] - 1 for task in tasks[1:]] + [len(lines)]
    for task, end in zip(tasks, ends):
        body = []
        for _number, line, fenced in plancheck.scan(lines[task['line']:end]):
            if not fenced and plancheck.SECTION_END_RE.match(line):
                break
            body.append(line)
        boxes = [plancheck.CHECKBOX_RE.match(line)
                 for _number, line, fenced in plancheck.scan(body) if not fenced]
        task.update(body=body, end=task['line'] + len(body), files=file_items(body))
        task['checks'] = [box.group(2) for box in boxes
                          if box and plancheck.TEST_WORDS_RE.search(box.group(2))]
    return tasks


# the explanation -------------------------------------------------------------------------------

def explain_path(flow, n):
    """The explanation file of round n (from 1) of the flow."""
    return common.flow_dir(flow) / EXPLAIN.format(n)


def listed(names, limit):
    """The first names, and how many more there are."""
    more = len(names) - limit
    return ', '.join(f'`{name}`' for name in names[:limit]) + (f' and {more} more' if more > 0
                                                              else '')


def part_lines(lines, name):
    return epicexplain.part_lines(lines, name, PARTS)


def without_tasks(lines, tasks):
    """lines with an empty line in place of each line of a task: the numbers stay. A plan can have
    its tasks directly below the Overview."""
    lines = list(lines)
    for task in tasks:
        lines[task['line'] - 1:task['end']] = [''] * (task['end'] - task['line'] + 1)
    return lines


def more_parts(lines, rel, tasks):
    """What the explanation does with each `##` part that is not in PARTS (lines: the plan
    `without_tasks`): (the full text of the ones for the owner, the text before the tasks, a link
    to each other one)."""
    spans = epicexplain.part_spans(lines, PARTS).values()
    heads = [head for head in design.headings(lines) if head[1] <= 2]
    owner, before, links = [], [], []
    for (at, level, words), end in zip(heads, [*(h[0] for h in heads[1:]), len(lines)]):
        if level == 1 or any(start <= at < stop for start, stop, _level in spans):
            continue
        text = epicexplain.moved(lines[at + 1:end], 2)
        if OWNER_RE.match(design.plain_title(words)):
            owner += ['', f'## {one_line(words)}', '', *(text or [NO_PART])]
        elif any(at < task['line'] - 1 < end for task in tasks):
            before += text
        else:
            links.append(link(rel, at + 1, one_line(words)))
    return owner, before, links


def task_lines(tasks, rel):
    """Each task in full, as the plan has it: its files, its steps and its other text."""
    out = []
    for task in tasks:
        head = link(rel, task['line'], f"Task {one_line(task['id'])}")
        done = f" ({task['done']} of {task['boxes']} steps done)" if task['done'] else ''
        out += ['', f"### {head} — {one_line(task['title'])}{done}", '',
                *(epicexplain.moved(task['body'], 3, 3) or [NO_STEPS])]
    return out


def file_rows(tasks, context):
    """The file table: each file of a **Files:** block with its changes and its tasks, then the
    files that only the context of the plan names (there a name can be the end of a path)."""
    found = {}
    for task in tasks:
        for change, name in task['files']:
            changes, ids = found.setdefault(name, ([], []))
            changes.append(change)
            ids.append(task['id'])
    rows = [f'| {cell(f"`{name}`")} | ' + ' | '.join(
        cell(', '.join(dict.fromkeys(filter(None, words)))) for words in parts) + ' |'
        for name, parts in found.items()]
    rows += [f'| {cell(f"`{name}`")} | named in the context | — |' for name in context
             if not any(f'/{known}'.endswith(f'/{name}') or f'/{name}'.endswith(f'/{known}')
                        for known in found)]
    return (['| File | Change | Tasks |', '|---|---|---|'] + rows) if rows else []


def check_rows(tasks):
    rows = [f"| {cell(task['id'])} | {cell(step, None)} |"
            for task in tasks for step in task['checks']]
    return (['| Task | Test step |', '|---|---|'] + rows) if rows else []


def check_lines(tasks, commands, rows):
    """The tests of the plan: its validation commands and the test steps of its tasks (rows)."""
    out = ['The runner runs these commands to check the work:', '', *commands] if commands else []
    if rows:
        out += ['', *rows] if out else rows
    bare = [task['id'] for task in tasks if not task['checks']]
    if rows and bare:
        out += ['', f"Tasks with no test step: {one_line(', '.join(bare))}."]
    return out or ['The plan has no test steps.']


def decision_rows(flow, story=simplestory.SIMPLE_ID):
    """The decisions of the flow and of the plan sessions of this story that the user did not make,
    with the notes of the driver. `epicexplain.decision_lines` reads the log of an epic and of its
    design sessions, so it has none of a plan session.

    The log of an epic has the lines of each story, so a story of an epic gets only the lines and
    the questions of its own plan sessions."""
    def of_story(meta):
        return meta.get('kind') == 'plan' and simplestory.of_story(meta, story)

    root = common.state_root() / 'sessions'
    sessions = {entry['session'] for entry in flows.flow_sessions(flow)
                if of_story(common.read_dict(root / entry['session'] / 'session.json'))}
    asked = {q['qid'] for q in flows.flow_questions(flow) if q.get('session') in sessions}

    def own(entry):
        return story == simplestory.SIMPLE_ID or entry.get('session') in sessions \
            or entry.get('qid') in asked

    return epicexplain.choice_rows(epicexplain.logged_choices(flow, of_story, NOT_CHOICES, own))


def place_text(option, info):
    """The place of an option with its folder: a new worktree names its path already."""
    return option['text'] if option.get('path') else f"{option['text']} ({info.get('repo')})"


def usable_places(place):
    """The places that can hold the run, the recommended one first: the first options of the
    decide question, in this order."""
    return [option for option in place['options'] if option['usable']]


def place_rows(place, info):
    rows = ['| Place | Use | Why |', '|---|---|---|']
    for option in place['options']:
        use, why = ('recommended', place['why']) if option['option'] == place['recommended'] \
            else ('possible', None) if option['usable'] else ('not possible', option['reason'])
        rows.append(f'| {cell(place_text(option, info))} | {use} | {cell(why)} |')
    return rows


def moves_of(place):
    """The files that a run in a new worktree takes there."""
    return next((option.get('moves') or [] for option in usable_places(place)
                 if option['option'] == 'worktree'), [])


def base_of(info, plan, place):
    """The branch that the pull request goes into: the one of `publish` (`place.run_work`)."""
    return run_work({'repo': info.get('repo') or '.', 'target': str(plan),
                     'start_branch': place.get('branch')})[2]


def publish_text(info, base):
    """What the driver does after the run, also with the choice of `flow publish-choice`."""
    choice = info.get('publish_choice') or {}
    if choice.get('mode') == 'off':
        return 'When done, I push nothing and open no pull request, as you chose.'
    if choice.get('mode') == 'push':
        return 'When done, I push the branch and open no pull request, as you chose.'
    return f"When done, I push the branch and open a {'draft ' if choice.get('draft') else ''}" \
           f'pull request into {base}.'


def path_of(tasks, info, base):
    """The way of the plan to its end, in one line."""
    mode = (info.get('publish_choice') or {}).get('mode') or 'pr'
    ends = {'off': [], 'push': ['push']}.get(mode, ['push', f'pull request into {base}'])
    return ' ─► '.join(['plan', count(len(tasks), 'task'), 'reviews', *ends])


def run_lines(tasks, info, path, place):
    """The run of the plan: its way to the end, its place and the publish."""
    base, moves = base_of(info, path, place), moves_of(place)
    out = ['```', path_of(tasks, info, base), '```', '',
           '**Note:** each arrow points to the next step. The runner makes one commit for each '
           'task. The reviews start after the last task.', '', *place_rows(place, info)]
    if moves:
        out += ['', f"Files that move to the new worktree: {listed(moves, MOVES_SHOWN)}."]
    return [*out, '', publish_text(info, base)]


def place_line(place, info):
    best = next((option for option in place['options']
                 if option['option'] == place['recommended']), None)
    return f'- **Place: {one_line(place_text(best, info))}**, recommended.' if best else \
        '- **Place: none**. The run cannot start now.'


def change_part(seen, text):
    """(the line of the summary, the part) about the changes from the plan text seen to text."""
    changes, number = epicexplain.change_lines(seen, text)
    if not number:
        return f'- **No part changed** since {BEFORE}.', []
    return (f"- **{count(number, 'part')} changed** since {BEFORE}.",
            ['', f'## What changed since {BEFORE}', '', epicexplain.CHANGE_NOTE, *changes])


def render(flow, info, path, rel, text, place=None, seen=None, story=simplestory.SIMPLE_ID,
           name='plan'):
    """The text of the explanation of the plan file path (its text: text).

    place: where the run can work, or None for a draft: its text has no part about the run. seen:
    the plan of the round before, or None. story: the story whose decisions the text gives. name:
    what the last link opens."""
    tasks, rows = read_tasks(text), decision_rows(flow, story)
    lines = without_tasks(text.splitlines(), tasks)
    owner, before, links = more_parts(lines, rel, tasks)
    files, tests = file_rows(tasks, involved(text)), check_rows(tasks)
    tested = sum(1 for task in tasks if task['checks'])
    out = [f'# {one_line(plan_heading(path) or Path(rel).stem)}', '', '## Summary', '',
           f"- **{link(rel, tasks[0]['line'] if tasks else None, count(len(tasks), 'task'))}**, "
           f"with {count(sum(task['boxes'] for task in tasks), 'step')}. "
           'The runner does one task at a time.',
           f"- **{count(len(files[2:]), 'file')}** in the file lists of the plan.",
           f"- **{count(len(tests[2:]), 'test step')}**, in {tested} of the "
           f"{count(len(tasks), 'task')}.",
           *([place_line(place, info)] if place else []),
           f"- **{count(len(rows[2:]), 'decision')} made without the user**."]
    if seen is not None:
        line, changes = change_part(seen, text)
        out += [line, *changes]
    for part in ('Overview', 'Context'):
        out += ['', f'## {part}', '', *(part_lines(lines, part) or [NO_PART])]
    out += [*owner, '', '## The tasks', *(['', *before] if before else [])]
    out += task_lines(tasks, rel) if tasks else ['', 'The plan has no tasks.']
    out += ['', '## The tests', '',
            *check_lines(tasks, part_lines(lines, 'Validation commands'), tests)]
    out += ['', '## The files', '', *(files or ['The plan names no files.'])]
    if place:
        out += ['', '## The run', '', *run_lines(tasks, info, path, place)]
    out += ['', '## Decisions made without the user', '',
            *(rows or ['No decision was made without the user.'])]
    out += ['', '## Your actions after the run', '',
            *(part_lines(lines, 'Post-Completion') or ['The plan names no action for you.'])]
    if links:
        out += ['', f"The plan also has these parts, which are not in this text: "
                    f"{', '.join(links)}."]
    out += ['', f'[Read the full {name}](<{path.as_posix()}>).', '']
    return '\n'.join(map(ini.scrub, out))  # line by line: a value ends at the end of its line


def round_path(flow, n):
    """The copy of the plan of round n that the owner saw last (`qexplain.save_seen`). Before the
    first show, it is the plan that the explanation of the round describes."""
    return common.flow_dir(flow) / ROUND.format(n)


def round_before(flow, n):
    """The plan text of the last round before round n, or None. A round with no question
    (`decide = 0`) has no copy."""
    texts = (epicexplain.kept_text(round_path(flow, k)) for k in range(n - 1, 0, -1))
    return next((text for text in texts if text is not None), None)


def write_explain(flow, plan, n, place, shown=False):
    """Write the explanation of the plan file for round n; returns its path as text.

    plan is absolute or relative to the repository of the flow, and place is the result of
    `place.implementation_place`. The same plan, place and decision log give the same bytes, so a
    conductor that starts again can write the file again. A missing or unreadable plan still gives
    a short file that says so. The copy of the plan is for the next round, which names its changes.
    shown: the owner saw this round already. Its copy stays then, and the text names the changes since
    that copy.
    """
    info = flows.load_flow(flow) or {}
    repo = info.get('repo') or '.'
    path, rel = Path(repo) / plan, Path(layout.repo_relative(repo, str(plan))).as_posix()
    text = read_text(path)
    if text is not None and not shown:
        common.atomic_write(round_path(flow, n), text)
    target = explain_path(flow, n)
    common.atomic_write(target, NOT_READ.format(f'plan {rel}', 'plan') if text is None else render(
        flow, info, path, rel, text, place, round_before(flow, n + 1 if shown else n)))
    return str(target)


# the decide question ---------------------------------------------------------------------------

def decide_question(flow, plan_rel, details, place):
    """The keyword arguments of `questions.add` for the decide question, or None when no place can
    hold the run: then there is nothing to recommend.

    The options are the usable places (`usable_places`), `Revise the plan` and `Stop here`. The
    reason names a place that is not usable. The response time is the one of the policy `decide`.
    """
    info, places = flows.load_flow(flow) or {}, usable_places(place)
    if not places or not place['recommended']:
        return None
    moves = moves_of(place)
    words = [f'The plan is {plan_rel}.',
             f"Recommended place: {place_text(places[0], info)}. Why: {place['why']}."]
    if moves:
        words.append(f'Files that move to the new worktree: {listed(moves, MOVES_SHOWN)}.')
    words += [f"Not possible: {place_text(option, info)} ({option['reason']})."
              for option in place['options'] if not option['usable']]
    words.append(publish_text(info, base_of(info, plan_rel, place)))
    return {'flow': flow, 'sender': epicexplain.SENDER, 'question': QUESTION,
            'reason': ' '.join(words), 'decision': 'decide', 'recommend': 1,
            'options': [f'Implement in {place_text(option, info)}' for option in places]
            + [REVISE, STOP],
            'details_file': str(details)}


# the pull request ------------------------------------------------------------------------------

def task_state(task):
    if not task['boxes']:
        return 'no steps'
    return 'done' if task['done'] == task['boxes'] \
        else f"open ({task['done']} of {task['boxes']} steps done)"


def body_text(flow, info):
    """The text of the pull request of the flow (info: its flow.json), at most `conductpr.LIMIT`
    characters: the title of the plan, its goal and its tasks with their states.

    The plan is where it is now (`simplestory.plan_path`): the runner moves it to `completed/` at
    the end of a run. With no file the title and the goal come from the story record.
    """
    story, path = simplestory.saved_story(info), simplestory.plan_path(info)
    text = read_text(path)
    title, goal = head_of(path) if text is not None else (None, None)
    title = one_line(title or story.get('title')) or f'The plan of flow {flow}'
    goal = goal or epicexplain.short(story.get('goal'), 2 * epicexplain.GOAL_LIMIT)
    rows = [f"| {cell(task['id'])} | {cell(task['title'])} | {task_state(task)} |"
            for task in (read_tasks(text) if text is not None else ())]
    head = [epicexplain.short(title, conductpr.TITLE_LIMIT), '', *([goal, ''] if goal else [])]
    head += BODY_HEAD if rows else [NO_PLAN if text is None else 'The plan has no tasks.']
    return conductpr.fitted(head, rows, 'More tasks: {}. See the plan file.', END)


def pr_body(flow, info):
    """Write the text of the pull request to the flow folder; returns its path as text, the
    `body_file` of `publish`."""
    target = common.flow_dir(flow) / BODY
    common.atomic_write(target, body_text(flow, info))
    return str(target)

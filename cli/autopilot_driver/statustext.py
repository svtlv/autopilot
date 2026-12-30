"""`status [--flow ID]...`: the status of flows as Markdown text, with no model and no host call:
the layout of "The Status of All Stories" in `monitoring.md`.

    select the flows ──► restore lost records, endpass.look ──► render, one flow at a time

    flow.json ─────────┐
    conductor.json ────┤
    session records ───┼──► render ──► first line, table, side tasks, diagram, Note
    questions, side ───┘

Note: `render` reads saved records and writes none of them. Only a lost record comes back from the
mirror: the command restores the records of each flow before it reads them. A record can be missing
or old, so each part has a fallback.

The command makes one other write: `endpass.look` starts the end pass of a flow whose conductor the
watchdog gave up, as each command that shows a flow does.

Titles and the other values of a record can come from the repository or from a model. `cell` takes
out each control character, cuts the value and escapes what Markdown reads as markup.

Layer: it imports `common`, `conductrec`, `design`, `endpass`, `epicmerge`, `flowdone`,
`flowlist`, `flows`, `guard`, `mirror`, `publish`, `side`, `simplestory`, `termreport` and `watch`.
Only `cli` imports it.
"""
import functools
import re

from . import (
    common, conductrec, design, endpass, epicmerge, flowdone, flowlist, flows, guard, mirror,
    publish, side, simplestory, termreport, watch)

TITLE_LIMIT = 60  # characters of a story title
VALUE_LIMIT = 40  # characters of each other value of a record
MARKUP_RE = re.compile(r'([\\|\[\]<`])')  # the backslash too, else it cancels the next escape
REQUEST_RE = re.compile(r'/(pull|merge_requests)/(\d+)')
ARROW = ' ──▶ '
STATES = {'done': '✅ done', 'running': '▶ running', 'ready': '🟢 ready', 'waiting': '⏳ waiting',
          'blocked': '⛔ blocked', 'failed': '❌ failed'}
ENDED = {'blocked': 'stopped: see the report', 'failed': 'failed: see the report'}
FLOW_STATES = {'pausing': 'The flow is pausing.', 'paused': 'The flow is paused.',
               'stopping': 'The flow is stopping.', 'stopped': 'The flow is stopped.',
               flows.DONE: 'The flow is done.'}
# `Now` of a running story by its stage. The stages `plan` and `run` read the session instead
STAGES = {'worktree': 'worktree', 'explain': 'explanation', 'decide': 'implement question',
          'ran': 'publish', 'publish': 'publish', 'ci': 'waits for CI', 'merge': 'merge'}
# the stage of a running story with no usable record, from its state in flow.json
BY_STATE = {'planning': 'plan', 'running': 'run', 'merging': 'merge'}


def add_parser(sub):
    """Add the command `status` to the subcommands of the driver."""
    # a description and no help: a help line would change the top help
    s = sub.add_parser('status', description='print the status of each open flow of this '
                                             'repository as Markdown: a table of the stories, '
                                             'their order and the side tasks')
    s.add_argument('--flow', action='append', metavar='ID',
                   help='print this flow, also a done one; the option can repeat')
    s.set_defaults(fn=cmd_status)


def cmd_status(args):
    """Print the status of each named flow, else of each open flow of this repository."""
    try:
        if args.flow:
            selected = list(dict.fromkeys(args.flow))
            for flow in selected:
                flows.require_flow(flow)  # an unknown id ends the command before any end pass
        else:
            selected = open_flows()
        for flow in selected:
            restore_lost(flow)  # first: the look reads conductor.json
            endpass.look(flow)  # before the read: a flow that this look ends shows as done
        metas = functools.cache(guard.session_metas)  # after each restore: one read for all flows
        blocks = []
        for flow in selected:
            heading = f'## {flow}\n\n' if len(selected) > 1 else ''
            blocks.append(heading + render(flow, metas))
    except (flows.FlowError, common.LockTimeout) as exc:
        common.die(str(exc))
    print('\n'.join(blocks) if blocks else 'There is no open flow.\n', end='')


def open_flows():
    """The ids of the flows of this repository that are not done, the newest first. A paused or
    stopped flow counts. Outside a repository each flow counts, as for `flow list`."""
    git_dir = common.git_common_dir()
    names = {folder.name for folder in
             flowlist.recent_folders(common.state_root() / 'flows', None)}
    if git_dir:  # a flow can survive in the mirror only
        names.update(mirror.mirrored_flows(git_dir))
    found, cache = [], {}
    for flow in names:
        info = flows.load_flow(flow)  # a lost record comes back from the mirror here
        if info is None or info.get('state') == flows.DONE:
            continue
        if git_dir and not flowlist.same_checkout(info, git_dir, cache):
            continue
        found.append((info.get('created') or 0, flow))
    return [flow for _, flow in sorted(found, reverse=True)]


def restore_lost(flow):
    """Bring back from the mirror what the flow lost in parts: `load_flow` brings back a whole flow
    folder only. A lost session must be back before the chain of resumed sessions is read, else an
    older session of the chain shows."""
    folder = common.flow_dir(flow)
    # the flow log first: each later restore writes a line into it, and a new short log would hide
    # the rules and the decisions of the mirror
    for name in ('decisions.jsonl', conductrec.RECORD, side.RECORD):
        if not (folder / name).is_file():
            common.on_lost(folder / name)
    common.on_sessions(flow)


def render(flow, metas=None):
    """The status of the flow as Markdown. FlowError: the flow is unknown. metas: a cached
    `guard.session_metas`, which several flows share."""
    metas = metas or functools.cache(guard.session_metas)
    info = flows.require_flow(flow)
    record = conductrec.read(flow)
    if simplestory.is_simple(info):
        rows, ready = [_simple_row(info, record, metas)], []  # one row: no diagram and no Note
    else:
        ready = flows.ready_steps(info)
        rows = _story_rows(info, record, ready, metas)
    blocks = [_first_line(info, rows, flows.flow_questions(flow))]
    if rows:
        blocks.append(_table(rows))
    blocks += _side_lines(flow)
    left = [row for row in rows if row['mark'] != 'done']
    if len(left) >= 2:
        arrows = _arrows(left)
        if arrows:
            blocks.append('\n'.join(['```', *arrows, '```']))
        blocks.append(_note(left, ready, bool(arrows), _quiet(info)))
    return '\n\n'.join(blocks) + '\n'


def cell(value, limit=VALUE_LIMIT):
    """A value of a record as safe Markdown text on one line."""
    return MARKUP_RE.sub(r'\\\1', termreport.brief(value, limit))


# the rows ----------------------------------------------------------------------------------------

def _quiet(info):
    """True for a held or a done flow: nothing starts in it."""
    return info.get('state') in flows.QUIET_STATES


def _ready_now(info, next_):
    if _quiet(info):
        return 'does not start now'
    return 'starts next' if next_ else 'starts when a place opens'


def _number_order(sid):
    number = re.match(r'\d+', sid)
    return int(number.group()) if number else 0, sid


def _story_rows(info, record, ready, metas):
    """One row for each step of flow.json, in the order of the story numbers. A row is {id, title,
    mark (a key of STATES), now, open (the dependencies that are not done)}."""
    steps = info.get('steps') or {}
    rows = []
    for sid in sorted(steps, key=_number_order):
        step = steps[sid]
        state = step.get('state') or 'queued'
        depends = step.get('depends_on')  # None: the design gave no usable list
        open_ = sorted((d for d in depends or () if (steps.get(d) or {}).get('state') != 'done'),
                       key=_number_order)
        if state == 'done':
            mark, now = 'done', _done_now(step)
        elif state in BY_STATE:
            mark, now = 'running', _running_now(record, sid, state, step.get('pr'), metas)
        elif state in ENDED:
            mark, now = state, ENDED[state]
        elif depends is None or open_:
            needs = ', '.join(cell(d) for d in open_)
            mark, now = 'waiting', f'needs {needs}' if needs else 'its dependencies are not known'
        else:
            mark, now = 'ready', _ready_now(info, sid in ready)
        rows.append({'id': sid, 'title': step.get('title'), 'mark': mark, 'now': now,
                     'open': open_})
    return rows


def _simple_row(info, record, metas):
    """The one row of a SIMPLE flow, from its saved records only. `simplestory.view` and
    `plan_path` search the worktree and the repository, so this does not use them."""
    story = simplestory.saved_story(info)
    published = info.get('publish') or {}
    session = story.get('run_session') or published.get('session')
    url = published.get('pr')
    if info.get('state') == flows.DONE:
        mark = _simple_end(info, session, metas)
        if mark == 'done':
            now = _simple_done_now(url, session, metas)
        else:
            now = f'{_request(url)}, {ENDED[mark]}' if url else ENDED[mark]
    elif session or story:
        mark = 'running'
        state = 'running' if session else 'planning'
        now = _running_now(record, simplestory.SIMPLE_ID, state, url, metas)
    else:
        mark, now = 'ready', _ready_now(info, True)
    return {'id': '1', 'title': story.get('title') or info.get('task'), 'mark': mark, 'now': now,
            'open': []}


def _simple_end(info, session, metas):
    """The mark of the story of a `done` SIMPLE flow. An `incomplete` flow can have a run that did not
    end `done`, or no run: its story is not done."""
    if info.get('result') != flowdone.INCOMPLETE:
        return 'done'
    path = _session_folder(session, metas) / 'state.json' if session else None
    state = common.read_json(path) if path else None
    status = state.get('status') if isinstance(state, dict) else None
    return status if status in ('done', 'failed') else 'blocked'


# Now ---------------------------------------------------------------------------------------------

def _request(url):
    """`PR #5`, or `MR !5` for GitLab."""
    found = REQUEST_RE.search(str(url))
    if not found:
        return 'PR'
    return f'MR !{found[2]}' if found[1] == 'merge_requests' else f'PR #{found[2]}'


def _done_now(step):
    if step.get('pr'):
        return _request(step['pr'])
    return 'merged, no PR' if epicmerge.no_request(step) else 'done, no PR'


def _simple_done_now(url, session, metas):
    if url:
        return _request(url)
    found = publish.ended_publish(_session_folder(session, metas)) if session else None
    return 'pushed, no PR' if found and found.get('pushed') else 'done, no PR'


def _running_now(record, sid, state, url, metas):
    """What a running story does now. state: its state in flow.json; url: its request, or None."""
    saved = ((record or {}).get('stories') or {}).get(sid)
    story = conductrec.story(record, sid) if isinstance(saved, dict) else None
    stage = story['stage'] if story else None
    if state == 'merging':
        stage = 'merge'
    elif stage not in (*STAGES, 'plan', 'run'):  # no record, or a story that ended and runs again
        stage = BY_STATE[state]
    if stage == 'plan':
        return _plan_now(_timeline(story and story['plan_session'], metas))
    if stage == 'run':
        return _run_now(_timeline(story and story['run_session'], metas))
    now = STAGES[stage]
    return f'{_request(url)}, {now}' if url and stage in ('ci', 'merge') else now


def _session_folder(session, metas):
    """The folder of the newest session of the chain of session: a resume makes a new one, and a
    held flow has no conductor that records it. Its lost files come back from the mirror."""
    folder = common.state_root() / 'sessions' / guard.newest(session, metas())
    # the log first: each later restore writes a line into it, and a log with a line stays
    for name in ('decisions.jsonl', 'state.json'):
        if not (folder / name).is_file():
            common.on_lost(folder / name)
    return folder


def _timeline(session, metas):
    """The events of the run of a session, all of them: its state holds only the last 40."""
    if not session:
        return []
    folder = _session_folder(session, metas)
    saved = common.read_json(folder / 'state.json')
    return watch.events_since(folder, saved if isinstance(saved, dict) else {}, 0)


def _with_round(name, section):
    """name with the round of the section, when it has one. The first code review is round 0, and
    no user counts from 0."""
    number = re.search(r'\d+', str(section or ''))
    return f'{name} round {int(number[0])}' if number and int(number[0]) else name


def _plan_now(events):
    """The conductor keeps the stage `plan` during the plan review, so the session tells it."""
    last = next((e for e in reversed(events) if e.get('kind') == 'phase-start'), None)
    if last and last.get('phase') == 'plan review':
        return _with_round('plan review', last.get('section'))
    return 'plan'


def _run_now(events):
    """`Task 3/8` of the last task start, or the phase that started after it. The key `tasks` of
    the state counts checkboxes, not tasks."""
    last = next((e for e in reversed(events) if e.get('kind') in ('task-start', 'phase-start')),
                None)
    if last is None:
        return 'run'
    if last['kind'] == 'phase-start':
        return _with_round(cell(last.get('phase') or 'run'), last.get('section'))
    if last.get('task') and last.get('tasks'):
        return f"Task {cell(last['task'])}/{cell(last['tasks'])}"
    return 'implementing tasks'  # a plan with no numbered task


# the blocks --------------------------------------------------------------------------------------

def _first_line(info, rows, questions):
    if rows:
        done = sum(row['mark'] == 'done' for row in rows)
        running = sum(row['mark'] == 'running' for row in rows)
        total = f'{len(rows)} story' if len(rows) == 1 else f'the {len(rows)} stories'
        parts = [f"{done} of {total} {'is' if done == 1 or len(rows) == 1 else 'are'} done, "
                 f"and {running} "
                 f"{'is' if running == 1 else 'are'} running."]
    else:
        parts = [f"The flow has no story yet. Its stage is {cell(info.get('stage'))}."]
    open_ = sum(map(flows.unanswered, questions))
    if not open_:
        parts.append('There are no open questions.')
    else:
        parts.append('There is 1 open question.' if open_ == 1
                     else f'There are {open_} open questions.')
    if info.get('state') in FLOW_STATES:
        parts.append(FLOW_STATES[info['state']])
    if info.get('state') == flows.DONE and info.get('result') == flowdone.INCOMPLETE:
        parts.append('Its result is incomplete: see the report.')
    return ' '.join(parts)


def _table(rows):
    lines = ['| # | Story | State | Now |', '|---|---|---|---|']
    lines += [f"| {cell(row['id'])} | {cell(row['title'], TITLE_LIMIT) or '—'} | "
              f"{STATES[row['mark']]} | {row['now']} |" for row in rows]
    return '\n'.join(lines)


def _side_lines(flow):
    """One line for each side task: its id, state and work place. No brief and no result text."""
    lines = []
    for sid, task in side.tasks_of(flow).items():
        work = task.get('work')
        kind = work.get('kind') if isinstance(work, dict) else None
        lines.append(' · '.join([sid, cell(task.get('state')), cell(kind)]))
    return lines


def _arrows(left):
    """`3, 4, 5 ──▶ 6`: the stories with the same open dependencies share one line."""
    groups = {}
    for row in left:
        if row['open']:
            groups.setdefault(tuple(row['open']), []).append(row['id'])
    return [', '.join(map(cell, needs)) + ARROW + ', '.join(map(cell, targets))
            for needs, targets in groups.items()]


def _note(left, ready, arrows, quiet):
    """What the arrows mean, the main blocker and what starts next."""
    if arrows:
        links = [{'id': row['id'], 'depends_on': row['open']} for row in left]
        # the first of the stories with the most followers: `left` is in number order
        blocker = max((row['id'] for row in left),
                      key=lambda sid: len(design.dependents(links, sid)))
        parts = ['Each arrow points to a story that waits for the stories before it.',
                 f'Story {cell(blocker)} is the main blocker.']
    else:
        parts = ['No story waits for another story.']
    waiting = [row['id'] for row in left if row['mark'] == 'ready']
    starts = [cell(sid) for sid in waiting if sid in ready]
    if quiet:
        parts.append('No story starts now.')
    elif len(starts) == 1:
        parts.append(f'Story {starts[0]} starts next.')
    elif starts:
        parts.append(f"Stories {', '.join(starts)} start next.")
    elif waiting:
        parts.append(f'Story {cell(waiting[0])} starts when a place opens.')
    else:
        parts.append('No story is ready to start.')
    return '**Note:** ' + ' '.join(parts)

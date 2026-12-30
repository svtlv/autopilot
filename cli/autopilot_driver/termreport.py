"""The final report of a flow as Markdown text: a fixed template, with no model call. `flow watch`
prints it.

It has the layout of "The Final Report" in `report.md`, in this order:

    the head                      the result, each line of `owner_actions`, what is left, the epic, the
                                  pull request, the worktree, the account changes, the limit waits and
                                  the number of the decisions
    1. Decided without you        a table: each decision of `without_user`, one row each
    2. Problems                   a table of `problems`, with the tries, the skipped work and the
                                  action of each one
    3. Goal and what was done     the task, the changed files, the stories, the sessions, the
                                  pull requests with the draft state and its reason, the conflicts,
                                  the CI retries, the checks, the required items and the clean-up
    4. Backlog items that wait    only when an item is in no branch
    5. Limits                     the values of `[limits]`, one line for each source

The text is for the user, so it names no step of a chat. `termhead` makes the head, and `termtext` makes
each value safe. A record can be missing or old: its place then has a short fixed text.

Layer: this module imports `cleanfacts`, `creation`, `decidelaunch`, `publish`, `reportfacts`, `retry`,
`termhead`, `termtext` and `timing`. `termwatch` imports it.
"""
import re

from . import cleanfacts, reportfacts, retry
from .creation import REMOVED
from .decidelaunch import is_decide
from .publish import RESULT_RE
from .termhead import DRAFTS, epic_state, head_blocks, title, work_branch
from .termtext import (
    ARROW, TITLE_LIMIT, brief, cell, clocks, count, cut, grid, joined, plain, table, where)
from .timing import NOT_ASKED

TASK_LIMIT = 400  # characters of the task of the user
TARGET_LIMIT = 80  # characters of the target of a session: its plan file or its task
NAMES_SHOWN = 5  # names of checks or files of one problem
MAKERS = {'agrouter': 'model router', 'ralphex': 'plan runner'}  # other makers keep their name
LOST = ('failed', 'blocked')  # the states of a story that tell their reason
# what each state of `reportfacts.CHECK_STATES` says to the user
CHECKS = {'passed': 'passed', 'failed': 'failed', 'skipped': 'skipped',
          'permitted': 'failed, and the project permits it',
          'unavailable': 'did not run (no runner, or it was cancelled)',
          'unfinished': 'did not end'}
# what each state of a row of `cleanfacts.rows` says to the user
CLEANUP = {'removed': 'removed', 'kept': 'kept', 'deliverable': 'the result of the flow'}
MERGED = {True: 'merged', False: 'not merged', None: 'merge not known'}
UNREAD = 'The driver did not read the checks.'  # a SIMPLE flow has no CI wait
# the start of a reason that the maker of the decision says already
SAID_RE = re.compile(r'^(?:trivial|no reply in \d+ min):\s*')
# how the user changes a decision
NOTHING, PLAN_AGAIN, RUN_AGAIN, REVERT, CLOSE = (
    'nothing to do', 'revise the plan and run it again', 'run the task again', 'revert the commit',
    'close the pull request')


def maker(d):
    """Who made a decision, and why the user did not ("Made by" in `report.md`)."""
    by = plain(d.get('by'))
    if by == 'agent' and plain(d.get('reason')).startswith('trivial:'):
        return 'agent, trivial'
    if by != 'auto':
        return MAKERS.get(by, by)
    if d.get('reason') == NOT_ASKED:
        return 'autopilot, not asked'
    waited = d.get('waited_min')
    return 'autopilot, no reply' + (f' in {round(waited)} min' if waited is not None else '') + (
        ', no recommendation was ready' if d.get('recommended') is False else '')


def what(d):
    """(question, answer) of a decision, the question '' for a choice that nothing asked. Some log
    lines have both in one text: "Review the plan draft → accept"."""
    question, chosen = plain(d.get('question')), plain(d.get('chosen'))
    first, arrow, rest = chosen.partition(ARROW)
    if arrow and (not question or question.rstrip('?') == first):
        return question or first, rest
    return question, chosen


def why(d):
    return brief(SAID_RE.sub('', plain(d.get('reason'))))


def decisions(data):
    """The entries of `without_user`, each decision once. The log of a session has the receipt of an
    answer that the flow log can have too: the answer of a queue question (the same `qid`), or the
    line "<question> → <answer>" of the conductor. The receipt is left out then."""
    def same(d):
        return (d.get('session'), *map(brief, what(d)), why(d))

    found = data.get('without_user') or []
    answers = [d for d in data.get('decisions') or [] if d.get('kind') == 'answer' and d.get('qid')]
    queue = {d['qid'] for d in answers if not d.get('session')}
    receipts = {(d['session'], d.get('t'), d.get('answer')) for d in answers
                if d.get('session') and d['qid'] in queue}
    in_one_text = {same(d) for d in found if not d.get('question')}
    return [d for d in found if not d.get('question') or not (
        same(d) in in_one_text or (d.get('session'), d.get('t'), d.get('chosen')) in receipts)]


def change(d):
    """How the user changes a decision: one short action. An answer to a question goes into the plan.
    A recovery, a wait and a choice of the driver with no question need nothing."""
    by, kind = d.get('by'), d.get('kind')
    question, chosen = what(d)
    if kind == 'fix':
        return REVERT
    if by == 'agrouter':
        return RUN_AGAIN
    if kind == 'recovery' or by == 'ralphex':
        return NOTHING
    if question:
        return PLAN_AGAIN
    if by == 'autopilot':
        return CLOSE if RESULT_RE.match(chosen) and '://' in chosen else NOTHING
    return RUN_AGAIN


def decision_row(d):
    """One decision: when, what, who, why and how to change it. `⚠ review` marks a choice with no
    recommendation."""
    return [cell(plain(d.get('t'))[:16]),
            joined('⚠ review' if d.get('recommended') is False else '',
                   ARROW.join(cut(x) for x in what(d) if x)),
            cell(maker(d), None), cut(SAID_RE.sub('', plain(d.get('reason')))), change(d)]


def decision_lines(data):
    found = decisions(data)
    if not found:
        return ['None. You made all decisions.']
    return grid(('When', 'Decision', 'Made by', 'Why', 'How to change it'),
                map(decision_row, found))


# the problems ------------------------------------------------------------------------------------

def happened(problem):
    """What happened, with the names of the checks or files. `retry` limits the length of each one."""
    names = [cell(name, None) for name in problem.get('names') or ()]
    more = f' and {len(names) - NAMES_SHOWN} more' if len(names) > NAMES_SHOWN else ''
    shown = ', '.join(names[:NAMES_SHOWN]) + more
    return cell(problem.get('what'), None) + (f' ({shown})' if shown else '')


def tries(problem):
    """The number of the tries, with the times that are known."""
    number, times = problem.get('count'), clocks(problem.get('tries') or ())
    return (f'{number}: {times}' if times else str(number)) if number else 'none'


def problem_row(problem, titles):
    """One problem. titles: the title of each story. The action is for an open one only."""
    subject, open_ = problem.get('subject'), problem.get('state') == retry.OPEN
    name, solved = cell(titles.get(subject), TITLE_LIMIT), cell(problem.get('solved_by'), None)
    return [cell(where(subject), None) + (f': {name}' if name else ''), happened(problem),
            tries(problem), cell(problem.get('skipped'), None),
            cell(problem.get('state')) + (f': {solved}' if solved and not open_ else ''),
            cell(problem.get('action'), None) if open_ else NOTHING]


def problem_lines(data):
    """The problems as a table."""
    found = data.get('problems') or []
    if not found:
        return ['None.']
    titles = {s.get('id'): s.get('title') for s in data.get('steps') or []}
    return grid(('Subject', 'What happened', 'Tries', 'Skipped work', 'State', 'Action'),
                (problem_row(problem, titles) for problem in found))


# the goal and the work ---------------------------------------------------------------------------

def story_lines(steps):
    """The stories as a table: id, state and title, and why a story failed or is blocked (the reason
    of another state can be an older one)."""
    rows = [('Story', 'State', 'Title')]
    for s in steps:
        reason = brief(s.get('reason')) if s.get('state') in LOST else ''
        rows.append((plain(s.get('id')), plain(s.get('state')) or 'queued',
                     brief(s.get('title')) + (f' ({reason})' if reason else '')))
    return table(rows)


def session_line(s):
    """One runner session: what it ran, how it ended and, when it failed, its last error."""
    done = sum(1 for task in (s.get('task_log') or {}).values() if task.get('done'))
    status = plain(s.get('status')) or 'unknown'
    minutes = s.get('minutes')
    no_review = brief(s.get('no_review'))
    return '- ' + joined(
        f"{plain(s.get('kind'))} {brief(s.get('target'), TARGET_LIMIT)}".strip(), status,
        f'{round(minutes)} min' if minutes is not None else '',
        f"{count(done, 'task')} done" if done else '',
        f'no external review: {no_review}' if no_review else '',
        brief(s.get('last_error')) if status != 'done' else '')


def session_lines(sessions):
    """The runner sessions; the starts of the decision models are one line with their number."""
    models = [s for s in sessions if is_decide(s)]
    lines = [session_line(s) for s in sessions if not is_decide(s)]
    if models:
        lines.append(f"- {count(len(models), 'decision model session')}")
    return lines or ['None. No runner started.']


def request_lines(data):
    """The pull requests with their whole links. `git.published` of an epic that has no request can
    be the line of a story, so an epic takes only `design.pr` and the links of its stories."""
    design, steps = data.get('design'), data.get('steps') or []
    if not design and not steps:
        return [plain((data.get('git') or {}).get('published')) or 'None. Nothing was published.']
    link = plain((design or {}).get('pr'))
    return [f'Epic: {link}{epic_state(data)}' if link else 'The epic has no pull request.'] + [
        f"Story {plain(s.get('id'))}: {plain(s['pr'])}" for s in steps if s.get('pr')]


def none_lines(data):
    """Why the run of a SIMPLE flow has no request, with the branch that has the work
    (`no_request`). No line with a request."""
    found = data.get('no_request')
    if not found:
        return []
    return [joined(f"No pull request for the branch {plain(found['branch'])}",
                   f"publish choice {plain(found['mode'])}", brief(found['reason']))]


def draft_lines(data):
    """Is the final request a draft, and why (`reportfacts.pull_request`). No line with no
    request."""
    found = data.get('pull_request')
    if not found:
        return []
    return [joined(f"Final request: {DRAFTS[found['draft']]}", plain(found['reason']))]


def conflict_line(row):
    return f"- {where(row['story'])}: {'resolved' if row['resolved'] else 'not resolved'}"


def retry_line(row):
    """One CI job with more than one try. A job with no result got no runner."""
    return f"- {where(row['story'])}: " + joined(
        brief(row['name']) or 'no name', f"commit {plain(row['commit'])[:10]}",
        f"{row['count']} tries at {clocks(row['tries'])}",
        plain(row['result']) or 'no runner took it')


def check_line(row):
    """One check: its request, its name, what happened and if it is required."""
    return f"- {where(row['story'])}: " + joined(brief(row['name']) or 'no name',
                                                 CHECKS[row['state']],
                                                 'required' if row['required'] else 'not required')


def required_line(row):
    """One required check or approval that a request with no merge still needs."""
    if row['state'] == reportfacts.APPROVAL:
        return f"- {where(row['story'])}: " + joined('approval is missing', plain(row['pr']))
    return f"- {where(row['story'])}: " + joined(brief(row['name']) or 'no name',
                                                 CHECKS[row['state']])


def removed_parts(row):
    """The parts of a kept row that are removed: a part in `left` stays. Never the remote branch: a
    branch that no remote has is not in `left` also."""
    return [cleanfacts.PARTS[part] for part in ('worktree', 'local_branch')
            if part not in row['left'] and (part != 'worktree' or row['worktree'])]


def cleanup_lines(data):
    """The clean-up, one line for each branch: why the flow made it, what is removed, is its work
    merged, and why it stays. A kept one with a row in "Problems" shows only its removed parts."""
    told, lines = {row.get('id') for row in data.get('problems') or []}, []
    for row in data.get('cleanup') or []:
        removed = row['state'] == REMOVED
        gone = [] if removed else removed_parts(row)
        shown = removed or cleanfacts.problem_id(row['subject'], row['branch']) not in told
        if not (shown or gone):
            continue
        state = CLEANUP[row['state']] if shown else ''
        lines.append(f"- {where(row['subject'])}: " + joined(
            brief(row['branch']), f"made for {plain(row['made_for'])}", state,
            f"removed: {', '.join(gone)}" if gone else '', MERGED[row['merged']],
            plain(row['reason']) if shown else ''))
    return lines


def block(title, lines):
    """A part of "Goal and what was done" with its title; nothing when it has no line."""
    return ['', f'{title}:', *lines] if lines else []


def work_lines(data, info):
    steps, changes = data.get('steps'), (data.get('git') or {}).get('changes')
    lines = [f"Goal: {brief(info.get('task'), TASK_LIMIT)}"]
    if changes and work_branch(data):
        lines.append(f'Changes: {plain(changes)}')
    if steps:
        lines += ['', *story_lines(steps)]
    checks = [check_line(row) for row in data.get('checks') or []]
    if data.get('checks_unread'):
        checks.append(UNREAD)
    return [*lines,
            *block('Sessions', session_lines(data.get('sessions') or [])),
            *block('Pull request', [*request_lines(data), *none_lines(data), *draft_lines(data)]),
            *block('Conflicts', [conflict_line(r) for r in data.get('conflicts') or []]),
            *block('CI retries', [retry_line(r) for r in data.get('ci_retries') or []]),
            *block('Checks', checks),
            *block('Required before the merge',
                   [required_line(r) for r in data.get('required_left') or []]),
            *block('Clean-up', cleanup_lines(data))]


def backlog_lines(pending):
    return ['These items are in no branch:',
            *(f"- {brief(item.get('title')) or plain(item.get('path'))}"
              for item in pending['items']),
            f"Their files are in {plain(pending['folder'])}"]


def limit_lines(limits):
    """One line for each source (default, shipped, user file, repository file), with its
    limits."""
    found = {}
    for row in limits:
        found.setdefault(row['source'], []).append(f"{row['key']} {row['value']}")
    return [f'{source}: {joined(*values)}' for source, values in found.items()]


def render(data, info):
    """The final report as text. data: `report.report_data`; info: flow.json, which has the task and
    the state of the flow."""
    flow = plain(data['flow'])
    parts = [('Decided without you', decision_lines(data)),
             ('Problems', problem_lines(data)),
             ('Goal and what was done', work_lines(data, info))]
    if data.get('backlog_pending'):
        parts.append(('Backlog items that wait', backlog_lines(data['backlog_pending'])))
    if data.get('limits'):
        parts.append(('Limits', limit_lines(data['limits'])))
    lines = [f'# Autopilot report: {title(data, info)}']
    for text in head_blocks(data, info, len(decisions(data))):
        lines += ['', text]
    for number, (name, body) in enumerate(parts, 1):
        lines += ['', f'## {number}. {name}', *body]
    lines += ['', f'All details: autopilot report --flow {flow}']
    return '\n'.join(lines) + '\n'

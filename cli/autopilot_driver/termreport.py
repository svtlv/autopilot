"""The final report of a flow for a terminal (`flow watch`): a fixed template, with no model call.

It keeps the content rules of "The Final Report" in `report.md`, in this order:

    1. Decided without you      each decision of `without_user`, one line each
    2. Goal and what was done   the task, the Git summary, the epic, the stories, the sessions
    3. Pull request             the published request, or the one of the epic and of each story
    4. Checks that did not pass only when a check was skipped, got no runner or did not end, or when it
                                failed and its project permits that: one line each
    5. Backlog items that wait  only when an item is in no branch
    6. Limits                   the values of `[limits]`, one line for each source

The text is for the user, so it names no step of a chat. Titles, questions, reasons and names of
checks come from the repository and from models: `plain` takes out each character that can control a
terminal.

Layer: this module imports `decidelaunch`, `epicexplain`, `epicstage`, `epicstory`, `flows`,
`report` and `timing`.
"""
import re

from . import epicstage
from .decidelaunch import is_decide
from .epicexplain import short
from .epicstory import is_epic
from .flows import QUIET_STATES
from .report import COMMITS_SHOWN
from .timing import NOT_ASKED

TASK_LIMIT = 400  # characters of the task of the user
TEXT_LIMIT = 160  # characters of a question, an answer, a reason or a title
TARGET_LIMIT = 80  # characters of the target of a session: its plan file or its task
ARROW = ' → '
MAKERS = {'agrouter': 'model router', 'ralphex': 'plan runner'}  # other makers keep their name
LOST = ('failed', 'blocked')  # the states of a story that tell their reason
# what each state of `report.CHECK_STATES` says to the user
CHECKS = {'skipped': 'skipped', 'permitted': 'failed, and the project permits it',
          'unavailable': 'did not run (no runner, or it was cancelled)',
          'unfinished': 'did not end'}
# the start of a reason that the maker of the decision says already
SAID_RE = re.compile(r'^(?:trivial|no reply in \d+ min):\s*')
CHANGE = 'To change a decision, revise the plan and run it again, or revert the commit.'


def safe(line):
    """line with a space for each character that can control a terminal. Its other spaces stay."""
    return ''.join(c if c.isprintable() else ' ' for c in line)


def plain(text):
    """text as one line that is safe in a terminal: no escape sequence and no control character."""
    return ' '.join(safe(str(text or '')).split())


def brief(text, limit=TEXT_LIMIT):
    return short(plain(text), limit)


def joined(*parts):
    """The parts that have a text, as one line."""
    return ' · '.join(part for part in parts if part)


def count(n, noun, more=''):
    return f"{n}{more} {noun}{'' if n == 1 else 's'}"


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


def decision_line(d):
    """One decision: when, what, who and why. `⚠ review` marks a choice with no recommendation."""
    return '- ' + joined('⚠ review' if d.get('recommended') is False else '',
                         plain(d.get('t'))[:16], ARROW.join(brief(x) for x in what(d) if x),
                         f'by {maker(d)}', why(d))


def decision_lines(data):
    found = decisions(data)
    if not found:
        return ['None. You made all decisions.']
    return [*map(decision_line, found), '', CHANGE]


def result_lines(info):
    """The state of a flow that ended, and why a stopped one stopped. No line for other flows."""
    if info.get('state') not in QUIET_STATES:
        return []
    reason = brief((info.get('stop') or {}).get('reason'))
    return [f"Result: {info['state']}" + (f' ({reason})' if reason else '')]


def git_lines(data):
    """The branch with its commits and changed files, and the folder of the work. No line before the
    first run and with no epic branch: the data then has the branch that the user works on."""
    git = data.get('git') or {}
    started = (data.get('design') or {}).get('branch') or any(
        s.get('kind') == 'run' for s in data.get('sessions') or [])
    if not (started and git.get('branch')):
        return []
    commits, stat = git.get('commits'), git.get('diffstat')
    lines = ['Branch: ' + joined(
        plain(git['branch']) + (f" into {plain(git['base'])}" if git.get('base') else ''),
        count(len(commits), 'commit', ' or more' if len(commits) >= COMMITS_SHOWN else '')
        if commits is not None else '',
        plain(stat[-1]) if stat else '')]
    if git.get('folder') and not git.get('worktree_removed'):
        lines.append(f"Folder: {plain(git['folder'])}")
    return lines


def story_lines(steps):
    """The stories as a table: id, state and title, and why a story failed or is blocked (the reason
    of another state can be an older one)."""
    rows = [('Story', 'State', 'Title')]
    for s in steps:
        reason = brief(s.get('reason')) if s.get('state') in LOST else ''
        rows.append((plain(s.get('id')), plain(s.get('state')) or 'queued',
                     brief(s.get('title')) + (f' ({reason})' if reason else '')))
    first, second = (max(len(row[n]) for row in rows) for n in (0, 1))
    return [f'{sid:<{first}}  {state:<{second}}  {title}'.rstrip() for sid, state, title in rows]


def session_line(s):
    """One runner session: what it ran, how it ended and, when it failed, its last error."""
    done = sum(1 for task in (s.get('task_log') or {}).values() if task.get('done'))
    status = plain(s.get('status')) or 'unknown'
    minutes = s.get('minutes')
    return '- ' + joined(
        f"{plain(s.get('kind'))} {brief(s.get('target'), TARGET_LIMIT)}".strip(), status,
        f'{round(minutes)} min' if minutes is not None else '',
        f"{count(done, 'task')} done" if done else '',
        brief(s.get('last_error')) if status != 'done' else '')


def session_lines(sessions):
    """The runner sessions; the starts of the decision models are one line with their number."""
    models = [s for s in sessions if is_decide(s)]
    lines = [session_line(s) for s in sessions if not is_decide(s)]
    if models:
        lines.append(f"- {count(len(models), 'decision model session')}")
    return lines or ['None. No runner started.']


def work_lines(data, info):
    design, steps = data.get('design'), data.get('steps')
    lines = [f"Goal: {brief(info.get('task'), TASK_LIMIT)}",
             *result_lines(info)]
    if design:
        path = plain(design.get('path'))
        lines.append('Epic: ' + (brief(design.get('title')) or 'no title')
                     + (f' ({path})' if path else ''))
    lines += git_lines(data)
    if steps:
        lines += ['', *story_lines(steps)]
    return [*lines, '', 'Sessions:', *session_lines(data.get('sessions') or [])]


def epic_state(data):
    """` · ready to merge` when the gate found the final request ready, else ` · <the last news line
    of the gate>: <its reason>` (the reason says when only the user can act), else ''."""
    shown = epicstage.view(epicstage.last(data.get('decisions')))
    if not shown:
        return ''
    if shown['ready']:
        return f" · {plain(shown['news'])}"
    return ' · ' + joined(f"not ready: {plain(shown['news'])}", brief(shown['reason']))


def request_lines(data):
    """The pull requests with their whole links. `git.published` of an epic that has no request can
    be the line of a story, so an epic takes only `design.pr` and the links of its stories."""
    design, steps = data.get('design'), data.get('steps') or []
    if not design and not steps:
        return [plain((data.get('git') or {}).get('published')) or 'None. Nothing was published.']
    link = plain((design or {}).get('pr'))
    return [f'Epic: {link}{epic_state(data)}' if link else 'The epic has no pull request.'] + [
        f"Story {plain(s.get('id'))}: {plain(s['pr'])}" for s in steps if s.get('pr')]


def check_line(row):
    """One check that did not pass: its request, its name, what happened and if it is required."""
    where = 'Epic' if is_epic(row['story']) else f"Story {plain(row['story'])}"
    return f"- {where}: " + joined(brief(row['name']) or 'no name', CHECKS[row['state']],
                                   'required' if row['required'] else 'not required')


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
             ('Goal and what was done', work_lines(data, info)),
             ('Pull request', request_lines(data))]
    if data.get('checks'):
        parts.append(('Checks that did not pass', map(check_line, data['checks'])))
    if data.get('backlog_pending'):
        parts.append(('Backlog items that wait', backlog_lines(data['backlog_pending'])))
    if data.get('limits'):
        parts.append(('Limits', limit_lines(data['limits'])))
    lines = [f'Autopilot report: {flow}']
    for number, (title, body) in enumerate(parts, 1):
        lines += ['', f'{number}. {title}', *body]
    lines += ['', f'All details: autopilot report --flow {flow}']
    return '\n'.join(lines) + '\n'

"""The final report of a flow for a terminal (`flow watch`): a fixed template, with no model call.

It keeps the content rules of "The Final Report" in `report.md`, in this order:

    Result                        the state of an ended flow, and `complete` or `incomplete`
    Owner actions                 each line of `owner_actions`
    Left                          the final request with its worktree, when nothing else of the
                                  flow is left (`left_lines`)
    1. Decided without you        each decision of `without_user`, one line each
    2. Problems                   a table of `problems`, with the tries, the skipped work and the
                                  action of each row below it
    3. Goal and what was done     the task, the Git summary, the epic, the stories, the sessions, the
                                  pull requests with the draft state and its reason, the conflicts,
                                  the CI retries, the checks, the required items and the clean-up
    4. Backlog items that wait    only when an item is in no branch
    5. Limits                     the values of `[limits]`, one line for each source

The text is for the user, so it names no step of a chat. Titles, questions, reasons and names of
checks come from the repository and from models: `plain` takes out each character that can control a
terminal. An action of the user is never cut, because it can end with a command.

Layer: this module imports `cleanfacts`, `cleanwatch`, `conductrec`, `creation`, `decidelaunch`,
`epicexplain`, `epicstage`, `epicstory`, `flowreopen`, `flows`, `report`, `reportfacts`, `retry`,
`simplestory` and `timing`.
"""
import re

from . import cleanfacts, conductrec, epicstage, flowreopen, reportfacts, retry, simplestory
from .cleanwatch import recorded_final
from .creation import REMOVED
from .decidelaunch import is_decide
from .epicexplain import short
from .epicstory import EPIC_ID, is_epic
from .flows import PAUSE_STATES, QUIET_STATES
from .report import COMMITS_SHOWN
from .timing import NOT_ASKED

TASK_LIMIT = 400  # characters of the task of the user
TEXT_LIMIT = 160  # characters of a question, an answer, a reason or a title
TARGET_LIMIT = 80  # characters of the target of a session: its plan file or its task
NAMES_SHOWN = 5  # names of checks or files of one problem
ARROW = ' → '
MAKERS = {'agrouter': 'model router', 'ralphex': 'plan runner'}  # other makers keep their name
LOST = ('failed', 'blocked')  # the states of a story that tell their reason
# what each state of `reportfacts.CHECK_STATES` says to the user
CHECKS = {'passed': 'passed', 'failed': 'failed', 'skipped': 'skipped',
          'permitted': 'failed, and the project permits it',
          'unavailable': 'did not run (no runner, or it was cancelled)',
          'unfinished': 'did not end'}
DRAFTS = {True: 'a draft', False: 'not a draft', None: 'draft state not known'}
# what each state of a row of `cleanfacts.rows` says to the user
CLEANUP = {'removed': 'removed', 'kept': 'kept', 'deliverable': 'the result of the flow'}
MERGED = {True: 'merged', False: 'not merged', None: 'merge not known'}
UNREAD = 'The driver did not read the checks.'  # a SIMPLE flow has no CI wait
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


def table(rows):
    """The rows with aligned columns, one line each. The last column is not padded."""
    widths = [max(len(row[n]) for row in rows) for n in range(len(rows[0]) - 1)]
    return ['  '.join([*(f'{cell:<{width}}' for cell, width in zip(row, widths)), row[-1]]).rstrip()
            for row in rows]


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


def result_lines(data, info):
    """The result of a flow that ended: its state, `complete` or `incomplete`, and why a stopped
    or paused one stopped. No line for other flows."""
    if info.get('state') not in QUIET_STATES:
        return []
    held = info.get('halt' if info['state'] in PAUSE_STATES else 'stop') or {}
    reason = brief(held.get('reason'))
    found = joined(f"Result: {info['state']}", plain(data.get('result')))
    return [found + (f' ({reason})' if reason else '')]


def action_lines(data):
    """The actions of the user, one line each."""
    actions = data.get('owner_actions') or []
    if not actions:
        return ['Owner actions: none']
    return ['Owner actions:', *(f'- {plain(line)}' for line in actions)]


def left_lines(data, info):
    """The one line that says what is left of a complete flow: its final request, not merged, with its
    worktree. No line when anything else stays or a fact of this is not in the records."""
    found = data.get('pull_request')
    if data.get('result') != 'complete' or not found or flowreopen.saw_merge(info) \
            or any(row['class'] == cleanfacts.CLASS for row in data.get('problems') or []):
        return []
    stays = [row for row in data.get('cleanup') or [] if row['state'] != REMOVED]
    if len(stays) != 1 or stays[0]['subject'] not in (EPIC_ID, simplestory.SIMPLE_ID) \
            or stays[0]['branch'] != recorded_final(info)['branch'] \
            or 'worktree' not in stays[0]['left'] or not stays[0]['worktree']:
        return []
    return [f"Left: the final pull request {plain(found['url'])} and its worktree "
            f"{plain(stays[0]['worktree'])}. Nothing else of the flow is left."]


def happened(problem):
    """What happened, with the names of the checks or files."""
    names = [plain(name) for name in problem['names']]
    more = f' and {len(names) - NAMES_SHOWN} more' if len(names) > NAMES_SHOWN else ''
    shown = brief(', '.join(names[:NAMES_SHOWN]) + more)
    return brief(problem['what']) + (f' ({shown})' if shown else '')


def details(problem):
    """The lines below the row of a problem: its tries, the skipped work, the action of the user for
    an open one, or what solved it."""
    found = (('tries', clocks(problem['tries'])), ('skipped', brief(problem['skipped'])),
             ('action', plain(problem['action']) if problem['state'] == retry.OPEN else ''),
             ('solved by', brief(problem['solved_by'])))
    return [f'    {name}: {value}' for name, value in found if value]


def problem_lines(data):
    """The problems as a table, with the details of each one below its row."""
    found = data.get('problems') or []
    if not found:
        return ['None.']
    header, *rows = table([('Subject', 'State', 'Tries', 'What happened'), *(
        (where(p['subject']), plain(p['state']), str(p['count'] or 'none'), happened(p))
        for p in found)])
    return [header, *(line for row, problem in zip(rows, found)
                      for line in (row, *details(problem)))]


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
    design, steps = data.get('design'), data.get('steps')
    lines = [f"Goal: {brief(info.get('task'), TASK_LIMIT)}"]
    if design:
        path = plain(design.get('path'))
        lines.append('Epic: ' + (brief(design.get('title')) or 'no title')
                     + (f' ({path})' if path else ''))
    lines += git_lines(data)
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
    lines = [f'Autopilot report: {flow}', '', *result_lines(data, info), *action_lines(data),
             *left_lines(data, info)]
    for number, (title, body) in enumerate(parts, 1):
        lines += ['', f'{number}. {title}', *body]
    lines += ['', f'All details: autopilot report --flow {flow}']
    return '\n'.join(lines) + '\n'

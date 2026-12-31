"""The final report of a flow as Markdown text: a fixed template, with no model call. `reportgroup`
prints it, for the command `report` and for the terminal watcher.

It has the layout of "The Final Report" in `report.md`, in this order:

    the head                      the result, each line of `owner_actions`, what is left, the epic, the
                                  pull request, the worktree, the account changes, the limit waits and
                                  the number of the decisions
    1. Decided without you        a table: each decision of `without_user`, one row each
    2. Problems                   a table of `problems`, with the tries, the skipped work and the
                                  action of each one
    3. Goal and what was done     `reportwork` makes this part and the next three
    Decision models               the start of each decision model
    Backlog items added           the backlog items of the flow, with the ones that are in no branch
    4. Open items                 what still needs the user, and the next steps

The text is for the user, so it names no step of a chat. `termhead` makes the head, and `termtext` makes
each value safe. A record can be missing or old: its place then has a short fixed text. The sessions and
the retry limits have no part here: they are in the JSON of the report.

Layer: this module imports `publish`, `reportwork`, `retry`, `termhead`, `termtext` and `timing`.
`reportgroup`, `termwatch` and `recoverask` import it.
"""
import re

from . import retry
from .publish import RESULT_RE
from .reportwork import backlog_lines, decision_model_lines, open_lines, work_lines
from .termhead import head_blocks, title
from .termtext import ARROW, TITLE_LIMIT, brief, cell, clocks, cut, grid, joined, plain, where
from .timing import NOT_ASKED

# a command in a text for the chat: `AP` is the short name of the launcher in the skill
CHAT_COMMAND_RE = re.compile(r'\bAP (?=(?:flow|resume|stop|question|design|publish|run|side) )')
NAMES_SHOWN = 5  # names of checks or files of one problem
MAKERS = {'agrouter': 'model router', 'ralphex': 'plan runner'}  # other makers keep their name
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


def render(data, info, note=''):
    """The final report as text. data: `report.report_data`; info: flow.json, which has the task and
    the state of the flow; note: a safe line for the place below the result."""
    flow = plain(data['flow'])
    parts = [('1. Decided without you', decision_lines(data)),
             ('2. Problems', problem_lines(data)),
             ('3. Goal and what was done', work_lines(data, info)),
             ('Decision models', decision_model_lines(data)),
             ('Backlog items added', backlog_lines(data)),
             ('4. Open items', open_lines(data, info))]
    lines = [f'# Autopilot report: {title(data, info)}']
    result, *head = head_blocks(data, info, len(decisions(data)))
    for text in filter(None, (result, note, *head)):
        lines += ['', text]
    for name, body in parts:
        lines += ['', f'## {name}', *body]
    lines += ['', f'All details: autopilot report --flow {flow}']
    return '\n'.join(lines) + '\n'

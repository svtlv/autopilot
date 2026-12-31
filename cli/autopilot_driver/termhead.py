"""The head of the final report: the title and the lines before its first part.

    Result ─► Owner actions ─► Left ─► Epic ─► Pull request ─► Worktree ─► Account change
           ─► Limit wait ─► Decided without you

Note: each line is one Markdown paragraph, in the order of "The Final Report" in `report.md`. A line
with no fact is left out. The result, the actions, the request and the last line are always there.

A record can be missing or old: its place then has a short fixed text.

Layer: it imports `account`, `acctswitch`, `cleanfacts`, `cleanwatch`, `creation`, `epicstage`,
`epicstory`, `flowdone`, `flowreopen`, `flows`, `simplestory` and `termtext`. `termreport` and
`reportwork` import it.
"""
from shlex import quote

from . import account, acctswitch, cleanfacts, epicstage, flowdone, flowreopen, simplestory
from .cleanwatch import recorded_final
from .creation import REMOVED
from .epicstory import EPIC_ID
from .flows import DONE, HELD_STATES, PAUSE_STATES
from .termtext import ARROW, TEXT_LIMIT, TITLE_LIMIT, cell, count, cut, joined, plain

DRAFTS = {True: 'a draft', False: 'not a draft', None: 'draft state not known'}
NO_END = 'no recorded end'  # the result of a flow that goes on, or of one with an old record


def title(data, info):
    """The task in a few words: the title of the epic, else the task."""
    return cell((data.get('design') or {}).get('title') or info.get('task') or data['flow'],
                TITLE_LIMIT)


def result_word(data, info):
    """The result in one or two words. An `incomplete` flow is `partly done` when a story or a run is
    done, else `failed`."""
    state = info.get('state')
    if state in HELD_STATES:
        return state
    if state != DONE:
        return NO_END
    if data.get('result') != flowdone.INCOMPLETE:
        return 'done'
    some = any(s.get('state') == 'done' for s in data.get('steps') or []) or any(
        s.get('kind') == 'run' and s.get('status') == 'done' for s in data.get('sessions') or [])
    return 'partly done' if some else 'failed'


def duration(info):
    """The time from the first start of the flow to its recorded end."""
    start, end = info.get('created'), flowdone.ended_at(info)
    if not all(isinstance(t, (int, float)) for t in (start, end)) or end < start:
        return 'duration not known'
    hours, minutes = divmod(round((end - start) / 60), 60)
    return ' '.join([*([f'{hours} h'] if hours else []),
                     *([f'{minutes} min'] if minutes or not hours else [])])


def is_merged(data, info):
    """True when a record says that the final request is merged: the mark of the clean-up, or the CI
    record, which comes first."""
    return flowreopen.saw_merge(info) or bool(data.get('final_merged'))


def work_branch(data):
    """The branch of the work, or '' before the first run and with no epic branch: the data then has
    the branch that the user works on."""
    started = (data.get('design') or {}).get('branch') or any(
        s.get('kind') == 'run' for s in data.get('sessions') or [])
    return plain((data.get('git') or {}).get('branch')) if started else ''


def result_line(data, info):
    """The result of the flow with its branch, commits, time and restarts, and why a stopped or paused
    one does not go on."""
    held = info.get('halt' if info.get('state') in PAUSE_STATES else 'stop') or {}
    reason = cut(held.get('reason')) if info.get('state') in HELD_STATES else ''
    branch, commits = work_branch(data), (data.get('git') or {}).get('commit_count')
    restarts = sum(len(s.get('restarts') or ()) for s in data.get('sessions') or [])
    return '**Result:** ' + joined(
        result_word(data, info) + (f' ({reason})' if reason else ''),
        cell(branch, None) or 'no branch',
        '' if not branch else count(commits, 'commit') if commits else 'commits not known',
        duration(info), count(restarts, 'restart') if restarts else '', cell(data.get('result')))


def action_lines(data):
    """The actions of the user, one line each."""
    actions = data.get('owner_actions') or []
    if not actions:
        return ['**Owner actions:** None.']
    return ['**Owner actions:**', *(f'- {cell(line, None)}' for line in actions)]


def left_line(data, info):
    """The one line that says what is left of a complete flow: its final request, not merged, with its
    worktree. '' when anything else stays or a fact of this is not in the records."""
    found = data.get('pull_request')
    if data.get('result') != 'complete' or not found or is_merged(data, info) \
            or any(row['class'] == cleanfacts.CLASS for row in data.get('problems') or []):
        return ''
    stays = [row for row in data.get('cleanup') or [] if row['state'] != REMOVED]
    if len(stays) != 1 or stays[0]['subject'] not in (EPIC_ID, simplestory.SIMPLE_ID) \
            or stays[0]['branch'] != recorded_final(info)['branch'] \
            or 'worktree' not in stays[0]['left'] or not stays[0]['worktree']:
        return ''
    return (f"**Left:** the final pull request {cell(found['url'], None)} and its worktree "
            f"{cell(stays[0]['worktree'], None)}. Nothing else of the flow is left.")


def epic_line(data):
    """The title, the file and the branch of the epic, or '' for a flow with no epic."""
    design = data.get('design')
    if not design:
        return ''
    return '**Epic:** ' + joined(cell(design.get('title'), TEXT_LIMIT) or 'no title',
                                 cell(design.get('path'), None), cell(design.get('branch'), None))


def epic_state(data):
    """` · ready to merge` when the gate found the final request ready, else ` · <the last news line
    of the gate>: <its reason>` (the reason says when only the user can act), else ''."""
    shown = epicstage.view(epicstage.last(data.get('decisions'), request=True))
    if not shown or shown['ready'] and data.get('final_hold'):  # a later read says no
        return ''
    if shown['ready']:
        return f" · {plain(shown['news'])}"
    return ' · ' + joined(f"not ready: {plain(shown['news'])}", cut(shown['reason']))


def request_line(data, info):
    """The final request with its base, its draft state and the state of the epic gate. With no
    request: is the branch pushed, and why there is none. `git.published` of an epic can be the line
    of a story, so an epic does not take it."""
    design, git, found = data.get('design'), data.get('git') or {}, data.get('pull_request')
    link = (found or {}).get('url') or (design or {}).get('pr')
    published = '' if design or data.get('steps') else plain(git.get('published'))
    if link:
        base = (design or git).get('base')
        text = cell(link, None) + (f' into {cell(base, None)}' if base else '')
        if is_merged(data, info):
            text += ' (merged)'
        elif found:
            reason = cut(found['reason'])
            text += f" ({DRAFTS[found['draft']]}{': ' + reason if reason else ''}){epic_state(data)}"
        else:
            text += epic_state(data)
    elif data.get('no_request'):
        none = data['no_request']
        pushed = none.get('mode') == 'push' or published.startswith('Pushed ')
        text = ('pushed only: ' if pushed else 'not published: ') + (
            cut(none.get('reason')) or 'no reason is recorded')
    else:
        text = cut(published) or 'not published'
    return f'**Pull request:** {text}'


def worktree_line(data, info):
    """The new worktree of the work and what removes it, or '' when the flow made none or it is gone.
    A worktree with a row in "Problems" has its action there."""
    design = data.get('design')
    path = design.get('worktree') if design else (info.get('run') or {}).get('path')
    record = info.get('epic' if design else 'run') or {}
    rows = [row for row in data.get('cleanup') or [] if row['worktree'] == path]
    if not path or record.get('worktree_removed') or (data.get('git') or {}).get('worktree_removed') \
            or any('worktree' not in row['left'] for row in rows):
        return ''
    if info.get('state') not in (DONE, 'stopped'):
        return f'**Worktree:** {cell(path, None)} (in use: the flow did not end)'
    told = {row.get('id') for row in data.get('problems') or []}
    if any(cleanfacts.problem_id(row['subject'], row['branch']) in told for row in rows):
        return f'**Worktree:** {cell(path, None)} (kept: see "Problems")'
    if data.get('pull_request') or (design or {}).get('pr'):
        step = 'The driver removes it after the merge.'
    else:
        step = f"To remove it, run {cell(f'git worktree remove {quote(path)}', None)}"
    return f'**Worktree:** {cell(path, None)} (kept for review). {step}'


def switch_lines(data):
    """Each change of the chat account: when, the two accounts, where the work was and how many
    sessions moved."""
    found = []
    for x in data.get('switches') or []:
        moved = sum(s.get('outcome') == acctswitch.MOVED for s in x.get('sessions') or [])
        place = [cell(x.get('stage')), x.get('story') and f"Story {cell(x['story'])}"]
        found.append('**Account change:** ' + joined(
            cell(plain(x.get('t'))[:16]),
            ARROW.join(cell(x.get(key), None) or account.UNKNOWN for key in ('old', 'new')),
            ', '.join(filter(None, place)), f"{count(moved, 'session')} moved"))
    return found


def wait_lines(data):
    """Each wait for a usage limit: its length, its two times and its reason."""
    found = []
    for x in data.get('waits') or []:
        armed, fired = (plain(x.get(key))[:16] for key in ('armed', 'fired'))
        minutes = x.get('waited_min')
        found.append('**Limit wait:** ' + joined(
            f'{minutes} min' if fired and minutes is not None else '' if fired else 'did not fire',
            ARROW.join(cell(t) for t in (armed, fired) if t), cut(x.get('reason'))))
    return found


def head_blocks(data, info, number):
    """The lines between the title and the first part. Each one is a paragraph: Markdown joins two
    lines with no empty line between them. number: how many decisions the first part has."""
    found = [result_line(data, info), '\n'.join(action_lines(data)), left_line(data, info),
             epic_line(data), request_line(data, info), worktree_line(data, info),
             *switch_lines(data), *wait_lines(data),
             f"**Decided without you:** {count(number, 'decision')}."
             + (' Review them below.' if number else '')]
    return [block_ for block_ in found if block_]

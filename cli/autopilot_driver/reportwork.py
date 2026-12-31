"""The work in the final report: part 3, the decision models, the backlog items and the open items.

    3. Goal and what was done    the task with its plan, the result of the work, the explanation, the
                                 stories, the tasks and the review steps of each story, the final
                                 request, the conflicts, the CI retries, the checks, the runs with no
                                 external review, the required items and the clean-up
    Decision models              one row for each start of a decision model, and one for the report model
    Backlog items added          the items in a branch, then the ones that are in no branch
    4. Open items                what still needs the user, by fixed rules, and the next steps

    the run sessions of a story ─┬─► `task_log`: the newest entry of a task gives its row
                                 └─► `router_log.selections`: the models of a task or a review step

Note: a resumed session has a copy of the task log of the session before it. So a task has one row, with
its newest entry, and the models of all its sessions in time order.

Rules:
- A table with no row is left out, with its title. So is an explanation that nobody wrote.
- The explanation is the text of a model (`reportmodel`), which made it safe before it saved it. So its
  Markdown stays, and a fixed line says who wrote it and which commit it describes.
- The models come from the log of agrouter. Only a session with no such log gives the models that the
  runner printed. A task or a step with no entry in the log says so: nobody guesses a model.
- An open item is work that nobody continued. It repeats no row of "Problems" and no owner action.

Layer: it imports `acctswitch`, `cleanfacts`, `creation`, `decidelaunch`, `flowdone`, `flows`,
`reportfacts`, `termhead` and `termtext`. `termreport` imports it.
"""
from . import acctswitch, cleanfacts, flowdone, reportfacts
from .creation import REMOVED
from .decidelaunch import is_model
from .flows import DONE, HELD_STATES
from .termhead import DRAFTS, is_merged, work_branch
from .termtext import cell, clocks, cut, grid, joined, plain, safe, where

TASK_LIMIT = 400  # characters of the task of the user
ERROR_START = 60  # characters of an error that find it in the text of a problem
STEPS_SHOWN = 3  # the next steps of a report with open items
# why the user must not merge, for each value of `reportfacts.final_hold`
HOLDS = {'conflict': 'it had a conflict at the last read of the host',
         'failed': 'a check failed at the last read of the host',
         'closed': 'it was closed at the last read of the host',
         'merge-unknown': 'the host did not say at the last read that it has no conflict'}
TASK_PHASE = 'implementing tasks'  # each other phase of a run is a review step
LOST = ('failed', 'blocked')  # the states of a story that tell their reason
# what each state of `reportfacts.CHECK_STATES` says to the user
CHECKS = {'passed': 'passed', 'failed': 'failed', 'skipped': 'skipped',
          'permitted': 'failed, and the project permits it',
          'unavailable': 'did not run (no runner, or it was cancelled)',
          'unfinished': 'did not end'}
# what each state of a row of `cleanfacts.rows` says to the user
CLEANUP = {'removed': 'removed', 'kept': 'kept', 'deliverable': 'the result of the flow'}
MERGED = {True: 'yes', False: 'no', None: 'not known'}
YES_NO = {True: 'yes', False: 'no'}
UNREAD = 'The driver did not read the checks.'  # a SIMPLE flow has no CI wait
NO_SELECTION = 'no agrouter selection logged'
NO_LOG = 'Models from the runner output: agrouter log not found.'
# who chose the model of a decision model, for each `source` of its start
SOURCES = {'agrouter': 'agrouter', 'default': 'host default, because agrouter failed',
           'rule': 'rule (no router in this repository)',
           'config': 'the `[decision]` model of the autopilot config'}
# what an account change left to the user, for each outcome of a session
LEFT = {acctswitch.BLOCKED: 'still runs on the old account. Do this step, then it moves',
        acctswitch.HELD: 'is stopped. Do this step, then run autopilot resume {}',
        acctswitch.FAILED: 'did not start again on the new account. Run autopilot resume {}. The reason',
        acctswitch.LONG_LIMIT: 'did not move to the new account'}


def place(sid):
    """The story of a row as a safe cell."""
    return cell(where(sid), None)


def short_sha(sha):
    return cell(plain(sha)[:10])


def table(header, rows):
    """A Markdown table, or nothing when it has no row."""
    rows = list(rows)
    return grid(header, rows) if rows else []


def titled(title, *bodies):
    """The blocks of a title and its bodies, or none when each body is empty."""
    found = [body for body in bodies if body]
    return [[f'**{title}:**'], *found] if found else []


# the goal and the work ---------------------------------------------------------------------------

def explanation(data):
    """The blocks of the explanation: who wrote it, the commits that it does not describe, and its
    Markdown text. None when the flow has none."""
    found = data.get('explanation')
    if not found:
        return []
    later = [f"- {short_sha(row['sha'])} {cut(row['subject'])}" for row in found['corrections']]
    return [[f"**Explanation:** a model wrote this text. It describes the commit "
             f"{short_sha(found['commit'])}."],
            ['The code changed after this commit. The text does not describe these later commits:',
             *later] if later else [],
            [safe(line).rstrip() for line in found['text'].strip('\n').splitlines()]]


def plan_path(data):
    """The plan file of a flow with no story: the one of its newest run, else of its newest plan
    session. '' for an epic: the table of the stories has each plan."""
    if data.get('steps') or data.get('design'):
        return ''
    sessions = data.get('sessions') or []
    runs = [s.get('target') for s in sessions if s.get('kind') == 'run']
    plans = [s.get('plan_file') for s in sessions if s.get('kind') == 'plan']
    return next((cell(path, None) for path in (*runs[::-1], *plans[::-1]) if path), '')


def goal_line(data, info):
    path = plan_path(data)
    return '**Goal:** ' + joined(cut(info.get('task'), TASK_LIMIT) or 'no task is recorded',
                                 f'Plan: {path}' if path else '')


def done_line(data, tasks):
    """The size of the work: the changed files, the stories and the tasks that are done. tasks: the
    newest entry of each task."""
    changes, steps = (data.get('git') or {}).get('changes'), data.get('steps') or []
    ended = sum(s.get('state') == 'done' for s in steps)
    return '**What was done:** ' + (joined(
        cell(changes, None) if changes and work_branch(data) else '',
        f'{ended} of {len(steps)} stories done' if steps else '',
        f"{sum(bool(entry.get('done')) for entry in tasks)} of {len(tasks)} tasks done"
        if tasks else '') or 'no work is recorded')


def story_row(step):
    """One story. A failed or blocked one has its reason: the reason of another state can be old."""
    reason = cut(step.get('reason')) if step.get('state') in LOST else ''
    title = cut(step.get('title'))
    return [place(step.get('id')) + (f': {title}' if title else ''),
            (cell(step.get('state')) or 'queued') + (f' ({reason})' if reason else ''),
            cell(step.get('plan'), None), cell(step.get('pr'), None),
            cell(', '.join(map(plain, step.get('depends_on') or ())), None)]


# the tasks and the review steps of a run ---------------------------------------------------------

def run_groups(data):
    """[(story id or None, its run sessions, oldest first)], in the order of the stories. The runs of
    no story come last."""
    found = {step.get('id'): [] for step in data.get('steps') or []}
    for session in data.get('sessions') or []:
        if session.get('kind') == 'run':
            found.setdefault(session.get('story'), []).append(session)
    return [(sid, runs) for sid, runs in found.items() if runs]


def newest_tasks(runs):
    """{title: (entry, session)} with the newest entry of each task that started."""
    return {title: (entry or {}, s) for s in runs for title, entry in (s.get('task_log') or {}).items()}


def log_found(session):
    return bool((session.get('router_log') or {}).get('found'))


def selections(runs, wanted):
    """The logged choices of agrouter in these sessions that `wanted` takes, in time order."""
    return [x for s in runs for x in (s.get('router_log') or {}).get('selections') or [] if wanted(x)]


def chooser(choice):
    """Who chose a model: agrouter, the config key with its file, a run flag or the default of the
    CLI. A fallback of the router says why."""
    fallback = choice.get('fallback')
    if fallback:
        why = cut(fallback.get('message') or fallback.get('code'))
        return 'router fallback' + (f': {why}' if why else '')
    return cell(plain(choice.get('how')).removeprefix('chosen by '), None) or 'not known'


def in_order(values):
    return ', then '.join(dict.fromkeys(value for value in values if value))


def models(picked, printed):
    """The cells "Model and effort" and "Chosen by" of a task or a review step. picked: its
    selections. printed: its {model, how} from the runner, or None when each log was found."""
    if not picked and printed is None:
        return [NO_SELECTION, '']
    found = picked or printed
    return [in_order(cell(x.get('model'), None) for x in found) or 'model not known',
            in_order(map(chooser, found))]


def printed_task(title, entry, runs):
    """The models that the runner printed for a task, or None when no session of the task lost the
    log of agrouter."""
    blind = [s for s in runs if title in (s.get('task_log') or {}) and not log_found(s)]
    hows = {step.get('model'): step.get('how') for s in blind for step in s.get('steps') or []
            if step.get('phase') == TASK_PHASE}
    return [{'model': model, 'how': hows.get(model)} for model in entry.get('models') or ()] \
        if blind else None


def task_row(title, entry, session, runs):
    """One task: ✓ is done, – still runs, ✗ did not end."""
    commit, _, subject = plain(entry.get('commit')).partition(' ')
    if entry.get('done'):
        mark = '✓'
        text = joined(cut(entry.get('did')), cut(entry.get('changes'))) or cut(subject)
    else:
        mark = '–' if session.get('alive') else '✗'
        text = joined(cut(entry.get('about')), 'not finished')
    minutes = entry.get('minutes')
    return [cut(title), mark, text,
            *models(selections(runs, lambda x: x.get('task') == title),
                    printed_task(title, entry, runs)),
            '' if minutes is None else cell(str(minutes)), cell(commit, None)]


def review_rows(runs):
    """One row for each review step of the runs, in time order. The steps of the runner name each one,
    and the log of agrouter can have one more."""
    def is_review(x):
        return x.get('phase') != TASK_PHASE

    steps = {}  # section -> [(its step record or None, its session)]
    for s in runs:
        found = [(x.get('section'), x) for x in s.get('steps') or [] if is_review(x)]
        found += [(x.get('section'), None) for x in selections([s], is_review)]
        for section, record in found:
            steps.setdefault(section, []).append((record, s))
    rows = []
    for section, records in steps.items():
        blind = [record for record, s in records if record and not log_found(s)]
        picked = selections(runs, lambda x: is_review(x) and x.get('section') == section)
        rows.append([cut(section) or 'step not known', *models(picked, blind or None)])
    return rows


def run_blocks(data, groups):
    """The task table and the table of the review steps of each story with a run."""
    titles = {step.get('id'): cut(step.get('title')) for step in data.get('steps') or []}
    blocks, blind = [], False
    for sid, runs in groups:
        name = place(sid) + (f': {titles[sid]}' if titles.get(sid) else '')
        tasks = [task_row(title, *found, runs) for title, found in newest_tasks(runs).items()]
        reviews = review_rows(runs)
        blind = blind or any(not log_found(s) and (s.get('task_log') or s.get('steps')) for s in runs)
        blocks += [
            [f'**{name}**' if titles or sid else '**Tasks:**'],
            table(('Task', 'Status', 'What was done', 'Model and effort', 'Chosen by', 'Minutes',
                   'Commit'), tasks) or ['No task started.'],
            table(('Step', 'Model and effort', 'Chosen by'), reviews)]
    return [*blocks, [NO_LOG] if blind else []]


# the requests, the checks and the clean-up -------------------------------------------------------

def draft_lines(data):
    """Is the final request a draft, and why (`reportfacts.pull_request`). No line with no
    request."""
    found = data.get('pull_request')
    if not found:
        return []
    return ['**Final request:** ' + joined(DRAFTS[found['draft']], cut(found['reason']))]


def none_lines(data):
    """Why the run of a SIMPLE flow has no request, with the branch that has the work
    (`no_request`). No line with a request."""
    found = data.get('no_request')
    if not found:
        return []
    return [joined(f"No pull request for the branch {cell(found['branch'], None)}",
                   f"publish choice {cell(found['mode'])}", cut(found['reason']))]


def conflict_row(row):
    return [place(row['story']), 'resolved' if row['resolved'] else 'not resolved']


def retry_row(row):
    """One CI job with more than one try. A job with no result got no runner."""
    times = clocks(row['tries'])
    return [place(row['story']), cut(row['name']) or 'no name', short_sha(row['commit']),
            f"{row['count']}: {times}" if times else str(row['count']),
            cell(row['result']) or 'no runner took it']


def check_row(row):
    """One check: its request, its name, what happened and if it is required."""
    return [place(row['story']), cut(row['name']) or 'no name', CHECKS[row['state']],
            YES_NO[bool(row['required'])]]


def unreviewed_row(row):
    """One run with no external review. A run of no story says so."""
    return [cell(row['session'], None), place(row['story']), cut(row['reason'])]


def required_row(row):
    """One required check or approval that a request with no merge still needs."""
    if row['state'] == reportfacts.APPROVAL:
        return [place(row['story']), 'approval', 'missing']
    return [place(row['story']), cut(row['name']) or 'no name', CHECKS[row['state']]]


def removed_parts(row):
    """The parts of a branch that are removed: a part in `left` stays. Never the remote branch: a
    branch that no remote has is not in `left` also."""
    names = dict(cleanfacts.PARTS, worktree=f"{cleanfacts.PARTS['worktree']} "
                                            f"{cell(row['worktree'], None)}")
    return ', '.join(names[part] for part in ('worktree', 'local_branch')
                     if part not in row['left'] and (part != 'worktree' or row['worktree']))


def cleanup_row(row, told):
    """One branch of the clean-up: why the flow made it, what is removed, is its work merged, and why
    it stays. told: the ids of the problems, which have the reason and the step of the owner."""
    state, reason = CLEANUP[row['state']], cut(row['reason'])
    if row['state'] != REMOVED and cleanfacts.problem_id(row['subject'], row['branch']) in told:
        reason = 'see "Problems"'
    return [f"{place(row['subject'])}: {cell(row['branch'], None)}", cut(row['made_for']),
            removed_parts(row) or 'nothing', MERGED[row['merged']],
            state + (f': {reason}' if reason else '')]


def side_row(row):
    return [cell(row.get('id'), None), cell(row.get('state')), cell(row.get('warning'), None) or '—']


def work_lines(data, info):
    """The body of part 3."""
    told = {row.get('id') for row in data.get('problems') or []}
    groups = run_groups(data)
    tasks = [entry for _, runs in groups for entry, _ in newest_tasks(runs).values()]

    def rows(make, key, *more):
        return [make(row, *more) for row in data.get(key) or []]
    blocks = [
        [goal_line(data, info)], [done_line(data, tasks)],
        *explanation(data),
        table(('Story', 'State', 'Plan', 'Pull request', 'Depends on'), rows(story_row, 'steps')),
        *run_blocks(data, groups), draft_lines(data), none_lines(data),
        *titled('Conflicts', table(('Story', 'Conflict'), rows(conflict_row, 'conflicts'))),
        *titled('CI retries', table(('Story', 'Job', 'Commit', 'Tries', 'Result'),
                                    rows(retry_row, 'ci_retries'))),
        *titled('Checks', table(('Story', 'Check', 'State', 'Required'), rows(check_row, 'checks')),
                [UNREAD] if data.get('checks_unread') else []),
        *titled('Side tasks', table(('Task', 'State', 'Warning'), rows(side_row, 'side'))),
        *titled('Runs with no external review', table(('Run', 'Story', 'Reason'), rows(
            unreviewed_row, 'no_external_review'))),
        *titled('Required before the merge', table(('Story', 'Missing item', 'State'),
                                                   rows(required_row, 'required_left'))),
        *titled('Clean-up', table(('Work', 'Made for', 'Removed', 'Merged', 'State'),
                                  rows(cleanup_row, 'cleanup', told)))]
    # an empty line between two blocks: Markdown joins them without it
    return [line for block in blocks if block for line in ('', *block)][1:]


# the decision models and the backlog items -------------------------------------------------------

def decision_model_row(row):
    """One start of a decision model or of the report model. A start of no story is of the flow."""
    source = SOURCES.get(row.get('source')) or cell(row.get('source')) or 'not known'
    reason = cut(row.get('reason')) if row.get('source') == 'default' else ''
    return [cell(row.get('event'), None), place(row.get('story') or 'flow'),
            cell(row.get('model'), None), cell(row.get('effort'), None),
            source + (f': {reason}' if reason else '')
            + (', same route as the first start' if row.get('reused') else '')]


def decision_model_lines(data):
    return table(('Event', 'Story', 'Model', 'Effort', 'Chosen by'),
                 map(decision_model_row, data.get('decision_starts') or [])) \
        or ['None. No decision model started.']


def item_line(item):
    """One item that is in a branch, with its file, its worth and its story."""
    facts = ', '.join(cell(item[key]) for key in ('worth', 'priority') if item.get(key))
    title, path = cut(item.get('title')) or 'no title', cell(item.get('file'), None)
    return '- ' + joined((f'[{title}]({path})' if path else title) + (f' ({facts})' if facts else ''),
                         place(item['step']) if item.get('step') else '')


def pending_items(data):
    """(folder, titles) of the backlog items that are in no branch."""
    found = data.get('backlog_pending') or {}
    return cell(found.get('folder'), None), [
        cut(item.get('title')) or cell(item.get('path'), None) for item in found.get('items') or []]


def backlog_lines(data):
    """The backlog items of the flow. A pending one is in no branch, so it has no link."""
    folder, waiting = pending_items(data)
    lines = [item_line(item) for item in data.get('backlog') or [] if item.get('state') != 'pending']
    lines += [f'- {title}: still pending, not in any branch' for title in waiting]
    return [*lines, *(['', f'The pending items are in {folder}'] if waiting else [])] or ['None.']


# the open items ----------------------------------------------------------------------------------

def is_ended(data, sid):
    """True when the story is done. Work of no story ends with a `complete` flow."""
    states = {step.get('id'): step.get('state') for step in data.get('steps') or []}
    if sid in states:
        return states[sid] == 'done'
    return data.get('result') == 'complete'


def is_closed(data, session):
    """True when nobody must continue this session: its story ended, or a later session of the story
    did its work (one of the same kind, or one that is done)."""
    sid, name = session.get('story'), session.get('session')
    runners = [s for s in data.get('sessions') or [] if not is_model(s)]
    names = [s.get('session') for s in runners]
    later = runners[names.index(name) + 1:] if name in names else []
    return is_ended(data, sid) or any(
        s.get('story') == sid and (s.get('kind') == session.get('kind') or s.get('status') == 'done')
        for s in later)


def is_told(data, session):
    """True when a problem or an owner action is about the end of this session already."""
    name, error = plain(session.get('session')), plain(session.get('last_error'))[:ERROR_START]
    lines = [plain(row.get(key)) for row in data.get('problems') or [] for key in ('id', 'what')]
    lines += map(plain, data.get('owner_actions') or [])
    return any(text and text in line for line in lines for text in (name, error))


def of_story(sid):
    return place(sid) if sid else ''


def open_tasks(data):
    """The tasks that started and did not end, of each story that is not done. A run that is done did
    each task before it, also one whose commit the driver did not see."""
    return [joined(of_story(sid), cut(title), 'not finished') for sid, runs in run_groups(data)
            if not is_ended(data, sid) for title, (entry, session) in newest_tasks(runs).items()
            if not entry.get('done')
            and not any(s.get('status') == 'done' for s in runs[runs.index(session):])]


def left_by_switch(data):
    """{session: line} of the sessions that an account change left to the user."""
    newest = {x.get('session'): x for switch in data.get('switches') or []
              for x in switch.get('sessions') or []}
    known = {s.get('session'): s for s in data.get('sessions') or []}
    lines = {}
    for name, x in newest.items():
        session = known.get(name) or {'session': name, 'kind': x.get('kind'), 'story': x.get('step')}
        if x.get('outcome') not in LEFT or session.get('status') == 'done' \
                or is_closed(data, session):
            continue
        shown = cell(name, None)
        why = cell(x.get('user_step') or x.get('text'), None)
        lines[name] = joined(of_story(session.get('story')), f'session {shown} '
                             + LEFT[x['outcome']].format(shown) + (f': {why}' if why else ''))
    return lines


def open_sessions(data):
    """The last error of each failed session that nobody continued, the sessions that still live, and
    the ones that an account change left. A decision model or a report model is work of the driver, not
    of the user."""
    moved, lines = left_by_switch(data), []
    for s in data.get('sessions') or []:
        name = joined(of_story(s.get('story')),
                      f"{cell(s.get('kind'))} session {cell(s.get('session'), None)}")
        if s.get('session') in moved:
            continue
        if s.get('alive'):
            lines.append(f'{name} is still alive')
        elif s.get('status') == 'failed' and not is_model(s) and not is_closed(data, s) \
                and not is_told(data, s):
            lines.append(f"{name} failed: {cut(s.get('last_error')) or 'no error is recorded'}")
    return [*lines, *moved.values()]


def open_side(data):
    """The side tasks that still run, and the ended ones whose result the chat did not give."""
    left = {'running': 'is still running', 'ended': 'ended, and its result is not handled'}
    return [f"side task {cell(row.get('id'), None)} {left[row['state']]}"
            for row in data.get('side') or [] if row.get('state') in left]


def merge_blocker(data, info):
    """Why the records do not permit the merge of the final request now, or ''. A missing approval is
    no reason: the user can give it with the review."""
    state, found = info.get('state'), data.get('pull_request') or {}
    if state != DONE:
        return f'the flow is {state}' if state in HELD_STATES else 'the flow did not end'
    if data.get('result') == flowdone.INCOMPLETE:
        return 'the flow is incomplete'
    if found.get('draft', False) is not False:
        return 'it is a draft' if found['draft'] else 'its draft state is not known'
    if any(row['state'] != reportfacts.APPROVAL for row in data.get('required_left') or []):
        return 'a required check did not pass'
    return HOLDS.get(data.get('final_hold'), '')


def next_steps(data, info):
    """The next steps of the user, the most important one first."""
    flow, state = cell(data.get('flow'), None), info.get('state')
    actions, taker = data.get('owner_actions') or [], info.get('taken_over')
    link = (data.get('pull_request') or {}).get('url') or (data.get('design') or {}).get('pr')
    steps = ['Do the owner actions at the start of this report.'] if actions else []
    if state in HELD_STATES:
        if taker:
            steps.append(f'Continue the flow {cell(taker, None)}, which has the work now.')
        elif not any('flow resume' in plain(line) for line in actions):
            steps.append(f'To continue the flow, run autopilot flow resume --flow {flow}')
    elif state != DONE:
        steps.append(f'The flow did not end. To watch it, run autopilot flow watch --flow {flow}')
    elif not actions and any(step.get('state') != 'done' for step in data.get('steps') or []):
        steps.append('Correct the cause of each story that is not done, then queue it again.')
    if link and not is_merged(data, info):
        why = merge_blocker(data, info)
        if why:
            advice = f'. Do not merge it yet: {why}.'
        elif data.get('checks_unread') or data.get('final_unread'):  # no result of the checks
            advice = ('. The driver did not read its checks: merge it only after each required '
                      'check passes.')
        else:
            advice = ', then merge it.'
        steps.append(f'Review the pull request {cell(link, None)}{advice}')
    elif not link and work_branch(data):
        steps.append(f'Review the branch {cell(work_branch(data), None)}.')
    folder, waiting = pending_items(data)
    if waiting:
        steps.append(f'Add the pending backlog items in {folder} to a branch.')
    return steps or ['No step is necessary.']


def open_lines(data, info):
    """The body of part 4."""
    _, waiting = pending_items(data)
    items = [*open_tasks(data), *open_sessions(data), *open_side(data),
             *(f'Backlog item: {title} · still pending, not in any branch' for title in waiting)]
    steps = next_steps(data, info)
    if not items:
        return ['None.', '', f'**Next step:** {steps[0]}']
    return [*(f'- {item}' for item in items), '', '**Next steps:**',
            *(f'- {step}' for step in steps[:STEPS_SHOWN])]

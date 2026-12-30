"""The facts of a flow for its final report (Story 9 of the retry epic): the problems and the
actions of the owner, the result and the final pull request, the conflicts, the CI retries and the
checks.

    problem notes ────────────────► problems ──► owner_actions ◄── a missing approval, the step
    records of the clean-up ──┬───►    ▲                           of `no_request`
                              └───► cleanup
    flow.json `no_request` ───────► no_request
    flow.json, conductor.json ────► result, pull_request, conflicts
    CI records of conductor.json ─► checks, ci_retries, required_left
    session entries of the report ► no_external_review

Note: each field comes from a record that the driver saved. This module reads no host and changes no
record. Only `retry.problems` appends a note that a kill left pending.

Rules:
- A choice of a timer is no problem. The report has it in `without_user`.
- A check is `passed` only when its CI record holds it in the list `passed`.
- A record of another request does not count, as in `conductci.merge_ci`.
- The head of the final request of a COMPLEX flow is the commit of the newest record that names one
  (`final_commit`): a publish, a read of the gate or a sync of the base. Its checks, `final_unread`
  and `final_hold` all come from the CI record of this commit for the request of the flow. After
  a publish with an empty proof, nobody knows the head: no older commit gives its checks.
- `final_merged` reads each CI record of the request: a merge stays.
- A COMPLEX flow has its checks read only when this CI record permits the merge. Else
  `final_unread`: a publish by hand and `flow done` read none.
- A result that permits the merge is not sufficient for the advice to merge: the host must also say
  that the request is `clean`. The check of a fix saves a result with no merge state (`final_hold`).
- The clean-up reads the request too. When it found it closed, `final_hold` is `closed`, also
  when the CI record is older and permits the merge.
- The driver has no CI wait for a SIMPLE flow (`checks_unread`). After the end of the flow, it looks
  at the final request only for the clean-up (`cleanwatch`). So an approval that came later is not here.
- A `stopping` or `stopped` flow takes no command but `flow resume`. So the action of each open
  problem is that command, also of a row of the clean-up. The fact of the problem and each missing
  approval stay. `flow resume` refuses a flow that another one took over (`taken_over`): then the
  action names that flow.
- The rows of the clean-up (`cleanfacts`) are in `problems` of the report only. They are no note of
  `retry`, so they change no result and no draft state.

Layer: it imports `ciwait`, `cleanfacts`, `conductrec`, `epicstory`, `flowdone`, `flows`, `retry`
and `simplestory`.
`report` imports it.
"""
import time

from . import ciwait, cleanfacts, conductrec, epicstory, flowdone, flows, retry, simplestory

# the states of a check in the report, in this order. Each one is a list of a CI record
CHECK_STATES = ('passed', 'failed', 'skipped', 'permitted', 'unavailable', 'unfinished')
LISTS = {'failed': 'failures'}  # the list with another name: `failed` of a record is a count
MISSING = ('failed', 'unavailable', 'unfinished')  # a required check in one of them holds the merge
APPROVAL = 'approval'  # the state of `required_left` for a missing approval
APPROVE = 'get the missing approval of the pull request: {}'
# the action of each open problem of a stopped flow. `flow resume` refuses a `stopping` flow
RESUME = 'when the flow is stopped, continue it: AP flow resume --flow {}'
TAKEN = 'continue the flow that took this flow over: AP flow next --flow {}'
# why the final request is a draft, or why it is not one
READY_BY_PERSON = 'a person marked the draft ready'
NO_HOST_DRAFTS = 'the host has no draft requests'
PROBLEMS_OPEN = 'problems of the flow are open'
ASKED = 'the run or the user asked for a draft'
WAITING = 'stories were not done at the last publish'
STAYED = 'the request stayed a draft at the last publish'
MARKED = 'the driver made it a draft for a problem that is solved now'
NOT_WRITTEN = 'the driver could not write the draft state'


def clock(t):
    """A time in epoch seconds in the form of the decision log; None stays None."""
    return None if t is None else time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))


def facts(flow, info):
    """The fields of the report that this module gives. info: flow.json, or None for a report of
    sessions with no flow: then each field is empty."""
    rec = conductrec.read(flow) if info else None
    notes = retry.problems(flow) if info else {}
    info = info or {}
    problems, left = problem_rows(notes), required_left(rec, info)
    if info:  # before the next lines: a stopped flow takes no step of the clean-up
        problems += cleanfacts.problems(info)
    if info.get('state') in flows.STOP_STATES:
        taker = info.get('taken_over')
        action = TAKEN.format(taker) if taker else RESUME.format(flow)
        for row in problems:
            if row['state'] == retry.OPEN:
                row['action'] = action
    request = pull_request(info, notes)
    none = None if request else info.get('no_request')
    return {'result': info.get('result'), 'pull_request': request, 'no_request': none,
            'problems': problems, 'owner_actions': owner_actions(problems, left, none),
            'conflicts': conflict_rows(rec, info), 'ci_retries': retry_rows(rec, info),
            'checks': check_rows(rec, info), 'checks_unread': simplestory.is_simple(info),
            'final_unread': final_unread(rec, info),
            'final_hold': 'closed' if info and cleanfacts.saw_closed(info)
            else final_hold(rec, info),
            'final_merged': final_merged(rec, info),
            'required_left': left, 'cleanup': cleanfacts.rows(info) if info else []}


def unreviewed(sessions):
    """{session, story, reason} of each run session of the report with no external review, in the
    order of the sessions. story is None for a run of no story."""
    return [{'session': s['session'], 'story': s['story'], 'reason': s['no_review']}
            for s in sessions if s['kind'] == 'run' and s['no_review']]


# the problems ------------------------------------------------------------------------------------

def problem_rows(notes):
    """One row for each problem id with its newest state, in the order of the first note. notes:
    `retry.problems`. A try with no time is one that was made before the driver counted tries."""
    return [{'id': pid, 'class': note['class'], 'subject': note['subject'], 'state': note['state'],
             'what': note['what'], 'names': note['names'],
             'tries': [clock(t) for t in note['tries']], 'count': note['count'],
             'skipped': note['skipped'], 'action': note['action'],
             'solved_by': note.get('solved_by')} for pid, note in notes.items()]


def owner_actions(problems, left, none=None):
    """One line for each thing that the owner must do, with its command or its link, and no line
    two times: the action of each open problem, each missing approval of `required_left`, and the
    step of `none`, the reason of a run with no request (`no_request` of flow.json)."""
    lines = [row['action'] for row in problems if row['state'] == retry.OPEN and row['action']]
    lines += [APPROVE.format(row['pr']) for row in left if row['state'] == APPROVAL]
    lines += [none['step']] if none and none.get('step') else []
    return list(dict.fromkeys(lines))


# the final pull request --------------------------------------------------------------------------

def asked_draft(info):
    """Why the last publish left the final request a draft, or None. It reads the publish record:
    `publish` of a SIMPLE flow, else `epic`."""
    if simplestory.is_simple(info):
        saved = info.get('publish') or {}
        if saved.get('draft') and not saved.get('ready'):
            return ASKED
        return STAYED if saved.get('stayed_draft') else None
    epic = info.get('epic') or {}
    if epic.get('published_waiting'):
        return WAITING
    stayed = epic.get('published_all') is False and epic.get('published_waiting', ()) is None
    return STAYED if stayed else None


def pull_request(info, notes):
    """{url, draft, reason} of the final request of the flow, or None when it has none. draft: None
    when the driver does not know it; reason: None for a ready request with nothing to say.

    The field `final` of flow.json is not enough: `finalpr.clear` removes it and keeps the draft of a
    run or of the user, and `finalpr.apply` writes none when no problem is open."""
    url = (info.get('publish') or {}).get('pr') if simplestory.is_simple(info) \
        else epicstory.pr_of(info)
    if not url:
        return None
    final = info.get(flowdone.FINAL) or {}
    state = final.get('state') if final.get('url') == url else None
    found = [note for note in notes.values() if note['state'] == retry.OPEN]
    held = any(not flowdone.about_request(note) for note in found)  # a problem of the work
    asked = asked_draft(info)
    if state == flowdone.READY:
        draft, reasons = False, [READY_BY_PERSON]
    elif state == flowdone.NO_DRAFTS:
        draft, reasons = False, [NO_HOST_DRAFTS]
    elif state == flowdone.DRAFT or asked:
        draft = True
        reasons = [text for text in (PROBLEMS_OPEN if held else None, asked) if text] or [MARKED]
    elif any(map(flowdone.about_request, found)):
        draft, reasons = None, [NOT_WRITTEN]
    else:
        draft, reasons = False, []
    return {'url': url, 'draft': draft, 'reason': '; '.join(reasons) or None}


def final_commit(rec, info):
    """The head of the final request from the newest record that names one: the proof of a publish, a
    read of the gate or a sync of the base into the epic branch. None with no record, and when the
    newest one is a publish with an empty proof: nobody knows the head that it pushed."""
    epic, gate = info.get('epic') or {}, conductrec.story(rec, epicstory.EPIC_ID)['ci'] or {}
    synced = ((rec or {}).get('epic') or {}).get('synced') or {}
    published = epic.get('published_at') or 0
    named = ((gate.get('t'), gate.get('sha')), (synced.get('t'), synced.get('head')),
             (published, (epic.get('proof') or {}).get('head')))
    newest, sha = max(((t or 0, sha) for t, sha in named if sha), key=lambda x: x[0],
                      default=(0, None))
    return None if epic.get('proof') == {} and published > newest else sha


def final_entry(rec, info):
    """The CI record of the head of the final request (`final_commit`), or None when it has none."""
    sha = final_commit(rec, info)
    entry = conductrec.commit(rec, sha) if sha else None
    return entry if entry and entry['url'] == epicstory.pr_of(info) else None


def final_unread(rec, info):
    """True when a COMPLEX flow has a final request and no CI result permits the merge of its
    head."""
    info = info or {}
    if simplestory.is_simple(info) or not epicstory.pr_of(info):
        return False
    entry = final_entry(rec, info)
    return not (entry and entry['result'] in ciwait.MERGEABLE)


def final_merged(rec, info):
    """True when a CI record of the final request says that it is merged. Each commit counts: a merge
    stays, also after a later publish. The clean-up saves its own mark later (`saw_merge`)."""
    url = epicstory.pr_of(info or {})
    entries = (conductrec.commit(rec, sha) for sha in (rec or {}).get('commits') or {})
    return bool(url) and any(e and (e['url'], e['result']) == (url, 'merged') for e in entries)


def final_hold(rec, info):
    """What the last read of the head of the final request says against a merge, or None: `conflict`,
    `failed` (a check failed, also an optional one), `closed`, or `merge-unknown` (the checks permit
    the merge, but the host did not say that there is no conflict)."""
    entry = final_entry(rec, info or {})
    if not entry or entry['result'] == 'merged':
        return None
    if entry['merge'] == 'conflict':
        return 'conflict'
    if entry['result'] in ('failed', 'closed'):
        return entry['result']
    unsure = entry['result'] in ciwait.MERGEABLE and entry['merge'] != 'clean'
    return 'merge-unknown' if unsure else None


# the conflicts -----------------------------------------------------------------------------------

def conflict_rows(rec, info):
    """{story, resolved} of each story and of the epic that had a conflict, from the progress of its
    story record: the merge removes the conflict from the step of flow.json."""
    steps, rows = info.get('steps') or {}, []
    for sid in (*steps, epicstory.EPIC_ID):
        found = conductrec.story(rec, sid)['progress'].get('conflict')
        if found:
            resolved = epicstory.conflict_solved(info, found.get('epic')) if epicstory.is_epic(sid) \
                else steps[sid].get('state') == 'done'
            rows.append({'story': sid, 'resolved': resolved})
    return rows


# the CI records ----------------------------------------------------------------------------------

def places(rec, info):
    """[(story, url, commit)] of the published commit of each story, in the order of flow.json, then
    of the head of the final request (story `epic`, `final_commit`)."""
    found = [(sid, step.get('pr'), step.get('published_sha'))
             for sid, step in (info.get('steps') or {}).items()]
    return [*found, (epicstory.EPIC_ID, epicstory.pr_of(info), final_commit(rec, info))]


def records(rec, info):
    """(story, url, CI record) of each place of `places` that has a record of its request."""
    for sid, url, sha in places(rec, info):
        entry = conductrec.commit(rec, sha)
        if entry and entry['url'] == url:
            yield sid, url, entry


def checks_of(entry, state):
    return entry[LISTS.get(state, state)]


def check_rows(rec, info):
    """One row for each CI check of the published commits: {story, pr, name, state, required}. state:
    one of CHECK_STATES. A commit whose wait goes on has no row. A SIMPLE flow has no CI wait and
    no row."""
    return [{'story': sid, 'pr': url, 'name': check['name'], 'state': state,
             'required': check['required']}
            for sid, url, entry in records(rec, info) if entry['result']
            for state in CHECK_STATES for check in checks_of(entry, state)]


def required_left(rec, info):
    """{story, pr, name, state} of each required check and approval that a request with no merge
    still needs. An approval has no name and the state APPROVAL. The merged story of `steps` needs
    nothing. A skipped check counts only when the host does not accept the skip."""
    steps, rows = info.get('steps') or {}, []
    for sid, url, entry in records(rec, info):
        merged = not epicstory.is_epic(sid) and steps[sid].get('state') == 'done'
        if merged or entry['result'] in ('merged', 'closed'):
            continue
        states = (*MISSING, *(('skipped',) if entry['result'] == 'skip-refused' else ()))
        if entry['result']:
            rows += [{'story': sid, 'pr': url, 'name': check['name'], 'state': state}
                     for state in states for check in checks_of(entry, state) if check['required']]
        if entry['review']:
            rows.append({'story': sid, 'pr': url, 'name': None, 'state': APPROVAL})
    return rows


def retry_rows(rec, info):
    """One row for each CI job with more than one try: {story, commit, name, tries, count, result},
    from each CI record, also of an older commit. A request names its story; story is None for a
    request that no story has now. result: `passed`, `failed`, or None when no runner took it."""
    stories = ((rec or {}).get('stories') or {}).items()
    owners = {(story.get('ci') or {}).get('url'): sid for sid, story in stories}
    owners.update({url: sid for sid, url, _ in places(rec, info) if url})
    rows = []
    for sha in (rec or {}).get('commits') or {}:
        entry = conductrec.commit(rec, sha)
        for job in entry['jobs'].values():
            tries = [*job.get('earlier', ()), *job.get('tries', ())]
            if len(tries) > 1:
                rows.append({'story': owners.get(entry['url']), 'commit': sha,
                             'name': job.get('name'), 'tries': [clock(t) for t in tries],
                             'count': len(tries), 'result': job.get('result')})
    return rows

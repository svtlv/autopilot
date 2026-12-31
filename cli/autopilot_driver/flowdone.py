"""The end of a flow: its state `done`, and the mark that its final report was posted.

    active ──► done     the end of an epic on the conductor (`flowend`), `design publish` by hand of
                        an epic with no open conductor record (every story is done and the pull
                        request exists), the publish of the done run of a simple flow, or `flow done`
    done   ──► active   a new question (`reopen`), or a runner launch, a requeue or `AP flow
                        conduct` (`flowreopen`)

A `done` flow needs no chat: `flow next` ends with `FLOW done`, the hooks ask for no watcher, and
nothing restarts a session or wakes the chat. No flow becomes done while one of its sessions is
live. A runner launch opens the flow under the same lock, so the one that comes last wins: a run
whose launch began while a simple flow was open gets its conductor back.

`close` also writes the field `result` of flow.json: `incomplete` while a problem of the flow is
open (`retry.problems`), else `complete`. Each problem of a `done` story is solved first, because its
merge ended it. In the same way, the publish of the done run of a simple flow (`close_run`) solves
the problems of its story, except a change that the user wanted and never named (`CHANGE`): no run
has it. A flow that opens again has no result (`reopen`, `flowreopen`). The conductor first writes
these problems into the final request (`open_problems`, `finalpr`), and then it closes the flow.

A story that did not end is `blocked` first (`block_open`), and each story with no merge has one
problem (`write_story`).

With a conductor record that did not end (`conducted`), `design publish` by hand ends no flow
(`close_epic`): it only publishes, and the gate of the conductor (`conductepic`) ends the flow after
its last look. A question can open a flow whose record is `done`. No gate runs for it again, so the
publish ends that flow.

`flow_finished` is the wider test of the watchdog: also an older flow, with a publish record and
no `done`, gets no restart and no wake-up. `reopened` in flow.json, the time of the launch that
opened the flow again, turns that older rule off: the record is of the work before. A merge
conflict that a conductor still handles (`conflict_open`) is work left too.

`close` also writes the record `cleanup` (`cleanwatch`): the watchdog then finds a later merge of the
final request with no chat. A flow that opens again loses it.

Each end owes the chat one line about the final report. `owe_line` writes the record `report_line` of
flow.json with the state `due`, in the same write as the end state (`flowcmd.settle_stop` does it for a
stop). `end_key` names the end, so the record of an earlier end counts for no later one. `reportline`
has the other states: `flow next` gives the line, or the watchdog sends it when no chat watches.

A report of a group shows more flows. `reportgroup` saves the end of each one that it showed in full
(`save_shown`), in the folder of the flow that the command named. `mark_group` marks each of them that
still has this end. So a flow that ended later, or that opened again, keeps its own line. The mirror has
no copy of this file: with no file, the mark asks for the report again.

The end and the record of the conductor (`end_record`) share the flow lock with `reopen` and with
`flowreopen`, so a conductor never ends the record of a flow that a launch opened.

Layer: it imports only `cleanwatch`, `common`, `conductrec`, `flows`, `retry` and `simplestory`.
"""
import hashlib

from . import cleanwatch, common, conductrec, retry, simplestory
from .common import die, emit, log_decision, now, session_dir, write_json
from .flows import (
    DONE, edit_flow, flow_file, flow_sessions, FlowError, HELD_STATES, load_flow, PAUSE_STATES,
    queue_summary, QUIET_STATES, requeue_command, run_flow_command, set_step)

WORK_LEFT = ('queued', 'planning', 'running', 'merging')  # a story with work left
COMPLETE, INCOMPLETE = 'complete', 'incomplete'  # the field `result` of a done flow
CHANGE = 'change'  # the class of the problem of a wanted plan change (`simpledecide.no_reply`)
REQUEST = 'final-'  # the start of the cause of a problem with the draft state of the final request
STOPPED = ('failed', 'blocked')  # the states of a story that ended with no merge
CONFLICT_STATES = ('blocked', *WORK_LEFT)  # the states in which a merge conflict is active
FINAL = 'final'  # the field of flow.json with the draft state that the driver gave the final request
DRAFT, NO_DRAFTS, READY = 'draft', 'no-drafts', 'ready'  # its `state` (`finalpr` explains them)
LINE = 'report_line'  # the field of flow.json with the record of the line about the final report
DUE = 'due'  # its first `state`: the chat did not get the line (`reportline` has the other ones)
EXPLANATION = 'explanation'  # the field of flow.json with the record of the report model (`reportmodel`)
DROPPED = 'dropped'  # its `state` after new work opened the flow (`flowreopen`)
REPORT_INPUT = 'report-input.txt'  # in the flow folder: what the report model reads
SHOWN = 'group-report.json'  # in the flow folder: the ends that its last group report showed


def conflicted(step):
    """True for a story of flow.json with an active merge conflict: a fix can still merge it. Also a
    story that is queued again or runs again keeps the conflict until its merge. A saved conflict
    (`saved_conflict` of a story that stopped, `flows.save_conflict`) does not count."""
    return step.get('state') in CONFLICT_STATES and bool(step.get('conflicts'))


def conflict_open(info):
    """True when a story has a merge conflict and the flow has a conductor that did not end: its
    `merge-conflict` decision goes on. A flow with no conductor keeps its rule: `blocked` ends."""
    if not any(conflicted(step) for step in (info.get('steps') or {}).values()):
        return False
    rec = conductrec.read(info['flow'])
    return rec is not None and rec.get('state') not in conductrec.FINAL


def flow_finished(info):
    """True for a flow that needs no restart and no wake-up: it is done, or an older one with a
    publish. A complex flow needs a pull request that has every merge (`epic_published`) and no
    story with work left: an early draft of the request is no end, so a conductor that died before
    the last publish still restarts. A simple flow needs the publish record of a done run (`done` is
    false for the draft of a failed or stopped run: it is no end)."""
    if info.get('state') == DONE:
        return True
    if info.get('reopened'):
        return False
    if info.get('kind') == 'complex':
        return epic_published(info) and all(
            (story.get('state') or 'queued') not in WORK_LEFT
            for story in (info.get('steps') or {}).values()) and not conflict_open(info)
    saved = info.get('publish')
    return info.get('kind') == 'simple' and bool(saved) and publish_done(saved)


def publish_done(saved):
    """True when the publish record of a simple flow (`publish` of flow.json) is of a done run. A
    record of an older version has no `done`: its run session says (a missing one counts as done).
    A record with a `proof` field needs a proof of its request and base: an empty one says that the
    driver did not read the request yet."""
    proof = saved.get('proof')
    if proof is not None and (
            not proof or (proof.get('url'), proof.get('base')) != (saved.get('pr'), saved.get('base'))):
        return False
    if saved.get('done') is not None:
        return bool(saved['done'])
    session = saved.get('session')
    if not session:
        return True
    status = (common.read_json(common.state_root() / 'sessions' / str(session) / 'state.json', {})
              or {}).get('status')
    return status in (None, 'done')


# the end of a story with no merge ----------------------------------------------------------------

def block_open(flow, why, still):
    """The flow ends: each story with work left is `blocked`, in one write. why: the start of the
    reason. still(record): is this end still wanted? It gets the conductor record under the flow lock,
    which a requeue holds too. False when it is not, and then nothing changes; else True."""
    def left(step):
        return (step.get('state') or 'queued') in WORK_LEFT or conflicted(step)
    if not any(map(left, ((load_flow(flow) or {}).get('steps') or {}).values())):
        return True  # no write in each pass
    with edit_flow(flow) as info:
        if not still(conductrec.read(flow) or {}):
            return False
        steps = info['steps']
        # a queued story comes last: the block of the story that it waits for blocks it too
        for sid in sorted(steps, key=lambda sid: (steps[sid].get('state') or 'queued') == 'queued'):
            if left(steps[sid]):
                set_step(flow, sid, 'blocked', held=info,
                         reason=f'{why}; queue it again: {requeue_command(flow, sid)}')
    return True


def changed_at(step, states):
    """The time of the newest change of the step into one of the states, 0 for none."""
    return max((h.get('t') or 0 for h in step.get('history') or () if h.get('to') in states),
               default=0)


def cause_of(story, step):
    """The cause of the problem of a story, from the facts of its block: the question that blocked
    it, else its open question, its decision, its run or plan session, else a short hash of the
    time of the block."""
    found = (step.get('block_cause'), (story['ask'] or {}).get('qid'),
             (story['decision'] or '').rpartition('.')[2], story['run_session'],
             story['plan_session'])
    return next(filter(None, found), None) \
        or hashlib.sha256(str(changed_at(step, STOPPED)).encode()).hexdigest()[:16]


def write_story(flow, sid, story, steps):
    """The problem of the story sid of steps (flow.json) that is `failed` or `blocked`: the reason,
    the stories that wait for it and the command that queues it again. story: its record."""
    step = steps.get(sid) or {}
    if step.get('state') not in STOPPED or step.get('blocked_by'):
        return
    since = changed_at(step, ('queued',))  # the newest requeue: an older problem is of older work
    found = {pid: note for pid, note in retry.problems(flow).items()
             if (note['subject'], note['state']) == (sid, retry.OPEN) and note.get('at', 0) >= since}
    if found:
        for pid, note in found.items():
            if not note['action']:  # such as a decision with no result: the owner needs a command
                retry.act(flow, pid, requeue_command(flow, sid))
        return
    waiting = [other for other, found in steps.items() if sid in (found.get('blocked_by') or ())]
    retry.problem(flow, conductrec.STORY, sid, cause_of(story, step),
                  f"the story is {step['state']}: {step.get('reason') or 'no reason is recorded'}",
                  names=waiting, skipped=f'story {sid} and the stories that wait for it',
                  action=requeue_command(flow, sid))


def write_stories(flow):
    """`write_story` for each story of the flow, also for one with no story record."""
    rec, steps = conductrec.read(flow), (load_flow(flow) or {}).get('steps') or {}
    for sid in sorted(steps):
        write_story(flow, sid, conductrec.story(rec, sid), steps)


# the end of a flow -------------------------------------------------------------------------------

def ended_at(info):
    """The recorded end of a flow that is done, stopped or paused, else None."""
    ends = {DONE: info.get('done_at'), 'stopped': (info.get('stop') or {}).get('stopped'),
            'paused': (info.get('halt') or {}).get('t')}
    return ends.get(info.get('state'))


def end_key(info):
    """The name of the end of a done or stopped flow, such as `done:1797415250.75`. A flow that opens
    again and ends again has another one. None for each other flow: a pause is no end."""
    state = info.get('state')
    return f'{state}:{ended_at(info) or 0}' if state in (DONE, 'stopped') else None


def owe_line(info):
    """In info (flow.json, the caller writes it with the end state): the chat gets the line about the
    final report of this end. A `reported` mark is of work before this end."""
    info.pop('reported', None)
    info[LINE] = {'key': end_key(info), 'state': DUE, 't': now()}


def live_sessions(flow):
    return [s['session'] for s in flow_sessions(flow) if s['alive']]


def about_request(found):
    """True for a problem with the draft state or the text of the final request (`finalpr`). It says
    nothing about the work of the flow."""
    return found['cause'].startswith(REQUEST)


def opened_draft(info, pr):
    """In info (flow.json, the caller writes it): a publish that wanted a draft got the request pr. The
    field `final` says what the driver opened, so a later look knows a draft that a person marked
    ready. For a request that was there before, only the end of the flow decides (`finalpr`)."""
    if (info.get(FINAL) or {}).get('url') != pr['url']:
        state = (DRAFT if pr.get('draft') else NO_DRAFTS) if pr.get('created') else None
        info[FINAL] = {'url': pr['url'], 'state': state}


def open_problems(info, published=None):
    """The problems that stay open at the end of the flow of `info`. First, each problem of a `done`
    story is solved. published: why the story of a simple flow ended (its done run is published), or
    None."""
    flow, steps, left = info['flow'], info.get('steps') or {}, []
    for pid, found in retry.problems(flow).items():
        if found['state'] != retry.OPEN:
            continue
        if (steps.get(found['subject']) or {}).get('state') == 'done':
            retry.solved(flow, pid, 'the story is merged')
        elif published and found['subject'] == simplestory.SIMPLE_ID and found['class'] != CHANGE:
            retry.solved(flow, pid, published)
        else:
            left.append(found)
    return left


def close(info, why, by='autopilot', published=None):
    """Make the flow of `info` done with its result, inside an edit_flow block: None, or why it stays
    as it is. published: see `open_problems`."""
    if info.get('state') in HELD_STATES:
        by = 'flow pause' if info['state'] in PAUSE_STATES else 'flow stop'
        return f"it is {info['state']} ({by})"
    live = live_sessions(info['flow'])
    if live:
        return f"it has a live session ({', '.join(live)})"
    if info.get('state') != DONE:
        # ends: `questions.sweep` cancels each open question that was asked before this end
        info.update(state=DONE, done_at=now(), ends=(info.get('ends') or 0) + 1,
                    result=INCOMPLETE if open_problems(info, published) else COMPLETE)
        cleanwatch.begin(info)
        owe_line(info)
        note(info['flow'], 'the flow is done', why, by)
    return None


def done_merges(info):
    """{story id: `merged_sha`} of each done story of flow.json: what a proof of the epic holds."""
    return {sid: step.get('merged_sha') for sid, step in (info.get('steps') or {}).items()
            if step.get('state') == 'done'}


def epic_proved(info):
    """True when `epic.proof` (`prhost.proof`) agrees with the request, the base and the done
    stories of flow.json. An empty or old proof is none. A record with no `proof` field, of an
    older version, keeps the rule of its publish."""
    epic = info.get('epic') or {}
    if 'proof' not in epic:
        return True
    proof = epic.get('proof') or {}
    return bool(proof) and proof.get('url') == epic.get('pr') \
        and proof.get('base') == (info.get('base_branch') or epic.get('base')) \
        and proof.get('stories') == done_merges(info)


def epic_published(info):
    """True when the pull request of the epic has every merge: its last publish came after the last
    merge, and the driver has its proof (`epic_proved`). The request of an earlier publish can be a draft that misses the later stories, also when
    a merge came before the save of the request (`published_all`: every story was done when the
    publish held git_lock). A draft that waited for stories (`published_waiting`) is the end when
    none of them is done now: a failed or blocked story ends the flow. A record with no such field
    is judged by its times."""
    epic = info.get('epic') or {}
    steps = info.get('steps') or {}
    merged = max((s.get('merged_at') or 0 for s in steps.values()), default=0)
    if epic.get('published_all') is False and (
            epic.get('published_waiting') is None
            or any((steps.get(sid) or {}).get('state') == 'done'
                   for sid in epic['published_waiting'])):
        return False
    return bool(epic.get('pr')) and (epic.get('published_at') or 0) >= merged \
        and epic_proved(info)


def keep_open(flow, info):
    """Mark an active flow `reopened` before the publish of its epic: with its request and a live
    session it stays active, and `flow_finished` would call it finished, so no watchdog would
    restart a conductor that a kill stopped there. The gate calls it, and so does a publish by hand of
    a flow that is `conducted`. Not inside an edit_flow block (the flow lock is not reentrant).
    info: its flow.json, when the caller has it."""
    if info.get('reopened'):
        return
    with edit_flow(flow) as fresh:
        if fresh.get('state') not in QUIET_STATES and not fresh.get('reopened'):
            fresh['reopened'] = now()


def conducted(flow):
    """True when the gate of a conductor can still end the flow: its record did not end, or nobody can
    read it. A lost record comes back from the mirror first."""
    path = conductrec.path(flow)
    if not path.exists():
        common.on_lost(path)
    rec = conductrec.read(flow)
    return path.exists() if rec is None else rec.get('state') not in conductrec.FINAL


def close_epic(info):
    """After a design publish, inside an edit_flow block: True when the epic is done now. It needs
    the saved proof of its request (`epic_proved`). An open flow that is `conducted` stays open: only
    the gate of the conductor ends it."""
    if info.get('state') != DONE and conducted(info['flow']):
        return False
    stories = (info.get('steps') or {}).values()
    if not (info.get('epic') or {}).get('pr') or any(s.get('state') != 'done' for s in stories) \
            or not epic_proved(info):
        return False
    return close(info, 'every story is merged and the pull request is open') is None


def close_run(flow, why='its run is done and published', unless=None):
    """After the publish of a done run with no story: True when its simple flow is done now. False
    while a session of the flow is live, and in a stopped flow. unless(): called inside the flow
    lock; True keeps the flow open (a newer run saved its session after the caller looked)."""
    if (load_flow(flow) or {}).get('kind') != 'simple':
        return False
    with edit_flow(flow) as info:
        if unless is not None and unless():
            return False
        return close(info, why, published=why) is None


def end_record(flow):
    """The conductor record of a done flow becomes `done`: True. False when a launch opened the flow
    again: the conductor has work."""
    with common.file_lock(common.flow_dir(flow) / 'flow.lock'):
        if (load_flow(flow) or {}).get('state') != DONE:
            return False
        conductrec.update(flow, state='done', step='done')
        conductrec.solve_restarts(flow)
        return True


def reopen(flow):
    """A new question: open a done or finished flow again. The caller holds the flow lock. New work
    of another kind (a runner launch, a requeue) goes through `flowreopen`, which also gives the
    conductor its work back."""
    info = load_flow(flow)
    if info and flow_finished(info):
        t = now()
        # they were of the end before this question; the next end gets its own report line
        for key in ('result', 'reported', cleanwatch.FIELD):
            info.pop(key, None)
        write_json(flow_file(flow), dict(info, state='active', reopened=t, updated=t))
        note(flow, 'the flow is open again', 'a new question comes in it')


def note(flow, text, reason, by='autopilot'):
    log_decision(common.flow_dir(flow), kind='note', by=by, text=text, reason=reason)


def done_by_hand(flow):
    """The end of the flow in `flow done` (`flowcmd.finish_flow`)."""
    with edit_flow(flow) as info:
        if queue_summary(flow)['open']:  # a done flow shows no question
            why = 'a question waits for the user'
        else:
            why = close(info, 'flow done', by='agent')
        if why:
            raise FlowError(f'flow {flow} cannot be done now: {why}')
    return {'flow': flow, 'state': DONE,
            'next': f'run AP flow next --flow {flow} one time: it gives the last news and ends at '
                    'once'}


def mark_flow(flow):
    """`mark-reported --flow`: each session of the flow, and the time in flow.json. The flow of a
    run outside a flow has sessions and no flow.json."""
    known = load_flow(flow) is not None  # first: it brings a lost flow back with its sessions
    found = [s['session'] for s in flow_sessions(flow)]
    if not known and not found:
        raise FlowError(f'unknown flow: {flow}')
    for sid in found:
        mark_session(common.state_root() / 'sessions' / sid)
    if known:
        with edit_flow(flow) as info:
            info['reported'] = now()
    return {'ok': True, 'flow': flow, 'sessions': found}


def save_shown(flow, ends):
    """Save what the group report of the flow showed. ends: {flow: `end_key`} of each flow that it showed
    in full. It replaces the record of the report before. A flow with no folder gets none."""
    folder = common.flow_dir(flow)
    if folder.is_dir():
        write_json(folder / SHOWN, {'t': now(), 'flows': ends})


def mark_end(flow, key):
    """`mark_flow` for a flow that still has the end `key`: True. False for a flow with another end or
    with none: nothing changes."""
    if end_key(load_flow(flow) or {}) != key:
        return False
    with edit_flow(flow) as info:
        if end_key(info) != key:  # new work opened it meanwhile
            return False
        for s in flow_sessions(flow):
            mark_session(common.state_root() / 'sessions' / s['session'])
        info['reported'] = now()
    return True


def mark_group(flow):
    """`mark-reported --flow --group`: `mark_end` for each flow that the last group report of this flow
    showed. A flow whose lock stays held does not hold back the other ones: the error at the end names
    it, and the same command marks it later."""
    if load_flow(flow) is None:
        raise FlowError(f'unknown flow: {flow}')
    ends = common.read_dict(common.flow_dir(flow) / SHOWN).get('flows')
    if not isinstance(ends, dict):
        raise FlowError(f'no group report of the flow {flow} is saved: run report --flow {flow} --group '
                        'and show its text, then run this command again')
    marked, left, busy = [], [], []
    for name, key in ends.items():
        try:
            (marked if mark_end(name, key) else left).append(name)
        except common.LockTimeout:
            busy.append(name)
    if busy:
        raise FlowError(f"another command works on {', '.join(busy)}, so it has no mark: run this "
                        'command again')
    return {'ok': True, 'flow': flow, 'marked': marked, 'not_marked': left}


def mark_session(sdir):
    write_json(sdir / 'reported.json', {'t': now()})


def cmd_mark_reported(args):
    if bool(args.session) == bool(args.flow):
        die('give a session or --flow ID')
    if args.flow:
        run_flow_command(mark_group if args.group else mark_flow, args.flow)
        return
    if args.group:
        die('--group needs --flow ID')
    mark_session(session_dir(args.session))
    emit({'ok': True})


def add_parsers(sub, flow, cmd_done):
    """Add `mark-reported` to the commands, and `done` to the subcommands of `flow`. cmd_done:
    `flowcmd.cmd_flow_done`, which also cleans up the merged work of the flow."""
    s = sub.add_parser('mark-reported')
    s.add_argument('session', nargs='?')
    s.add_argument('--flow', help='every session of this flow')
    s.add_argument('--group', action='store_true',
                   help='with --flow: each flow that the last `report --group` of this flow showed, '
                        'when it still has the same end')
    s.set_defaults(fn=cmd_mark_reported)
    s = flow.add_parser('done', help='the work of the flow is finished: its watcher ends, and '
                                     'nothing wakes its chat')
    s.add_argument('--flow', required=True)
    s.set_defaults(fn=cmd_done)

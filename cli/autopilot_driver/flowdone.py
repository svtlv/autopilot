"""The end of a flow: its state `done`, and the mark that its final report was posted.

    active ──► done     design publish (every story is done and the pull request exists), the end
                        of an epic on the conductor (`flowend`), the publish of the done run of a
                        simple flow, or `flow done`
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

`flow_finished` is the wider test of the watchdog: also an older flow, with a publish record and
no `done`, gets no restart and no wake-up. `reopened` in flow.json, the time of the launch that
opened the flow again, turns that older rule off: the record is of the work before. A merge
conflict that a conductor still handles (`conflict_open`) is work left too.

The end and the record of the conductor (`end_record`) share the flow lock with `reopen` and with
`flowreopen`, so a conductor never ends the record of a flow that a launch opened.

Layer: it imports only `common`, `conductrec`, `flows`, `retry` and `simplestory`.
"""
from . import common, conductrec, retry, simplestory
from .common import die, emit, log_decision, now, session_dir, write_json
from .flows import (
    DONE, edit_flow, flow_file, flow_sessions, FlowError, load_flow, queue_summary, QUIET_STATES,
    run_flow_command, STOP_STATES)

WORK_LEFT = ('queued', 'planning', 'running', 'merging')  # a story with work left
COMPLETE, INCOMPLETE = 'complete', 'incomplete'  # the field `result` of a done flow
CHANGE = 'change'  # the class of the problem of a wanted plan change (`simpledecide.no_reply`)
REQUEST = 'final-'  # the start of the cause of a problem with the draft state of the final request
CONFLICT_STATES = ('blocked', *WORK_LEFT)  # the states in which a merge conflict is active
FINAL = 'final'  # the field of flow.json with the draft state that the driver gave the final request
DRAFT, NO_DRAFTS, READY = 'draft', 'no-drafts', 'ready'  # its `state` (`finalpr` explains them)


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
    record of an older version has no `done`: its run session says (a missing one counts as done)."""
    if saved.get('done') is not None:
        return bool(saved['done'])
    session = saved.get('session')
    if not session:
        return True
    status = (common.read_json(common.state_root() / 'sessions' / str(session) / 'state.json', {})
              or {}).get('status')
    return status in (None, 'done')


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
    if info.get('state') in STOP_STATES:
        return f"it is {info['state']} (flow stop)"
    live = live_sessions(info['flow'])
    if live:
        return f"it has a live session ({', '.join(live)})"
    if info.get('state') != DONE:
        # ends: `questions.sweep` cancels each open question that was asked before this end
        info.update(state=DONE, done_at=now(), ends=(info.get('ends') or 0) + 1,
                    result=INCOMPLETE if open_problems(info, published) else COMPLETE)
        note(info['flow'], 'the flow is done', why, by)
    return None


def epic_published(info):
    """True when the pull request of the epic has every merge: its last publish came after the last
    merge. The request of an earlier publish can be a draft that misses the later stories, also when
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
    return bool(epic.get('pr')) and (epic.get('published_at') or 0) >= merged


def keep_open(flow, info):
    """Mark an active flow `reopened` before the publish of its epic: with its request and a live
    session it stays active, and `flow_finished` would call it finished, so no watchdog would
    restart a conductor that a kill stopped there. info: its flow.json, when the caller has it."""
    if info.get('reopened'):
        return
    with edit_flow(flow) as fresh:
        if fresh.get('state') not in QUIET_STATES and not fresh.get('reopened'):
            fresh['reopened'] = now()


def close_epic(info):
    """After a design publish, inside an edit_flow block: True when the epic is done now."""
    stories = (info.get('steps') or {}).values()
    if not (info.get('epic') or {}).get('pr') or any(s.get('state') != 'done' for s in stories):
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
        info.pop('result', None)  # it was of the end before this question
        write_json(flow_file(flow), dict(info, state='active', reopened=t, updated=t))
        note(flow, 'the flow is open again', 'a new question comes in it')


def note(flow, text, reason, by='autopilot'):
    log_decision(common.flow_dir(flow), kind='note', by=by, text=text, reason=reason)


def done_by_hand(flow):
    """`flow done`."""
    with edit_flow(flow) as info:
        if queue_summary(flow)['open']:  # a done flow shows no question
            why = 'a question waits for the user'
        else:
            why = close(info, 'flow done', by='agent')
        if why:
            raise FlowError(f'flow {flow} cannot be done now: {why}')
    return {'flow': flow, 'state': DONE,
            'next': 'write the final report, if it is not written; start no new watcher'}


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


def mark_session(sdir):
    write_json(sdir / 'reported.json', {'t': now()})


def cmd_flow_done(args):
    run_flow_command(done_by_hand, args.flow)


def cmd_mark_reported(args):
    if bool(args.session) == bool(args.flow):
        die('give a session or --flow ID')
    if args.flow:
        run_flow_command(mark_flow, args.flow)
        return
    mark_session(session_dir(args.session))
    emit({'ok': True})


def add_parsers(sub, flow):
    """Add `mark-reported` to the commands, and `done` to the subcommands of `flow`."""
    s = sub.add_parser('mark-reported')
    s.add_argument('session', nargs='?')
    s.add_argument('--flow', help='every session of this flow')
    s.set_defaults(fn=cmd_mark_reported)
    s = flow.add_parser('done', help='the work of the flow is finished: its watcher ends, and '
                                     'nothing wakes its chat')
    s.add_argument('--flow', required=True)
    s.set_defaults(fn=cmd_flow_done)

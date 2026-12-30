"""The flows of a repository that ran in the same time: the run time of each one, and the group of a flow.
The reports of a group belong together (`reportgroup`).

Each flow of the repository has a run time. Flows whose run times overlap make one group,
also through a third flow:

    A  ├──────────┤                     A, B and C are one group: B overlaps both others.
    B          ├──────────┤             D is another one.
    C                  ├──────┤
    D                               ├─────┤

    start   `created`, else the start of the first session
    end     the recorded end of a flow that is done, stopped or paused. A flow that runs ends now. Each
            other flow ends at the last work of a claim or a session. A watch is no work
    no end  a flow with no saved time joins no group

Note: "now" is never the end of a flow that does not run. So an old flow that nobody ended joins no two
groups that have a long time between them.

Rules:
- A saved `done`, `stopped` or `paused` wins: such a flow does not run, also while its conductor or a
  session of it still lives. So two flows that end at the same moment both get their report.
- This module restores and reads the records of each flow of the repository, and starts nothing for it.
- A flow can have no readable flow.json. The mirror or its sessions then say its repository.

Layer: it imports `common`, `conductrec`, `flowdone`, `flowlist`, `flows`, `idlewake`, `mirror` and
`quotadisk`. `reportgroup`, `reportline` and `termwatch` import it. It stays below `watchdog`, which gives
the report line when no chat watches: so it imports no part of the report text.
"""
import collections
import contextlib
from pathlib import Path

from . import common, conductrec, flowdone, flowlist, flows, idlewake, mirror
from .quotadisk import epoch

OLD_S = 24 * 3600  # a flow with work left and no work for longer was left: it does not run
Session = collections.namedtuple('Session', 'dir meta st')
# one flow of the repository. start and end: its run time, None for a time that no record has; runs:
# the flow still runs; title: the epic or the task of a flow that runs, as the record has it
Span = collections.namedtuple('Span', 'flow start end runs title')


# --- the end of an epic

def unfinished(flow):
    """The stories that are not done, {id: state}, of an epic that ended: its flow is `done`, or an
    older conductor ended and left the flow `active`. Else {}. The record is read first: a conductor
    ends the flow before it."""
    record = (conductrec.read(flow) or {}).get('state')
    info = flows.load_flow(flow) or {}
    if info.get('kind') != 'complex' or info.get('state') != flows.DONE and (
            record != 'done' or info.get('state') in flows.QUIET_STATES
            or flowdone.live_sessions(flow)):  # the user resumed a run
        return {}
    return {sid: step.get('state') for sid, step in (info.get('steps') or {}).items()
            if step.get('state') != 'done'}


# --- the flows of the repository and their run times

def session_folders():
    """{flow id: [(folder, session.json) of its sessions, oldest first]}, in one scan."""
    root, found = common.state_root() / 'sessions', {}
    for folder in sorted(root.iterdir()) if root.is_dir() else ():
        meta = common.read_json(folder / 'session.json')
        flow = meta.get('flow') if isinstance(meta, dict) else None
        if isinstance(flow, str) and common.FLOW_ID_RE.fullmatch(flow):
            found.setdefault(flow, []).append((folder, meta))
    return found


def with_state(folder, meta):
    """The session with its state.json, which comes back from the mirror when it is lost."""
    mirror.restore_session(folder)
    st = common.read_json(folder / 'state.json')
    return Session(folder, meta, st if isinstance(st, dict) else {})


def place(info, sessions):
    """What says the repository of a flow, as `flowlist.same_checkout` reads it: flow.json, else the
    checkout of its first session. The worktree of a session can be gone, its source is not."""
    if info:
        return info
    meta = next((meta for _, meta in sessions), {})
    return {'repo': meta.get('source_repo') or meta.get('repo')}


def git_dir_of(where):
    """The common Git folder of the repository that `place` gave, or None."""
    if where.get('git_dir'):
        return Path(where['git_dir'])
    repo = where.get('repo')
    return common.git_common_dir(repo) if repo and Path(repo).is_dir() else None


def still_runs(flow, info, sessions, last):
    """True while the flow runs ("Rules" above). last: the time of its last work, or 0."""
    if info.get('state') in (flows.DONE, 'stopped', 'paused'):
        return False
    alive = [common.session_active(s.st) for s in sessions]
    if any(alive):
        return True
    if not info or unfinished(flow):  # an older conductor ended the epic and left it `active`
        return False
    if conductrec.alive(conductrec.read(flow)) or conductrec.locked(flow) \
            or flows.queue_summary(flow)['open']:
        return True
    return common.now() - last <= OLD_S and bool(flowlist.flow_activity(flow, info, [
        {'session': s.dir.name, 'alive': lives} for s, lives in zip(sessions, alive)]))


def span(flow, info, sessions):
    """The run time of one flow. With records that nobody can read, it has none."""
    with contextlib.suppress(Exception):
        starts = [t for t in (epoch(s.meta.get('created')) for s in sessions) if t]
        start = epoch(info.get('created')) or min(starts, default=None)
        end, runs = epoch(flowdone.ended_at(info)), False
        if end is None:
            last = idlewake.last_work(info, sessions)
            runs = still_runs(flow, info, sessions, last)
            end = common.now() if runs else last
        return Span(flow, start, max(start, end) if start and end else None, runs,
                    ((info.get('design') or {}).get('title') or info.get('task')) if runs else None)
    return Span(flow, None, None, False, None)


def spans(flow):
    """The run time of each flow in the repository of this flow, and of the flow itself. The lost
    records of each one come back first."""
    mine, sessions, cache = flows.load_flow(flow) or {}, session_folders(), {}
    git_dir = git_dir_of(place(mine, sessions.get(flow) or ()))
    known = mirror.mirrored_flows(git_dir) if git_dir else {}
    names = {folder.name for folder in flowlist.recent_folders(common.state_root() / 'flows', None)}
    infos = {}
    for name in {flow, *names, *known, *sessions} if git_dir else {flow}:
        if not common.FLOW_ID_RE.fullmatch(name):
            continue
        info = flows.load_flow(name) or known.get(name)
        info = info if isinstance(info, dict) else {}
        if name == flow or flowlist.same_checkout(
                place(info, sessions.get(name) or ()), git_dir, cache):
            mirror.restore_lost(name)
            infos[name] = info
    sessions = session_folders()  # again: a lost session is back now
    return [span(name, info, [with_state(*found) for found in sessions.get(name) or ()])
            for name, info in infos.items()]


# --- the group

def group_of(flow, found):
    """The spans that belong to the flow, the oldest first: its own one, and each one that overlaps a
    span of the group."""
    mine = next(s for s in found if s.flow == flow)
    if mine.end is None:
        return [mine]
    group, end = [], 0
    timed = (s for s in found if s.end is not None)
    for s in sorted(timed, key=lambda s: (s.start, s.end, s.flow)):
        if s.start >= end:  # a new group starts here
            if mine in group:
                break
            group = []
        group.append(s)
        end = max(end, s.end)
    return group


def members(flow):
    """The group of the flow, the oldest one first."""
    return group_of(flow, spans(flow))


def is_whole(flow, group):
    """True when the line at the end of the flow names `--group`: the group has more flows, and none
    of the other ones runs. Else it names `--text`."""
    return len(group) > 1 and not any(s.runs for s in group if s.flow != flow)

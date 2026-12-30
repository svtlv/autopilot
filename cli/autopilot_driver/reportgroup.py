"""The final report as the user gets it: the text of `report --flow ID --text` and `--group`, which the
terminal watcher prints too, and the flows whose reports belong together.

    restore the lost records ──► endpass.look ──► the group ──► one report for each flow
          (each flow of the         (the named      │
           repository)               flow only)     └─► a flow that still runs: its name only

The group. Each flow of the repository has a run time. Flows whose run times overlap make one group,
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
- `endpass.look` can start a process that publishes work. So only the flow that the user names gets it.
  This module restores and reads the records of each other flow, and starts nothing for it.
- A flow whose records cannot make a report gives one short line, and the other reports go on. Such a
  flow can have no readable flow.json. The mirror or its sessions then say its repository.

Layer: it imports `common`, `conductrec`, `endpass`, `flowdone`, `flowlist`, `flows`, `idlewake`,
`mirror`, `quotadisk`, `report`, `termhead`, `termreport` and `termtext`. `cli` and `termwatch` import
it.
"""
import collections
import contextlib
from pathlib import Path

from . import (
    common, conductrec, endpass, flowdone, flowlist, flows, idlewake, mirror, report, termreport)
from .quotadisk import epoch
from .termhead import ended_at, title
from .termtext import cell

OLD_S = 24 * 3600  # a flow with work left and no work for longer was left: it does not run
SEPARATOR = '\n---\n\n'  # between two reports, with empty lines: else Markdown makes a heading
Session = collections.namedtuple('Session', 'dir meta st')
# one flow of the repository. start and end: its run time, None for a time that no record has; runs:
# the flow still runs; title: of a flow that runs, as safe text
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


def unfinished_line(flow):
    """The stories of `unfinished` with the command that queues one again, or ''. The command is code:
    Markdown reads `<id>` as markup."""
    left = unfinished(flow)
    if not left:
        return ''
    names = ', '.join(f"{cell(sid, None)} ({cell(state) or 'queued'})"
                      for sid, state in left.items())
    return (f'\nThe epic ended, but these stories are not done: {names}. Correct the cause, then '
            f"queue a story again: `{flows.requeue_command(flow, '<id>')}`\n")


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
        end, runs = epoch(ended_at(info)), False
        if end is None:
            last = idlewake.last_work(info, sessions)
            runs = still_runs(flow, info, sessions, last)
            end = common.now() if runs else last
        return Span(flow, start, max(start, end) if start and end else None, runs,
                    title({'flow': flow, 'design': info.get('design')}, info) if runs else '')
    return Span(flow, None, None, False, '')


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


# --- the text

def running_line(running):
    """One line that names the flows that still run, or '' for none."""
    names = [f'{cell(s.flow, None)} ({s.title})' for s in running]
    return f"**Still running:** {', '.join(names)}" if names else ''


def one_report(flow, note=''):
    """The whole report of one flow, or one short line when its records cannot make it. note: a line
    for the place below the result."""
    info, why = flows.load_flow(flow), 'no readable flow.json'
    if info is not None:
        try:
            return termreport.render(report.report_data(flow), info, note) + unfinished_line(flow)
        except (Exception, SystemExit) as exc:
            why = type(exc).__name__
    return (f'The records of the flow {cell(flow, None)} cannot make a report ({why}). To look at '
            f'it, run autopilot report --flow {cell(flow, None)}\n')


def text(flow, whole=None):
    """The complete text of the final report of the flow. whole: True for each flow of its group that
    does not run (`--group`), False for this flow only (`--text`), and None for the one that the line
    at the end names (`is_whole`). FlowError: nobody knows the flow."""
    if flows.load_flow(flow) is None and flow not in session_folders():
        flows.require_flow(flow)  # it raises
    mirror.restore_lost(flow)  # first: the look reads conductor.json
    endpass.look(flow)  # before the read: a flow that this look ends shows as done
    group = members(flow)
    if whole is None:
        whole = is_whole(flow, group)
    if whole and len(group) > 1:
        parts = [one_report(s.flow) for s in group if not s.runs]
        running = running_line(s for s in group if s.runs)
        found = SEPARATOR.join([*parts, *([f'{running}\n'] if running else [])])
    else:
        found = one_report(flow, running_line(s for s in group if s.runs and s.flow != flow))
    return termreport.CHAT_COMMAND_RE.sub('autopilot ', found)


# --- the command

def add_parser(sub):
    """Add the command `report` to the subcommands of the driver."""
    s = sub.add_parser('report')
    s.add_argument('session', nargs='?')
    s.add_argument('--flow')
    form = s.add_mutually_exclusive_group()
    form.add_argument('--text', action='store_true',
                      help='print the final report of the flow as Markdown, not as JSON')
    form.add_argument('--group', action='store_true',
                      help='as --text, for each flow of the repository that ran in the same time')
    s.set_defaults(fn=cmd_report)


def cmd_report(args):
    """Print the report: the JSON of `report.report_data`, or its text."""
    if not (args.text or args.group):
        report.cmd_report(args)
        return
    if args.session or not args.flow:
        common.die('--text and --group need --flow ID and no session')
    try:
        found = text(args.flow, args.group)
    except (flows.FlowError, common.LockTimeout) as exc:
        common.die(str(exc))
    print(found, end='')

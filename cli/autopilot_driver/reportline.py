"""The line about the final report: the chat gets it one time for each end of a flow.

    the end state is written ──► due ─┬─ a chat watches ──► flow next prints the line ──────► given
    (`flowdone.close`,                │
     `flowcmd.settle_stop`)           └─ no chat ──► pending ──► one wake line ─┬─ it is out ► given
                                                        ▲                       └─ nobody ──► failed
                                                        └───── 30 min, 3 more times ────────────┘

Note: an end is a flow that is `done` or `stopped`. A paused flow did not end. After `pending` and
`failed`, `flow next` still gives the line. The record is the field `report_line` of flow.json:

    key     the end that it is for (`flowdone.end_key`)
    state   `due`; `pending`: a wake line goes out now; `failed`: it reached nobody; `given`: the chat
            has the line
    path    what wrote the state: `next` is `flow next`, `wake` is the watchdog
    t       the time of the state
    tries   the number of wake lines that the watchdog tried

Rules:
- An end is due while no record says that its line is given and nobody marked the flow as reported
  (`mark-reported`). So an end of an older version, which has no record, is due too.
- The one that gives the line holds `watcher.lock` of the flow (`flowwatch.watch_lock`) from the test
  `due` to the write of the result. The lock order is `watcher.lock`, then `flow.lock`. So two callers
  never both give it.
- The clean-up holds `flow.lock` during a push, and it takes git_lock first. So each path of the line
  holds git_lock too, and no clean-up blocks the write of the result. `flow next` waits for it before
  `watcher.lock` (`after_clean_up`). The wake line takes it after `watcher.lock`, with no wait, so the
  two orders make no deadlock. A wake line that reached nobody is then `failed`, not `pending`.
- In `flow next`, `given` comes after the line is out: a kill between the two gives the line again and
  never loses it.
- Each line orders `mark-reported`, and that command waits for the flow lock. So a chat that obeys a
  line whose result nobody could write does not get the line again.
- The wake line has `pending` before it goes out, and `given` only after a confirmed delivery
  (`wake.deliver_checked`). After a kill between the two, nobody knows if the chat has the line. So the
  watchdog sends no second one, and the next `flow next` gives the line.
- The wake line has no age limit for an end with a record: a watchdog that was off sends it later. An
  end with no record gets one in its first 24 hours only, so an upgrade sends none for an old flow.
- Each line holds fixed text and the flow id only. It names `--group` when more flows ran in the same
  time and none of them runs now (`flowgroup.is_whole`), else `--text`. A line with `--group` names it
  for the mark too, so one mark is for each flow of that report, and the other flows owe no line then.
- `commands` reads the records of each flow of the repository. Call it before the lock.
- A terminal watcher takes no line: it prints the report itself. While it watches, no wake line goes out.
- After `flow stop --after-task` the conductor exits, so with no chat no process ends the stop. The
  pass of the watchdog ends it (`end_stop`), for a stop of the last 24 hours only. It restarts and
  moves nothing.

Layer: it imports `common`, `flowdone`, `flowgroup`, `flows`, `gitlock`, `idlewake`, `quotadisk`,
`wake` and `wakeplan`. `flowwatch` and `watchdog` import it.
"""
import contextlib
import sys

from . import common, flowdone, flowgroup, flows, gitlock, idlewake
from .idlewake import SKIP
from .quotadisk import epoch
from .wake import deliver_checked, wake_mode
from .wakeplan import ERROR, RESEND_S, RESENDS, SENT, WAIT

PENDING, FAILED, GIVEN = 'pending', 'failed', 'given'  # the states after `flowdone.DUE`
NEXT, WAKE = 'next', 'wake'  # the paths
KEY = 'report'  # the key of a flow in a check result of the watchdog: `report <flow>`
NEW_S = 24 * 3600  # an end with no record that is older gets no wake line
LOCK_S = 2  # a path of the line waits this long for a lock of the flow: it can hold `watcher.lock`
SETTLE_TRIES = 5  # the tries to write what became of a line
CLEAN_S = 360  # `flow next` waits this long for a clean-up: more than one push of it
STOP_S = 360  # the longest run of the `flow status` that ends a stop


def record(info):
    """The record of the line for the end that the flow has now, or {}. info: flow.json."""
    found = info.get(flowdone.LINE)
    return found if isinstance(found, dict) and found.get('key') == flowdone.end_key(info) else {}


def due(info):
    """The key of the end whose line the chat did not get, or None. info: flow.json."""
    if info.get('reported') or record(info).get('state') == GIVEN:
        return None
    return flowdone.end_key(info)


def settle(flow, key, state, path):
    """Write what became of the line of the end `key`. The caller holds `watcher.lock`. A flow that
    opened again meanwhile keeps its record. With a flow lock that stays held for each try, the record
    stays as it is, and the next `flow next` gives the line again."""
    for _ in range(SETTLE_TRIES):
        with contextlib.suppress(flows.FlowError):
            try:
                with flows.edit_flow(flow, LOCK_S) as info:
                    if flowdone.end_key(info) == key:
                        info[flowdone.LINE] = dict(
                            record(info), key=key, state=state, path=path, t=common.now())
            except common.LockTimeout:
                continue
        return


def after_clean_up(flow):
    """git_lock of the flow for `flow next`, which takes it before `watcher.lock`. A clean-up holds it
    while it holds `flow.lock`, so its long push ends first and `settle` can write `given`. A lock that
    stays held raises LockTimeout: the line stays due."""
    return gitlock.git_lock(flow, wait=CLEAN_S)


def commands(flow):
    """The two commands of a line: the one that prints the report of the flow, or of its group, and the
    one that marks each flow of this report. A record of another flow that nobody can read gives the
    report of this flow only."""
    whole = False
    with contextlib.suppress(Exception, SystemExit):
        whole = flowgroup.is_whole(flow, flowgroup.members(flow))
    return (f"AP report --flow {flow} {'--group' if whole else '--text'}",
            f"AP mark-reported --flow {flow}{' --group' if whole else ''}")


def text(flow):
    """The line of `flow next`."""
    report, mark = commands(flow)
    return f'REPORT: the flow ended · run {report} · show its text as it is · then run {mark}'


# --- the wake line of the watchdog, when no chat watches

def tries(info):
    """The number of wake lines that the watchdog tried for the end of the flow."""
    return record(info).get('tries') or 0


def wake_due(info, t):
    """The key of the end that can still get a wake line, at t or later, or None. info: flow.json."""
    key, found = due(info), record(info)
    if not key or found.get('state') == PENDING:
        return None
    if found:
        return key if tries(info) <= RESENDS else None
    ended = epoch(flowdone.ended_at(info))
    return key if ended and t - ended <= NEW_S else None


def watched(flow):
    """True while a chat or a terminal watches the flow, and in the watch gap after its last watch:
    the next one can start in a moment."""
    return flows.watcher_state(flow)['watched'] \
        or common.now() - idlewake.last_watch(flow) <= common.WATCH_GAP_S


def missed(info):
    """The reason in the log of the watchdog after a line that reached nobody."""
    return f'report line: try {tries(info)} of {RESENDS + 1} reached nobody'


def hold(flow, info, sessions, t):
    """Why a flow gets its wake line later and not now, as (action, reason, work), or None."""
    if watched(flow):
        return SKIP, 'a chat watches it', True
    if record(info).get('state') == FAILED and t - (epoch(record(info).get('t')) or 0) < RESEND_S:
        return WAIT, missed(info), True
    return None if idlewake.online(sessions) else (WAIT, 'report line: the network is off', True)


def stop_left(info, t):
    """True for a flow that is `stopping` after a stop of the last 24 hours. An older stop gets no
    end from the watchdog, so an upgrade sends no line for an old flow. info: flow.json or None."""
    if not info or info.get('state') != 'stopping':
        return False
    at = epoch((info.get('stop') or {}).get('t'))
    return bool(at) and t - at <= NEW_S


def end_stop(flow):
    """`flow status` makes a `stopping` flow `stopped` when no runner of it is left
    (`flowcmd.settle_stop`), and that write owes the line."""
    if not any(s['alive'] for s in flows.flow_sessions(flow)):
        common.run_quiet([sys.executable, str(common.SCRIPT), 'flow', 'status', '--flow', flow],
                         timeout=STOP_S)


def claim(flow, key, t):
    """Write `pending` before the wake line goes out: flow.json with it, or None when the line is not
    due any more. The caller holds `watcher.lock`."""
    with flows.edit_flow(flow, LOCK_S) as info:
        if wake_due(info, t) != key:
            return None
        info[flowdone.LINE] = {'key': key, 'state': PENDING, 'path': WAKE, 't': common.now(),
                               'tries': tries(info) + 1}
    return info


def send_line(flow, info, calls):
    """Bring the wake line to the chat of the flow: (how, True for a confirmed delivery). calls: the
    `commands` of the flow. Fixed text and the flow id only: the chat reads the line as a message of
    the user."""
    report, mark = calls
    typed = [call.replace('AP', 'autopilot', 1) for call in calls]
    how, _, confirmed = deliver_checked(
        info, f'autopilot: report flow {flow} (it ended and no chat watches it): run {report}, show its '
              f'text as it is, then run {mark}',
        f'flow {flow} ended. Run {typed[0]}, then {typed[1]}.')
    return how, confirmed


def pass_flow(flow, sessions, t):
    """The pass of one flow: (action, reason, work), or None for a flow that gets no wake line."""
    info = flows.load_flow(flow)
    if stop_left(info, t):
        if watched(flow):
            return SKIP, 'a chat watches it', True
        end_stop(flow)
        info = flows.load_flow(flow)
        if stop_left(info, t):
            return WAIT, 'report line: the stop is not at its end', True
    owed = wake_due(info, t) if info else None
    if not owed:
        return None
    later = hold(flow, info, sessions, t)
    if later:
        return later
    calls = commands(flow)
    busy = WAIT, 'report line: another command works on the flow', True
    try:
        with common.file_lock(common.flow_dir(flow) / 'watcher.lock', LOCK_S), \
                gitlock.idle_git_lock(flow) as free:
            if not free:
                return busy
            if watched(flow):  # again: a chat can have come since
                return SKIP, 'a chat watches it', True
            info = claim(flow, owed, t)
            if info is None:
                return None
            how, confirmed = send_line(flow, info, calls)
            settle(flow, owed, GIVEN if confirmed else FAILED, WAKE)
    except common.LockTimeout:
        return busy
    return (SENT, f'report line: {how}', False) if confirmed \
        else (WAIT, missed(info), tries(info) <= RESENDS)


def key(flow):
    return f'{KEY} {flow}'


def watch_pass(t, sessions):
    """One pass over all flows: {`report <flow>`: (action, reason, work)}. sessions: as in
    `idlewake.watch_pass`."""
    out = {}
    if wake_mode() == 'off':
        return out
    for flow, mine in sorted(idlewake.by_flow(sessions).items()):
        try:
            found = pass_flow(flow, mine, t)
        except (Exception, SystemExit) as exc:  # a damaged flow never stops the others
            found = (ERROR, f'{type(exc).__name__}: {exc}', False)
        if found:
            out[key(flow)] = found
    return out


def has_work(t, skip=()):
    """True when a flow can get a wake line now or later, or has a stop to end: the watchdog stays
    alive for it. It changes nothing. skip: the keys whose last pass failed."""
    if wake_mode() == 'off':
        return False
    for flow in idlewake.by_flow(()):
        with contextlib.suppress(Exception, SystemExit):  # a damaged flow is no work
            info = flows.load_flow(flow)
            if key(flow) not in skip and info and (wake_due(info, t) or stop_left(info, t)):
                return True
    return False

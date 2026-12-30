"""The line about the final report: the chat gets it one time for each end of a flow.

    the end state is written ──► due ──► flow next prints the line ──► given
    (`flowdone.close`, `flowcmd.settle_stop`)

Note: an end is a flow that is `done` or `stopped`. A paused flow did not end. The record is the field
`report_line` of flow.json:

    key     the end that it is for (`flowdone.end_key`)
    state   `due`, or `given`: the chat has the line
    path    what gave the line: `next` is `flow next`
    t       the time of the state

Rules:
- An end is due while no record says that its line is given and nobody marked the flow as reported
  (`mark-reported`). So an end of an older version, which has no record, is due too.
- The one that gives the line holds `watcher.lock` of the flow (`flowwatch.watch_lock`) from the test
  `due` to the write of `given`. The lock order is `watcher.lock`, then `flow.lock`. So two callers never
  both give it.
- `given` comes after the line is out: a kill between the two gives the line again and never loses it.
- The line holds fixed text and the flow id only. It names `--group` when more flows ran in the same time
  and none of them runs now (`flowgroup.is_whole`), else `--text`.
- `text` reads the records of each flow of the repository. Call it before the lock.
- A terminal watcher takes no line: it prints the report itself.

Layer: it imports `common`, `flowdone`, `flowgroup` and `flows`. `flowwatch` imports it.
"""
import contextlib

from . import common, flowdone, flowgroup, flows

GIVEN = 'given'
NEXT = 'next'


def record(info):
    """The record of the line for the end that the flow has now, or {}. info: flow.json."""
    found = info.get(flowdone.LINE)
    return found if isinstance(found, dict) and found.get('key') == flowdone.end_key(info) else {}


def due(info):
    """The key of the end whose line the chat did not get, or None. info: flow.json."""
    if info.get('reported') or record(info).get('state') == GIVEN:
        return None
    return flowdone.end_key(info)


def give(flow, key, path):
    """The line of the end `key` is out: write `given`. The caller holds `watcher.lock`. A flow that
    opened again meanwhile keeps its record. With a held flow lock, the next call gives the line
    again."""
    with contextlib.suppress(common.LockTimeout, flows.FlowError), flows.edit_flow(flow) as info:
        if flowdone.end_key(info) == key:
            info[flowdone.LINE] = dict(record(info), key=key, state=GIVEN, path=path, t=common.now())


def command(flow):
    """The command that prints the report of the flow, or of its group. A record of another flow that
    nobody can read gives the report of this flow only."""
    whole = False
    with contextlib.suppress(Exception, SystemExit):
        whole = flowgroup.is_whole(flow, flowgroup.members(flow))
    return f"AP report --flow {flow} {'--group' if whole else '--text'}"


def text(flow):
    """The line of `flow next`."""
    return (f'REPORT: the flow ended · run {command(flow)} · show its text as it is · then run AP '
            f'mark-reported --flow {flow}')

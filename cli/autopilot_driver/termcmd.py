"""The flow commands of a terminal: `flow watch` and `flow start --watch`.

Each one ends with the exit code of its watch (`termwatch`). Its output is text for a person. Only
an error that ends the command is the JSON line of the other commands.

Layer: it imports `flowcmd`, `flows` and `termwatch`. `termwatch` imports `flowcmd`, so `cli` calls
the two commands here, and `flowcmd` knows nothing of them.
"""
import sys

from . import common, flowcmd, termwatch
from .flows import FlowError


def start_and_watch(args):
    """Start a flow, print what it is, then watch it: the exit code."""
    out = flowcmd.begin_flow(args)
    watcher = termwatch.Watcher(out['flow'])
    watcher.say(f"Flow: {out['flow']}", f"Kind: {out['kind']}", f"State folder: {out['flow_dir']}",
                *termwatch.conductor_lines(out))
    return watcher.run()


def end_with(fn, *args):
    """End the command with the exit code that fn gives; a FlowError or a lock timeout is an error."""
    try:
        code = fn(*args)
    except (FlowError, common.LockTimeout) as exc:
        common.die(str(exc))
    sys.exit(code)


def cmd_flow_start(args):
    """`flow start`; with --watch the terminal then watches the new flow."""
    if args.watch:
        end_with(start_and_watch, args)
    else:
        flowcmd.cmd_flow_start(args)


def cmd_flow_watch(args):
    """`flow watch`: the terminal watcher of a flow."""
    end_with(termwatch.Watcher(args.flow).run)

"""The process of the conductor of a flow: `AP flow conduct --flow <flow>`.

    due? ── yes: open the flow again (`flowreopen`) ── refused: exit (`idle`)
      │
      ▼
    idle? ── yes: exit (`idle`)
      │ no
      ▼
    process lock ── another conductor holds it: exit (`busy`); `--by requeue` waits for it
      │
      ▼
    conductor.Conductor.run ──► the lock is free ──► active flow, record not final? ── yes: again
                                                        │ no
                                                        ▼
                                                   the result

Note: a requeue can come while the old conductor ends. It does not get lost: the old process runs
again, or the process of the requeue runs after it.

Rules:
- A flow that is due (`flowreopen.due`) opens again first: a reopening that a kill stopped, or a
  queued story of an ended flow. A refusal keeps the open question of the epic step. A refusal for
  a merged final request also sets the record to `done` and removes the mark, so the watchdog starts
  no conductor again.
- One conductor for each flow: the process holds the lock `conductor.lock` while it runs.
- A pending or quiet flow, or a record that is `done` or `stopped`: it exits with no work.
- Only a start by a requeue waits for the lock (the default wait of `common.file_lock`). Each
  other start exits at once when a live conductor holds it.
- The start `--by end-pass` ends a flow whose conductor the watchdog gave up (`endpass`): each pass does
  the end only. When the refusal is gone, the same process goes on as the conductor. After a stop answer
  of the user, `begin` stops the flow: no `Conductor` runs, and the answer is `idle`.
- A start of the owner takes such a flow back first (`endpass.take_back`). So an end pass that is at work
  goes on as the conductor too, and this start exits (`busy`).
- A conductor that runs completes a `flow resume` that a kill stopped after it opened the flow: it
  continues the sessions of the mark `resuming` (`flowresume.finish`), then drops the mark
  (`flowresume.drop_mark`).

Layer: it imports `common`, `conductlaunch`, `conductor`, `conductrec`, `endpass`, `flowcmd`,
`flowreopen`, `flowresume`, `flows`, `jobs` and `simplestory`. Only `cli` imports it; `flowcmd`,
`endpass` and the watchdog start it through `conductlaunch`.
"""
import contextlib
import os
from pathlib import Path
import sys

from . import (
    common, conductlaunch, conductor, conductrec, endpass, flowcmd, flowreopen, flowresume, flows,
    jobs, simplestory)

LOCK = conductrec.PROCESS_LOCK  # held while the process runs


def idle_reason(flow, info):
    """Why the flow needs no conductor now, or None."""
    why = simplestory.idle_reason(info)
    if why:
        return why
    rec = conductrec.read(flow)
    if rec and rec['state'] in conductrec.FINAL:
        return f"the conductor record is {rec['state']}"
    return None


def open_again(flow):
    """Open the flow that is due: None, or why it stays closed."""
    why = flowreopen.blocker(flow)
    if why is None:
        flowcmd.cancel_epic_question(flow, conductrec.read(flow), 'the flow opens again')
        try:
            flowreopen.reopen(flow)
        except flows.FlowError as exc:  # a stop came between
            why = str(exc)
    elif why.endswith(flowreopen.MERGED):  # no later try can open it
        flowreopen.drop_mark(flow, why)
    return why


def conduct(flow, by='user'):
    """Run the conductor of the flow until it is done, stopped or quiet; its result."""
    info = flows.load_flow(flow)
    repo = (info or {}).get('repo')
    if repo and Path(repo).is_dir():
        os.chdir(repo)  # the repository config and the design session start here
    why = None
    if by not in conductlaunch.KEEPS:
        endpass.take_back(flow, info)
    if flowreopen.due(flow, info):
        why = open_again(flow)
        info = flows.load_flow(flow)
    why = why or idle_reason(flow, info)
    if why:
        conductrec.solve_restarts(flow)  # also after a kill at the end of a conductor
        return {'flow': flow, 'conductor': 'idle', 'reason': why}
    wait = None if by == conductlaunch.REQUEUE else 0  # None: the old process releases the lock
    while True:
        with contextlib.ExitStack() as stack:
            try:  # stale 0: the lock of a conductor that exited is taken over at once
                stack.enter_context(
                    common.file_lock(common.flow_dir(flow) / LOCK, wait=wait, stale=0))
            except common.LockTimeout:
                return {'flow': flow, 'conductor': 'busy',
                        'reason': 'another conductor runs this flow'}
            stopped = by == conductlaunch.END and endpass.begin(flow) == endpass.STOPPED
            if not stopped:
                flowresume.finish(flow)  # before the drop: it reads the mark
                flowresume.drop_mark(flow)
                result = conductor.Conductor(flow, by).run()
        if stopped:  # `begin` stopped the flow: no conductor runs
            endpass.settle_stopped(flow)
            return {'flow': flow, 'conductor': 'idle',
                    'reason': conductrec.read(flow)['stop_reason']}
        # the lock is free now: a requeue that came at the end found it held
        if idle_reason(flow, flows.load_flow(flow)) is not None:
            conductrec.solve_restarts(flow)
            return result
        wait = 0


def cmd_flow_conduct(args):
    if args.env_file:  # a service manager start: the clean environment, then a fresh process
        env = jobs.load_launch_env(args.env_file, args.launch_method, args.launch_label)
        if not common.WINDOWS:
            os.execve(sys.executable, [
                sys.executable, str(common.SCRIPT), 'flow', 'conduct', '--flow', args.flow,
                '--by', args.by, '--launch-method', args.launch_method,
                '--launch-label', args.launch_label], env)
        os.environ.update(env)
    try:
        result = conduct(args.flow, args.by)
    finally:
        jobs.release_job(args.launch_method, args.launch_label)
    common.emit(result)


def add_parsers(flow):
    """The sub-parser of `flow conduct`; flow: the `flow` sub-parsers."""
    s = flow.add_parser('conduct', help='the conductor of a flow, with no worker and no '
                                        'chat: a complex flow runs the design, the stories with '
                                        'their publish, CI wait and merge, and the epic pull '
                                        'request; a simple flow runs its one story')
    s.add_argument('--flow', required=True)
    s.add_argument('--by', default='user', choices=conductlaunch.BY, help='who started it')
    s.add_argument('--env-file', help='the clean environment of a service-manager start')
    s.add_argument('--launch-method', default='popen', help='how the launcher started this process')
    s.add_argument('--launch-label', default='', help='the job label in the service manager')
    s.set_defaults(fn=cmd_flow_conduct)

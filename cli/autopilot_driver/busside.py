"""The command `autopilot-bus` of a side task: it uses the bus folder itself.

    side/<id>/bin/autopilot-bus ─► AP _shim autopilot-bus-side <task folder> ─► main
                                                       │ the folder gives the state root,
                                                       ▼ the flow and the task
    read · say ────► busfacts.refresh ─► busagent.Agent <flow>/s<N> ─► the bus folder ─► print
    who · search ────────────────────► busagent.Agent <flow>/s<N> ─► the bus folder ─► print

Note: a side task has no supervisor, so it has no outbox. It uses the class of the agent of a run,
so the limits, the secret filter and the read mark are the same.

- The shim holds the task folder only. So the command finds the same state root from each folder and
  in a sandbox.
- The agent has the repository and the channel of the work of the task (`busfacts.side_place`).
- `read` and `say` first read the files of the task, so a new overlap message is in the same `read`.
- The read mark moves only after the print.
- A `say` that the system does not let write (a sandbox) gives the read-only text: `who`, `read` and
  search still work. Each other problem of the bus says that the chat is not available.
- The exit code is 2 for a wrong command line, else 0: no agent stops for the chat.

`main` also gives the command of the agent of a runner to `busshim.main`, so `control.cmd_shim` has
one call for both shims.

Layer: it imports `busagent`, `busfacts`, `busshim`, `common`, `flows`, `outbox` and `side`. Only
`control` imports it.
"""
import errno
import os
from pathlib import Path

from . import busagent, busfacts, busshim, common, flows, outbox, side

NAMES = (busshim.NAME, busshim.SIDE)  # the names that a shim gives to `_shim`
NOT_SAVED = ('The read mark is not saved, so `read` can show these messages again. '
             f'{busshim.GO_ON}')


def _task(folder):
    """(flow, task id) of the task folder `<state>/flows/<flow>/side/<id>`, with its state root set
    for this process. None for a folder that is no task of a flow."""
    if len(folder.parents) < 4 or folder.parent.name != side.FOLDER \
            or folder.parents[2].name != 'flows':
        return None
    os.environ['AUTOPILOT_STATE_DIR'] = str(folder.parents[3])
    flow, sid = folder.parents[1].name, folder.name
    if flows.load_flow(flow) is None or sid not in side.tasks_of(flow):
        return None
    return flow, sid


def _run(flow, sid, request):
    """Do one checked request of the task, and print the answer."""
    command = request['command']
    if command in (outbox.READ, outbox.SAY):
        busfacts.refresh(flow, sid)
    agent = busagent.Agent(flow, sid, *busfacts.side_place(flow, sid))
    if command == outbox.READ:
        answer, mark = agent.read()
        print(answer, flush=True)
        try:
            agent.save(mark)
        except OSError:
            print(NOT_SAVED)
    elif command == outbox.WHO:
        print(agent.who())
    elif command == outbox.SEARCH:
        print(agent.search(request['text'], request['everywhere']))
    else:
        print(agent.say(request['text'], request['to']))


def _refused_write(exc):
    """True when the system does not permit the write: a sandbox or a read-only file system."""
    return isinstance(exc, PermissionError) or getattr(exc, 'errno', None) == errno.EROFS


def _side_main(folder, args):
    """Run the command line args of a side task with the task folder; the exit code."""
    try:
        request = {'text': None, 'to': None, 'everywhere': False, **busshim.parse(args)}
        if len(outbox.request(**request)) > outbox.MAX_BYTES:  # the limit of an outbox entry
            raise busshim.Refused(f'The text is too long. {busshim.GO_ON}')
    except busshim.Refused as exc:
        print(exc)
        return 2
    try:
        found = _task(folder)
        if found:
            _run(*found, request)
        else:
            print(busshim.NO_CHAT)
    except (Exception, SystemExit) as exc:  # SystemExit: `common.die`
        say = request['command'] == outbox.SAY
        print(busshim.READ_ONLY if say and _refused_write(exc) else busshim.NO_CHAT)
    return 0


def main(name, folder, args):
    """Run the shim name of `NAMES`; the exit code. folder: the outbox folder of a run, or the
    folder of a side task."""
    if name == busshim.NAME:
        return busshim.main(folder, args)
    return _side_main(Path(folder), list(args))

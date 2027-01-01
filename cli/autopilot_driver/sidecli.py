"""The commands of the side work and their parsers: `side start`, `show`, `done`, `list` and
`clean`.

cli.build_parser calls add_parsers; only cli imports this module. Each command prints one JSON
line. Only `side show` prints text of the user (the result, checked and cut). The brief comes from
a file (`--brief-file`), never from the command line. A wrong call prints one JSON error line with
no part of the text, writes nothing and ends with exit code 1.

The chat calls `start` before it starts the subagent, and `done` after it relayed the result. No
command makes a network call or starts a program of the repository (only Git).
"""
from pathlib import Path

from . import busfacts, cleanup, flows, side
from .flows import FlowError


def add_parsers(sub):
    """Add the `side` group to the subcommands of the driver."""
    # a description and no help: a help line would change the top help (test_help_is_the_v1_help)
    group = sub.add_parser('side', description='side work of the user, done by a background '
                                               'subagent beside the flow: record it, show its '
                                               'result, close it, clean its worktree')
    cmds = group.add_subparsers(dest='side_cmd', required=True)
    s = cmds.add_parser('start', help='record a side task and make its work place')
    s.add_argument('--flow', required=True)
    s.add_argument('--brief-file', required=True, metavar='FILE',
                   help='the task for the subagent; no secret and no name of a secret key')
    s.add_argument('--host', required=True, choices=side.HOSTS,
                   help='the host of the subagent')
    s.add_argument('--worktree', action='store_true',
                   help='work in a new worktree on a new branch (default: no work place)')
    s.add_argument('--repo', metavar='PATH',
                   help='with --worktree: the repository of the worktree (default: the flow)')
    s.add_argument('--base', metavar='REF',
                   help='with --worktree: the branch or commit to start from (default: the base '
                        'branch of the flow, or HEAD of --repo)')
    s.add_argument('--dir', metavar='PATH',
                   help='work in this existing folder; the driver never removes it')
    s.set_defaults(fn=cmd_side_start)
    s = cmds.add_parser('show', help='print the result of a task, checked and cut')
    s.add_argument('--flow', required=True)
    s.add_argument('--id', required=True, metavar='S', help='the task id s<N>')
    s.set_defaults(fn=cmd_side_show)
    s = cmds.add_parser('done', help='close a task after its result went to the user')
    s.add_argument('--flow', required=True)
    s.add_argument('--id', required=True, metavar='S', help='the task id s<N>')
    s.add_argument('--result-file', metavar='FILE',
                   help='the final message of a subagent that could not write the result file')
    s.set_defaults(fn=cmd_side_done)
    s = cmds.add_parser('list', help='the tasks of a flow and their states, with no text')
    s.add_argument('--flow', required=True)
    s.set_defaults(fn=cmd_side_list)
    s = cmds.add_parser('clean', help='remove the worktree and branches of a done task when '
                                      'its work is merged')
    s.add_argument('--flow', required=True)
    s.add_argument('--id', required=True, metavar='S', help='the task id s<N>')
    s.set_defaults(fn=cmd_side_clean)


def read_brief(path):
    """The text of --brief-file. A FlowError for a file that cannot be read, is too large or is no
    UTF-8: nothing is recorded then."""
    try:
        with open(Path(path), 'rb') as fh:
            raw = fh.read(side.READ_BYTES + 1)
    except OSError as exc:
        raise FlowError(f'cannot read --brief-file {path}: {exc.strerror or exc}') from exc
    if len(raw) > side.READ_BYTES:
        raise FlowError(f'--brief-file is over {side.READ_BYTES} bytes: give a shorter brief')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError:
        raise FlowError('--brief-file is not valid UTF-8: give plain text') from None


def start_task(args):
    return side.start(args.flow, read_brief(args.brief_file), args.host, worktree=args.worktree,
                      repo=args.repo, base=args.base, dir_=args.dir)


def list_tasks(flow):
    return {'flow': flow, 'tasks': side.list_tasks(flow)}


def close_task(flow, sid, result_file):
    """`side done`. The driver reads the files of the live task first, so an overlap message comes
    before the end fact, which `cli.main` posts after the command."""
    busfacts.refresh(flow, sid)
    return side.done(flow, sid, result_file)


def cmd_side_start(args):
    flows.run_flow_command(start_task, args)


def cmd_side_show(args):
    flows.run_flow_command(side.show, args.flow, args.id)


def cmd_side_done(args):
    flows.run_flow_command(close_task, args.flow, args.id, args.result_file)


def cmd_side_list(args):
    flows.run_flow_command(list_tasks, args.flow)


def cmd_side_clean(args):
    flows.run_flow_command(cleanup.clean_side, args.flow, args.id)

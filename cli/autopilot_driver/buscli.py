"""The command `bus` of the owner: read the message bus, follow it, search it and post in it.

    bus [filters] [--follow] ─► catch up ─► the log ─► filters ─► one framed block, one line each
    bus who ──────────────────► endpass.look, catch up ─► live board + flow records ─► the live stories
    bus say [--to ADDRESS] ───► a person? ─► check the address ─► busstore.post ─► one JSON line

Note: the bus is a view of the flow records, so each read first posts the facts that a kill lost
(`busfacts.sync` for each flow of a live record). It changes no record of a flow. `who` and
`say --to` show a flow, so they first start the end pass that a lost conductor left (`endpass.look`).

- The frame, the line of a message, the live stories and the check of an address are in `busview`: an
  agent has the same ones. A message is untrusted text, so each value there is safe on one line.
- `say` posts as the owner. So it refuses in the environment of an agent (`hostenv.AGENT_ENV`), and
  when its input or its output is no terminal: a tool of an agent has none by default. An agent posts
  with `autopilot-bus`. No variable and no option skips the check.
- `say` posts to the channel of the current repository. `say --to` posts to the channel of the
  address (`busfacts.target_channel`), so it works in each folder.
- A problem of the bus and a refused secret end the command with one `error` line. It holds the
  class of the secret only.

Layer: it imports `busfacts`, `busstore`, `busview`, `common`, `endpass`, `flows`, `hostenv` and
`termtext`. Only `cli` imports it.
"""
import argparse
import contextlib
import os
import sys
import time

from . import busfacts, busstore, busview, common, endpass, flows, hostenv
from .busview import OWNER, SHOWN
from .termtext import plain

FOLLOW_S = 1  # between two looks of --follow


def _limit(text):
    if not (text.isascii() and text.isdigit()):
        raise argparse.ArgumentTypeError(f'{text!r} is not a number from 0')
    return int(text)


def add_parser(sub):
    """Add the command `bus` to the subcommands of the driver."""
    # a description and no help: a help line would change the top help
    s = sub.add_parser('bus', description='the message bus of all autopilot flows of this computer: '
                                          'print its last messages, the oldest first')
    s.add_argument('--here', action='store_true', help='only the messages of this repository')
    s.add_argument('--flow', metavar='ID', help='only the messages of this flow and to it')
    s.add_argument('--from', dest='sender', metavar='ADDRESS',
                   help=f'only the messages of this author: {OWNER}, or <flow>/<story>')
    s.add_argument('--kind', choices=busstore.KINDS, help='only the messages of this kind')
    s.add_argument('--search', metavar='TEXT',
                   help='only the messages with this part of the text, the branch, the request, the '
                        'commit or a file name; upper and lower case are the same')
    s.add_argument('--limit', type=_limit, default=SHOWN, metavar='N',
                   help=f'print the last N messages (default: {SHOWN}; 0: all of them)')
    s.add_argument('--follow', action='store_true',
                   help='then print each new message, until Ctrl+C')
    s.set_defaults(fn=cmd_bus)
    cmds = s.add_subparsers(dest='bus_cmd', metavar='{who,say}')
    s = cmds.add_parser('who', description='print each live story with its stage, its branch and '
                                           'its changed files')
    # no default here: it would replace the value of `bus --here who`
    s.add_argument('--here', action='store_true', default=argparse.SUPPRESS,
                   help='only the stories of this repository')
    s.set_defaults(fn=cmd_who)
    s = cmds.add_parser('say', description='post a message as the owner, from a terminal, to the '
                                           'channel of this repository or to one address')
    s.add_argument('--to', metavar='ADDRESS',
                   help='<flow>/<part>: a story id, simple, design, epic, flow or a side task s<N>')
    s.add_argument('text', nargs='?', metavar='TEXT',
                   help='one text in quotes; write -- before a text that starts with -')
    s.set_defaults(fn=cmd_say)


def _checked(fn, *args):
    """The result of fn. A wrong call or a problem of the bus ends the command with one JSON error
    line."""
    try:
        return fn(*args)
    except (flows.FlowError, busstore.SecretRefused) as exc:
        common.die(str(exc))
    except OSError as exc:  # also common.LockTimeout
        common.die(f'the message bus has a problem: {exc}')


def _here():
    """The channel of the current repository."""
    git_dir = common.git_common_dir()
    if git_dir is None:
        raise flows.FlowError('the current folder is not in a Git repository, so it has no channel')
    return str(git_dir)


def _frame(title, lines):
    print('\n'.join(busview.framed(title, lines)), flush=True)


# the messages ------------------------------------------------------------------------------------

def _filter(args):
    """The test of a message for the filters of the command."""
    channel = _here() if args.here else None
    flow = f'{args.flow}/'

    def fits(message):
        return (channel in (None, message['channel'])
                and args.sender in (None, message['author'])
                and args.kind in (None, message['kind'])
                and (not args.flow or message['author'].startswith(flow)
                     or str(message.get('to')).startswith(flow))
                and busview.matches(message, args.search or ''))
    return fits


def _catch_up():
    """Post each fact that a kill lost, such as the end of a story whose conductor is gone."""
    for flow in dict.fromkeys(record['flow'] for record in busstore.live()):
        busfacts.sync(flow)


def cmd_bus(args):
    """Print the last messages of the filters; with --follow then each new one, until Ctrl+C."""
    def show(messages):
        _frame('messages', [busview.line(message, args.search or '') for message in messages])

    with contextlib.suppress(KeyboardInterrupt):
        fits = _checked(_filter, args)
        _checked(_catch_up)
        read = busstore.Tail().read if args.follow else lambda: busstore.read()[0]
        found = [message for message in _checked(read) if fits(message)]
        if found:
            show(found[-args.limit:])  # 0: all of them
        else:
            print('No message found.', flush=True)
        while args.follow:
            time.sleep(FOLLOW_S)
            found = [message for message in _checked(read) if fits(message)]
            if found:
                show(found)


# the live stories --------------------------------------------------------------------------------

def _live_blocks(channel):
    """The text of each live story, of one channel or of all of them (None)."""
    for flow in dict.fromkeys(record['flow'] for record in busview.live_records(channel)):
        endpass.look(flow)  # before each read of the flow: this look can end it
        busfacts.sync(flow)  # it writes new live records and removes the ended ones
    return busview.stories(channel)


def cmd_who(args):
    blocks = _checked(lambda: _live_blocks(_here() if args.here else None))
    if blocks:
        _frame('live stories', ['\n\n'.join(blocks)])
    else:
        print('No story is live.')


# the posts ---------------------------------------------------------------------------------------

def _target(address):
    """`busview.target`, after the end pass of a lost conductor: the reply says if the story ended."""
    endpass.look(address.partition('/')[0])
    return busview.target(address)


def at_terminal():
    """True when the input and the output of the command are a terminal, so a person can be there."""
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout))


def _refuse_agent():
    """Raise when an agent can be the one that posts: each reader takes the author as the owner."""
    if hostenv.AGENT_ENV in os.environ:
        raise flows.FlowError('only the owner posts with this command: an agent posts with '
                              '`autopilot-bus say`')
    if not at_terminal():
        hint = '. A window of Git Bash can have none: use cmd, PowerShell or Windows Terminal' \
            if common.WINDOWS else ''
        raise flows.FlowError('only the owner posts with this command, so its input and its output '
                              f'must be a terminal{hint}')


def _say(texts, to):
    """Post the one text of the owner. The result names the end of a story that reads it too late."""
    _refuse_agent()
    if len(texts) != 1:
        raise flows.FlowError('give the message as one text in quotes')
    text, = texts
    if not text.strip():
        raise flows.FlowError('the message has no text')
    repo, ended = common.git_root(), None
    if found := busstore.secret_class(text, repo):  # `post` knows the secrets of one repository
        raise busstore.SecretRefused(found)
    message = {'author': OWNER, 'text': text}
    if to is None:
        message.update(channel=_here(), kind=busstore.MESSAGE)
    else:
        info, part = _target(to)
        busview.refuse_secrets(info, text)
        ended, repo = busfacts.ending(info['flow'], part), info.get('repo')
        message.update(channel=busfacts.target_channel(info, part), kind=busstore.DIRECT, to=to)
    out = {'message': busstore.post(message, repo=repo)['id'], 'to': to}
    if ended:
        out['ended'] = {name: value and plain(value) for name, value in ended.items()}
        out['note'] = 'the story ended, so no agent of it reads the message'
    return out


def cmd_say(args):
    # `cli.main` cuts the arguments after `--`
    common.emit(_checked(_say, [*filter(None, [args.text]), *args.cli_args], args.to))

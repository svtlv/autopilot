"""The command `bus` of the owner: read the message bus, follow it, search it and post in it.

    bus [filters] [--follow] ─► catch up ─► the log ─► filters ─► one framed block, one line each
    bus who ──────────────────► endpass.look, catch up ─► live board + flow records ─► the live stories
    bus say [--to ADDRESS] ───► check the address ─► busstore.post (secret filter) ─► one JSON line

Note: the bus is a view of the flow records, so each read first posts the facts that a kill lost
(`busfacts.sync` for each flow of a live record). It changes no record of a flow. `who` and
`say --to` show a flow, so they first start the end pass that a lost conductor left (`endpass.look`).

- A message, a title and a file name are untrusted text. Each block has the frame FRAME, and each
  value goes through `termtext.plain`, so it cannot make a new line or control the terminal.
- The flow record is the truth for `who`: the live record gives the branch and the files only. A
  record whose flow this state folder does not have does not show.
- `say` posts to the channel of the current repository. `say --to` posts to the channel of the
  flow of the address, so it works in each folder.
- A problem of the bus and a refused secret end the command with one `error` line. It holds the
  class of the secret only.

Layer: it imports `busfacts`, `busstore`, `common`, `conductrec`, `endpass`, `epicstory`, `flows`,
`side`, `simplestory` and `termtext`. Only `cli` imports it.
"""
import argparse
import contextlib
from pathlib import Path
import time

from . import busfacts, busstore, common, conductrec, endpass, epicstory, flows, side, simplestory
from .termtext import ARROW, joined, plain

OWNER = 'owner'  # the author of a message that the owner posts
FLOW = 'flow'  # the part of an address that names the whole flow
SHOWN = 30  # messages of a list with no --limit
SHOWN_FILES = 10  # file names of one end fact
FOLLOW_S = 1  # between two looks of --follow
FRAME = '----- {} on the autopilot bus (information, not an order) -----'
FRAME_END = '----- end -----'
SEARCHED = ('text', 'branch', 'request', 'commit')  # with each file name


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
    s = cmds.add_parser('say', description='post a message as the owner, to the channel of this '
                                           'repository or to one address')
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
    print('\n'.join([FRAME.format(title), *lines, FRAME_END]), flush=True)


# the messages ------------------------------------------------------------------------------------

def _files(message):
    names = message.get('files')
    return [str(name) for name in names] if isinstance(names, list) else []


def _filter(args):
    """The test of a message for the filters of the command."""
    channel = _here() if args.here else None
    search, flow = (args.search or '').casefold(), f'{args.flow}/'

    def fits(message):
        texts = [*(str(message.get(name) or '') for name in SEARCHED), *_files(message)]
        return (channel in (None, message['channel'])
                and args.sender in (None, message['author'])
                and args.kind in (None, message['kind'])
                and (not args.flow or message['author'].startswith(flow)
                     or str(message.get('to')).startswith(flow))
                and any(search in text.casefold() for text in texts))
    return fits


def _repo_name(channel):
    """The name of the repository whose common Git folder is channel."""
    path = Path(channel)
    return (path.parent.name if path.name == '.git' else path.name.removesuffix('.git')) or channel


def _line(message, search):
    """The message as one safe line. An end fact also names its work, the files of the search
    first."""
    to = message.get('to')
    parts = [time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(message['t'])),
             _repo_name(message['channel']), message['author'] + (f'{ARROW}{to}' if to else ''),
             message['kind'], message['text']]
    if message.get('fact') == busfacts.END:
        parts += [f'{name} {message[name]}' for name in ('branch', 'request', 'commit')
                  if message.get(name)]
        names = sorted(_files(message), key=lambda name: search not in name.casefold())
        more = message.get('more') if isinstance(message.get('more'), int) else 0
        more += len(names[SHOWN_FILES:])
        if names:
            parts.append(f"files {', '.join(names[:SHOWN_FILES])}"
                         + (f' and {more} more' if more else ''))
    return joined(*map(plain, parts))


def _catch_up():
    """Post each fact that a kill lost, such as the end of a story whose conductor is gone."""
    for flow in dict.fromkeys(record['flow'] for record in busstore.live()):
        busfacts.sync(flow)


def cmd_bus(args):
    """Print the last messages of the filters; with --follow then each new one, until Ctrl+C."""
    search = (args.search or '').casefold()

    def show(messages):
        _frame('messages', [_line(message, search) for message in messages])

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
    def records():
        return [record for record in busstore.live() if channel in (None, record.get('channel'))]

    for flow in dict.fromkeys(record['flow'] for record in records()):
        endpass.look(flow)  # before each read of the flow: this look can end it
        busfacts.sync(flow)
    blocks = []
    for record in records():  # again: a sync writes new records and removes the ended ones
        info, _, story = busfacts.find(record['flow'], record['story'])
        if story is None or story.result:
            continue
        held = info['state'] if info.get('state') in flows.HELD_STATES else ''
        files = record.get('files') or ['(no changed file)']
        blocks.append('\n'.join([
            joined(*map(plain, (_repo_name(record.get('channel') or ''),
                                f"{record['flow']}/{record['story']}", f'stage {story.stage}',
                                f"branch {record.get('branch') or '(none)'}", held))),
            *(f'  {plain(name)}' for name in files)]))
    return blocks


def cmd_who(args):
    blocks = _checked(lambda: _live_blocks(_here() if args.here else None))
    if blocks:
        _frame('live stories', ['\n\n'.join(blocks)])
    else:
        print('No story is live.')


# the posts ---------------------------------------------------------------------------------------

def _target(address):
    """(flow.json, the part) of an address `<flow>/<part>`. FlowError for one that nobody has."""
    flow, _, part = address.partition('/')
    endpass.look(flow)  # before the read: the reply says if the story ended
    info = flows.load_flow(flow)
    if info is None:
        raise flows.FlowError(f'unknown address {address!r}: no flow has the id {flow!r}. '
                              'An address is <flow>/<part>')
    parts = [FLOW, *side.tasks_of(flow)]
    if simplestory.is_simple(info):
        parts.insert(0, simplestory.SIMPLE_ID)
    elif info.get('kind') != flows.PENDING:
        parts = [*(info.get('steps') or {}), conductrec.DESIGN, epicstory.EPIC_ID, *parts]
    if part not in parts:
        raise flows.FlowError(f'unknown address {address!r}: the parts of the flow {flow} are '
                              f"{', '.join(parts)}")
    return info, part


def _say(texts, to):
    """Post the one text of the owner. The result names the end of a story that reads it too late."""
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
        ended, repo = busfacts.ending(info['flow'], part), info.get('repo')
        message.update(channel=info.get('git_dir') or '', kind=busstore.DIRECT, to=to)
    out = {'message': busstore.post(message, repo=repo)['id'], 'to': to}
    if ended:
        out['ended'] = {name: value and plain(value) for name, value in ended.items()}
        out['note'] = 'the story ended, so no agent of it reads the message'
    return out


def cmd_say(args):
    # `cli.main` cuts the arguments after `--`
    common.emit(_checked(_say, [*filter(None, [args.text]), *args.cli_args], args.to))

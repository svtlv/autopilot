"""The overlap messages of the message bus: two live stories that change the same file learn it.

    the changed files of two stories ─► counted ─► tell ─► a common file that the pair does not know?
                                                    │ yes, and no message in the last QUIET_S
                                                    ▼
      busstore.post: one message to each story ─► crash point `bus.overlap` ─► the mark in overlap.json

Note: the caller reads the files and says which stories are live. This module compares two of them,
and it posts only what the two stories do not know. The key of a post comes from the starts of the
stories, the message number and the new files. So a kill before the mark posts nothing again, and a
file that came in after the kill still gets its message.

Rules:
- The first story of a message is the one that got a common file first. With equal times, it is the
  one that started first, then the one with the smaller address. The mark keeps this answer: it is the
  same in each later message of the pair.
- A pair gets one message to each story. A new common file gives one more, QUIET_S or more after the
  last one. A file that came in this time waits for the next call after it.
- A story that starts again is a new story: its pairs start again.
- A plan file does not count (`counted`), and the caller gives no file of a runner folder.
- A file name with a secret is `[hidden]` in the message and in the mark. Two of them count as one
  file, because the live board has only the hidden name.

`overlap.json` holds {the two addresses, in order: mark}. A mark has:

    starts  the start times of the two stories     files   the common files that they know
    first   the address of the first story         number  the number of messages to each one
    t       the time of the last message

Layer: it imports `busstore` and `common`. `busfacts` imports it. A fault of the bus is an OSError: a
caller in a flow goes on.
"""
import hashlib

from . import busstore, common

DRIVER = 'driver'  # the author
QUIET_S = 3600  # between two messages to one pair
SHOWN_FILES = 10  # the file names in the text
NEW_MARK = {'starts': None, 'first': None, 't': 0, 'files': [], 'number': 0}


def counted(names, plans):
    """The files that count for an overlap: names ({name: first-seen time}) without the ones below the
    plans folder (its path in the repository)."""
    return {name: seen for name, seen in names.items() if not name.startswith(f'{plans}/')}


def _seen(side, repo):
    """{name as the bus stores it: first-seen time} of the files of one side."""
    out = {}
    for name, seen in zip(busstore.safe_names(side['files'], repo), side['files'].values()):
        out[name] = min(seen, out.get(name, seen))
    return out


def _text(first, second, names):
    shown, more = ', '.join(names[:SHOWN_FILES]), len(names[SHOWN_FILES:])
    return (f"{first} and {second} change the same file{'s' if names[1:] else ''}: {shown}"
            f"{f' and {more} more' if more else ''}. {first} was first")


def tell(mine, theirs, channel, repo):
    """Post one overlap message to each of two live stories when they have a common file that they do
    not know. Each side is {address, started, files}, with files as {name: first-seen time}. channel:
    the one of both stories; repo: their repository, whose config also names secrets."""
    sides = sorted((mine, theirs), key=lambda side: side['address'])
    seen = [_seen(side, repo) for side in sides]
    common_files = [name for name in seen[0] if name in seen[1]]
    if not common_files:
        return
    addresses, starts = [side['address'] for side in sides], [side['started'] for side in sides]
    pair = ' '.join(addresses)
    with busstore.pair_marks() as marks:
        t, mark = common.now(), marks.get(pair)  # with the lock held: another process can wait here
        if not isinstance(mark, dict) or mark.get('starts') != starts:
            mark = {**NEW_MARK, 'starts': starts}
        known = set(mark['files'])
        new = [name for name in common_files if name not in known]
        if not new or (mark['number'] and 0 <= t - mark['t'] < QUIET_S):
            return
        number = mark['number'] + 1
        earliest = [min(files[name] for name in common_files) for files in seen]
        first = mark['first'] or min(zip(earliest, starts, addresses))[-1]
        second = next(address for address in addresses if address != first)
        names = new + [name for name in common_files if name in known]
        told = hashlib.sha256('\0'.join(sorted(new)).encode('utf-8')).hexdigest()[:16]
        key = ' '.join(map(str, [pair, *starts, number, told]))
        for to in addresses:
            busstore.post({
                'channel': channel, 'author': DRIVER, 'kind': busstore.OVERLAP, 'to': to,
                'text': _text(first, second, names), 'files': names[:busstore.MAX_FILES],
                'more': len(names[busstore.MAX_FILES:]),
            }, key=f'{busstore.OVERLAP}/{to}/{key}', repo=repo)
        common.crash_point('bus.overlap')
        alive = {f"{live['flow']}/{live['story']}" for live in busstore.live()}
        for old in [old for old in marks if not alive.issuperset(old.split())]:
            del marks[old]
        marks[pair] = {'starts': starts, 'first': first, 't': t,
                       'files': [*mark['files'], *new], 'number': number}

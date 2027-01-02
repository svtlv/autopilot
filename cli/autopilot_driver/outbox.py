"""The outbox of a run: the one place where an agent of the run and its supervisor exchange files.

    outbox/req/ID.json ───► requests ───► (id, request) ───► the supervisor posts or reads
    outbox/ans/ID.json ◄─── answer ◄───── the text for the agent; the request goes first
    outbox/who.txt, read.txt, new ◄────── write: the digest, and the messages for the hook

Note: the agent controls the outbox, so each entry in it is untrusted. The bus folder is in no file of
the outbox. `busshim` is the side of the agent.

- `requests` reads a regular file only, and `MAX_BYTES` of it at most. A link, a FIFO, a folder, a
  larger file, another name and a text that is no request give no message and one line of `note`.
- One pass takes `MAX_ENTRIES` entries, the oldest first, and it removes the other ones with no read. A
  name that starts with `.` is a file that a command writes now: it stays.
- A request stays until `answer`, so a caller can stop in the middle of a pass and go on later.
- A new file gets another name first, with an exclusive create, and then it replaces the target. So
  the driver never writes through a link. A removal takes the entry, never the target of a link.
- POSIX: the descriptor of the outbox stays open from the start (`close` ends it), and each folder in it
  is opened from there with no link follow. So a swap of a folder has no effect outside the outbox.
- Windows has no such call. The driver checks each folder before the use, and a swap between the check
  and the use is a known limit.
- A line of `note` holds no name and no text of the agent: it can be a secret.

An unusable folder or a full disk is an OSError. The bus is help only: the caller goes on without it.

Layer: it imports `common`, `decidejob` and `gitpath`. `busshim`, `busside` and the supervisor
import it.
"""
import contextlib
import json
import os
import re
import secrets
import stat
import time

from . import common, decidejob, gitpath

FOLDER = 'outbox'  # in the temporary folder of a run
REQUESTS, ANSWERS = 'req', 'ans'
WHO_TEXT, READ_TEXT, NEW = 'who.txt', 'read.txt', 'new'
MAX_BYTES = 8192  # of one request
MAX_ENTRIES = 50  # of one pass
REPLACE_TRIES = 10  # Windows: a reader or a virus scanner can hold the target for a moment
COMMANDS = WHO, READ, SEARCH, SAY = 'who', 'read', 'search', 'say'
OPEN_FOLDER = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
NEW_FILE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) \
    | getattr(os, 'O_BINARY', 0)
REQUEST_RE = re.compile(r'([0-9]{13}-[0-9a-f]{8})\.json')


class Refused(ValueError):
    """An entry that is no request. The text is fixed: it holds nothing of the entry."""


def new_id():
    """The id of a new request. The ids of one computer sort by time."""
    return f'{time.time_ns() // 1_000_000:013d}-{secrets.token_hex(4)}'


def request(command, text=None, to=None, everywhere=False):
    """The bytes of the file of a request."""
    return json.dumps({'command': command, 'text': text, 'to': to, 'all': everywhere}).encode()


def _parsed(raw):
    """The request in the bytes of a file, or Refused."""
    if len(raw) > MAX_BYTES:
        raise Refused(f'it is larger than {MAX_BYTES} bytes')
    try:
        found = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        raise Refused('it is no JSON text') from None
    if not isinstance(found, dict) or set(found) != {'command', 'text', 'to', 'all'}:
        raise Refused('it is no request')
    command, text, to = found['command'], found['text'], found['to']
    if (command not in COMMANDS or not isinstance(found['all'], bool)
            or not isinstance(text, str if command in (SEARCH, SAY) else type(None))
            or not isinstance(to, (str, type(None)))):
        raise Refused('it is no request')
    return found


class _Folder:
    """One open folder of the outbox. fd: its descriptor, and each name is relative to it. None on
    Windows: there, the path (checked before) names the folder."""

    def __init__(self, path, fd):
        self.path, self.fd = path, fd

    def at(self, name):
        return name if self.fd is not None else os.path.join(self.path, name)

    def names(self):
        return os.listdir(self.path if self.fd is None else self.fd)

    def has(self, name):
        try:
            os.lstat(self.at(name), dir_fd=self.fd)
        except FileNotFoundError:
            return False
        return True

    def read(self, name):
        return decidejob.read_plain(self.at(name), MAX_BYTES, self.fd)

    def remove(self, name):
        """Remove the entry itself. OSError for a folder that is not empty."""
        entry = self.at(name)
        folder = stat.S_ISDIR(os.lstat(entry, dir_fd=self.fd).st_mode)
        (os.rmdir if folder else os.unlink)(entry, dir_fd=self.fd)

    def write(self, name, text):
        """Replace name with a new file that holds text."""
        temp = self.at(f'.{secrets.token_hex(8)}.tmp')
        try:
            with os.fdopen(os.open(temp, NEW_FILE, 0o600, dir_fd=self.fd), 'wb') as fh:
                fh.write(text.encode('utf-8', 'replace'))
            self._replace(temp, self.at(name))
        except OSError:  # a full disk, or a target that is a folder
            with contextlib.suppress(OSError):
                os.unlink(temp, dir_fd=self.fd)
            raise

    def _replace(self, temp, target):
        for left in reversed(range(REPLACE_TRIES)):
            try:
                return os.replace(temp, target, src_dir_fd=self.fd, dst_dir_fd=self.fd)
            except PermissionError:
                if not common.WINDOWS or not left:
                    raise
                time.sleep(0.02)


class Outbox:
    """The side of the supervisor. path: the folder of the outbox; note(line): one line for the
    supervisor log."""

    def __init__(self, path, note):
        self.path, self.note = str(path), note
        self.fd = None  # POSIX: the open outbox folder
        self.left = set()  # entries of `req` that nobody can remove, such as a folder with files
        with contextlib.suppress(FileExistsError):
            os.mkdir(self.path, 0o700)
        if not common.WINDOWS:
            self.fd = os.open(self.path, OPEN_FOLDER)
        try:
            with self._opened() as folder:
                for name in (REQUESTS, ANSWERS):
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(folder.at(name), 0o700, dir_fd=folder.fd)
        except OSError:
            self.close()
            raise

    def close(self):
        """Let the outbox folder go. No other call comes after it."""
        fd, self.fd = self.fd, None
        if fd is not None:
            os.close(fd)

    @contextlib.contextmanager
    def _opened(self, name=''):
        """The _Folder name of the outbox; name '': the outbox itself. OSError for a link, a junction
        and each other thing that is no folder."""
        if common.WINDOWS:
            place = os.path.join(self.path, name) if name else self.path
            for folder in (self.path, place):
                if not gitpath.real_folder(folder):
                    raise NotADirectoryError('a folder of the outbox is a link or no folder')
            yield _Folder(place, None)
            return
        fd = os.open(name or '.', OPEN_FOLDER, dir_fd=self.fd)
        try:
            yield _Folder(self.path, fd)
        finally:
            os.close(fd)

    def _drop(self, folder, name):
        """Remove an entry of `req`. One that stays counts as gone for each later pass."""
        try:
            folder.remove(name)
        except FileNotFoundError:
            pass
        except OSError:
            self.left.add(name)

    def requests(self):
        """[(id, request)] of one pass, the oldest first. Each request has the keys `command`, `text`,
        `to` and `all`. The caller calls `answer` for each one that it took."""
        found = []
        with self._opened(REQUESTS) as folder:
            names = sorted(name for name in folder.names()
                           if not name.startswith('.') and name not in self.left)
            for name in names[:MAX_ENTRIES]:
                try:
                    match = REQUEST_RE.fullmatch(name)
                    if not match:
                        raise Refused('its name is no name of a request')
                    found.append((match[1], _parsed(folder.read(name))))
                except FileNotFoundError:  # the command took its request back
                    continue
                except (OSError, Refused) as exc:
                    self.note(f'outbox: removed an entry: {getattr(exc, "strerror", None) or exc}')
                    self._drop(folder, name)
            more = names[MAX_ENTRIES:]
            if more:
                self.note(f'outbox: one pass takes {MAX_ENTRIES} entries: removed {len(more)} more '
                          'with no read')
            for name in more:
                self._drop(folder, name)
        return found

    def answer(self, rid, text):
        """Remove the request rid, then write its answer. In this order, an answer that cannot be
        written brings no request a second time."""
        with self._opened(REQUESTS) as folder:
            self._drop(folder, f'{rid}.json')
        with self._opened(ANSWERS) as folder:
            folder.write(f'{rid}.json', json.dumps({'text': text}))

    def has_answer(self, rid):
        """True while no command took the answer of the request rid."""
        with self._opened(ANSWERS) as folder:
            return folder.has(f'{rid}.json')

    def write(self, name, text):
        """Replace the file name of the outbox: WHO_TEXT, READ_TEXT or NEW."""
        with self._opened() as folder:
            folder.write(name, text)

    def has(self, name):
        with self._opened() as folder:
            return folder.has(name)

    def remove(self, name):
        """Remove the file name of the outbox. False when it is gone: then somebody else took it."""
        with self._opened() as folder:
            try:
                folder.remove(name)
            except FileNotFoundError:
                return False
        return True

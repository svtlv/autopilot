"""The store of the message bus: one log for all autopilot runs of this computer, and a live board.

    post ───────► secret filter ─► bus.lock ─► YYYY-MM.jsonl               one line, never changed
    write_live ─► secret filter ─────────────► live/<flow>.<story>.json   replaced at each change
    read, live, health ◄────────────────────── the same files, with no lock
    pair_marks ─► overlap.lock ──────────────► overlap.json             what `busoverlap` told

Note: only this module writes the bus folder. A log line stays for ever: the driver deletes, rotates
and repairs no message. A live record goes when its story ends.

- The folder is `bus/` of the state root, or `dir` of `[bus]` in the config of the user. A repository
  config cannot move the bus. A value that is no absolute path counts as not set, and `health` says so.
- Only the user can read the files: the driver makes its folders with mode 0700 and each file with
  mode 0600, also in a folder that other users can read.
- `post` adds one message (`FIELDS`; a kind of the driver also has the fields of `DRIVER_FIELDS`). A
  `key` that the log holds already posts nothing, so a caller can post again after a kill. A `check`
  can refuse a post: it runs under the lock, so two posts at the same time cannot both pass one limit.
- `secret_class` is the filter. It refuses a message (`SecretRefused`, with the class of the secret
  only). In a fact, in an overlap message and in a live record, it writes `[hidden]` for the field or
  the file name. A text that names files takes them from `safe_names`: else one secret name hides all
  of the text.
- `read` skips a damaged line and counts it. A writer that was killed leaves such a line: the next
  post ends it and keeps it.
- `Tail` gives the new messages at each call. It reads full lines only: a writer can be in the middle
  of the last one.
- A write problem is an OSError (also `common.LockTimeout`). The bus is help only: a caller in a flow
  goes on without it.
"""
import contextlib
import json
import os
import re
import secrets
import stat
import time
from pathlib import Path

from . import common, configfile, decidejob, ini

SECTION, DIR_KEY = 'bus', 'dir'  # `[bus] dir` of the user config
LIVE = 'live'
LOCK = 'bus.lock'
OVERLAPS, OVERLAP_LOCK = 'overlap.json', 'overlap.lock'
LOCK_WAIT_S = 5  # a step of a flow never waits long for the bus
MONTH_RE = re.compile(r'[0-9]{4}-[0-9]{2}\.jsonl')
# the kinds of a message: to a channel, to one address (`to`), of the driver about a story, and of the
# driver to a story that changes the same file as another one
KINDS = MESSAGE, DIRECT, FACT, OVERLAP = 'message', 'direct', 'fact', 'overlap'
FIELDS = ('channel', 'author', 'kind', 'to', 'text')
FACT_FIELDS = ('fact', 'flow', 'story', 'stage', 'result', 'branch', 'request', 'commit', 'files',
               'more')
# the more fields of a kind that only the driver posts. A secret in it is hidden, not refused
DRIVER_FIELDS = {FACT: FACT_FIELDS, OVERLAP: ('files', 'more')}
MAX_FILES = 500  # the file names of one message; its field `more` counts the other ones
# the fields whose text comes from Git, a host or a person. The other ones are ids and fixed words of
# the driver, and `channel` is the path that names the repository: a hidden one would lose the message
FREE_FIELDS = ('text', 'branch', 'request', 'commit')
NEEDED = ('id', 'channel', 'author', 'kind', 'text')  # each reader uses them: always a text
HIDDEN = '[hidden]'


class SecretRefused(ValueError):
    """A message with a secret. The error names its fixed class; no text of the message is in it."""

    def __init__(self, found):
        super().__init__(f'the text holds a secret ({found})')


def _place():
    """(the bus folder, what is wrong with `[bus] dir` or None)."""
    config = ini.global_autopilot_config()
    try:
        value = ini.merged([config], ini.read_lines).get(SECTION, {}).get(DIR_KEY)
        value = ini.unquote(value or '').strip()
        path = Path(value).expanduser()
    except (OSError, ValueError):
        return common.state_root() / 'bus', f'{config} cannot be read, so its [bus] dir is not used'
    except RuntimeError:  # `~name` of a user that this computer does not have
        path = Path()
    if path.is_absolute():
        return path, None
    problem = f'[bus] dir in {config} is not an absolute path, so it is not used' if value else None
    return common.state_root() / 'bus', problem


def folder():
    """The bus folder. It can be missing: the first post makes it."""
    return _place()[0]


def _make_folder():
    path = folder()
    for place in (path, path / LIVE):
        configfile.make_private_folder(place)
    return path


def _private(path, flags):
    """An opener: only the user can read the new file, from its first byte."""
    return os.open(path, flags, 0o600)


def _month_names(t):
    """The names of the month file of the time t and of the month before it."""
    year, month = time.localtime(t)[:2]
    before = (year, month - 1) if month > 1 else (year - 1, 12)
    return ['{:04}-{:02}.jsonl'.format(*pair) for pair in ((year, month), before)]


# The secret filter

def _secret(text, known):
    """secret_class with the known secret values, which a caller with many texts reads one time."""
    found = decidejob.secret_in(text, known)
    if found:
        return found
    if any(not decidejob.masked(m[0][len(m[1]):-1]) for m in ini.LOGIN_RE.finditer(text)):
        return 'secret-login'
    at = 0
    while match := ini.ASSIGN_RE.search(text, at):
        if '=' in match[2] and ini.is_secret_key(match[1]) and not decidejob.masked(match[3]):
            return 'secret-assign'
        at = match.start(3)  # its value can hold a secret one: `url: docs?access_token=<value>`
    return None


def _known(repo, configs):
    """The secret values of the runner configs of the user and of repo, and of the files configs."""
    return decidejob.known_secrets(repo) + decidejob.secrets_of(configs)


def secret_class(text, repo=None, configs=()):
    """The fixed class of the first secret in text, else None.

    The classes of `decidejob.secret_in` (a secret argument, a line that sets a secret key, a known
    secret value of `_known`), `secret-login` (a URL with a login)
    and `secret-assign` (`secret_key=value` inside a line). A bare key name is no secret, and no
    `name: value` inside a line: it is prose (`the token: see docs`).
    """
    return _secret(text, _known(repo, configs))


def _shown(names, known):
    """The names, with HIDDEN in the place of each one that holds a secret."""
    names = list(names)
    if not _secret('\n'.join(names), known):  # one check for the normal case
        return names
    return [HIDDEN if _secret(name, known) else name for name in names]


def _hide(record, known):
    """Write HIDDEN for each free field and each file name of record that holds a secret."""
    for name in FREE_FIELDS:
        if record.get(name) and _secret(record[name], known):
            record[name] = HIDDEN
    files = record.get('files')
    if files:
        shown = _shown(files, known)
        record['files'] = dict(zip(shown, files.values())) if isinstance(files, dict) else shown


def hide(record, repo=None, configs=()):
    """`_hide` for a record that a caller shows and does not store. repo, configs: as for `post`."""
    _hide(record, _known(repo, configs))


def _encodable(value):
    """The JSON value with a `?` for each character that UTF-8 cannot hold: an argument of a command
    and a file name can have any bytes."""
    return json.loads(json.dumps(value, ensure_ascii=False).encode('utf-8', 'replace'))


def safe_names(names, repo=None, configs=()):
    """The file names in their order, as the bus stores them: HIDDEN for one with a secret. A raw name
    and a name of a live record then compare as equal. repo, configs: as for `post`."""
    return _shown(_encodable(list(names)), _known(repo, configs))


# The log

def _is_file(path):
    """True for a regular file, no link to one: a read of a pipe would wait for ever."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except FileNotFoundError:
        return False


def _parsed(line):
    """The message of a log line, or None for a damaged one."""
    try:
        message = json.loads(line.decode('utf-8', 'replace'))
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict) or not all(isinstance(message.get(k), str) for k in NEEDED):
        return None
    t = message.get('t')  # each reader makes a clock time of it
    return message if isinstance(t, (int, float)) and 0 <= t < 1e10 else None


def _messages(raw):
    """(messages, number of damaged lines) of a part of a month file."""
    found = [_parsed(line) for line in raw.split(b'\n') if line.strip()]
    messages = [message for message in found if message is not None]
    return messages, len(found) - len(messages)


def _read_month(path):
    """_messages of one month file; nothing for no regular file."""
    try:
        return _messages(path.read_bytes() if _is_file(path) else b'')
    except FileNotFoundError:  # the owner removed it at this moment
        return [], 0


def _month_files(path):
    """The names of the month files in the bus folder path, the oldest first."""
    try:
        return sorted(filter(MONTH_RE.fullmatch, os.listdir(path)))
    except FileNotFoundError:  # nobody posted yet
        return []


def _read(path):
    messages, damaged = [], {}
    for name in _month_files(path):
        more, bad = _read_month(path / name)
        messages += more
        if bad:
            damaged[name] = bad
    return messages, damaged


def read():
    """(the messages of all month files, oldest first, {month file: number of damaged lines}).

    OSError when the folder or a month file cannot be read."""
    return _read(folder())


class Tail:
    """A reader that goes on: each `read` gives the messages whose lines ended since the last one."""

    def __init__(self):
        self.path, self.ends = folder(), {}  # {month file: the end of its last full line}

    def read(self):
        """The new messages, oldest first; the first call gives all of them. The part of a last line
        with no line end waits for the next call. OSError as for the function `read`."""
        messages = []
        for name in _month_files(self.path):
            path = self.path / name
            with contextlib.suppress(FileNotFoundError):  # the owner removed it at this moment
                if not _is_file(path):
                    continue
                with open(path, 'rb') as fh:
                    size = fh.seek(0, os.SEEK_END)
                    start = fh.seek(min(self.ends.get(name, 0), size))  # shorter: edited by hand
                    raw = fh.read()
                full = raw[:raw.rfind(b'\n') + 1]
                self.ends[name] = start + len(full)
                messages += _messages(full)[0]
        return messages


def _ready_month(path):
    """Make a missing month file. OSError for a path that is no regular file."""
    if not os.path.lexists(path):
        common.atomic_write(path, b'', opener=_private)
    elif not _is_file(path):
        raise OSError(f'{path} is not a regular file')


def post(message, key=None, repo=None, check=None, configs=()):
    """Append message to the log of this month; the stored message.

    message: a dict with FIELDS, and with the DRIVER_FIELDS of its kind; a missing field is null. key:
    None comes back, and nothing is written, when a message of this month or of the month before has
    the same one. repo: the repository whose runner config also names secrets. configs: more runner
    config files that name secrets. check(messages, t) gets the messages of these two months and the
    time of the post, and it raises to refuse the post. Raises SecretRefused (not for a kind of
    DRIVER_FIELDS) and OSError.
    """
    kind = message.get('kind')
    body = _encodable({name: message.get(name) for name in FIELDS + DRIVER_FIELDS.get(kind, ())})
    known = _known(repo, configs)
    if kind in DRIVER_FIELDS:
        _hide(body, known)
    elif found := _secret(body['text'] or '', known):
        raise SecretRefused(found)
    path = _make_folder()
    with common.file_lock(path / LOCK, wait=LOCK_WAIT_S):
        t = common.now()  # with the lock held, so the times of the log go up
        this, before = _month_names(t)
        old = [message for name in (before, this) for message in _read_month(path / name)[0]] \
            if key or check else ()
        if key and any(message.get('key') == key for message in old):
            return None
        if check:
            check(old, t)
        stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(t))
        record = {'id': f'm-{stamp}-{secrets.token_hex(3)}', 't': round(t, 3), **body}
        if key:
            record['key'] = key
        _ready_month(path / this)
        common.append_jsonl(path / this, record, cut=False, wait=LOCK_WAIT_S)
    return record


# The live board

def _live_path(flow, story):
    for part in (flow, story):
        if not common.FLOW_ID_RE.fullmatch(part or ''):
            raise ValueError(f'bad address of a live record: {flow!r}, {story!r}')
    return folder() / LIVE / f'{flow}.{story}.json'


def write_live(record, repo=None, configs=()):
    """Write the live record of the story `story` of the flow `flow` (two keys of record). Its
    `files` is {name: the time when the driver first saw the change}."""
    record = _encodable(record)
    path = _live_path(record['flow'], record['story'])
    _hide(record, _known(repo, configs))
    _make_folder()
    common.atomic_write(path, json.dumps(record, ensure_ascii=False), opener=_private)


def remove_live(flow, story):
    _live_path(flow, story).unlink(missing_ok=True)


def live():
    """Each live record, in the order of the file names. A damaged one is left out.

    OSError when the folder cannot be read."""
    path = folder() / LIVE
    try:
        names = sorted(name for name in os.listdir(path)
                       if name.endswith('.json') and not name.startswith('.'))
    except FileNotFoundError:
        # Windows gives this error also when the bus folder is a file
        if os.path.lexists(path.parent) and not os.path.isdir(path.parent):
            raise NotADirectoryError(f'{path.parent} is not a folder') from None
        return []
    records = [common.read_dict(path / name) for name in names if _is_file(path / name)]
    return [record for record in records
            if all(isinstance(record.get(name), str) for name in ('flow', 'story'))]


# The overlap marks

@contextlib.contextmanager
def pair_marks():
    """The marks of `busoverlap`, {pair of stories: mark}, under OVERLAP_LOCK. The with block changes the
    dict in place. A change is saved at the end of the block, and not after an error in it."""
    path = _make_folder()
    with common.file_lock(path / OVERLAP_LOCK, wait=LOCK_WAIT_S):
        marks = common.read_dict(path / OVERLAPS) if _is_file(path / OVERLAPS) else {}
        before = json.dumps(marks)
        yield marks
        if json.dumps(marks) != before:
            common.atomic_write(path / OVERLAPS, json.dumps(marks, ensure_ascii=False),
                                opener=_private)


# The health

def _write_problem(path):
    """Why a post into the bus folder path would fail, or None. It makes no file and no folder."""
    for place in (path, path / LIVE):
        while not os.path.lexists(place) and place != place.parent:
            place = place.parent
        if not os.path.isdir(place):
            return f'{place} is not a folder'
        if not os.access(place, os.W_OK | os.X_OK):
            return f'the driver has no right to write in {place}'
    month = path / _month_names(common.now())[0]
    if os.path.lexists(month):
        if not _is_file(month):
            return f'{month} is not a regular file'
        if not os.access(month, os.R_OK | os.W_OK):
            return f'the driver has no right to change {month}'
    return None


def health():
    """The state of the bus for `doctor`: the `folder`, the `write_problem` and the `dir_problem` (a
    text or None) and `damaged` ({month file: number of damaged lines}). It never raises, and it
    creates nothing."""
    out = {'folder': None, 'write_problem': None, 'dir_problem': None, 'damaged': {}}
    try:
        path, out['dir_problem'] = _place()
        out['folder'] = str(path)
        out['write_problem'] = _write_problem(path)
        out['damaged'] = _read(path)[1]
    except (OSError, ValueError, RuntimeError) as exc:
        out['write_problem'] = out['write_problem'] or f'the bus cannot be read: {exc}'
    return out

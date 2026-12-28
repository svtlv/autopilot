"""The record of a publish write in the epic worktree: `epic.writes` of flow.json.

    record ──► write the files ──► commit ──► clear
                     │ a kill
                     ▼
    finish (the epic gate, or the next publish)
      ├─ HEAD has each new state ──────────► mark the items
      ├─ a file or index entry differs ────► change nothing, keep the record
      ├─ a design move ────────────────────► back to HEAD
      └─ a backlog write ──► write, commit ► mark the items

Note: the record is saved before the first change of a file, so a kill leaves no file without it.

The record:

    {'message': of the commit, 'move': bool, 'items': [backlog keys], 'temps': [paths],
     'files': {path: {'before': sha256 or None, 'new': [state, ...]}}}

A state is None (no file) or {'sha256', 'text'} ('b64' in place of 'text' for bytes that are not
UTF-8). The new states of a file are in their order, and the last one is what the commit holds.

Rules:
- Each file and its index entry are a recorded state or the HEAD state. No line end or space is
  changed for the compare of a file with a recorded state.
- With no record, the driver restores nothing.
- The record stays while one of its files has a change that is not committed.
- An item becomes `merged` only when the README links its file. A commit after the kill can give
  the README another content: the next publish then lands the item again.
- Only the temporary files of `temps` are removed.

Layer: it imports `backlog`, `common`, `designmove`, `flows`, `layout` and `worktree`. `steps`,
`epicmerge` and `epicdirty` import it.
"""
import base64
import contextlib
import hashlib
import os
import subprocess
from pathlib import Path

from . import backlog, common, designmove
from .flows import FlowError, edit_flow, load_flow
from .layout import BACKLOG_DIR
from .worktree import porcelain_paths

KEY = 'writes'
NAV = f'{BACKLOG_DIR}/{backlog.README}'
OTHER = object()  # a path with a link or a folder, or an unmerged entry: no recorded state


def saved(info):
    """The record of info (flow.json), or None."""
    return ((info or {}).get('epic') or {}).get(KEY)


def digest(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def present(wt, path):
    """The bytes of the file path of wt; None with no file; OTHER for a link or a folder."""
    file = Path(wt) / path
    if file.is_symlink() or file.is_dir():
        return OTHER
    try:
        return file.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None


def sha_now(wt, path):
    data = present(wt, path)
    return 'other' if data is OTHER else digest(data)


def packed(data):
    if data is None:
        return None
    try:
        return {'sha256': digest(data), 'text': data.decode('utf-8')}
    except UnicodeDecodeError:
        return {'sha256': digest(data), 'b64': base64.b64encode(data).decode('ascii')}


def unpacked(state):
    if state is None:
        return None
    return state['text'].encode('utf-8') if 'text' in state else base64.b64decode(state['b64'])


def temps_of(wt, paths):
    return [str(common.temp_path(Path(wt) / path)) for path in paths]


def record(flow, wt, message, files, items=(), move=False, keep=()):
    """Save the record of a write before its first change. files: {path: [state, ...]}, the new
    states of each file of the write, as bytes (None: no file). keep: more paths of the commit,
    which the write does not change."""
    files = dict(files)
    for path in keep:
        data = present(wt, path)
        if path not in files and data is not OTHER:
            files[path] = [data]
    writes = {'message': message, 'move': move, 'items': list(items),
              'temps': temps_of(wt, [p for p, states in files.items() if states[-1] is not None]),
              'files': {path: {'before': sha_now(wt, path), 'new': [packed(s) for s in states]}
                        for path, states in files.items()}}
    with edit_flow(flow) as info:
        info['epic'][KEY] = writes


def clear(flow):
    if saved(load_flow(flow)):
        with edit_flow(flow) as info:
            info['epic'].pop(KEY, None)


def land(flow, wt, steps, close, commit):
    """The backlog write of `design publish`, in one commit: the items of the flow that no story
    merge brings, and the README (`backlog.land_items`). close: a manual publish also takes each
    changed file of the backlog folder, so the files of a failed commit are not lost. commit:
    `steps.commit_paths`. (the landed items, the commit or None)."""
    left = [p for p in porcelain_paths(str(wt)) if close and p.startswith(f'{BACKLOG_DIR}/')]

    def message_of(landed):
        written = [i for i in landed if i['written']] or [p for p in left if p != NAV]
        return (f'docs(backlog): add {len(written)} item(s) of stories that did not merge'
                if written else 'docs(backlog): update the navigation')

    def before(texts, landed):
        record(flow, wt, message_of(landed), {path: [data] for path, data in texts.items()},
               items=[i['finding_key'] for i in landed], keep=left)

    landed = backlog.land_items(flow, wt, steps=steps, before=before)
    common.crash_point('design-publish.landed')
    made = commit(wt, [NAV] + [i['file'] for i in landed] + left, message_of(landed))
    clear(flow)
    return landed, made


# the recovery --------------------------------------------------------------------------------

def git(wt, *argv, data=None):
    """The output of git in wt, as bytes; FlowError when git fails."""
    feed = {'stdin': subprocess.DEVNULL} if data is None else {'input': data}
    try:
        done = subprocess.run(['git', *argv], cwd=str(wt), capture_output=True, timeout=60,
                              **feed, **common.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        raise FlowError(f'git {argv[0]} failed in {wt}: {exc}')
    if done.returncode:
        raise FlowError(f'git {argv[0]} failed in {wt}: '
                        f"{done.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    return done.stdout


def listing(wt, paths, *argv):
    """{path: [the words before the tab, for each line]} of `git ls-files` or `git ls-tree`."""
    found = {}
    for line in git(wt, *argv, '--', *paths).decode('utf-8', 'surrogateescape').split('\0'):
        if line:
            words, path = line.split('\t', 1)
            found.setdefault(path, []).append(words.split())
    return found


def head_entries(wt, paths):
    """{path: (mode, blob)} of HEAD."""
    return {path: (rows[0][0], rows[0][2])
            for path, rows in listing(wt, paths, 'ls-tree', '-z', 'HEAD').items()}


def index_entries(wt, paths):
    """{path: (mode, blob)} of the index; OTHER for an unmerged path."""
    return {path: (rows[0][0], rows[0][1]) if len(rows) == 1 and rows[0][2] == '0' else OTHER
            for path, rows in listing(wt, paths, 'ls-files', '-s', '-z').items()}


def blob(wt, path, data):
    """The id of the blob that `git add` makes of data at path."""
    return git(wt, 'hash-object', '--stdin', f'--path={path}', data=data).decode('ascii').strip()


def same(wt, path, data, tree):
    """True when the bytes data (None: no file) are the HEAD state tree (mode, blob) of path."""
    if data is None or tree is None:
        return data is None and tree is None
    return blob(wt, path, data) == tree[1]


def differing(wt, files, head, index):
    """The paths whose file or index entry is no recorded state and not the HEAD state."""
    out = []
    for path, entry in files.items():
        data, tree, at = present(wt, path), head.get(path), index.get(path)
        states = entry['new']
        file_ok = data is not OTHER and (
            digest(data) in (entry['before'], *(s and s['sha256'] for s in states))
            or same(wt, path, data, tree))
        mode = tree[0] if tree else '100644'
        index_ok = at == tree or at is None and None in states or any(
            s and at == (mode, blob(wt, path, unpacked(s))) for s in states)
        if not (file_ok and index_ok):
            out.append(path)
    return out


def write_missing(flow, wt, files):
    """Write each file that is still in its state before the write."""
    todo = {path: unpacked(entry['new'][-1]) for path, entry in files.items()
            if entry['new'][-1] and entry['new'][-1]['sha256'] != entry['before']
            and sha_now(wt, path) == entry['before']}
    if todo:
        with edit_flow(flow) as info:  # the temporary files of this process are recorded first
            info['epic'][KEY]['temps'] += temps_of(wt, todo)
    for path, data in todo.items():
        common.atomic_write(Path(wt) / path, data)


def linked(flow, wt, keys):
    """Those of keys whose file has its link in the README of wt."""
    items = backlog.load_record(flow)['items']
    data = present(wt, NAV)
    text = data.decode('utf-8', 'replace') if isinstance(data, bytes) else ''
    return [key for key in keys
            if f"]({Path((items.get(key) or {}).get('file') or '').name})" in text]


def finish(flow, wt, commit):
    """Finish the publish write that a kill stopped. commit: `steps.commit_paths`. The paths that
    differ from the record, with nothing changed; else []. The caller holds git_lock and checked
    the branch of wt."""
    writes = saved(load_flow(flow))
    if not writes:
        return []
    files = writes['files']
    paths = list(files)
    head = head_entries(wt, paths)
    done = all(same(wt, path, unpacked(entry['new'][-1]), head.get(path))
               for path, entry in files.items())
    if not done:
        differ = differing(wt, files, head, index_entries(wt, paths))
        if differ:
            return differ
    for temp in writes['temps']:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
    if not done and writes['move']:
        designmove.take_back(wt, paths)
    elif not done:
        write_missing(flow, wt, files)
        commit(wt, paths, writes['message'])
    backlog.mark_merged(flow, linked(flow, wt, writes['items']))
    if not designmove.dirty(wt, paths):
        clear(flow)
    return []

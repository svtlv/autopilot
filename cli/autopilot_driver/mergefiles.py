"""The files of an open merge as Git and the worktree have them (Story 4): `openmerge` saves them.

    index ── entries, open and resolved conflicts ──┐
    HEAD ─── changed, deleted, `git add -N` ────────┼──► read: the record and the copy of each path
    worktree ── the edited files ───────────────────┘

Note: only `remove` changes a file; nothing here changes the index or a branch. A path and a content stay bytes for Git: a
name of a file can have bytes that are no text (`os.fsdecode` keeps them).

Layer: it imports `common`, `flows` and `steps`. Only `openmerge` imports it.
"""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess

from . import common, flows, steps

GITLINK, SYMLINK = '160000', '120000'  # file modes of Git: a submodule has no content here


def git(wt, *argv, data=None, ok=(0,)):
    """The output of git in wt as bytes (a name or a content is no text). FlowError on another exit
    code than ok (None: each one is good)."""
    try:
        res = subprocess.run(['git', *argv], cwd=str(wt), input=data if data is not None else b'',
                             capture_output=True, timeout=300, **common.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        raise flows.FlowError(f'git {argv[0]} did not run in {wt}: {exc}')
    if ok is not None and res.returncode not in ok:
        raise flows.FlowError(f'git {argv[0]} failed in {wt}: '
                              f"{steps.tail(res.stderr.decode('utf-8', 'replace'))}")
    return res.stdout


def names(raw):
    """The paths of an output with -z."""
    return [os.fsdecode(name) for name in raw.split(b'\0') if name]


def joined(paths):
    return b''.join(os.fsencode(path) + b'\0' for path in paths)


def merge_head(wt):
    """The commit that the open merge of the worktree takes, or None with no open merge."""
    code, out = steps.git(wt, 'rev-parse', '-q', '--verify', 'MERGE_HEAD')
    return out.split()[0] if code == 0 and out else None


def head_of(wt):
    return git(wt, 'rev-parse', 'HEAD').decode().strip()


def entries(raw):
    """{path: {stage: [mode, object]}} of `ls-files` with -s, -u or --resolve-undo."""
    found = {}
    for line in raw.split(b'\0'):
        if line:
            fields, _, name = line.partition(b'\t')
            mode, oid, stage = fields.decode().split()
            found.setdefault(os.fsdecode(name), {})[stage] = [mode, oid]
    return found


def conflicts(wt):
    """(open, resolved): the conflict files with their three stages."""
    return (entries(git(wt, 'ls-files', '-u', '-z')),
            entries(git(wt, 'ls-files', '--resolve-undo', '-z')))


def staged(wt):
    """{path: [mode, object]} of each merged entry of the index."""
    return {path: found['0'] for path, found in entries(git(wt, 'ls-files', '-s', '-z')).items()
            if '0' in found}


def differs(wt, flag):
    """{(path, status)} of the index against HEAD. flag: how Git sees an entry of `git add -N`."""
    found = git(wt, 'diff-index', '--cached', '--name-status', '--no-renames', flag, '-z',
                'HEAD').split(b'\0')
    return {(os.fsdecode(path), status) for status, path in zip(found[::2], found[1::2])}


def blobs(wt, oids):
    """{object: its bytes}, with one process for all of them."""
    oids = sorted(set(oids))
    raw = git(wt, 'cat-file', '--batch', data=''.join(f'{oid}\n' for oid in oids).encode())
    found, at = {}, 0
    for oid in oids:
        end = raw.index(b'\n', at)
        size = int(raw[at:end].split()[2])
        found[oid] = raw[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return found


def above(path):
    """The folders above a path of Git, as paths of Git."""
    return [str(folder) for folder in PurePosixPath(path).parents][:-1]


def on_disk(wt, path):
    """(mode, bytes) of a file of the worktree, or None when no file is there. A file behind a link
    in place of a folder has another path, so it is not this file."""
    if any((Path(wt) / folder).is_symlink() for folder in above(path)):
        return None
    file = Path(wt) / path
    if file.is_symlink():
        return SYMLINK, os.fsencode(os.readlink(file))
    if not file.is_file():
        return None
    return ('100755' if file.stat().st_mode & stat.S_IXUSR else '100644'), file.read_bytes()


def remove(wt, path):
    """Delete a file of the worktree when it is there (see `on_disk`)."""
    if on_disk(wt, path):
        (Path(wt) / path).unlink()


def in_the_way(wt, files):
    """The untracked files that no save has and that an abort must remove: a file or a link in place
    of the folder of a saved path, or a file below a saved path. An ignored file is no work."""
    folders = {folder for path in files for folder in above(path)}
    found = [name.rstrip('/') for name in names(
        git(wt, 'ls-files', '--others', '--exclude-standard', '-z'))]
    return [path for path in found if path not in files and (
        path in folders or any(folder in files for folder in above(path)))]


def read(wt):
    """(files, copies) of the open merge: the record of each path to save, and the bytes of each
    copy by its name in the save folder.

    files: {path: {open: the conflict is not resolved, stages: the three stages of a conflict or
    None, entry: [mode, object] of the staged file or None (a deletion, `git add -N`, or `open`),
    staged: the name of its copy, work: the file of the worktree when it differs: {mode, copy}, or
    {gone: true}}}. The name of a copy depends on its path only.
    """
    git(wt, 'update-index', '-q', '--refresh', ok=None)  # only new times: no change of a file
    unsolved, solved = conflicts(wt)
    seen, real = (differs(wt, f'--ita-{how}-in-index') for how in ('visible', 'invisible'))
    added = {path for path, _ in seen ^ real}  # by `git add -N`: the index has an empty file
    index = {path: entry for path, entry in staged(wt).items() if path not in added}
    edited = set(names(git(wt, 'diff-files', '--name-only', '--ignore-submodules', '-z')))
    paths = sorted({*(path for path, _ in seen | real), *solved, *unsolved})
    contents = blobs(wt, [index[p][1] for p in paths if p in index and index[p][0] != GITLINK])
    files, copies = {}, {}
    for path in paths:
        entry, is_open = index.get(path), path in unsolved
        copy = 'files/' + hashlib.sha256(os.fsencode(path)).hexdigest()[:12] + '-' + re.sub(
            r'[^A-Za-z0-9._-]+', '-', path.rsplit('/', 1)[-1])[-60:]
        found = {'open': is_open, 'stages': unsolved.get(path) or solved.get(path),
                 'entry': entry, 'staged': None, 'work': None}
        if entry and entry[0] != GITLINK:
            found['staged'] = f'{copy}.staged'
            copies[found['staged']] = contents[entry[1]]
        disk = on_disk(wt, path)
        # a file that is staged as deleted and still there counts as edited: Git does not list it
        if is_open or entry and path in edited or entry is None and disk:
            found['work'] = {'gone': True}
            if disk:
                found['work'] = {'mode': disk[0], 'copy': f'{copy}.work'}
                copies[found['work']['copy']] = disk[1]
        files[path] = found
    return files, copies

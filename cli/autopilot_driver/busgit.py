"""The Git reads of the message bus: what a story or a side task changed in its work place.

    changed    the files that differ from the base, and the untracked ones     (the live board)
    own_files  the files of its own commits, with no file of a merge into it   (the end fact)
    read       one Git read

Rules:
- A read that fails gives None, not an empty result: the caller keeps the values that it has.
- No read takes the index lock of the folder (`_diff`): an agent works there.

Layer: it imports `common`, `place` and `worktree`. `busfacts` imports it.
"""
import contextlib
import os
from pathlib import Path
import shutil
import tempfile

from . import common, place, worktree

GIT_S = 30  # for one Git read


def read(folder, *argv, env=None):
    """The output of a Git read in folder, or None."""
    code, out = common.run_quiet(['git', *argv], cwd=str(folder), timeout=GIT_S, stderr=False,
                                 env=env)
    return out if code == 0 else None


def _names(out):
    return worktree.without_runner(name for name in (out or '').split('\0') if name)


def _known(folder, names):
    """The names that Git can read here. The branch of a base can be on the remote only: it must not
    end the read of the other one."""
    names = [name for name in names if name]
    return names if len(names) < 2 else [
        name for name in names
        if read(folder, 'rev-parse', '--verify', '-q', f'{name}^{{commit}}')]


def _git_dir(folder):
    """The Git folder of the checkout folder, which the file `.git` of a linked worktree names: this
    read needs no process."""
    git_dir = Path(folder) / '.git'
    if git_dir.is_file():
        git_dir = Path(folder, os.fsdecode(git_dir.read_bytes()).partition('gitdir:')[2].strip())
    return git_dir


def _in_merge(folder):
    """True while a merge is open in the checkout folder."""
    return (_git_dir(folder) / 'MERGE_HEAD').exists()


def _diff(folder, since):
    """The tracked files that differ from the commit since, as `git diff` prints them, or None.

    `git diff` takes `index.lock` and writes the index again when a file has a new time only. An agent
    works in this folder, and its `git add` or `git commit` would fail then. So Git reads a copy of the
    index. With no refresh at all (`diff.autoRefreshIndex`), it would list each such file."""
    with tempfile.TemporaryDirectory(prefix='ap-index-') as tmp:
        index = Path(tmp) / 'index'
        with contextlib.suppress(FileNotFoundError):  # no index: an empty one for Git too
            # copy2 keeps the time: Git reads the text of each file that is as new as the index
            shutil.copy2(_git_dir(folder) / 'index', index)
        return read(folder, 'diff', '--name-only', '--no-renames', '-z', since, '--',
                    env={**os.environ, 'GIT_INDEX_FILE': str(index)})


def changed(folder, bases):
    """The files that differ from the newest commit that `HEAD` shares with one of bases, and the
    untracked ones with no config; None when Git cannot say it. With no such commit, only the files
    with no commit. With an open merge, Git cannot say it: the files that the merge brings are no work
    of the story, and no commit has them in its history yet."""
    bases = _known(folder, bases)
    since = bases and read(folder, 'merge-base', 'HEAD', *bases) or 'HEAD'
    tracked = _diff(folder, since)
    new = read(folder, 'ls-files', '--others', '--exclude-standard', '-z')
    return None if tracked is None or new is None or _in_merge(folder) \
        else list(dict.fromkeys([*_names(tracked),
                                 *(name for name in _names(new) if not place.is_config(name))]))


def own_files(repo, bases, head):
    """The files of the own commits of a story, which no one of bases has: no file of a merge into its
    branch."""
    bases = _known(repo, bases) if repo and head else ()
    if not bases:
        return []
    out = read(repo, 'log', '--no-show-signature', '--first-parent', '--no-merges', '--no-renames',
               '--name-only', '--format=', '-z', head, '--not', *bases, '--')
    return list(dict.fromkeys(_names(out)))

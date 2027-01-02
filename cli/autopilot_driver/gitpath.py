"""The Git program that the driver may start before it knows the repository.

The repository text is untrusted, so a `git` file of the checkout never starts. `common` finds the
repository with this program (`git_root`, `git_common_dir`). It reads the file system only.
"""
import os
import re
import stat
from pathlib import Path

WINDOWS = os.name == 'nt'


def _open_no_wait(path, flags):
    return os.open(path, flags | getattr(os, 'O_NONBLOCK', 0))  # a pipe opens with no writer


def _valid_head(head):
    """True for a `HEAD` that Git accepts: a ref below `refs/` or an object id."""
    mode = os.lstat(head).st_mode
    if stat.S_ISLNK(mode):
        return os.readlink(head).startswith('refs/')
    if not stat.S_ISREG(mode):  # the read of a pipe does not end
        return False
    with open(head, 'rb', opener=_open_no_wait) as stream:
        # a pipe can replace the file after `lstat`: look at the open file too
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            return False
        text = stream.read(255)
    if text.startswith(b'ref:'):  # the white space of Git: no `\v` and no `\f`
        return text[4:].lstrip(b' \t\r\n').startswith(b'refs/')
    return bool(re.match(rb'[0-9a-fA-F]{40}', text))


def _stops_git(entry):
    """True for a `.git` that ends the search of Git: a file, or a folder with a valid `HEAD`, and
    with `objects` and `refs` that this user can search. A link with no target and a folder that is
    not complete do not, so a checkout around them can be the one that Git uses. A folder with
    `commondir` does not either: Git then looks for the two folders in another place, and one more
    checkout is the safe side."""
    try:
        if stat.S_ISREG(os.stat(entry).st_mode):
            return True
        return _valid_head(entry / 'HEAD') \
            and not os.path.lexists(entry / 'commondir') \
            and all(os.path.isdir(entry / name) and os.access(entry / name, os.X_OK)
                    for name in ('objects', 'refs'))
    except OSError:
        return False


def checkout_tops(start=None, strict=False):
    """The folders that hold `.git` above `start` (else the current folder), the nearest first, up to
    the first one whose `.git` ends the search of Git (`_stops_git`).

    The entry `.git` itself counts: a link whose target cannot be read still marks a checkout. A
    link loop raises nothing. A look at `.git` can also fail with another error than "no such file".
    Then the search goes on above that folder. With `strict`, it raises this OSError: the folder can
    be a checkout.
    """
    # not `Path.resolve`: before Python 3.13 it raises RuntimeError for a link loop
    folder = Path(os.path.realpath(start or os.getcwd()))
    found = []
    # not `Path.exists` or `lexists`: they can give False for a look that failed
    for parent in (folder, *folder.parents):
        try:
            os.lstat(parent / '.git')
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            if strict:
                raise
            continue
        found.append(parent)
        if _stops_git(parent / '.git'):
            break
    return found


def inside(path, folder):
    """True when `path` is `folder` or below it. The files on disk decide (`samefile`), so the
    letter case of a name on a case-insensitive file system does not matter."""
    while True:
        try:
            if os.path.samefile(path, folder):
                return True
        except OSError:
            pass
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


def real_folder(path):
    """True for a folder that is no link and no junction."""
    found = os.lstat(path)
    reparse = getattr(found, 'st_file_attributes', 0) & 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISDIR(found.st_mode) and not reparse


def same(first, second):
    """True when both paths name the same existing folder (False for an unset or missing one)."""
    try:
        return bool(first and second) and os.path.samefile(first, second)
    except OSError:
        return False


def trusted_git(start=None):
    """The absolute path of Git that may start, or None.

    The lookup takes only the absolute PATH folders (no empty or relative entry, and on Windows
    not the current folder), skips a folder inside a checkout of `checkout_tops`, and skips a link
    into it or a link in it. When a look for the checkout fails, no Git is trusted.
    """
    try:
        tops = checkout_tops(start, strict=True)
    except OSError:
        return None
    here = os.getcwd()
    names = ['git'] + (['git' + e for e in os.environ.get('PATHEXT', '.EXE;.CMD').split(';') if e]
                       if WINDOWS else [])
    for folder in os.environ.get('PATH', '').split(os.pathsep):
        if not os.path.isabs(folder) or (WINDOWS and not os.path.splitdrive(folder)[0]):
            continue
        if WINDOWS and any(same(folder, base) for base in (here, start)):
            continue  # a file in the current folder (or the start folder) is not the system Git
        for name in names:
            path = os.path.join(folder, name)
            if not (os.path.isfile(path) and (WINDOWS or os.access(path, os.X_OK))):
                continue
            # the entry (its folder, as listed) and its target must both be outside the checkout:
            # a link in the checkout to an outside file never passes
            if any(inside(os.path.abspath(folder), top) or inside(os.path.realpath(path), top)
                   for top in tops):
                break  # the next folder
            return path
    return None

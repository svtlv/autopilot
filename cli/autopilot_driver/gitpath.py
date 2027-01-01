"""The Git program that the driver may start before it knows the repository.

The repository text is untrusted, so a `git` file of the checkout never starts. `common` finds the
repository with this program (`git_root`, `git_common_dir`). It reads the file system only.
"""
import os
import stat
from pathlib import Path

WINDOWS = os.name == 'nt'


def checkout_top(start=None):
    """The folder that holds `.git` above `start` (else the current folder), or None."""
    folder = Path(start or os.getcwd()).resolve()
    return next((p for p in (folder, *folder.parents) if (p / '.git').exists()), None)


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
    not the current folder), skips a folder inside the checkout, and skips a link into it
    or a link in it.
    """
    top = checkout_top(start)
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
            if top and (inside(os.path.abspath(folder), top)
                        or inside(os.path.realpath(path), top)):
                break  # the next folder
            return path
    return None

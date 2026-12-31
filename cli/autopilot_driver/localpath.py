"""The absolute paths of this computer in a text of the driver.

    private(text, local_roots(info)) ──► the same text with `<local path>` in place of each path

Note: a pull request, the input of the report model and the `Last error` line of a question use it. A
URL and a relative path stay.

Layer: it imports `common` only. `finalpr` and `qcontext` import it, and `reportinput` calls the two
functions through `finalpr`.
"""
import os
from pathlib import Path
import re

from . import common

LOCAL = '<local path>'  # in place of a folder or a file of this computer
# the starts of an absolute path that need no second `/`: `~/`, `C:\` and `\\server`
ROOTED = r'~[\\/]|[A-Za-z]:[\\/]|\\\\'
# a path can stick to a one letter option, such as `-I/opt/inc` or `git -C/work`
OPTION = r'(?<=(?<![\w\-])-[A-Za-z])'
# a quoted path can hold spaces
QUOTED_RE = re.compile(rf'([\'"`])(?:/[^/\n\'"`]+/|{ROOTED})[^\n]*?\1')
FILE_RE = re.compile(r'(?<=file://)[^\s\'"`]+')  # a `file:` URL names a folder of this computer
# another path ends at a space or a quote. A URL and a relative path have a name before their first
# `/`, and the `//` of `://` starts no path. A `>` after a name ends a placeholder (`<flow>/x`), and
# a `>` after a number or a space is a redirect
PATH_RE = re.compile(
    rf'(?:(?<![\w.\-~/\\<}}\]])(?<![A-Za-z_]>)|{OPTION})'
    rf'(?:(?!(?<=:)//)//?[^\s/\'"`]+/|{ROOTED})[^\s\'"`]*')


def local_roots(info):
    """A pattern for each folder of this computer that a text of a problem can name, the longest
    first: the state folder, the home folder, the repository and each worktree of the flow. It
    also finds a folder with a space in its name."""
    found = [common.state_root(), Path.home(), info.get('repo'),
             (info.get('epic') or {}).get('worktree'), (info.get('run') or {}).get('path'),
             *(step.get('worktree') for step in (info.get('steps') or {}).values())]
    forms = {form.rstrip('\\/') for root in found if root
             for form in (str(root), os.path.realpath(root))}
    return [re.compile(rf'(?:(?<![\w.\-])|{OPTION})' + r'[\\/]+'.join(map(re.escape, re.split(r'[\\/]+', form)))
                       + r'(?![\w\-])[^\s\'"`]*', re.IGNORECASE if common.WINDOWS else 0)
            for form in sorted(forms, key=len, reverse=True)
            if re.search(r'[\\/]', form)]  # never the root of the file system


def hidden(match):
    """LOCAL for one path; the punctuation after it stays."""
    found = match[0]
    return LOCAL + found[len(found.rstrip('.,:;)]}>')):]


def private(text, roots):
    """text with LOCAL in place of each absolute path of this computer. A URL and a relative path
    stay. roots: `local_roots`."""
    text = QUOTED_RE.sub(rf'\1{LOCAL}\1', str(text))
    for pattern in (*roots, FILE_RE, PATH_RE):
        text = pattern.sub(hidden, text)
    return text

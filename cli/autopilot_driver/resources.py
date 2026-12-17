"""The data files that the CLI carries inside its own package, in `data/`.

The driver reads no file of `plugin/`. What it needs, it finds here:

- `DATA`: the `data/` folder next to this module.
- `read_text(name)`: the text of one data file (`decision-model.md`, `design-format.md`).
- `asset(name)`: the path of one wrapper template in `data/assets/`.
- `cli_version()`: the version of the CLI, from the one line of `data/VERSION`.

Epic question 4 (which messages stay when no plugin exists?): each message of the CLI names a CLI
command, or it carries its short text. No message names a plugin file or a skill. Long text prints
from these data files with `autopilot guide <topic>`. A layout test scans the string constants of
`cli/` for a plugin file, a `references/` path and a skill name.

This module imports nothing from the package, so each module can import it.
"""
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'
VERSION_RE = re.compile(r'\d+\.\d+\.\d+')


def read_text(name):
    """The text of the data file `name`; OSError when it is missing."""
    return (DATA / name).read_text(encoding='utf-8')


def asset(name):
    """The path of the wrapper template `name` in `data/assets/`."""
    return DATA / 'assets' / name


def cli_version():
    """The version of the CLI (`N.N.N`) from `data/VERSION`, or None when the file is missing or
    holds no such line. It reads no manifest: the plugin has its own version line."""
    try:
        line = (DATA / 'VERSION').read_text(encoding='utf-8').strip()
    except (OSError, ValueError):
        return None
    return line if VERSION_RE.fullmatch(line) else None

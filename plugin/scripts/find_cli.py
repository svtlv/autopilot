#!/usr/bin/env python3
"""Find the installed `autopilot` command for the plugin, check its version, and run it.

    find_cli.py where           print the absolute path of the CLI (exit 0), or say what is wrong
    find_cli.py run ARGS...     run the CLI with ARGS; a hook uses this and fails open
    find_cli.py plugin          print the `doctor` options of the loaded plugin; it needs no CLI

`plugin` reads the folder that holds this script, by the path that loaded it: the version from its
manifest, and the marketplace from a path `.../plugins/cache/<marketplace>/autopilot/<version>`.

The plugin never runs a file of the checkout. The lookup follows the rules of `toolcheck.lookup`
of the driver (`cli/autopilot_driver/toolcheck.py`): it searches the absolute `PATH` folders and
the install folders of the install scripts, and it skips a relative or empty `PATH` entry, a folder
of the repository, a link into the repository and, on Windows, the current folder. The shell never
sees a path: the script starts the CLI itself, with no shell.

Exit codes of `where`: 0 found (the path is on stdout), 2 wrong use, 3 no CLI, 4 CLI below the
range of `cli-versions.json`, 5 CLI above it, 6 the CLI does not answer `--version`. `run` exits
with the code of the CLI, and with 0 and no output when there is no usable CLI. `plugin` exits
with 0, or with 7 when the loaded plugin has no readable version.

The script uses the standard library only and runs on Python 3.9 and newer.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from typing import Mapping, NamedTuple, Optional, Sequence

COMMAND = 'autopilot'
HERE = os.path.dirname(os.path.realpath(__file__))
# the plugin folder as the host loaded it: a link stays, so the cache path keeps its marketplace
LOADED = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFESTS = (('.claude-plugin', 'plugin.json'), ('.codex-plugin', 'plugin.json'))
RANGE_FILE = os.path.join(HERE, 'cli-versions.json')
REPO_URL = 'https://github.com/svtlv/autopilot'
SCRIPTS_URL = 'https://raw.githubusercontent.com/svtlv/autopilot/master/scripts'
GIT_TIMEOUT_S = 2
VERSION_TIMEOUT_S = 4  # git (2 s) + this run leave 9 s of the 15 s of a hook for the real call
READ_LIMIT = 65536
PATHEXT = ('.COM', '.EXE', '.BAT', '.CMD')
WINDOWS = os.name == 'nt'
NO_WINDOW = {'creationflags': 0x08000000} if WINDOWS else {}  # CREATE_NO_WINDOW
CLAUSE_RE = re.compile(r'(>=|<=|==|>|<)\s*([0-9]+(?:\.[0-9]+)*)')
VERSION_LINE_RE = re.compile(r'autopilot ([0-9]+\.[0-9]+\.[0-9]+)')

INSTALL = {
    'darwin': ('brew tap svtlv/autopilot https://github.com/svtlv/autopilot.git',
               'brew install --cask autopilot',
               f'curl -fsSL {SCRIPTS_URL}/install.sh | sh'),
    'linux': (f'curl -fsSL {SCRIPTS_URL}/install.sh | sh',),
    'win32': (f'irm {SCRIPTS_URL}/install-windows.ps1 | iex',),
}
UPGRADE = {
    'darwin': ('brew update && brew upgrade --cask autopilot',
               f'curl -fsSL {SCRIPTS_URL}/install.sh | sh'),
    'linux': (f'curl -fsSL {SCRIPTS_URL}/install.sh | sh',),
    'win32': (f'irm {SCRIPTS_URL}/install-windows.ps1 | iex',),
}
# the same commands as `updates.plugin_commands` of the driver
PLUGIN_COMMANDS = {
    'claude': ('claude plugin marketplace update {}', 'claude plugin update autopilot@{}'),
    'codex': ('codex plugin marketplace upgrade {}', 'codex plugin add autopilot@{}'),
}
MARKETPLACES = ('svtlv-autopilot', 'svtlv-cc-stuff')  # both list this plugin
MARKETPLACE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')  # never read as an option of a command
PLUGIN_VERSION_RE = re.compile(r'[0-9]+\.[0-9]+\.[0-9]+')


class Host(NamedTuple):
    """The machine of a lookup: the fields of `toolcheck.Host`."""

    system: str                 # sys.platform: win32, darwin, linux
    folders: Sequence[str]      # the PATH folders, in their order
    env: Mapping[str, str]      # the environment of a run
    home: str
    cwd: str
    repo: Optional[str] = None
    manager: Optional[str] = None   # not used: the finder installs nothing
    pathext: Sequence[str] = PATHEXT  # Windows: the endings of a program


def same(path, other):
    try:
        return os.path.samefile(path, other)
    except OSError:
        return False


def inside(path, folder):
    """True when path (with its links followed) is folder or is below it."""
    while not same(path, folder):
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent
    return True


def off_limits(path, host):
    """True when path (with its links followed) is in the repository or the current folder."""
    if host.repo and inside(path, host.repo):
        return True
    # the current folder is the home folder or above it: only a file directly in it
    if inside(os.path.realpath(host.home), host.cwd):
        return same(os.path.dirname(path), host.cwd)
    return inside(path, host.cwd)


def absolute(folder):
    # Windows: `\tools` has no drive, so it depends on the current folder
    return os.path.isabs(folder) and (not WINDOWS or bool(os.path.splitdrive(folder)[0]))


def file_names(command, host):
    if host.system != 'win32':
        return [command]
    endings = list(host.pathext) or list(PATHEXT)
    if os.path.splitext(command)[1].lower() in [e.lower() for e in endings]:
        return [command]
    return [command + ending for ending in endings]


def program_in(folder, command, host):
    """The file of command that folder holds and that the system can start, or None."""
    for name in file_names(command, host):
        path = os.path.join(folder, name)
        if os.path.isfile(path) and (host.system == 'win32' or os.access(path, os.X_OK)):
            return path
    return None


def held_back(folder, name, host):
    """True when the entry name of folder belongs to the repository or the current folder. The
    links of the folder count; the link of the entry itself does not."""
    return off_limits(os.path.join(os.path.realpath(folder), name), host)


def install_folders(host):
    """The folders where the install scripts put the launcher, after the PATH folders."""
    folders = [os.path.join(host.home, '.local', 'bin')]
    local = host.env.get('LOCALAPPDATA')
    if host.system == 'win32' and local:
        folders.append(os.path.join(local, 'Programs', 'autopilot'))
    return folders


def lookup(command, host):
    """(path, repo_only) of command, with the rules of `toolcheck.lookup`.

    path is the program that the finder can start, or None. repo_only: the command is only in the
    repository or the current folder, or its file links there. Such a file never starts.
    """
    seen = False
    for folder in filter(absolute, [*host.folders, *install_folders(host)]):
        path = program_in(folder, command, host)
        if not path:
            continue
        if held_back(folder, os.path.basename(path), host):
            seen = True
            continue
        linked = off_limits(os.path.realpath(path), host)
        return (None if linked else path), linked
    # a relative PATH folder, and on Windows the current folder: a shell finds a program there
    others = [os.path.join(base, folder) for folder in host.folders
              if folder and not absolute(folder)
              for base in (host.cwd, host.repo) if base]
    if host.system == 'win32':
        others.append(host.cwd)
    for folder in others:
        path = program_in(folder, command, host)
        seen = seen or bool(path and held_back(folder, os.path.basename(path), host))
    return None, seen


def child_env(host):
    """The environment of a run. Its PATH has no folder that the lookup skips, so a script such
    as `#!/usr/bin/env node` cannot reach a file of the repository."""
    env = {k: v for k, v in host.env.items()
           if not (host.system == 'win32' and k.upper() == 'PATH')}
    env['PATH'] = os.pathsep.join(
        f for f in host.folders if absolute(f) and not held_back(f, 'any-program', host))
    return env


def stop_tree(proc):
    """End a run that took too long, with the processes that it started."""
    if WINDOWS:
        subprocess.call(['taskkill', '/T', '/F', '/PID', str(proc.pid)], stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, **NO_WINDOW)
        proc.kill()
    else:  # the run has a session of its own, so its group holds the whole tree
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.wait()


def run_bounded(argv, env, folder, timeout):
    """(exit code, stdout text) of argv with no shell and no input; the code is None after a
    timeout (the whole process tree ends) or when the program cannot start."""
    # a file, not a pipe: a process that stays behind cannot hold the check
    with tempfile.TemporaryFile() as out:
        try:
            proc = subprocess.Popen(
                argv, shell=False, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.DEVNULL, start_new_session=not WINDOWS, **NO_WINDOW)
        except OSError:
            return None, ''
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stop_tree(proc)
            return None, ''
        out.seek(0)
        return code, out.read(READ_LIMIT).decode('utf-8', 'replace')


def git_root(host):
    """The Git root of the current folder, or None when Git fails or does not answer in time."""
    safe = Host(host.system, host.folders, host.env, host.home, host.cwd, None, None, host.pathext)
    git, _ = lookup('git', safe)
    if not git:
        return None
    code, out = run_bounded([git, 'rev-parse', '--show-toplevel'], child_env(safe), host.cwd,
                            GIT_TIMEOUT_S)
    top = out.strip().splitlines()[0] if code == 0 and out.strip() else ''
    return os.path.realpath(top) if top else None


def machine(environ=None):
    """The Host of this process."""
    env = dict(os.environ if environ is None else environ)
    endings = tuple(e for e in env.get('PATHEXT', '').split(';') if e)
    try:
        cwd = os.getcwd()
    except OSError:  # the current folder was deleted
        cwd = os.path.expanduser('~')
    host = Host(system=sys.platform, folders=env.get('PATH', '').split(os.pathsep), env=env,
                home=os.path.expanduser('~'), cwd=cwd, pathext=endings or PATHEXT)
    return host._replace(repo=git_root(host))


def number(text):
    return tuple(int(part) for part in text.split('.'))


def parse_range(text):
    """The clauses [(sign, version tuple)] of a range such as `>=1.0.0,<2.0.0`, or None."""
    clauses = []
    for part in str(text).split(','):
        match = CLAUSE_RE.fullmatch(part.strip())
        if not match:
            return None
        clauses.append((match.group(1), number(match.group(2))))
    return clauses


def read_range(path=RANGE_FILE):
    """(text, clauses) of the range that the plugin accepts. ValueError when the file is bad."""
    try:
        with open(path, encoding='utf-8-sig') as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ValueError(f'cannot read {os.path.basename(path)}: {exc}') from exc
    text = data.get('cli') if isinstance(data, dict) else None
    clauses = parse_range(text) if isinstance(text, str) else None
    if not clauses:
        raise ValueError(f'{os.path.basename(path)} needs {{"cli": ">=X.Y.Z,<X.Y.Z"}}')
    return text, clauses


def padded(version, other):
    length = max(len(version), len(other))
    return version + (0,) * (length - len(version)), other + (0,) * (length - len(other))


def state_of(version, clauses):
    """`below`, `inside` or `above`: where the version tuple lies against the range."""
    for sign, bound in clauses:
        got, want = padded(version, bound)
        if sign in ('>=', '>', '==') and (got < want or (sign == '>' and got == want)):
            return 'below'
    for sign, bound in clauses:
        got, want = padded(version, bound)
        if (sign in ('<', '<=', '==') and (got > want or (sign == '<' and got == want))):
            return 'above'
    return 'inside'


def parse_version(text):
    """The version tuple of a line `autopilot X.Y.Z`, or None."""
    for line in text.splitlines():
        match = VERSION_LINE_RE.fullmatch(line.strip())
        if match:
            return number(match.group(1))
    return None


def commands(system, table):
    return '\n'.join(f'  {line}' for line in table.get(system, table['linux']))


def install_message(system, accepted):
    return (f'The plugin needs the autopilot CLI ({accepted}), and no CLI was found.\n'
            f'Install it:\n{commands(system, INSTALL)}\n'
            f'Repository: {REPO_URL}\n'
            f'Then start the command again.')


def upgrade_message(system, installed, accepted):
    return (f'The installed autopilot CLI is {installed}. The plugin accepts {accepted}.\n'
            f'Upgrade the CLI:\n{commands(system, UPGRADE)}\n'
            f'Repository: {REPO_URL}\n'
            f'Then start the command again.')


def plugin_version(root=LOADED):
    """The version N.N.N of the manifest of the plugin folder root, or None."""
    for parts in MANIFESTS:
        try:
            with open(os.path.join(root, *parts), encoding='utf-8-sig') as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        version = data.get('version') if isinstance(data, dict) else None
        if isinstance(version, str) and PLUGIN_VERSION_RE.fullmatch(version):
            return version
    return None


def plugin_marketplace(root=LOADED):
    """The marketplace of a folder `.../plugins/cache/<marketplace>/autopilot/<version>`, or None
    for another folder, such as a checkout."""
    parts = os.path.normpath(root).split(os.sep)
    if len(parts) < 5 or parts[-5:-3] != ['plugins', 'cache'] or parts[-2] != 'autopilot':
        return None
    return parts[-3] if MARKETPLACE_RE.fullmatch(parts[-3]) else None


def plugin_options(root=LOADED):
    """The `doctor` options that name the plugin folder root, or None without a version."""
    version = plugin_version(root)
    if not version:
        return None
    market = plugin_marketplace(root)
    return f'--plugin-version {version}' + (f' --plugin-marketplace {market}' if market else '')


def plugin_commands(host, marketplace):
    """The commands that update the plugin of host from marketplace."""
    return [command.format(marketplace) for command in PLUGIN_COMMANDS[host]]


def plugin_message(installed, accepted, marketplace=None):
    """The message for a CLI above the range. With no known marketplace, it gives the commands for
    each marketplace that lists the plugin."""
    markets = (marketplace,) if marketplace else MARKETPLACES
    lines = [f'  {line}' for market in markets for host in PLUGIN_COMMANDS
             for line in plugin_commands(host, market)]
    which = '' if marketplace else ' Use the commands of your host and your marketplace.'
    return (f'The installed autopilot CLI is {installed}. The plugin accepts {accepted}.\n'
            f'Problem: the plugin needs a newer version: update the plugin.{which}\n'
            + '\n'.join(lines) + '\n'
            'Then start the command again.')


def silent_message(path):
    return (f'Problem: the CLI does not answer `--version`: {path}\n'
            'Run that command with `--version` in a terminal to see the error.')


def check(host, range_file=RANGE_FILE):
    """(code, path, message): code 0 with the path of a CLI that is inside the range; else the
    exit code of `where` (3 to 6) and the message for the user."""
    path, _ = lookup(COMMAND, host)
    try:
        accepted, clauses = read_range(range_file)
    except ValueError as exc:
        return 6, None, f'The plugin has a bad range file ({exc}). Update the plugin.'
    if not path:
        return 3, None, install_message(host.system, accepted)
    folder = tempfile.mkdtemp(prefix='ap-find-')  # no project file changes the run
    try:
        code, out = run_bounded([path, '--version'], child_env(host), folder, VERSION_TIMEOUT_S)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    version = parse_version(out) if code == 0 else None
    if version is None:
        return 6, None, silent_message(path)
    text = '.'.join(str(part) for part in version)
    state = state_of(version, clauses)
    if state == 'below':
        return 4, None, upgrade_message(host.system, text, accepted)
    if state == 'above':
        return 5, None, plugin_message(text, accepted, plugin_marketplace())
    return 0, path, ''


def run(args, host, path):
    """Start the CLI with args, and return its exit code. It inherits the three streams."""
    try:
        code = subprocess.call([path, *args], shell=False, env=child_env(host))
    except OSError:
        return 0
    return code if code >= 0 else 128 - code  # a signal: the usual shell code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in ('where', 'run', 'plugin') or (argv[0] != 'run' and len(argv) > 1):
        print('usage: find_cli.py where | find_cli.py run ARGS... | find_cli.py plugin',
              file=sys.stderr)
        return 2
    if argv[0] == 'plugin':  # no lookup: neither the CLI nor Git is needed
        options = plugin_options()
        if options:
            print(options)
            return 0
        print('Problem: cannot read the version of the loaded plugin.', file=sys.stderr)
        return 7
    host = machine()
    code, path, message = check(host)
    if argv[0] == 'where':
        if code == 0:
            print(path)
        else:
            print(message, file=sys.stderr)
        return code
    return run(argv[1:], host, path) if code == 0 else 0  # a hook fails open


if __name__ == '__main__':
    sys.exit(main())

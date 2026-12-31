"""The launch of a report model: a session of kind `report` with no tools (Story 5).

Before a flow with code changes is `done`, the driver starts one model that writes the explanation
of the final report. Its input holds repository text, which is untrusted. So this launch is not the
one of a decision model (`decidecommand`), which gives rights. The model gets its whole input on
standard input, and the driver takes only its text:

    claude -p --safe-mode --strict-mcp-config --tools "" --no-session-persistence
           --session-id <uuid> [--model <model>] [--effort <effort>]

    new_start ─► switch off?  ──► `off`
              ─► executor of the repository is not claude ──► `host`
              ─► no claude on the safe PATH ──► `no-cli`
              ─► administrator settings, or not excluded ──► `managed`
              ─► the route (`decideroute.route_report`) ─► the command and its identifier

Note: each word on the right is the fixed reason why no model starts. Then the report has no
explanation, and nothing waits.

Administrator settings (settled answer 9): `--safe-mode` keeps the hooks that an administrator set,
and a report model runs with no hook. So a model starts only when `managed` finds none of these
sources. A source that the driver cannot read counts as found:

    the system folder       `managed-settings.json`, `managed-settings.d/*.json`, `managed-mcp.json`
                            (with the last one, Claude Code refuses `--strict-mcp-config`)
    macOS preferences       `com.anthropic.claudecode.plist` below `/Library/Managed Preferences`
    Windows registry        the key `SOFTWARE\\Policies\\ClaudeCode` in HKLM or HKCU
    WSL                     always: Windows settings can apply there, and the driver cannot read them
    the server cache        `remote-settings.json` in the Claude folder of the login or in `~/.claude`
    the server              each login but `pro` and `max` of claude.ai: only a team or an
                            enterprise gets settings from the server

The conductor calls `new_start` before each start. The supervisor calls `managed` again right before
it starts the program: the start can come later (a kill), with another login.

The environment (`environment`): no variable of a chat session or of autopilot, and a `PATH` with no
folder of the repository (`toolcheck.child_env`), so a launcher such as `#!/usr/bin/env node` reaches
no file of it. The login status and the model get the same environment.

Two test-only variables work for a state root in a temp folder only (`in_test`):

    AUTOPILOT_REPORT_MODEL=off            no report model starts
    AUTOPILOT_REPORT_ADMIN_ROOT=<folder>  `system/`, `preferences/` and `registry` of this folder
                                          take the place of the sources of this computer

Layer: above `decideroute` and `decidecommand`, below `supervisor`. It imports neither `sessions`
nor `decide`.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

from . import common, decidecommand, decideroute, hostenv, routing, toolcheck, watchdogjob
from .timing import load_policy

HOST = 'claude'  # the one executor whose CLI can start with no tool and no hook
FLAGS = ('--safe-mode', '--strict-mcp-config', '--tools', '', '--no-session-persistence')
ANSWER = 'answer.txt'  # in the session folder: the output of the model as it came
SWITCH = 'AUTOPILOT_REPORT_MODEL'  # test only: `off`
ADMIN_ROOT = 'AUTOPILOT_REPORT_ADMIN_ROOT'  # test only
# why no model starts
OFF, OTHER_HOST, NO_CLI, MANAGED = 'off', 'host', 'no-cli', 'managed'

STATUS_ARGS = ('auth', 'status', '--json')
STATUS_TIMEOUT_S = 20
PERSONAL = ('pro', 'max')  # the claude.ai plans that get no settings from the server
SYSTEM_FOLDERS = {'linux': '/etc/claude-code',
                  'darwin': '/Library/Application Support/ClaudeCode',
                  'win32': r'C:\Program Files\ClaudeCode'}
SYSTEM_FILES = ('managed-settings.json', 'managed-mcp.json')
SYSTEM_PARTS = 'managed-settings.d'
PREFERENCES = '/Library/Managed Preferences'
PLIST = 'com.anthropic.claudecode.plist'
REGISTRY_KEY = r'SOFTWARE\Policies\ClaudeCode'
SERVER_CACHE = 'remote-settings.json'

BRIEF_FILE = 'brief.md'
# the numbers of the brief, in their order: the brief holds no other fact of the flow
COUNTS = (('stories', 'Merged stories'), ('commits', 'Commits'), ('files', 'Changed files'),
          ('characters', 'Characters of the prompt'))
BRIEF = ('Report model start brief\n\n'
         'Task: read the finished code changes of one flow, and write a summary and an explanation '
         'with ASCII diagrams for the user. The whole input is in the prompt. The model has no '
         'tools and changes nothing.\n')


# --- the test-only variables

def in_test():
    """True for a state root in a temp folder: only there the test-only variables count."""
    return watchdogjob.in_temp(common.state_root())


def enabled():
    """False only when the test-only switch is `off` in a test."""
    return os.environ.get(SWITCH) != 'off' or not in_test()


# --- the sources of administrator settings; an OSError is a source that cannot be read

def there(path):
    """True when the path exists, also as a broken link."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def names_in(folder):
    """The names in a folder; none when there is no such folder."""
    try:
        return os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return []


def in_system_folder(folder):
    """True when the system folder of Claude Code holds a file of an administrator."""
    return any(there(os.path.join(folder, name)) for name in SYSTEM_FILES) \
        or any(name.lower().endswith('.json')
               for name in names_in(os.path.join(folder, SYSTEM_PARTS)))


def in_preferences(folder):
    """True when the managed preferences of macOS, of the computer or of a user, name Claude Code."""
    return any(name == PLIST or there(os.path.join(folder, name, PLIST))
               for name in names_in(folder))


def in_registry():
    """True when the Windows registry has the policy key of Claude Code."""
    import winreg  # Windows only
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            winreg.CloseKey(winreg.OpenKey(hive, REGISTRY_KEY))
        except FileNotFoundError:
            continue
        return True
    return False


def in_wsl():
    """True on Linux below Windows."""
    return 'microsoft' in os.uname().release.lower()


def on_computer():
    """True when this computer has administrator settings, or can have some that the driver cannot
    read (WSL, and a system that Claude Code does not name)."""
    root = os.environ.get(ADMIN_ROOT)
    if root and in_test():
        return in_system_folder(os.path.join(root, 'system')) \
            or in_preferences(os.path.join(root, 'preferences')) \
            or there(os.path.join(root, 'registry'))
    system = 'linux' if sys.platform.startswith('linux') else sys.platform
    if system not in SYSTEM_FOLDERS or in_system_folder(SYSTEM_FOLDERS[system]):
        return True
    if system == 'darwin':
        return in_preferences(PREFERENCES)
    return in_registry() if system == 'win32' else in_wsl()


def login(program, env):
    """The answer of `claude auth status --json`, or {} when the driver cannot read it. Nobody
    stores it: it names the user."""
    folder = tempfile.mkdtemp(prefix='ap-login-')  # no project file changes the answer
    try:
        code, out = common.run_quiet([program, *STATUS_ARGS], cwd=folder, env=env,
                                     timeout=STATUS_TIMEOUT_S, stderr=False)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    try:
        found = json.loads(out) if code == 0 else None
    except ValueError:
        found = None
    return found if isinstance(found, dict) else {}


def from_server(program, env):
    """True when Claude Code can get administrator settings from the server, or keeps some."""
    found = login(program, env)
    folder = found.get('configDirectory')
    if found.get('loggedIn') is not True or found.get('authMethod') != 'claude.ai' \
            or found.get('apiProvider', 'firstParty') != 'firstParty' \
            or found.get('subscriptionType') not in PERSONAL \
            or not (isinstance(folder, str) and os.path.isabs(folder)):
        return True
    return any(there(os.path.join(base, SERVER_CACHE))
               for base in (folder, Path.home() / '.claude'))


def managed(program, env):
    """True when administrator settings apply to a start of `program` in the environment `env`, or
    when the driver cannot exclude them."""
    try:
        return on_computer() or from_server(program, env)
    except OSError:
        return True


# --- the start

def environment(host):
    """The environment of the login status and of the model on the machine `host`
    (`routing.clean_machine`)."""
    env = {name: value for name, value in toolcheck.child_env(host).items()
           if not name.startswith('AUTOPILOT_')}
    return {**env, 'NO_COLOR': '1', 'PYTHONUTF8': '1'}


def brief_text(counts):
    """The text that routes the start: fixed words, and the numbers of COUNTS."""
    return BRIEF + ''.join(f'{label}: {int(counts[key])}\n' for key, label in COUNTS
                           if counts.get(key) is not None)


def route(flow, workdir, counts):
    """The route of a start. A failed one gives the default of the host and one note in the flow
    log. The brief lives only as long as the call."""
    folder = tempfile.mkdtemp(prefix='ap-report-')
    try:
        brief = Path(folder) / BRIEF_FILE
        common.atomic_write(brief, brief_text(counts))
        found = decideroute.route_report(workdir, brief, HOST)
    except OSError:
        found = decideroute.failed_route(HOST, decideroute.FAIL_ERROR, decideroute.BRIEF_REASON)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    decideroute.note_report(flow, found)
    return found


def private(path, flags):
    """An opener for a file of a report model: only the user can read it, from its first byte."""
    return os.open(path, flags, 0o600)


def no_host(workdir):
    """Why no host of the flow can run a report model, or None. It reads no login and no input, so the
    step asks it first."""
    if not enabled():
        return OFF
    if decidecommand.executor_of(workdir) != HOST:
        return OTHER_HOST
    found = toolcheck.lookup(hostenv.headless_of(HOST)[0], routing.clean_machine(workdir))[0]
    return None if found else NO_CLI


def new_start(flow, workdir, counts):
    """What `sessions.launch_reserved` needs for a new report model of the flow, whose supervisor
    works in workdir (a repository root): {'command', 'target', 'route'}. Or {'reason': word}, and
    no model starts. counts: the numbers of the brief (COUNTS).

    `target` is a new random UUID. It is the session target and the value of `--session-id`, so the
    command line of the process has one identifier of this start, and it is no secret.
    """
    reason = no_host(workdir)
    if reason:
        return {'reason': reason}
    host = routing.clean_machine(workdir)
    headless = hostenv.headless_of(HOST)
    program = toolcheck.lookup(headless[0], host)[0]
    if managed(program, environment(host)):
        return {'reason': MANAGED}
    found = route(flow, workdir, counts)
    target = str(uuid.uuid4())
    argv = [program, *headless[1:], *FLAGS, '--session-id', target,
            *hostenv.model_args(HOST, found.get('model'), found.get('effort'))]
    return {'command': {'argv': argv, 'cli_args': [], 'executor': HOST,
                        'runner_command': headless[0], 'policy': load_policy()},
            'target': target, 'route': found}

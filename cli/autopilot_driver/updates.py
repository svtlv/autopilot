"""Tool versions, release lookup and pending or skipped updates."""
import http.client
import json
import os
import re
import shutil
import threading
import time
import urllib.request
from pathlib import Path

from . import common, resources, templaterecord
from .common import CLI_NAMES, ROUTER, state_root


def latest_release(repo, contains=None, timeout=10):
    url = f'https://api.github.com/repos/{repo}/releases?per_page=10'
    version = resources.cli_version()
    agent = f'autopilot-cli/{version}' if version else 'autopilot-cli'
    req = urllib.request.Request(url, headers={'User-Agent': agent,
                                               'Accept': 'application/vnd.github+json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for rel in json.loads(resp.read().decode()):
                tag = rel.get('tag_name', '')
                if rel.get('draft') or (contains and contains not in tag):
                    continue
                return tag
    except (OSError, ValueError):
        return None
    return None


def read_json(url, headers, timeout):
    """The JSON object at url, read with no login; None after an error."""
    version = resources.cli_version()
    agent = f'autopilot-cli/{version}' if version else 'autopilot-cli'
    req = urllib.request.Request(url, headers={'User-Agent': agent, **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return data if isinstance(data, dict) else None


def stable_release(repo, timeout=10):
    """The tag vX.Y.Z of the newest full release; None after an error or for another tag.

    releases/latest, not the list: many pre-releases cannot hide the stable release there."""
    rel = read_json(f'https://api.github.com/repos/{repo}/releases/latest',
                    {'Accept': 'application/vnd.github+json'}, timeout)
    if not rel or rel.get('draft') or rel.get('prerelease'):
        return None
    tag = rel.get('tag_name')
    return tag if isinstance(tag, str) and STABLE_TAG_RE.fullmatch(tag) else None


def manifest_version(url, timeout=10):
    """The `version` N.N.N of a JSON manifest; None after an error or for another value."""
    version = (read_json(url, {}, timeout) or {}).get('version')
    return version if isinstance(version, str) and resources.VERSION_RE.fullmatch(version) else None


def tool_info(name, env=None, fresh=False):
    """{path, version line} of a tool; env: the environment of the lookup and the run.

    The line comes from the record while the tool file is the same, so no process starts.
    fresh (the setup commands) reads it again.
    """
    path = shutil.which(name) if env is None else shutil.which(name, path=env.get('PATH', ''))
    if not path and os.path.isfile(name):  # a file path that PATHEXT does not list (.py on Windows)
        path = name
    if not path:
        return {'path': None, 'version': None}
    stamp = templaterecord.file_stamp(path)  # before the run: an upgrade during it shows later
    version = None if fresh or not stamp else templaterecord.cached_version(path, stamp)
    if version is None:
        code, out = common.run_quiet([path, '--version'], env=env)
        version = out.splitlines()[0] if out else None
        if code == 0 and version and stamp:
            templaterecord.keep_version(path, stamp, version)
    return {'path': path, 'version': version}


# where the newest releases come from: doctor key -> (GitHub repository, tag filter)
UPDATE_SOURCES = {'cli': ('svtlv/ralphex', '-windows'), 'router': ('svtlv/agrouter', None)}
# the CLI takes full releases only; the plugin has no release, so its version is the manifest on
# master, which both marketplaces follow
AUTOPILOT_REPO = 'svtlv/autopilot'
PLUGIN_MANIFEST = (
    'https://raw.githubusercontent.com/svtlv/autopilot/master/plugin/.claude-plugin/plugin.json')
UPDATE_KEYS = (*UPDATE_SOURCES, 'autopilot', 'plugin')
STABLE_TAG_RE = re.compile(r'v\d+\.\d+\.\d+')
MARKETPLACE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')  # never read as an option of a command
ENTRY = common.SCRIPT  # a path only, for the install way: no process starts from it
PLUGIN_COMMANDS = {
    'claude': ('claude plugin marketplace update {}', 'claude plugin update autopilot@{}'),
    'codex': ('codex plugin marketplace upgrade {}', 'codex plugin add autopilot@{}'),
}
UPDATE_INTERVAL = 24 * 3600   # how long a release lookup stays fresh
UPDATE_RETRY = 3600       # a failed lookup (offline, GitHub limit) is retried after an hour


def install_via(path):
    """How a tool was installed, from where it lives: brew, package, script, go or None (unknown).

    brew, package (.deb/.rpm in /usr/bin) and script (the release installers) are the
    supported ways; go marks an old `go install` copy that setup replaces."""
    if not path:
        return None
    where, real = Path(path), str(Path(path).resolve()).replace('\\', '/')
    if '/Caskroom/' in real or '/Cellar/' in real or where.as_posix().startswith(
            ('/opt/homebrew/', '/home/linuxbrew/')):
        return 'brew'
    if where.parent.as_posix() == '/usr/bin':
        return 'package'
    local = os.environ.get('LOCALAPPDATA')
    if where.parent == Path.home() / '.local/bin' or (
            local and where.parent.parent == Path(local) / 'Programs'):
        return 'script'
    gobin = os.environ.get('GOBIN') or Path(os.environ.get('GOPATH') or Path.home() / 'go') / 'bin'
    if where.parent == Path(gobin):
        return 'go'
    return None


def cli_install_via(script=ENTRY):
    """How the user installed this CLI, from its entry file: brew, script or None (unknown)."""
    entry = Path(script).resolve()
    if '/Caskroom/' in entry.as_posix():
        return 'brew'
    lib = entry.parent
    if lib.name != 'lib':
        return None
    local = os.environ.get('LOCALAPPDATA')  # Windows: one install folder, no version folder
    if local and same_folder(lib.parent, Path(local) / 'Programs' / 'autopilot'):
        return 'script'
    shared = os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share'
    data = os.environ.get('AUTOPILOT_DATA_DIR') or Path(shared) / 'autopilot'
    # POSIX: <data>/<version>/lib
    if re.match(r'\d+\.\d+\.\d+', lib.parent.name) and same_folder(lib.parent.parent, data):
        return 'script'
    return None


def same_folder(path, other):
    return os.path.normcase(str(path)) == os.path.normcase(str(Path(other).resolve()))


def plugin_commands(host, marketplace):
    """The commands that update the plugin; none for an unknown host or a bad marketplace name."""
    if not MARKETPLACE_RE.fullmatch(marketplace or ''):
        return []
    return [command.format(marketplace) for command in PLUGIN_COMMANDS.get(host, ())]


def other_copies(name, first):
    """Other copies of a command later on PATH: an upgrade must replace the first one."""
    seen, out = {os.path.normcase(str(Path(first).resolve()))} if first else set(), []
    for folder in os.environ.get('PATH', '').split(os.pathsep):
        found = folder and shutil.which(name, path=folder)
        key = found and os.path.normcase(str(Path(found).resolve()))
        if found and key not in seen:
            seen.add(key)
            out.append(found)
    return out


def version_tag(text):
    """'v1.7.0-windows.4' from 'ralphex v1.7.0-windows.4'; the text itself when no version is in it."""
    m = re.search(r'v?\d+\.\d+\.\d+(?:-[\w.]+)?', text or '')
    return m.group(0) if m else text


def update_cache_path():
    return state_root() / 'updates.json'


def read_update_cache():
    try:
        data = json.loads(update_cache_path().read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_update_cache(data):
    path = update_cache_path()
    try:
        common.atomic_write(path, json.dumps(data, indent=1))
    except OSError:
        pass  # the check still works, it just runs again next time


def lookup_latest(key, timeout):
    if key == 'autopilot':
        return stable_release(AUTOPILOT_REPO, timeout)
    if key == 'plugin':
        return manifest_version(PLUGIN_MANIFEST, timeout)
    repo, contains = UPDATE_SOURCES[key]
    return latest_release(repo, contains, timeout=timeout)


def fetch_latest():
    """{key: newest version or None} for UPDATE_KEYS.

    AUTOPILOT_LATEST="cli=v1,router=v2,autopilot=v3,plugin=4" stands in for GitHub."""
    fake = os.environ.get('AUTOPILOT_LATEST')
    if fake is not None:
        pairs = dict(item.split('=', 1) for item in fake.split(',') if '=' in item)
        return {key: pairs.get(key) or None for key in UPDATE_KEYS}
    found = {}
    threads = [threading.Thread(target=lambda k=key: found.__setitem__(k, lookup_latest(k, 5)),
                                daemon=True) for key in UPDATE_KEYS]
    for t in threads:
        t.start()
    deadline = time.monotonic() + 12  # one limit for all lookups, not one for each
    for t in threads:
        t.join(max(0, deadline - time.monotonic()))
    return {key: found.get(key) for key in UPDATE_KEYS}


def latest_versions(force=False):
    """(latest tags, how they were got: fresh / cached / off, skipped tags per tool).

    The lookup runs at most once per UPDATE_INTERVAL (24h), so each start of a skill costs no
    GitHub request; force (doctor --latest) always asks GitHub.
    """
    cache = read_update_cache()
    skipped = cache.get('skipped') or {}
    interval = UPDATE_INTERVAL
    latest = cache.get('latest') or {}
    complete = all(latest.get(key) for key in UPDATE_KEYS)
    fresh_for = interval if complete else min(interval or 0, UPDATE_RETRY)
    known = all(key in latest for key in UPDATE_KEYS)  # an older CLI wrote fewer keys
    if not force and known and time.time() - cache.get('checked', 0) < fresh_for:
        return latest, 'cached', skipped
    latest = fetch_latest()
    cache.update(checked=time.time(), latest=latest)
    write_update_cache(cache)
    return latest, 'fresh', skipped


def pending_updates(info, latest):
    """Installed tools with a newer release: one entry per tool, newest tag and how to reach it."""
    out = []
    for key, name in (('cli', info['cli'].get('name') or CLI_NAMES[0]), ('router', ROUTER)):
        tool, tag = info.get(key) or {}, latest.get(key)
        have, want = runner_version(tool.get('version')), runner_version(tag)
        if not tool.get('path') or have is None or want is None or want <= have:
            continue
        out.append({'tool': name, 'key': key, 'installed': version_tag(tool['version']),
                    'latest': tag, 'path': tool['path'], 'via': install_via(tool['path']),
                    'other_copies': other_copies(name, tool['path'])})
    for key, fields in (('autopilot', ('path', 'via')), ('plugin', ('host', 'marketplace'))):
        own, tag = info.get(key) or {}, latest.get(key)
        have, want = runner_version(own.get('version')), runner_version(tag)
        if have is None or want is None or want <= have:
            continue
        out.append({'tool': key, 'key': key, 'installed': own['version'], 'latest': tag,
                    **{field: own.get(field) for field in fields}})
    return out


def skip_updates(updates):
    """Do not offer these releases again; a newer release is offered as usual."""
    cache = read_update_cache()
    skipped = cache.get('skipped') or {}
    for item in updates:
        skipped[item['tool']] = item['latest']
    cache['skipped'] = skipped
    write_update_cache(cache)


def runner_version(text):
    """(1, 7, 0, 4) from 'ralphex v1.7.0-windows.4'; None when the version is unknown."""
    m = re.search(r'v?(\d+)\.(\d+)\.(\d+)(?:-windows\.(\d+))?', text or '')
    return tuple(int(g or 0) for g in m.groups()) if m else None

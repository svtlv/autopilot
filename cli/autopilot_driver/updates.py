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
INSTALL_HINT = 'see install.md of the autopilot plugin'  # no command is known: the skill has them
NEW_MAJOR_HINT = '; a new major version: update the skills too, then start a new session'
UPDATE_INTERVAL = 24 * 3600   # how long a release lookup stays fresh
UPDATE_RETRY = 3600       # a failed lookup (offline, GitHub limit) is retried after an hour
CACHE_LOCK_WAIT = 5       # seconds: each holder of the lock only reads and writes the cache
SKIP_NOT_SAVED = 'the skip is not saved: the update cache is busy, not readable or not writable'
SKIP_NO_RELEASE = ('the skip is not saved for {}: the newest release is not known; '
                   'name it as NAME=VERSION')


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


def load_update_cache():
    """The update cache, {} for no file or a bad one; OSError when the file cannot be read."""
    try:
        data = json.loads(update_cache_path().read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {}
    return valid_cache(data) if isinstance(data, dict) else {}


def valid_cache(data):
    """data without a time or a release of a wrong form, so a bad value stops no `doctor`."""
    if not isinstance(data.get('checked', 0), (int, float)):
        del data['checked']
    latest = data.pop('latest', None)
    if isinstance(latest, dict):
        data['latest'] = {key: tag for key, tag in latest.items()
                          if tag is None or isinstance(tag, str)}
    return data


def read_update_cache():
    try:
        return load_update_cache()
    except OSError:
        return {}


def write_update_cache(data):
    path = update_cache_path()
    try:
        common.atomic_write(path, json.dumps(data, indent=1))
    except OSError:
        return False  # the check still works, it just runs again next time
    return True


def skipped_releases(cache):
    """{tool: the releases that the user skipped}; an older CLI wrote one release, no list.

    A value of another form is left out, so a bad entry stops no `doctor`."""
    skipped, out = cache.get('skipped'), {}
    for tool, found in skipped.items() if isinstance(skipped, dict) else ():
        found = [found] if isinstance(found, str) else found
        if isinstance(found, list):
            out[tool] = [release for release in found if isinstance(release, str)]
    return out


def edit_update_cache(change):
    """Read the cache again, change it and write it, all under its lock.

    Gives the written cache, or None when it is not saved.

    A lookup takes seconds, and another session can record a skip during it."""
    try:
        with common.file_lock(update_cache_path().with_suffix('.lock'), wait=CACHE_LOCK_WAIT):
            cache = load_update_cache()  # a failed read must not write over the skips
            change(cache)
            return cache if write_update_cache(cache) else None
    except OSError:  # no lock (a LockTimeout too) or no read: the cache stays as it is
        return None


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


def newest(*tags):
    """The tag of the highest version; None when there is no tag."""
    return max(filter(None, tags), key=lambda tag: runner_version(tag) or (), default=None)


def latest_versions(force=False):
    """(latest tags, how they were got: fresh / cached / off, skipped tags per tool).

    The lookup runs at most once per UPDATE_INTERVAL (24h), so each start of a skill costs no
    GitHub request; force (doctor --latest) always asks GitHub.
    """
    cache = read_update_cache()
    skipped = skipped_releases(cache)
    interval = UPDATE_INTERVAL
    latest = cache.get('latest') or {}
    complete = all(latest.get(key) for key in UPDATE_KEYS)
    fresh_for = interval if complete else min(interval or 0, UPDATE_RETRY)
    known = all(key in latest for key in UPDATE_KEYS)  # an older CLI wrote fewer keys
    if not force and known and time.time() - cache.get('checked', 0) < fresh_for:
        return latest, 'cached', skipped
    # the releases too: a lookup can add one and keep the time of the other lookup
    seen, started = (cache.get('checked', 0), cache.get('latest')), time.time()
    mine = {'checked': started, 'latest': fetch_latest()}

    def save(now):
        if (now.get('checked', 0), now.get('latest')) == seen:  # no other lookup was saved
            now.update(mine)
            return
        # another lookup was saved during this one: the highest release of each tool wins, so the
        # order in which the lookups start and end does not count
        other = now.get('latest') or {}
        saved = now.get('checked', 0)
        now.update(checked=max(started, saved if saved <= time.time() else 0),
                   latest={key: newest(mine['latest'].get(key), other.get(key))
                           for key in UPDATE_KEYS})

    current = edit_update_cache(save)
    if current is None:  # not saved: another session can still have written during the lookup
        current = read_update_cache()
        save(current)
    latest = {key: current['latest'].get(key) for key in UPDATE_KEYS}
    return latest, 'fresh', skipped_releases(current) or skipped  # skips only grow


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
        if key == 'autopilot' and want[0] > have[0]:
            out[-1]['new_major'] = True  # the loaded skills can refuse a new major version
        if key == 'plugin':
            out[-1]['commands'] = plugin_commands(own.get('host'), own.get('marketplace'))
            if not out[-1]['commands']:
                out[-1]['note'] = INSTALL_HINT
    return out


def update_fix(update):
    """The fix text of the optional item of a pending update."""
    if update['key'] == 'autopilot':
        if update['via'] == 'brew':
            # a plain `brew upgrade` can install a major version that the plugin refuses
            fix = f'upgrade it: check the version of the cask first, {INSTALL_HINT}'
        elif update['via'] == 'script':
            # with no pin, the script installs the newest release, which the plugin can refuse
            fix = ('upgrade it: run the install script of your system with '
                   f"AUTOPILOT_VERSION={update['latest']}, {INSTALL_HINT}")
        else:
            fix = f'upgrade it the way you installed it: {INSTALL_HINT}'
        return fix + NEW_MAJOR_HINT if update.get('new_major') else fix
    if update['key'] == 'plugin':
        if not update['commands']:
            return f'upgrade it: {INSTALL_HINT}'
        commands = ' and then '.join(f'`{command}`' for command in update['commands'])
        return f'upgrade it: run {commands}; a new session loads it'
    return 'upgrade it: `autopilot tools` shows the install command'


def add_options(parser):
    """The update options of `doctor`."""
    parser.add_argument('--latest', action='store_true', help='look up latest releases on GitHub')
    parser.add_argument('--updates', action='store_true',
                        help='report newer releases of the runner, router, CLI and plugin '
                             '(looked up once a day)')
    parser.add_argument('--skip-updates', nargs='*', metavar='NAME',
                        help='stop offering the releases --updates reports now; with names, only '
                             'those of these tools; NAME=VERSION skips that release, also when a '
                             'newer one is out')
    parser.add_argument('--plugin-version', help='the version of the loaded plugin')
    parser.add_argument('--plugin-host', choices=tuple(PLUGIN_COMMANDS),
                        help='the agent host that loaded the plugin')
    parser.add_argument('--plugin-marketplace', help='the marketplace of the loaded plugin')


def report(info, args):
    """Add to a doctor report how each tool was installed, the CLI and the loaded plugin, and
    the update check when args ask for it."""
    for key in ('cli', 'router'):
        if info[key]['path']:
            info[key]['via'] = install_via(info[key]['path'])
    info['autopilot'] = {'version': resources.cli_version(), 'path': str(ENTRY),
                         'via': cli_install_via()}
    if args.plugin_version:  # the CLI reads no file of the plugin: the skill says what it loaded
        info['plugin'] = {'version': args.plugin_version, 'host': args.plugin_host,
                          'marketplace': args.plugin_marketplace}
    skip = args.skip_updates  # None: no skip; an empty list: skip all
    if not (args.latest or args.updates or skip is not None):
        return
    if info['host']['network_disabled'] and not args.latest:
        info['updates_check'] = 'offline'
        if skip is not None:  # a skip needs no network: the releases of the cache serve
            try:
                cached = load_update_cache().get('latest') or {}
            except OSError:  # with no releases, a skip by name would save nothing and say nothing
                info['updates_skip_error'] = SKIP_NOT_SAVED
            else:
                save_skip(info, skip, pending_updates(info, cached), cached)
        return
    latest, how, skipped = latest_versions(force=args.latest)
    info['updates_check'] = how if any(latest.values()) or how == 'off' else 'offline'
    if how != 'off':
        info['latest'] = latest
    updates = pending_updates(info, latest)
    if skip is not None:  # after a failed save, report only what the cache held before
        skipped = save_skip(info, skip, updates, latest) or skipped
    info['updates'] = [u for u in updates if not was_skipped(u, skipped)]
    info['updates_skipped'] = [u for u in updates if was_skipped(u, skipped)]


def was_skipped(update, skipped):
    """The user skipped this release or a higher one: a cache can hold an older release."""
    # the user can name a release with no `v`; the text after it still counts (v2.0.0-rc1)
    releases = [release.removeprefix('v') for release in skipped.get(update['tool'], ())]
    want = runner_version(update['latest'])
    return update['latest'].removeprefix('v') in releases or any(
        (runner_version(release) or ()) > want for release in releases)


def save_skip(info, names, updates, latest):
    """Record the releases of `--skip-updates`; the skips of the cache, None when not saved."""
    skipped = skip_updates(chosen_releases(names, updates))
    unknown = unknown_releases(names, latest)
    if skipped is None:
        info['updates_skip_error'] = SKIP_NOT_SAVED
    elif unknown:
        info['updates_skip_error'] = SKIP_NO_RELEASE.format(', '.join(unknown))
    return skipped


def unknown_releases(names, latest):
    """The names with no =VERSION whose newest release latest does not have."""
    keys = {**dict.fromkeys(CLI_NAMES, 'cli'), ROUTER: 'router',
            'autopilot': 'autopilot', 'plugin': 'plugin'}
    return [tool for tool, _, release in (name.partition('=') for name in names)
            if not release and not latest.get(keys.get(tool))]


def chosen_releases(names, updates):
    """The releases that `--skip-updates` names: {tool, latest} each; all of updates for no name.

    NAME=VERSION is the release that the user saw. A lookup after the offer can find a newer one,
    and that one stays in the offer."""
    if not names:
        return updates
    pending = {u['tool']: u['latest'] for u in updates}
    wanted = (name.partition('=')[::2] for name in names)  # one tool can be there two times
    return [{'tool': tool, 'latest': release or pending[tool]}
            for tool, release in wanted if release or tool in pending]


def skip_updates(updates):
    """Do not offer these releases again; each other release is offered as usual.

    The cache keeps each skipped release, so a late reply to an older offer removes no skip.
    Gives the skips that the cache holds now, or None when it did not take them."""
    def change(cache):
        skipped = skipped_releases(cache)
        for item in updates:
            releases = skipped.setdefault(item['tool'], [])
            if item['latest'] not in releases:
                releases.append(item['latest'])
        cache['skipped'] = skipped

    saved = edit_update_cache(change)
    return None if saved is None else skipped_releases(saved)


def runner_version(text):
    """(1, 7, 0, 4) from 'ralphex v1.7.0-windows.4'; None when the version is unknown."""
    m = re.search(r'v?(\d+)\.(\d+)\.(\d+)(?:-windows\.(\d+))?', text or '')
    return tuple(int(g or 0) for g in m.groups()) if m else None

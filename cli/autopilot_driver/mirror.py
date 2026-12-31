"""The state mirror: a copy of the flow and session records in <git common dir>/autopilot-mirror/,
and the restore of the records that the state folder lost.

The mirror has the layout of the state folder: flows/<flow>/ and sessions/<id>/, with the files
of MIRRORED and NUMBERED only (no lease, no lock), and the subfolders of the NESTED folders (the
decisions/<id>/ folders of the decision models, with one more level: decisions/<id>/out/; the
changes/<id>/ folders with the plans before a change request; the merges/<id>/ folders with the
saved work of an open merge, with one more level: merges/<id>/files/).
Importing this module puts its functions into the hooks of common (on_written, on_appended,
on_removed, on_missing, on_lost,
on_listed, on_sessions). A mirror problem never fails the state write or read that
led to it.

A log line is appended to the mirror log, never copied over it, so a log that starts again after
a loss does not replace the long mirror log. A restore adds only the missing files, and a log
that is shorter than its mirror. `restore_record` is the one restore that replaces a file: the
damaged `decision.json` of a decision, which stays beside the new one.

AUTOPILOT_MIRROR_FENCE (test only) limits the mirror to the Git folders below that folder.
"""
import contextlib
import json
import os
import re
import shutil
import threading
from pathlib import Path

from . import common, decidestore

MIRROR_DIR = 'autopilot-mirror'
FENCE = 'AUTOPILOT_MIRROR_FENCE'
# kind (the folder below the state root): the identity file, the mirrored files, the folders
# whose files are all mirrored
MIRRORED = {
    'flows': ('flow.json', ('flow.json', 'decisions.jsonl', 'backlog.json', 'seen.json',
                            'accepted-design.md', 'wake.json', 'conductor.json',
                            'changes.jsonl', 'epic-explain.md', 'epic-seen.md', 'pr-body.md',
                            'side.json', 'retry.json', 'explanation.md', 'bus.json'),
              ('questions', 'ops', 'backlog')),
    'sessions': ('session.json', ('session.json', 'state.json', 'decisions.jsonl', 'guard.json',
                                  'switch.json', 'chat-account.json', 'draft.md',
                                  'owner-stop.json'), ('ops',)),
}
# kind: the folders whose subfolders hold plain files, each one mirrored (decisions/<id>/job.md,
# changes/<id>/<story>.md), and plain folders of plain files one level deeper
# (decisions/<id>/out/result.json, merges/<id>/files/<hash>-app.py.staged)
NESTED = {'flows': ('decisions', 'changes', 'merges')}
# kind: the mirrored files with a number in the name: the plan of each round and its explanation,
# and the explanation of each draft
NUMBERED = {'flows': re.compile(r'(?:plan-explain|plan-round|draft-explain|blocked)-[0-9]+\.md')}
DAMAGED_SUFFIX = '.damaged'  # the damaged record that a restore keeps: decision.json.damaged

_mirrors = {}  # state folder of a flow or session: its mirror folder
_checkouts = {}  # current folder: the common Git folder of its repository
# on: set while a restore writes (it is no news for the mirror); path: the file that `lost` restores
_busy = threading.local()


def _root():
    return Path(os.path.abspath(common.state_root()))


def _plain(name):
    """False for the temp file of a write and for a lock."""
    return not name.startswith('.') and not name.endswith(('.lock', '.takeover'))


def _numbered(kind, name):
    return kind in NUMBERED and bool(NUMBERED[kind].fullmatch(name))


def _locate(path):
    """(kind, the flow or session folder, the path inside it) of a mirrored state file, or None."""
    path = Path(os.path.abspath(path))
    for kind, (_, files, folders) in MIRRORED.items():
        for depth in (1, 2, 3, 4):
            if len(path.parts) < depth + 3 or path.parts[-depth - 2] != kind:
                continue
            rel = path.parts[-depth:]
            if depth == 1:
                wanted = rel[0] in files or _numbered(kind, rel[0])
            elif depth == 2:
                wanted = rel[0] in folders and _plain(rel[1])
            else:
                wanted = rel[0] in NESTED.get(kind, ()) and all(_plain(name) for name in rel[1:])
            folder = path.parents[depth - 1]
            if wanted and folder.parent.parent == _root():
                return kind, folder, '/'.join(rel)
    return None


def _allowed(git_dir):
    """The Git folder exists and, with a fence (test only), lies below it."""
    if not git_dir.is_dir():
        return False
    fence = os.environ.get(FENCE)
    if not fence:
        return True
    try:
        git_dir.resolve().relative_to(Path(fence).resolve())
    except ValueError:
        return False
    return True


def _fenced_off():
    """Test only: the fence folder is empty or missing, so no Git folder is below it. This answer
    needs no Git process, and most tests write their state with such a fence."""
    fence = os.environ.get(FENCE)
    if not fence:
        return False
    try:
        with os.scandir(fence) as entries:
            return next(entries, None) is None
    except OSError:
        return True


def _checkout():
    """The common Git folder of the current folder, or None."""
    cwd = os.getcwd()
    if cwd not in _checkouts:
        found = common.git_common_dir(cwd)
        if found is None:
            return None
        _checkouts[cwd] = found
    return _checkouts[cwd]


def _recorded_git_dir(kind, folder):
    """The common Git folder that the records of a flow or session name, or None."""
    info = common.read_json(folder / MIRRORED[kind][0])
    if not isinstance(info, dict):
        return None
    flow = info
    if kind == 'sessions':
        name = info.get('flow') or ''
        flow = common.read_json(folder.parent.parent / 'flows' / name / 'flow.json') \
            if common.FLOW_ID_RE.fullmatch(name) else None
    if isinstance(flow, dict) and flow.get('git_dir'):
        return Path(flow['git_dir'])
    repo = info.get('repo')
    return common.git_common_dir(repo) if repo and Path(repo).is_dir() else None


def mirror_of(kind, folder):
    """The mirror folder of a flow or session folder, or None (no repository, or fenced off).

    The Git folder is found once for each folder. A folder that lost its records uses the mirror
    of the current repository, when that mirror knows it.
    """
    if _fenced_off():
        return None
    found = _mirrors.get(str(folder))
    if found is None:
        git_dir = _recorded_git_dir(kind, folder)
        if git_dir is None:
            git_dir = _checkout()
            # the fence first: a fenced mirror is not even read
            if git_dir is None or not _allowed(git_dir) or not (
                    git_dir / MIRROR_DIR / kind / folder.name / MIRRORED[kind][0]).is_file():
                return None
        found = _mirrors[str(folder)] = git_dir / MIRROR_DIR / kind / folder.name
    return found if _allowed(found.parents[2]) else None


def _records(kind, folder):
    """The mirrored files that folder holds, the identity file last: a copy that a kill stops
    has no identity file, so it runs again."""
    identity, files, folders = MIRRORED[kind]
    out = [name for name in files if name != identity and (folder / name).is_file()]
    out += sorted(p.name for p in folder.iterdir() if _numbered(kind, p.name) and p.is_file())
    for sub in folders:
        if (folder / sub).is_dir():
            out += [f'{sub}/{p.name}' for p in sorted((folder / sub).iterdir())
                    if _plain(p.name) and p.is_file()]
    for sub in NESTED.get(kind, ()):
        inner = [d for d in sorted((folder / sub).iterdir()) if _plain(d.name) and d.is_dir()] \
            if (folder / sub).is_dir() else []
        for d in inner:
            out += [f'{sub}/{d.name}/{p.name}' for p in sorted(d.iterdir())
                    if _plain(p.name) and p.is_file()]
            out += [f'{sub}/{d.name}/{e.name}/{p.name}' for e in sorted(d.iterdir())
                    if _plain(e.name) and e.is_dir()
                    for p in sorted(e.iterdir()) if _plain(p.name) and p.is_file()]
    return out + ([identity] if (folder / identity).is_file() else [])


def _copy_all(kind, folder, target):
    for rel in _records(kind, folder):
        common.atomic_write(target / rel, (folder / rel).read_bytes())


def _state_file(path):
    """(kind, folder, rel, mirror folder, True when the mirror has no copy of the folder yet) of
    a state file to mirror now, or None."""
    if getattr(_busy, 'on', False):
        return None
    found = _locate(path)
    if found is None:
        return None
    kind, folder, rel = found
    target = mirror_of(kind, folder)
    if target is None:
        return None
    return kind, folder, rel, target, not (target / MIRRORED[kind][0]).is_file()


def written(path, raw):
    with contextlib.suppress(Exception):  # a mirror problem never fails the state write
        found = _state_file(path)
        if found is None:
            return
        kind, folder, rel, target, new = found
        if not new:
            common.atomic_write(target / rel, raw)
        elif (folder / MIRRORED[kind][0]).is_file():  # the identity file came: copy the rest
            _copy_all(kind, folder, target)


def appended(path, obj):
    with contextlib.suppress(Exception):
        found = _state_file(path)
        if found is None:
            return
        kind, folder, rel, target, new = found
        if new:
            if (folder / MIRRORED[kind][0]).is_file():
                _copy_all(kind, folder, target)
        elif (target / rel).is_file():
            common.append_jsonl(target / rel, obj)
        else:
            common.atomic_write(target / rel, Path(path).read_bytes())


def removed(path):
    """The driver deletes path on purpose (a finished journal, a session folder): the mirror
    loses it too."""
    with contextlib.suppress(Exception):
        path = Path(os.path.abspath(path))
        if path.parent == _root() / 'sessions':
            target = mirror_of('sessions', path)
            if target is not None:
                shutil.rmtree(target, ignore_errors=True)
            return
        found = _state_file(path)
        if found is not None:
            _, _, rel, target, _ = found
            (target / rel).unlink()


def _source(kind, folder):
    """The mirror folder to restore folder from, or None when no mirror holds it."""
    target = mirror_of(kind, folder)
    return target if target and (target / MIRRORED[kind][0]).is_file() else None


def _put_back(src, dest):
    """Copy one lost file back; True when it wrote it. A log also comes back when it is shorter
    than its mirror, under its append lock, so a new line is never written over. The caller holds
    restore.lock."""
    log = dest.name.endswith('.jsonl')
    if log:
        common.make_dirs(dest.parent)
    with common.file_lock(dest.with_name(dest.name + '.lock')) if log \
            else contextlib.nullcontext():
        if dest.exists() and (not log or dest.stat().st_size >= src.stat().st_size):
            return False
        common.atomic_write(dest, src.read_bytes())
    return True


def _restore_files(kind, source, folder):
    """Copy the lost files of one folder back; returns how many."""
    count = 0
    _busy.on = True
    try:
        for rel in _records(kind, source):
            count += _put_back(source / rel, folder / rel)
    finally:
        _busy.on = False
    _mirrors[str(folder)] = source
    return count


def _sessions_of(source, flow):
    """The mirrored sessions of the flow, in the mirror that holds source."""
    root = source.parents[1] / 'sessions'
    return [d for d in (sorted(root.iterdir()) if root.is_dir() else [])
            if common.read_dict(d / 'session.json').get('flow') == flow]


def restore(kind, folder):
    """Restore a flow (with its sessions) or a session that has no identity file; True when files
    came back. A session of a lost flow restores the whole flow. One lock for all restores of a
    mirror, and one recovery decision for each restore."""
    identity = MIRRORED[kind][0]
    source = _source(kind, folder)
    if source is None:
        return False
    if kind == 'sessions':
        flow = (common.read_json(source / identity, {}) or {}).get('flow') or ''
        if common.FLOW_ID_RE.fullmatch(flow):
            flow_folder = folder.parent.parent / 'flows' / flow
            if not (flow_folder / 'flow.json').exists() and restore('flows', flow_folder) \
                    and (folder / identity).is_file():
                return True
    with common.file_lock(source.parents[1] / 'restore.lock'):
        if (folder / identity).exists():  # another process restored it meanwhile
            return True
        count = _restore_files(kind, source, folder)
        sessions = 0
        if kind == 'flows':
            for src in _sessions_of(source, folder.name):
                other = folder.parent.parent / 'sessions' / src.name
                if not (other / 'session.json').exists():
                    count += _restore_files('sessions', src, other)
                    sessions += 1
    what = f'flow {folder.name} and {sessions} session(s)' if kind == 'flows' \
        else f'session {folder.name}'
    log_to = folder
    if kind == 'sessions':
        flow = (common.read_json(folder / identity, {}) or {}).get('flow') or ''
        if common.FLOW_ID_RE.fullmatch(flow) and \
                (folder.parent.parent / 'flows' / flow / 'flow.json').is_file():
            log_to = folder.parent.parent / 'flows' / flow
    common.log_decision(log_to, kind='recovery', by='autopilot', restored=True,
                        text=f'restored {what} from the state mirror ({count} files)',
                        reason=f'{identity} was missing in the state folder')
    return True


def missing(folder):
    if getattr(_busy, 'on', False):  # a restore reads: its lock is not reentrant
        return False
    with contextlib.suppress(Exception):  # no restore: the caller reports the unknown record
        folder = Path(os.path.abspath(folder))
        kind = folder.parent.name
        if kind not in MIRRORED or folder.parent.parent != _root() \
                or not common.FLOW_ID_RE.fullmatch(folder.name) \
                or (folder / MIRRORED[kind][0]).exists():
            return False
        return restore(kind, folder)
    return False


def lost(path):
    """Restore one lost mirrored file of a flow or session folder that has its identity file
    (`restore` does nothing for such a folder); True when the file is there now.

    `log_decision` calls this for a lost log, also for the note of the restore. So the note comes
    after restore.lock is free (it is not reentrant), and a call for the file that this thread
    restores now does nothing. The note of another file can restore a lost log first."""
    with contextlib.suppress(Exception):  # no restore: the caller reads no file
        path = Path(os.path.abspath(path))
        outer = getattr(_busy, 'path', None)
        if getattr(_busy, 'on', False) or path == outer:
            return False
        _busy.path = path
        try:
            return _restore_lost(path)
        finally:
            _busy.path = outer
    return False


def _restore_lost(path):
    found = _locate(path)
    if found is None:
        return False
    kind, folder, rel = found
    source = _source(kind, folder)
    if source is None or not (source / rel).is_file():
        return False
    with common.file_lock(source.parents[1] / 'restore.lock'):
        _busy.on = True
        try:
            if not _put_back(source / rel, path):  # another process or a new line came first
                return True
        finally:
            _busy.on = False
    common.log_decision(folder, kind='recovery', by='autopilot', restored=True,
                        text=f'restored {rel} from the state mirror',
                        reason=f'{rel} was missing in the state folder')
    return True


def listed(folder):
    """Restore each lost file of one mirrored subfolder of a flow or session folder, such as
    questions/: its reader takes the files that are there, so it does not ask for a lost one."""
    if getattr(_busy, 'on', False):
        return
    with contextlib.suppress(Exception):  # no restore: the caller reads what is there
        folder = Path(os.path.abspath(folder))
        kind, parent = folder.parent.parent.name, folder.parent
        if kind not in MIRRORED or folder.name not in MIRRORED[kind][2] \
                or parent.parent != _root() / kind:
            return
        source = _source(kind, parent)
        if source is None or not (source / folder.name).is_dir():
            return
        gone = [p for p in sorted((source / folder.name).iterdir())
                if _plain(p.name) and not (folder / p.name).exists()]
        if not gone:
            return
        log = parent / 'decisions.jsonl'
        if not log.is_file():  # first: a new short log would hide the rules of the mirror
            lost(log)
        for src in gone:
            lost(folder / src.name)


def _record_copy(path, flow, did):
    """The bytes of the mirrored record at path, or None when they are no valid record of this
    decision."""
    try:
        raw = path.read_bytes()
        return raw if decidestore.valid(json.loads(raw), flow, did) else None
    except (OSError, ValueError):
        return None


def restore_record(flow, did):
    """Restore `decision.json` of one decision while `flow.json` exists (`missing` does nothing
    then); True when the record can be read now.

    It replaces a missing or a damaged record only. After an access error the file can be a good
    record, so it stays. The caller holds no record lock: the locks are not reentrant. A busy lock
    raises LockTimeout, as each step of `decide.advance` does: it does not mean "no copy"."""
    try:
        folder = Path(os.path.abspath(common.flow_dir(flow)))
        source = _source('flows', folder)
        rel = f'decisions/{did}/{decidestore.RECORD}'
        if source is None or _record_copy(source / rel, flow, did) is None:
            return False  # before the lock: it would make the folder of an unknown decision
        # the read asks `missing` for a lost flow, which takes restore.lock: so it comes before it
        with decidestore.record_lock(flow, did):
            rec, why = decidestore.read_safe(flow, did)
            if rec or why == decidestore.DENIED:
                return bool(rec)
            with common.file_lock(source.parents[1] / 'restore.lock'):
                why = _put_record(source / rel, folder / rel, flow, did)
            if why:
                common.log_decision(folder, kind='recovery', by='autopilot', restored=True,
                                    text=f'restored {rel} from the state mirror',
                                    reason=f'{rel} was {why} in the state folder')
            return decidestore.read_safe(flow, did)[0] is not None
    except common.LockTimeout:
        raise
    except Exception:  # a mirror problem never fails the read that led to it
        return False


def _put_record(copy, path, flow, did):
    """Put the mirrored record at copy in the place of the record at path; the reason class of
    the old one, or None when nothing was written. The caller holds both locks."""
    raw = _record_copy(copy, flow, did)
    _busy.on = True  # no news for the mirror, and no second restore under restore.lock
    try:
        why = decidestore.read_safe(flow, did)[1]
        if raw is None or why not in (decidestore.MISSING, decidestore.DAMAGED):
            return None
        if why == decidestore.DAMAGED:
            common.atomic_write(path.with_name(path.name + DAMAGED_SUFFIX), path.read_bytes())
        common.atomic_write(path, raw)
        return why
    finally:
        _busy.on = False


def mirrored_flows(git_dir):
    """{flow id: its flow.json} of the mirror of the common Git folder git_dir, with no restore."""
    root = Path(git_dir) / MIRROR_DIR / 'flows'
    if not _allowed(Path(git_dir)) or not root.is_dir():
        return {}
    return {folder.name: common.read_json(folder / MIRRORED['flows'][0])
            for folder in sorted(root.iterdir())}


def sessions(flow):
    """Restore each mirrored session of the flow that has no session.json: it was lost alone,
    or a kill stopped the restore of its flow."""
    with contextlib.suppress(Exception):
        if not common.FLOW_ID_RE.fullmatch(flow or ''):
            return
        source = _source('flows', _root() / 'flows' / flow)
        root = source.parents[1] / 'sessions' if source else None
        for src in sorted(root.iterdir()) if root and root.is_dir() else ():
            folder = _root() / 'sessions' / src.name
            if (folder / 'session.json').exists() or \
                    common.read_dict(src / 'session.json').get('flow') != flow:
                continue
            _mirrors[str(folder)] = src  # known: no need for the current repository
            restore('sessions', folder)


def restore_lost(flow):
    """Bring back from the mirror what the flow lost in parts: `load_flow` brings back a whole flow
    folder only. A lost session must be back before a reader takes the sessions of the flow, else an
    older session of a resume chain shows."""
    # the flow log first: each later restore writes a line into it, and a new short log would hide
    # the rules and the decisions of the mirror
    _bring_back(common.flow_dir(flow), 'decisions.jsonl', 'conductor.json', 'side.json')
    common.on_sessions(flow)


def restore_session(folder):
    """Bring back the lost log and state of a session folder. The log first, as in `restore_lost`: a
    log with a line stays."""
    _bring_back(folder, 'decisions.jsonl', 'state.json')


def _bring_back(folder, *names):
    for name in names:
        if not (folder / name).is_file():
            common.on_lost(folder / name)


common.on_written = written
common.on_appended = appended
common.on_removed = removed
common.on_missing = missing
common.on_lost = lost
common.on_listed = listed
common.on_sessions = sessions

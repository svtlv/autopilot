"""The side work of a flow: the record `<flow folder>/side.json` and the folder `side/<id>/`.

The user asks for work beside the flow, and the chat starts a background subagent for it. The driver
keeps one record of each task, with fixed fields only: ids, fixed words, numbers, hashes and paths.
The brief and the result are text of the user. They stay in files of the task folder, and only
`show` prints a part of the result.

    start ─► `starting` ─► `running` ─► `ended` ─► `done`        (the chat calls start and done)
                │              │          ▲
                │              └──────────┘  the driver sees `result.txt` (refresh)
                └──► `stopped` ◄── `flow stop` marks a `starting` or `running` task

    id        `s<N>`, counted under the lock of the record
    work      the work place: kind `none`, `worktree` (path, repo, base, base_sha, branch, target,
              channel) or `dir`. `target` is the branch of the base at the start: the clean-up looks
              for the merged work there. With no target (a commit, a tag or a detached `HEAD`), it
              stays. `channel` is the common Git folder of `repo`: the team chat needs it after the
              repository is gone
    route     `{host, model, effort, source}`: fixed words only, never the text of agrouter. `start`
              routes the brief (type `side`) after the task is `running`; a kill during the call
              leaves a `running` task with the host only (the host default)
    result    `side/<id>/result.txt`: the subagent writes it as its last act. A file that is not
              empty and has not changed for QUIET_S seconds ends the task (`refresh`)
    secret    the result holds a secret or the name of a secret key (`show` prints no text then)

The subagent of a task is on the team chat too. After the route, `start` writes the command
`autopilot-bus` of the task into `side/<id>/bin/` and adds the chat rules to `brief.md`, so the
route sees the brief of the user only. The shim holds the task folder only (`busside`).

`ran` is the time at which the task reached `running`. The team chat needs it: a task that ended
before its start fact went out still gets its two facts (`busfacts`).

The record is written before the work place is made (`starting`). A kill in between leaves a task
with the worktree that `flow stop`, `done` and `clean` find again. The driver never deletes
`side.json` or a folder `side/<id>/`: a task that cannot start is taken out of the record only.
`done` keeps a worktree; `cleanup.remove_side` removes it.

Layer: it imports `busrules`, `busshim`, `common`, `decidejob`, `flows`, `gitlock`, `ini`,
`routing`, `sideplace` and `worktree`. `busfacts`, `busside`, `busview`, `placeuse`, `cleanup`,
`flowcmd` and `sidecli` import it, so it never imports them.
"""
import contextlib
import json
import os
import re

from . import busrules, busshim, common, decidejob, ini, routing, sideplace
from .backlog import same_path
from .flows import PENDING, QUIET_STATES, STOP_STATES, FlowError, require_flow
from .gitlock import places_lock
from .worktree import bytes_state, dirty_snapshot, without_runner

RECORD = 'side.json'
LOCK = 'side.lock'  # held while an id is counted or the record changes
FOLDER = 'side'  # the folder of the tasks: side/<id>/
BRIEF, RESULT = 'brief.md', 'result.txt'
BIN = 'bin'  # the command of the team chat of a task: side/<id>/bin/
STATES = ('starting', 'running', 'ended', 'done', 'stopped')
OPEN = ('starting', 'running')
HOSTS = ('claude', 'codex')
ID_RE = re.compile(r's[0-9]+')
BRIEF_CHARS = 20000  # the longest brief
READ_BYTES = 1024 * 1024  # the most that `show` and `done --result-file` read
SHOW_CHARS = 4000  # `show` cuts the text here
CUT = ' ... (cut)'
# A running task has "no sign of life" after this time: the default of `flow next --timeout`
# (the flow wait setting; a test pins the two together). Story 4 uses `stale` for recovery.
STALE_S = 6900
QUIET_S = 5  # a result file that changed more recently is still being written
WORK_KEYS = ('kind', 'path', 'repo', 'base', 'base_sha', 'branch')
TARGET = 'target'  # of `work`, for the clean-up only: no output shows it
CHANNEL = 'channel'  # of `work`, for the team chat only: no output shows it
OUT_KEYS = ('id', 'state', 'work', 'route', 'started', 'ended', 'done', 'result_size', 'secret',
            'checkout_changed', 'cleaned', 'worktree_removed')
CHECKOUT_NOTE = ('the task has no work place: its brief must tell the subagent to change no file '
                 'in the repository of the flow')
CHECKOUT_WARNING = ('the status of the flow checkout changed since the task started: check it')
SECRET_NOTE = ('the result holds a secret or the name of a secret key, so it is not shown: tell '
               'the user to read the result file')


# the record ----------------------------------------------------------------------------------

def record_path(flow):
    return common.flow_dir(flow) / RECORD


def task_dir(flow, sid):
    return common.flow_dir(flow) / FOLDER / sid


def result_path(flow, sid):
    return task_dir(flow, sid) / RESULT


def _number(sid):
    return int(sid[1:])


def tasks_of(flow):
    """{id: task} of the record, in the order of the ids. A lost state folder comes back from the
    mirror (`flow.json` is the mark of a lost folder); a bad entry is left out."""
    folder = common.flow_dir(flow)
    if not (folder / 'flow.json').is_file():
        common.on_missing(folder)
    data = common.read_json(folder / RECORD)
    found = data.get('tasks') if isinstance(data, dict) else None
    if not isinstance(found, dict):
        return {}
    return {sid: found[sid] for sid in sorted((s for s in found if ID_RE.fullmatch(str(s))
                                               and isinstance(found[s], dict)), key=_number)}


@contextlib.contextmanager
def edit(flow):
    """The tasks of the flow under `side.lock`: written back when the block ends with no error."""
    folder = common.flow_dir(flow)
    with common.file_lock(folder / LOCK):
        tasks = tasks_of(flow)
        yield tasks
        common.write_json(folder / RECORD, {'tasks': tasks})


def get(flow, sid):
    """The task sid, or a FlowError for a bad id and for an unknown task."""
    if not ID_RE.fullmatch(str(sid)):
        raise FlowError(f'bad side task id {sid!r}: it looks like s<N>')
    task = tasks_of(flow).get(sid)
    if task is None:
        raise FlowError(f'unknown side task {sid} in flow {flow}: side list shows the tasks')
    return task


def update_task(flow, sid, **fields):
    """Set fixed fields of one task under the lock (`cleanup.remove_side` records `cleaned`)."""
    with edit(flow) as tasks:
        if sid in tasks:
            tasks[sid].update(fields)


def _new_task(sid, host, work, checkout):
    return {'id': sid, 'state': 'starting', 'work': work, 'route': {'host': host},
            'started': common.now(), 'ran': None, 'ended': None, 'done': None, 'result_size': None,
            'secret': None, 'checkout_state': checkout, 'checkout_changed': None, 'cleaned': None,
            'worktree_removed': False}


def may_roll_back(task):
    """True for a task that a failed start can still take out of the record: it did not reach
    `running`. The next task then gets its id."""
    return not task.get('ran') and task.get('state') in ('starting', 'stopped')


def public(flow, task, now=None):
    """The fixed fields of a task for an output: no text, and no hash of the checkout."""
    out = {key: task.get(key) for key in OUT_KEYS}
    out['work'] = {key: (task.get('work') or {}).get(key) for key in WORK_KEYS}
    out['route'] = dict(task.get('route') or {})
    out['result_file'] = str(result_path(flow, task['id']))
    out['stale'] = stale(flow, task, now)
    return out


# the checks before a write -------------------------------------------------------------------

def check_brief(text, repo):
    """The brief as it is stored. A FlowError for a text that is empty, too long, no UTF-8, or has
    a NUL character, a secret or the name of a secret key. No error names a part of the text."""
    text = (text or '').strip()
    if not text:
        raise FlowError('the brief is empty: write the task into the brief file')
    if len(text) > BRIEF_CHARS:
        raise FlowError(f'the brief has {len(text)} characters: at most {BRIEF_CHARS}')
    if '\0' in text:
        raise FlowError('the brief has a NUL character: give plain text')
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        raise FlowError('the brief is not valid UTF-8') from None
    if ini.names_secret(text) or decidejob.secret_in(text, decidejob.known_secrets(repo)):
        raise FlowError('the brief holds a secret or the name of a secret key (such as password '
                        'or api_key): nothing is stored. Write it without them')
    return text + '\n'


def check_flow(flow, info):
    """A FlowError when the flow takes no side task: it waits for triage, stops or ended."""
    if info.get('kind') == PENDING:
        raise FlowError(f'flow {flow} waits for triage: record its kind first, then start side '
                        'work')
    if info.get('state') in QUIET_STATES:
        raise FlowError(f"flow {flow} is {info['state']}: it takes no new side task")


def check_options(host, worktree, repo, base, dir_):
    if host not in HOSTS:
        raise FlowError(f"bad host {host!r}: use {' or '.join(HOSTS)}")
    if worktree and dir_:
        raise FlowError('--worktree and --dir exclude each other: pick one work place')
    if (repo or base) and not worktree:
        raise FlowError('--repo and --base need --worktree: they name the new worktree')


def plan_place(flow, info, worktree, repo, base, dir_):
    """The checked work place of a new task, with nothing made: the `work` fields."""
    work = dict.fromkeys((*WORK_KEYS, TARGET, CHANNEL))
    work['kind'] = 'none'
    if dir_:
        work.update(kind='dir', path=str(sideplace.check_dir(flow, dir_)))
    elif worktree:
        top = sideplace.check_repo(flow, repo) if repo else str(info['repo'])
        own = same_path(top, info['repo'])
        ref, sha = sideplace.resolve_base(top, base, info.get('base_branch') if own else None)
        work.update(kind='worktree', repo=top, base=ref, base_sha=sha,
                    target=sideplace.target_of(top, ref),
                    channel=str(common.git_common_dir(top) or ''))
    return work


def checkout_state(info):
    """A hash of the files that have changes in the checkout of the flow, with the folders of the
    runner left out. `start` and `done` compare it (advisory)."""
    snap = dirty_snapshot(info['repo'])
    keep = set(without_runner(snap))
    rows = sorted((path, state) for path, state in snap.items() if path in keep)
    return bytes_state(json.dumps(rows).encode('utf-8'))


# start ---------------------------------------------------------------------------------------

def start(flow, brief_text, host, worktree=False, repo=None, base=None, dir_=None):
    """Record a new side task and make its work place. Returns its output; a FlowError writes
    nothing (the work place that fails to start leaves no task). `start` does not start the
    subagent: the chat does.

    The task is `starting` while its work place is made. A kill in between leaves it so, with
    its worktree (the branch is in the record); `flow stop` and `done` then close it.
    """
    info = require_flow(flow)
    check_flow(flow, info)
    check_options(host, worktree, repo, base, dir_)
    text = check_brief(brief_text, info['repo'])
    checkout = checkout_state(info)
    with places_lock():  # no clean-up removes the folder between its check and the record
        work = plan_place(flow, info, worktree, repo, base, dir_)
        with edit(flow) as tasks:
            check_flow(flow, require_flow(flow))  # `flow stop` sets the state, then marks the tasks
            sid = f's{max(map(_number, tasks), default=0) + 1}'
            if work['kind'] == 'worktree':
                work['branch'] = sideplace.branch_name(flow, sid)
            tasks[sid] = _new_task(sid, host, dict(work), checkout)
    try:
        folder = task_dir(flow, sid)
        common.make_dirs(folder)
        common.atomic_write(folder / BRIEF, text)
        if work['kind'] == 'worktree':
            work.update(sideplace.make_worktree(work['repo'], flow, sid, work['base_sha']))
    except (FlowError, OSError) as exc:
        _roll_back(flow, sid)
        if isinstance(exc, FlowError):
            raise
        raise FlowError(f'cannot make the side task: {exc.strerror or exc}') from exc
    common.crash_point('side.placed')
    with edit(flow) as tasks:
        task = tasks[sid]
        task['work'] = dict(work)
        if task['state'] == 'starting':
            # `flow stop` can have set the state and not marked the task yet
            if require_flow(flow).get('state') in STOP_STATES:
                task.update(state='stopped', ended=common.now())
            else:
                task.update(state='running', ran=common.now())
    if task['state'] != 'running':  # `flow stop` came while the work place was made
        raise FlowError(f'flow {flow} stopped while side task {sid} started: the task is '
                        f"{task['state']}; start no subagent for it")
    task = _route_task(flow, sid, host, info['repo'])
    if task is None:  # `flow stop` or `done` came while agrouter was called
        raise FlowError(f'side task {sid} was closed while its model was routed; '
                        'start no subagent for it')
    _give_chat(task_dir(flow, sid), text)
    out = {'flow': flow, **public(flow, task), 'brief_file': str(task_dir(flow, sid) / BRIEF)}
    if work['kind'] == 'none':
        out['checkout'] = CHECKOUT_NOTE
    return out


def _route_task(flow, sid, host, repo):
    """Route the brief of the running task (type `side`), store the route and write its log line.
    Returns the task, or None when it is gone or no longer `running`. The call holds no lock: a
    kill during it leaves a `running` task with no route. The route and the line hold fixed words
    only: the `reason` of agrouter can hold its stderr, so it never reaches them."""
    route = routing.route_agent(routing.SIDE, task_dir(flow, sid) / BRIEF, host, repo)
    decided = route['source'] == 'agrouter'
    fixed = 'routed by agrouter' if decided else 'host default'
    with edit(flow) as tasks:
        task = tasks.get(sid)
        if task is None or task['state'] != 'running':
            return None
        task['route'] = {'host': host, 'model': route['model'], 'effort': route['effort'],
                         'source': route['source']}
        stored = dict(task)
    routing.log_route(flow, f'side-{sid}', routing.SIDE, host, route, reason=fixed)
    return stored


def _give_chat(folder, brief):
    """Write the command of the team chat into `bin` of the task folder, then add its rules to the
    brief. A failure stops no task: its subagent then gets no rules."""
    with contextlib.suppress(OSError):
        bindir = common.make_dirs(folder / BIN)
        busshim.write(bindir, folder, busshim.SIDE)
        rules = busrules.side_section(str(bindir / busshim.NAME), common.WINDOWS)
        common.atomic_write(folder / BRIEF, f'{brief}\n{rules}')


def _roll_back(flow, sid):
    """Take a task whose work place failed out of the record, and remove the files that this call
    made. The task has no worktree then: `make_worktree` failed. A task that `done` closed in the
    meantime stays (`may_roll_back`): the team chat can have its id already.

    The files go under `side.lock`: the next task gets this id, and with no lock this call could
    remove its brief."""
    with edit(flow) as tasks:
        if not may_roll_back(tasks.get(sid, {})):
            return
        tasks.pop(sid)
        folder = task_dir(flow, sid)
        with contextlib.suppress(OSError):
            (folder / BRIEF).unlink()
        with contextlib.suppress(OSError):
            folder.rmdir()


# the result ----------------------------------------------------------------------------------

def settled_size(flow, sid, now=None):
    """The size of the result file when it is not empty and still for QUIET_S seconds, else None."""
    try:
        found = result_path(flow, sid).stat()
    except OSError:
        return None
    if found.st_size > 0 and (common.now() if now is None else now) - found.st_mtime >= QUIET_S:
        return found.st_size
    return None


def refresh(flow):
    """Move each running task with a settled result file to `ended`: the ids moved. A file that
    changed a moment ago keeps the task `running`; the next call tries again."""
    require_flow(flow)
    if not any(t.get('state') == 'running' and settled_size(flow, sid)
               for sid, t in tasks_of(flow).items()):
        return []
    moved = []
    with edit(flow) as tasks:
        for sid, task in tasks.items():
            size = settled_size(flow, sid) if task.get('state') == 'running' else None
            if size:
                task.update(state='ended', ended=common.now(), result_size=size)
                moved.append(sid)
    return moved


def seen_state(flow, task, now=None):
    """The state of a task as `refresh` would leave it: `ended` for a `running` task whose result
    file is settled, else the state of the record. It writes nothing (recovery and the views)."""
    if task.get('state') == 'running' and settled_size(flow, task['id'], now):
        return 'ended'
    return task.get('state')


def news(flow, reported):
    """(ids, ended, starts) for `flow next`: the ids of the record; the tasks `ended` that the
    state in `reported` ({id: state}) does not name as `ended`; the `running` tasks it does not
    name at all. It moves a task with a settled result file to `ended` (`refresh`)."""
    refresh(flow)
    tasks = tasks_of(flow)
    ended = [sid for sid, t in tasks.items()
             if t.get('state') == 'ended' and reported.get(sid) != 'ended']
    starts = [sid for sid, t in tasks.items()
              if t.get('state') == 'running' and sid not in reported]
    return list(tasks), ended, starts


def read_result(flow, sid):
    """(text, size): the first READ_BYTES of the result file as text, and its size in bytes."""
    path = result_path(flow, sid)
    with open(path, 'rb') as fh:
        raw = fh.read(READ_BYTES)
    return raw.decode('utf-8', errors='replace'), path.stat().st_size


def holds_secret(text, repo):
    return bool(ini.names_secret(text) or decidejob.secret_in(text, decidejob.known_secrets(repo)))


def cut(text, limit=SHOW_CHARS):
    """text, or its head with the mark CUT when it is longer than limit."""
    return text if len(text) <= limit else text[:limit - len(CUT)].rstrip() + CUT


def written(flow, sid):
    """True when the result file of the task exists and is not empty."""
    try:
        return result_path(flow, sid).stat().st_size > 0
    except OSError:
        return False


def waiting_reason(flow, task):
    """Why a task with no settled result cannot be shown or closed."""
    sid = task['id']
    if written(flow, sid):
        return (f'the result file of side task {sid} changed a moment ago: it may still be '
                f'written; try again in {QUIET_S} seconds')
    return f"side task {sid} has no result yet (it is {task['state']})"


def show(flow, sid):
    """The checked, cut text of the result. A result with a secret gives `secret` and no text.

    It records `secret` and `result_size`. A task with no settled result file is refused.
    """
    info = require_flow(flow)
    refresh(flow)
    task = get(flow, sid)
    if task['state'] in OPEN or not written(flow, sid):
        raise FlowError(waiting_reason(flow, task))
    text, size = read_result(flow, sid)
    secret = holds_secret(text, info['repo'])
    with edit(flow) as tasks:
        tasks[sid].update(secret=secret, result_size=size)
    out = {'flow': flow, 'id': sid, 'state': task['state'], 'result_size': size,
           'secret': secret, 'result_file': str(result_path(flow, sid))}
    if secret:
        return {**out, 'note': SECRET_NOTE}
    shown = cut(text)
    return {**out, 'text': shown, 'cut': shown != text}


def _final_message(path, repo):
    """The text of `done --result-file`: read, checked and as UTF-8. A FlowError for a file that
    cannot be read, is empty or too large, or holds a secret; nothing is written then."""
    try:
        with open(path, 'rb') as fh:
            raw = fh.read(READ_BYTES + 1)
    except OSError as exc:
        raise FlowError(f'cannot read --result-file: {exc.strerror or exc}') from exc
    if len(raw) > READ_BYTES:
        raise FlowError(f'--result-file is over {READ_BYTES} bytes: give a shorter result')
    text = raw.decode('utf-8', errors='replace')
    if not text.strip():
        raise FlowError('--result-file is empty: give the final message of the subagent')
    if holds_secret(text, repo):
        raise FlowError('--result-file holds a secret or the name of a secret key: nothing is '
                        'stored. Remove it and give the file again')
    return text


# done ----------------------------------------------------------------------------------------

def done(flow, sid, result_file=None):
    """Close a task after the chat relayed its result. The worktree stays.

    From `ended` or `stopped`. A `running` task needs `result_file`: the final message of a
    subagent that could not write the result file (the file must be absent or empty). `done` of a
    `done` task answers `already`. It compares the status of the flow checkout with the one of
    `start` and sets `checkout_changed`; the output then holds one fixed warning line. It writes
    the result and closes the task under `side.lock`, and only while the task that it read is still
    in the record.
    """
    info = require_flow(flow)
    refresh(flow)
    task = get(flow, sid)
    if task['state'] == 'done':
        return {'flow': flow, 'already': True, **public(flow, task)}
    if task['state'] == 'starting':
        raise FlowError(f'side task {sid} is still starting: when a kill stopped its start, run '
                        'flow stop for the flow, then close the task')
    text = None
    if result_file is not None:
        if task['state'] not in ('running', 'stopped') or written(flow, sid):
            raise FlowError(f"side task {sid} has its result already (it is {task['state']}): "
                            'leave out --result-file and close it with done')
        text = _final_message(result_file, info['repo'])
    elif task['state'] not in ('ended', 'stopped'):
        raise FlowError(f"{waiting_reason(flow, task)}; with no result file, give --result-file "
                        'with the final message of the subagent')
    changed = bool(task.get('checkout_state')) and checkout_state(info) != task['checkout_state']
    read = task.get('started')
    with edit(flow) as tasks:
        # a start that failed since the read took its task out (`_roll_back`): the next one has
        # the id, or no task has it
        task = tasks.get(sid)
        if task is None or task.get('started') != read:
            raise FlowError(f'side task {sid} is no longer the task that this call read: its start '
                            'failed. Nothing is stored; side list shows the tasks')
        if task['state'] == 'done':  # a second `done` at the same moment came first
            return {'flow': flow, 'already': True, **public(flow, task)}
        if text is not None:
            common.atomic_write(result_path(flow, sid), text)
            task.update(ended=common.now(), result_size=len(text.encode('utf-8')), secret=False)
        task.update(state='done', done=common.now(), checkout_changed=changed)
    out = {'flow': flow, 'already': False, **public(flow, task)}
    if changed:
        out['warning'] = CHECKOUT_WARNING
    return out


# the list ------------------------------------------------------------------------------------

def last_sign(flow, task):
    """The time of the newest sign of life of a task: its start, or a change of a file of its
    folder (the result file, or a note that the subagent keeps there)."""
    newest = task.get('started') or 0
    try:
        with os.scandir(task_dir(flow, task['id'])) as entries:
            for entry in entries:
                with contextlib.suppress(OSError):
                    newest = max(newest, entry.stat().st_mtime)
    except OSError:
        pass
    return newest


def stale(flow, task, now=None):
    """True for a `running` task with no sign of life for STALE_S seconds."""
    if task.get('state') != 'running':
        return False
    return (common.now() if now is None else now) - last_sign(flow, task) > STALE_S


def list_tasks(flow):
    """Each task with its fixed fields (no text), oldest first. It sees a settled result file."""
    require_flow(flow)
    refresh(flow)
    now = common.now()
    return [public(flow, task, now) for task in tasks_of(flow).values()]


def mark_stopped(flow, wanted=None):
    """`flow stop`: each `starting` or `running` task becomes `stopped`. It does not stop the
    subagent (the chat does that), and a result file stays readable. wanted: asked under
    `side.lock`, False when a resume overtook the stop; no task changes then. The ids marked."""
    folder, stopped = common.flow_dir(flow), []
    # the lock first: a `start` that passed `check_flow` under it has not saved its task yet
    with common.file_lock(folder / LOCK):
        if wanted and not wanted():
            return []
        tasks = tasks_of(flow)
        for sid, task in tasks.items():
            if task.get('state') in OPEN:
                task.update(state='stopped', ended=common.now())
                stopped.append(sid)
        if stopped:
            common.write_json(folder / RECORD, {'tasks': tasks})
    return stopped

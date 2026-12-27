"""Flow state: <state>/flows/<flow>/flow.json, the claim and the leases of the conductor, the step
states of a design, the flow watcher lease and the flows of a repository."""
import contextlib
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import common, layout, timing
from .common import FLOW_ID_RE, die, emit, now, read_json, session_active, write_json
from .design import (
    ACTIVE_STATES, blob_hash, check_design, dependents, design_problem, ready, step_brief)
from .wake import host_session_id, own_agent, own_tab
from .worktree import dirty_snapshot

KINDS = ('simple', 'complex')
PENDING = 'pending'  # a flow in triage: its kind comes with flow kind
STOP_STATES = ('stopping', 'stopped')
PAUSE_STATES = ('pausing', 'paused')  # of `flow pause`
HELD_STATES = (*STOP_STATES, *PAUSE_STATES)  # the owner holds the flow: nothing starts in it
DONE = 'done'  # its work is finished (flowdone)
QUIET_STATES = (*HELD_STATES, DONE)  # a flow that nothing restarts, moves or wakes
STAGES = ('triage', 'design', 'design-review', 'plan', 'explain', 'decide', 'run', 'publish',
          'merge', 'report')
FIRST_STAGE = {'simple': 'plan', 'complex': 'design', PENDING: 'triage'}
STEP_STATES = ('queued', 'planning', 'running', 'merging', 'done', 'failed', 'blocked')
# the changes `design step` may make; `done` and `merging` belong to `design merge`
MOVES = {
    'queued': ('planning', 'failed', 'blocked'),
    'planning': ('queued', 'running', 'failed', 'blocked'),
    'running': ('failed', 'blocked'),
    'merging': ('failed', 'blocked'),
    'failed': ('queued',),
    'blocked': ('queued', 'failed'),
    'done': (),
}
SETTABLE = tuple(s for s in MOVES if s not in ('done', 'merging'))  # what `design step` sets
HISTORY = 50  # state changes kept per step
# of one block, `set_step` drops them: no proof for the merge (commit, `last_look`), the question
NO_PROOF = ('no_proof', 'last_look', 'block_cause')
# the step fields that flow status shows
STATUS_STEP_KEYS = ('title', 'state', 'depends_on', 'blocked_by', 'reason', 'plan', 'session',
                    'pr', 'branch', 'worktree', 'published_sha', 'merged_sha', 'conflicts',
                    'saved_conflict', 'worktree_removed')
# the merge conflict of a step: active in these fields, or `saved_conflict` holds both of them
CONFLICT_KEYS = ('conflicts', 'conflict_sha')


class FlowError(ValueError):
    """A flow command that cannot be done; the text says why and what to do."""


class SlotsFull(FlowError):
    """No slot is free for one more active story: the story waits, it did not fail."""


def new_flow_id():
    return f"flow-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"


def flow_file(flow):
    return common.flow_dir(flow) / 'flow.json'


def load_flow(flow):
    """The flow.json of a flow, or None for no flow, a bad id or a flow without one (v1)."""
    if not flow or not FLOW_ID_RE.fullmatch(flow):
        return None
    path = flow_file(flow)
    if not path.exists():
        common.on_missing(path.parent)  # a lost state folder: the mirror brings it back
    info = read_json(path)
    return info if isinstance(info, dict) else None


def require_flow(flow):
    info = load_flow(flow)
    if info is None:
        raise FlowError(f'unknown flow {flow}: it has no flow.json; start it with flow start')
    return info


@contextlib.contextmanager
def edit_flow(flow):
    """flow.json of an existing flow for a change under the flow lock.

    Parallel workers write the same file, so every change reads it again under the lock
    (common.file_lock) and writes it back when the block ends without an error.
    """
    if not flow or not FLOW_ID_RE.fullmatch(flow):
        raise FlowError(f'bad flow id: {flow!r}')
    folder = common.flow_dir(flow)
    missing = f'unknown flow {flow}: it has no flow.json; start it with flow start'
    if not (folder / 'flow.json').is_file():
        common.on_missing(folder)
    if not (folder / 'flow.json').is_file():  # no lock file in the folder of an unknown flow
        raise FlowError(missing)
    with common.file_lock(folder / 'flow.lock'):
        info = read_json(folder / 'flow.json')
        if not isinstance(info, dict):
            raise FlowError(missing)
        yield info
        info['updated'] = now()
        write_json(folder / 'flow.json', info)


def abs_state_root():
    return Path(os.path.abspath(common.state_root()))


def start_flow(kind, task, repo, base_branch=None, flow=None, plan=None, record=None,
               path_rule=False):
    """Make the flow folder and its flow.json; the dirty files of repo become the baseline.

    No kind (or `pending`) starts the flow in triage: the triage question gets a flow id for
    the queue, and flow kind records the result. plan: the input plan file, for flow recover.
    record holds more fields of flow.json (flow rebuild): one write, so no other command sees
    the flow without them. path_rule: the PATH mark of its new sessions.
    """
    kind = kind or PENDING
    if kind not in KINDS + (PENDING,):
        raise FlowError(f'bad kind {kind!r}: use simple or complex')
    flow = flow or new_flow_id()
    folder = common.flow_dir(flow, create=True)
    if not base_branch:
        code, out = common.run_quiet(['git', 'branch', '--show-current'], cwd=repo)
        base_branch = out if code == 0 and out else None
    root = abs_state_root()
    info = {'flow': flow, 'kind': kind, 'task': task, 'owner': host_session_id(),
            'tab': own_tab(), 'agent': own_agent(), 'repo': str(repo), 'base_branch': base_branch,
            'created': now(), 'created_iso': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'state_root': str(root), 'stage': FIRST_STAGE[kind], 'state': 'active',
            'design': None, 'steps': {}, 'path_rule': path_rule,
            'workers': {}, 'baseline': dirty_snapshot(repo),
            'git_dir': str(common.git_common_dir(repo) or '') or None, 'plan': plan and str(plan),
            **(record or {})}
    with common.file_lock(folder / 'flow.lock'):
        if (folder / 'flow.json').exists():
            raise FlowError(f'flow {flow} exists already')
        write_json(folder / 'flow.json', info)
    return info


def step_id(step):
    """A step id as the design parser writes it: "Story 6A" and "6A" give "6a"."""
    if step is None:
        return None
    text = str(step).strip().lower()
    for word in ('story ', 'step '):
        if text.startswith(word):
            text = text[len(word):].strip()
    return text


def story_label(info, step):
    """How the user-facing text names a story: "Story 3: UserService" (or "Story 3")."""
    if step is None:
        return None
    sid = step_id(step)
    title = (((info or {}).get('steps') or {}).get(sid) or {}).get('title')
    return f'Story {sid}: {title}' if title else f'Story {sid}'


def launch_problem(flow, info=None):
    """Why the flow starts no runner now (a pending or stopped flow), or None.

    start_session calls it for every runner launch (plan, plan-review, run, resume), and
    design start and design worktree call it too.
    """
    info = info if info is not None else load_flow(flow)
    if not info:
        return None
    if info.get('kind') == PENDING:
        return (f'flow {flow} waits for triage: record the result first with flow kind --flow '
                f'{flow} --kind simple|complex')
    if info.get('state') in HELD_STATES:
        by = 'flow pause' if info['state'] in PAUSE_STATES else 'flow stop'
        return f"flow {flow} is {info['state']} ({by}): it starts no new runner"
    return None


def accept_design(flow, revision, by, qid=None):
    """Record the design revision the user approved (design-review question): path and blob."""
    with edit_flow(flow) as info:
        if info.get('kind') != 'complex':
            raise FlowError(f"flow {flow} is {info.get('kind')}: only a complex flow has an epic")
        info['accepted_design'] = {'path': revision['path'], 'blob': revision['blob'], 'by': by,
                                   'qid': qid, 't': now(),
                                   't_iso': time.strftime('%Y-%m-%dT%H:%M:%S')}
        info['stage'] = 'design-review' if info.get('stage') in ('design', 'design-review') \
            else info.get('stage')
        return dict(info['accepted_design'])


def claim(flow, worker, stage):
    """Record that worker works on stage of the flow, before any runner starts.

    The conductor makes the one claim of a flow, with the label `driver` (`conductlease`). The
    same label with the same stage renews its claim; another stage makes a new claim of that
    label. A claim of a label ends every other active claim of the flow (`released`): so an old
    claim of a chat worker ends at the first conductor claim.
    """
    if stage not in STAGES:
        raise FlowError(f"bad stage {stage!r}: use {', '.join(STAGES)}")
    if not worker or not worker.strip():
        raise FlowError('worker label is empty')
    worker = worker.strip()
    with edit_flow(flow) as info:
        workers = info.setdefault('workers', {})
        mine = workers.get(worker) or {}
        if mine.get('state') == 'active' and mine.get('stage') == stage:
            mine['renewed'] = now()
        else:
            mine = {'worker': worker, 'stage': stage, 'claimed': now(),
                    'claimed_iso': time.strftime('%Y-%m-%dT%H:%M:%S'), 'state': 'active'}
        for label, other in workers.items():
            if label != worker and other.get('state') == 'active':
                other.update(state='released', ended=now())
        workers[worker] = mine
        info['stage'] = stage
    renew_lease(flow, worker, 'claim')
    return dict(mine, flow=flow)


def release(flow, worker):
    """End the claim of worker (the conductor: `driver`); a second call changes nothing."""
    with edit_flow(flow) as info:
        mine = (info.get('workers') or {}).get(worker)
        if not mine:
            raise FlowError(f'worker {worker} has no claim in flow {flow}')
        if mine.get('state') == 'active':
            mine.update(state='released', ended=now())
        return dict(mine, flow=flow)


def step_list(info):
    """The steps of flow.json in design order, as the design functions take them."""
    return [{'id': sid, 'depends_on': s.get('depends_on') or []}
            for sid, s in (info.get('steps') or {}).items()]


def max_active(info):
    """The limit of active stories of the flow: the config of its repository decides."""
    return timing.max_active(info.get('repo'))


def ready_steps(info):
    return ready(step_list(info), info.get('steps') or {}, max_active(info))


def set_design(flow, path, repo=None):
    """Attach a design to the flow: its path, title and steps (new steps are queued).

    Refuses a design that `design check` does not call ready. `design start` calls it.
    """
    result = check_design(path)
    if result['verdict'] != 'ready':
        raise FlowError('the design is not ready: ' + '; '.join(result['problems']))
    path = Path(path).resolve()
    rel = layout.rel(repo, path) if repo else path.as_posix()
    with edit_flow(flow) as info:
        old = info.get('steps') or {}
        info['design'] = {'path': rel, 'file': str(path), 'title': result['title']}
        info['steps'] = {s['id']: dict(old.get(s['id']) or {'state': 'queued'},
                                       title=s['title'], depends_on=s['depends_on'])
                         for s in result['steps']}
        return info


def add_history(step, old, new, reason=None):
    """Append one state change to the history of a step (the last HISTORY changes stay)."""
    step.setdefault('history', []).append(
        {'from': old, 'to': new, 't': now(), **({'reason': reason} if reason else {})})
    step['history'] = step['history'][-HISTORY:]


def save_conflict(step):
    """Move the active merge conflict of a step that stops to `saved_conflict`: it holds no end of
    the epic, and a requeue finds it again (`restore_conflict`)."""
    found = {key: step.pop(key) for key in CONFLICT_KEYS if key in step}
    if found.get('conflicts'):
        step['saved_conflict'] = found


def restore_conflict(step):
    """Make the saved merge conflict of a step active again. A conflict that is active stays."""
    saved = step.pop('saved_conflict', None)
    if saved and not step.get('conflicts'):
        step.update(saved)


def conflict_of(step):
    """The merge conflict of a step, active or saved: {conflicts, conflict_sha}, or {}."""
    if step.get('conflicts'):
        return {key: step.get(key) for key in CONFLICT_KEYS}
    return step.get('saved_conflict') or {}


def free_dependents(steps, sid):
    """Remove sid from the blockers of other steps; queue the ones nothing blocks any more.

    A step blocked by hand stays blocked. Returns the ids of the steps queued again.
    """
    freed = []
    for dep, other in steps.items():
        by = other.get('blocked_by') or []
        if sid in by:
            by.remove(sid)
            if not by:
                other.pop('blocked_by', None)
                if other.get('state') == 'blocked' and not other.get('manual_block'):
                    other['state'] = 'queued'
                    restore_conflict(other)
                    freed.append(dep)
    return freed


def record_step(flow, sid, drop=(), unless=None, **fields):
    """Record fields of a design step (not None), remove drop ones; unless(step) keeps it."""
    with edit_flow(flow) as info:
        step = (info.get('steps') or {}).get(step_id(sid))
        if step is None:
            raise FlowError(f'flow {flow} has no step {step_id(sid)}')
        if not (unless and unless(step)):
            step.update({k: v for k, v in fields.items() if v is not None})
        for name in drop:
            step.pop(name, None)
        return dict(step)


def set_step(flow, sid, state, reason=None, plan=None, session=None, pr=None, extra=None,
             held=None):
    """Change the state of one design step; returns the change and the ready steps.

    A failed or blocked step blocks each step that needs it; a retry (back to queued) frees them.
    `planning` needs each dependency done and a free slot (at most max_active(info) active steps),
    else SlotsFull. extra holds more step fields; a callable value gets the step inside the lock
    and returns the value. held: flow.json of a caller that holds `flow.lock` and writes it itself.

    A merge conflict is active (`conflicts`, `conflict_sha`) or saved (`saved_conflict`). In one
    write, a step that becomes failed or blocked saves its conflict, and a queued one gets it back.
    A new conflict in extra (`design merge`) replaces the old one and stays active. The fields of
    NO_PROOF go away with each call that does not set them in extra."""
    if state == 'done':
        raise FlowError('only design merge sets a step done: it merges the step branch into '
                        'the integration branch first')
    if state == 'merging':
        raise FlowError('only design merge sets a step merging')
    if state not in MOVES:
        raise FlowError(f"bad state {state!r}: use {', '.join(SETTABLE)}")
    sid = step_id(sid)
    with (edit_flow(flow) if held is None else contextlib.nullcontext(held)) as info:
        steps = info.get('steps') or {}
        if not steps:
            raise FlowError(f'flow {flow} has no design steps: run design start first')
        step = steps.get(sid)
        if step is None:
            raise FlowError(f"flow {flow} has no step {sid}; its steps: {', '.join(steps)}")
        old = step.get('state') or 'queued'
        if state != old and state not in MOVES[old]:
            allowed = ', '.join(MOVES[old]) or 'none (final)'
            raise FlowError(f'step {sid} cannot go from {old} to {state}; from {old} it can go '
                            f'to: {allowed}')
        if state == 'planning' and old != 'planning':
            waiting = [d for d in step.get('depends_on') or []
                       if (steps.get(d) or {}).get('state') != 'done']
            if waiting:
                raise FlowError(f"step {sid} waits for step(s) {', '.join(waiting)}: a step "
                                'starts only after every dependency is merged (done)')
            active = [k for k, s in steps.items() if k != sid and s.get('state') in ACTIVE_STATES]
            limit = max_active(info)
            if len(active) >= limit:
                raise SlotsFull(f"{len(active)} steps are active ({', '.join(active)}): the limit "
                                f'of steps that plan, run or merge at the same time is {limit}')
        step['state'] = state
        if 'conflicts' in (extra or {}):
            step.pop('saved_conflict', None)
        elif state in ('failed', 'blocked'):
            save_conflict(step)
        elif state == 'queued':
            restore_conflict(step)
        for name in NO_PROOF:
            step.pop(name, None)
        for name, value in (('reason', reason), ('plan', plan), ('session', session), ('pr', pr),
                            *(extra or {}).items()):
            value = value(step) if callable(value) else value
            if value is not None:
                step[name] = value
        if state == 'blocked':  # set by hand: a retry of a dependency does not free it
            step['manual_block'] = True
        add_history(step, old, state, reason)
        blocked, freed = [], []
        if state in ('failed', 'blocked'):
            for dep in dependents(step_list(info), sid):
                other = steps[dep]
                if other.get('state') in ('queued', 'blocked'):
                    by = other.setdefault('blocked_by', [])
                    if sid not in by:
                        by.append(sid)
                    if other.get('state') == 'queued':
                        other['state'] = 'blocked'
                        save_conflict(other)
                        blocked.append(dep)
        elif state == 'queued':
            step.pop('manual_block', None)  # of the old work
            freed = free_dependents(steps, sid)
        return {'flow': flow, 'step': sid, 'state': state, 'from': old, 'blocked': blocked,
                'unblocked': freed, 'ready': ready_steps(info)}


def session_entry(d, meta):
    st = read_json(d / 'state.json', {}) or {}
    return {'session': d.name, 'kind': meta.get('kind'), 'step': meta.get('step'),
            'target': meta.get('target'), 'status': st.get('status'),
            'alive': session_active(st)}


def flow_sessions(flow):
    """The runner sessions of a flow, oldest first."""
    common.on_sessions(flow)
    root = common.state_root() / 'sessions'
    out = []
    if not flow or not root.exists():
        return out
    for d in sorted(root.iterdir()):
        meta = read_json(d / 'session.json', {}) or {}
        if meta.get('flow') == flow:
            out.append(session_entry(d, meta))
    return out


def requeue_command(flow, sid):
    """The command that queues a story of the flow again: the owner action of a blocked story."""
    return f'AP design step {sid} --flow {flow} --state queued'


def flow_questions(flow):
    """The question records of the flow's queue (questions/q<N>.json), oldest first."""
    folder = common.flow_dir(flow) / 'questions'
    found = [read_json(p) for p in folder.glob('q*.json')] if folder.is_dir() else []
    return sorted((q for q in found if isinstance(q, dict) and isinstance(q.get('seq'), int)),
                  key=lambda q: q['seq'])


def unanswered(q):  # an open question that waits for the user: no answer is kept for it
    return q.get('state') == 'open' and not q.get('kept_answer')


def queue_summary(flow):
    """The unanswered questions of the flow and its head (the oldest of them)."""
    open_ = [q for q in flow_questions(flow) if unanswered(q)]
    head = open_[0] if open_ else None
    return {'open': len(open_), 'head': head['qid'] if head else None,
            'head_shown': bool(head and head.get('shown'))}


def status(flow):
    """What a new chat needs to carry on: the stage, the claims and the steps."""
    info = require_flow(flow)
    workers = info.get('workers') or {}
    return {'flow': flow, 'kind': info.get('kind'), 'stage': info.get('stage'),
            'state': info.get('state') or 'active', 'task': info.get('task'),
            'repo': info.get('repo'), 'accepted_design': info.get('accepted_design'),
            'base_branch': info.get('base_branch'), 'owner': info.get('owner'),
            'state_root': str(abs_state_root()), 'design': info.get('design'),
            'claims': [{k: w.get(k) for k in ('worker', 'stage', 'state', 'claimed_iso')}
                       for w in workers.values()],
            'active_claims': sorted(k for k, w in workers.items() if w.get('state') == 'active'),
            'epic': info.get('epic'), 'run': info.get('run'), 'publish': info.get('publish'),
            'steps': {sid: {k: s.get(k) for k in STATUS_STEP_KEYS if s.get(k) not in (None, [])}
                      for sid, s in (info.get('steps') or {}).items()},
            'ready': ready_steps(info) if info.get('steps') else [], 'result': info.get('result'),
            'baseline_files': len(info.get('baseline') or {}), 'questions': queue_summary(flow),
            'sessions': flow_sessions(flow)}


def step_text(flow, sid, repo=None):
    """(text of the design file, design record, step id) of a design step of the flow."""
    info = require_flow(flow)
    sid = step_id(sid)
    found = info.get('design') or {}
    if not found.get('path'):
        raise FlowError(f'flow {flow} has no design: run design start first')
    candidates = [Path(repo) / found['path']] if repo else []
    candidates.append(Path(found.get('file') or found['path']))
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise FlowError(f"the design file is gone: {found['path']}")
    return path.read_text(encoding='utf-8', errors='replace'), found, sid


def step_description(flow, sid, repo=None):
    """(one-line plan description, session extra) of a design step of the flow."""
    text, found, sid = step_text(flow, sid, repo)
    brief = step_brief(text, sid, found['path'])
    if brief is None:
        raise FlowError(f"the design {found['path']} has no step {sid}")
    return brief, {'step': sid, 'design': found['path']}


def session_owner(flow):
    """(owner chat, tab) of the flow for a new session, or (None, None) without flow.json."""
    info = load_flow(flow) or {}
    return info.get('owner'), info.get('tab')


# a worker command renews its lease this often while it runs (well under the watch gap)
LEASE_RENEW_S = float(os.environ.get('AUTOPILOT_LEASE_RENEW_S', 30))
LABEL_RE = re.compile(r'[^A-Za-z0-9._-]+')


def lease_file(flow, worker):
    """The lease file of a worker: <state>/flows/<flow>/leases/<label>.json."""
    name = LABEL_RE.sub('-', str(worker).strip()).strip('-.') or 'worker'
    return common.flow_dir(flow) / 'leases' / f'{name}.json'


def _write_lease(flow, worker, command, holding):
    try:
        write_json(lease_file(flow, worker), {'worker': worker, 'pid': os.getpid(), 't': now(), 'command': command,
                          'holding': holding})
    except OSError:
        pass  # a lease is a hint for the flow watcher: it never fails a command


def renew_lease(flow, worker, command=None):
    """Record that worker of the flow is alive now (no flow.json or no worker: nothing)."""
    worker = (worker or '').strip()
    if worker and load_flow(flow) is not None:
        _write_lease(flow, worker, command, False)


@contextlib.contextmanager
def worker_lease(flow, worker, command):
    """Hold the lease of worker while the with block runs.

    The lease is renewed every LEASE_RENEW_S from a thread, so a command that waits long (a
    question wait, a push, a merge) never looks like a lost worker to `flow next`. Without a
    worker label or a flow.json it does nothing."""
    worker = (worker or '').strip()
    if not worker or load_flow(flow) is None:
        yield
        return
    stop = threading.Event()
    _write_lease(flow, worker, command, True)

    def beat():
        while not stop.wait(LEASE_RENEW_S):
            _write_lease(flow, worker, command, True)
    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)
        _write_lease(flow, worker, command, False)


def lease_time(flow, claim_info):
    """The last sign of life of a claimed worker: its lease, else its claim time."""
    lease = read_json(lease_file(flow, claim_info['worker']), {}) or {}
    return max(lease.get('t') or 0, claim_info.get('claimed') or 0, claim_info.get('renewed') or 0)


def lapsed_workers(flow, info=None):
    """The active claims whose worker renewed no lease for longer than the watch gap."""
    info = info or load_flow(flow) or {}
    out = []
    for label, w in (info.get('workers') or {}).items():
        if w.get('state') != 'active':
            continue
        quiet = now() - lease_time(flow, dict(w, worker=label))
        if quiet > common.WATCH_GAP_S:
            out.append({'worker': label, 'stage': w.get('stage'),
                        'quiet_s': int(quiet), 'since': lease_time(flow, dict(w, worker=label))})
    return out


def watcher_state(flow):
    """The flow watcher lease (flows/<flow>/watcher.json): who watches and whether it is live.
    `watched`: a `flow next` process holds the lease now. `between_watches`: the last watch
    ended less than the watch gap ago, so its chat starts the next one in a moment."""
    w = read_json(common.flow_dir(flow) / 'watcher.json', {}) or {}
    # the process token: a pid that another process uses now is not the watch
    watched = bool(w.get('pid')) and not common.owner_gone(w.get('pid'), w.get('proc'))
    return {'watched': watched,
            'between_watches': not watched and not w.get('pid') and bool(w.get('ended'))
            and now() - w['ended'] < common.WATCH_GAP_S,
            'watcher_owner': w.get('owner')}


def run_flow_command(fn, *args, **kwargs):
    """Call fn and emit its result; a FlowError or a lock timeout ends the command with an error."""
    try:
        emit(fn(*args, **kwargs))
    except (FlowError, common.LockTimeout) as exc:
        die(str(exc))

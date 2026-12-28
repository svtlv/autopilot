"""Who uses the folder of a worktree: the records of each flow, the side tasks and the sessions of
the state root. The clean-up of merged work removes no folder that somebody uses.

    claims        the records that name the folder: the checkout, the epic, story and run worktrees
                  and the creation records of each flow, in each state, and the side tasks (`--dir`,
                  `--repo` and `--worktree`)
    busy          the sessions that can still work in the folder
    end_finished  ends an own session that has its result and did not exit

Rules:
- The record of the removed work itself is no claim. A record that says "removed" is none either.
- A flow that another one took over (`taken_over`) has no claim on a folder and branch of its `moved`
  list. Its other folders, its side tasks and its sessions still count.
- The folder of a sibling worktree gets the same name again (`<repo>-side-s1`). So a record of a
  `done` flow with another branch for this folder is an old one: the caller knows the branch there.
- A `--dir` task counts in each state when its folder goes away with the removal. One exception: a
  `done` task of the same flow, because a follow-up of a side task works in the worktree of the first
  one. While a task is not `done`, its folder can also hold the one of the caller.
- A record that nobody can read now can hold a claim: it counts as `UNREAD`.

A finished session is over for its work, but its supervisor can still live: the decision of a
decision model is in its record, and the session waits. `end_finished` lets `agent_exit_wait` pass
first. Then it reads the result, the resume chain and the processes again, and it ends the session
only when no runner of it lives (`sessionstop.stop` can stop a live runner). It can wait for a lock
of a resume, and a resume can wait for git_lock: call it with no Git lock.

Layer: it imports `backlog`, `common`, `creation`, `decidelaunch`, `decidestore`, `flows`, `guard`, `layout`,
`retry`, `sessions`, `sessionstop` and `side`. `cleanup` imports it.
"""
import contextlib
from pathlib import Path

from . import common, creation, decidelaunch, decidestore, guard, retry, sessions, sessionstop, side
from .backlog import same_path
from .flows import DONE
from .layout import inside

USED, SESSION, UNREAD = 'used', 'session', 'unread'  # the reason codes of `cleanup`


def _dict(value):
    return value if isinstance(value, dict) else {}


# the records ---------------------------------------------------------------------------------

def _records():
    """(flow id, flow.json or None when nobody can read it) of each flow of the state root. A flow
    that `flow rebuild` makes now has only its draft of the creation records."""
    root = common.state_root() / 'flows'
    for folder in sorted(root.iterdir()) if root.is_dir() else ():
        path = folder / 'flow.json'
        if not path.exists():
            common.on_missing(folder)  # a lost state folder: the mirror has it
        if path.exists():
            info = common.read_json(path)
            yield folder.name, info if isinstance(info, dict) else None
        elif (folder / creation.DRAFT).exists():
            yield folder.name, {creation.FIELD: creation.read_draft(folder.name)}


def _worktrees(info):
    """(folder, branch, what) of each worktree that flow.json records and that is not removed."""
    epic, run = _dict(info.get('epic')), _dict(info.get('run'))
    yield epic.get('worktree'), epic.get('branch'), 'the epic worktree'
    if not run.get('worktree_removed'):
        yield run.get('path'), run.get('branch'), 'the run worktree'
    for sid, step in _dict(info.get('steps')).items():
        if not _dict(step).get('worktree_removed'):
            yield _dict(step).get('worktree'), _dict(step).get('branch'), f'story {sid}'
    for entry in creation.entries(info):
        if creation.result(entry, 'worktree') not in (creation.REMOVED, creation.GONE):
            yield entry['folder'], entry['branch'], f"{entry['kind']} {entry['id']}"


def _side_claims(flow, folder, own, old):
    """The claims of the side tasks of flow on folder; own: (flow, branch) of the caller. old: the
    flow is `done`, so its worktree with another branch was here before the one of the caller."""
    path = side.record_path(flow)
    if path.exists() and not isinstance(_dict(common.read_json(path)).get('tasks'), dict):
        yield UNREAD, f'the side record of flow {flow} cannot be read'
        return
    for sid, task in side.tasks_of(flow).items():
        work, what = _dict(task.get('work')), f'side task {sid} of flow {flow}'
        place = work.get('path')
        if work.get('kind') == 'dir':
            closed = task.get('state') == 'done'
            if place and (inside(place, folder) and not (closed and flow == own[0])
                          or not closed and inside(folder, place)):
                yield USED, f'{what} uses it'
        elif not task.get('cleaned') and (flow, work.get('branch')) != own:
            here = place and not task.get('worktree_removed') and inside(place, folder)
            if here and not (old and work.get('branch') != own[1]) \
                    or work.get('repo') and inside(work['repo'], folder):
                yield USED, f'{what} uses it'


def claims(folder, flow, branch):
    """[(code, text)] of each record that uses folder, but the record of the work itself: branch of
    flow, which is checked out there."""
    found = []
    for name, info in _records():
        if info is None:
            found.append((UNREAD, f'the record of flow {name} cannot be read'))
            continue
        moved = [row for row in info.get('moved') or () if isinstance(row, dict)] \
            if info.get('taken_over') else []
        old = info.get('state') == DONE
        for place, on, what in _worktrees(info):
            if not place or not inside(place, folder) or (name, on) == (flow, branch) \
                    or old and on != branch or any(
                        row.get('branch') == on and same_path(row.get('folder'), place)
                        for row in moved):
                continue
            found.append((USED, f'{what} of flow {name} uses it'))
        if info.get('repo') and inside(info['repo'], folder):
            found.append((USED, f'it is the checkout of flow {name}'))
        found += _side_claims(name, folder, (flow, branch), old)
    return list(dict.fromkeys(found))


# the sessions --------------------------------------------------------------------------------

def _folders(meta):
    """The folders that a session works in."""
    yield meta.get('repo')
    yield _dict(meta.get('worktree')).get('path')
    if meta.get('kind') == 'run' and meta.get('repo') and meta.get('target'):
        yield guard.run_folder(meta)


def sessions_in(folder):
    """(id, session.json, or None when nobody can read it) of each session that works in folder."""
    root = common.state_root() / 'sessions'
    for path in sorted(root.glob('*/session.json')):
        meta = common.read_json(path)
        if not isinstance(meta, dict):
            yield path.parent.name, None
        elif any(place and inside(place, folder) for place in _folders(meta)):
            yield path.parent.name, meta


def _child_lives(st):
    return bool(st.get('child_pid')) and not common.owner_gone(st['child_pid'],
                                                               st.get('child_token'))


def _works(sid, st):
    """True when a process of the session with the state st lives or can still start."""
    if _child_lives(st):
        return True
    if sessionstop.unrecorded(st):  # its supervisor died as it started the runner
        try:
            sessionstop.refuse_orphan(sessionstop.folder_of(sid), st)
        except sessionstop.FAILED:
            return True
    return st.get('status') not in sessions.ENDED and (
        sessionstop.registering(sid, st)
        or not common.owner_gone(st.get('pid'), st.get('pid_token')))


def busy(folder):
    """[(code, text)] of the sessions of each flow, and of no flow, that can work in folder."""
    works, unread = [], []
    for sid, meta in sessions_in(folder):
        st = sessions.read_state(sessionstop.folder_of(sid)) if meta else None
        if not st:
            unread.append(sid)
        elif _works(sid, st):
            works.append(sid)
    return [(code, f"{text} ({', '.join(found)})") for code, text, found in (
        (SESSION, 'a live session works in it', works),
        (UNREAD, 'the state of a session in it cannot be read', unread)) if found]


def _finished(sid, meta):
    """The time when the work of the session was over and its result was in a record. None for a
    session with no result, with a runner that lives or can live, or with a newer session in its
    resume chain."""
    st = sessions.read_state(sessionstop.folder_of(sid))
    if not st or _child_lives(st) or sessionstop.unrecorded(st) or guard.newest(sid) != sid:
        return None
    if st.get('status') in sessions.ENDED:
        return st.get('ended') or st.get('updated')
    flow, _, did = str(meta.get('decision') or '').rpartition('.')
    if not decidelaunch.is_decide(meta) or not flow:
        return None
    record, _ = decidestore.read_safe(flow, did)
    if not record or record.get('state') not in decidestore.ENDED:
        return None
    try:
        return (decidestore.folder(flow, did) / decidestore.RECORD).stat().st_mtime
    except OSError:
        return None


def end_finished(flow, folder):
    """End each session of flow in folder that has its result, did not exit in `agent_exit_wait` and
    has no live runner. It reports nothing: `busy` says after it what still works there."""
    if not folder or not Path(folder).is_dir():
        return
    for sid, meta in list(sessions_in(folder)):
        if not meta or meta.get('flow') != flow:
            continue
        st = sessions.read_state(sessionstop.folder_of(sid))
        if not st or not _works(sid, st):
            continue
        at = _finished(sid, meta)
        if at is None or common.now() - at < retry.limit('agent_exit', 'wait', flow):
            continue
        with contextlib.suppress(*sessionstop.FAILED):  # `busy` finds it, and the folder stays
            sessionstop.stop(sid, 'its result is saved, and its work is merged')

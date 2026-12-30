"""`flow list`: the flows of a repository, and why a flow still runs.

    the flow folders, the last changed first ──► of this repository? ──► its activity ──► the list

Note: `flow list` reads each flow folder. The hooks run on every prompt, so they give a limit.

A flow is active (`flow_activity`) while it has an active claim, an open question, a live session or a
story with work left. A `done` flow has no activity. A `paused` flow has none too: its questions wait,
and only the owner goes on with it.

Layer: it imports `common`, `flowdone` and `flows`. `hooks`, `reportgroup`, `statustext` and
`cli` import it.
"""
from pathlib import Path

from . import common
from .common import read_json
from .flowdone import WORK_LEFT
from .flows import (
    DONE, FlowError, flow_sessions, HELD_STATES, load_flow, queue_summary, run_flow_command,
    session_entry, watcher_state)


def sessions_by_flow(limit=200):
    """{flow: its sessions, oldest first} over the newest limit sessions: one scan for many flows."""
    root = common.state_root() / 'sessions'
    out = {}
    for d in sorted(root.iterdir(), reverse=True)[:limit] if root.exists() else []:
        meta = read_json(d / 'session.json', {}) or {}
        if meta.get('flow'):
            out.setdefault(meta['flow'], []).insert(0, session_entry(d, meta))
    return out


def flow_activity(flow, info, sessions=None):
    """Why the flow still runs (empty: it ended or was left): claims, questions, sessions, steps."""
    why = []
    if info.get('state') in (DONE, 'paused'):
        return why
    sessions = flow_sessions(flow) if sessions is None else sessions
    active = sorted(k for k, w in (info.get('workers') or {}).items() if w.get('state') == 'active')
    if active:
        why.append(f"active worker(s) {', '.join(active)}")
    queue = queue_summary(flow)
    if queue['open']:
        why.append(f"{queue['open']} open question(s)")
    live = [s['session'] for s in sessions if s['alive']]
    if live:
        why.append(f'{len(live)} live session(s)')
    left = [sid for sid, s in (info.get('steps') or {}).items() if s.get('state') in WORK_LEFT]
    if left and info.get('state') not in HELD_STATES:  # a stop or a pause leaves stories as they are
        why.append(f"stories left: {', '.join(left)}")
    return why


def same_checkout(info, common_dir, cache):
    """True when the flow was started in the repository whose common Git folder is common_dir."""
    if info.get('git_dir'):
        return Path(info['git_dir']) == common_dir
    repo = info.get('repo')
    if repo not in cache:
        cache[repo] = common.git_common_dir(repo) if repo and Path(repo).is_dir() else None
    return cache[repo] == common_dir


def recent_folders(root, limit):
    """The flow folders of root, the last changed first (all of them without a limit)."""
    def changed(folder):
        try:
            return folder.stat().st_mtime
        except OSError:
            return 0
    folders = sorted(root.iterdir(), key=changed, reverse=True) if root.is_dir() else []
    return folders[:limit] if limit else folders


def flow_list(repo=None, active_only=False, limit=None):
    """The flows of a repository (the main checkout or any linked worktree), newest first.

    repo is a folder of the repository (default: the current folder); outside a repository
    every flow is listed. With active_only, only flows that still run. With limit, only the
    limit flow folders changed last are read (the hooks run on every prompt).
    """
    root = common.state_root() / 'flows'
    common_dir = common.git_common_dir(repo) if repo or common.git_root() else None
    if repo and common_dir is None:
        raise FlowError(f'not a git repository: {repo}')
    found, cache, index = [], {}, None
    for folder in recent_folders(root, limit):
        info = load_flow(folder.name)
        if info is None or (common_dir and not same_checkout(info, common_dir, cache)):
            continue
        index = sessions_by_flow() if index is None else index
        sessions = index.get(folder.name, [])
        why = flow_activity(folder.name, info, sessions)
        if active_only and not why:
            continue
        steps = info.get('steps') or {}
        queue = queue_summary(folder.name)
        found.append({
            'flow': folder.name, 'kind': info.get('kind'), 'stage': info.get('stage'),
            'state': info.get('state') or 'active', 'task': info.get('task'),
            'repo': info.get('repo'), 'owner': info.get('owner'),
            'created': info.get('created'), 'created_iso': info.get('created_iso'),
            'active': bool(why), 'why_active': why, **watcher_state(folder.name),
            'open_questions': queue['open'], 'head': queue['head'],
            'stories': {'done': sum(s.get('state') == 'done' for s in steps.values()),
                        'total': len(steps)} if steps else None,
            'sessions': [x['session'] for x in sessions],
            'next': f'flow next --flow {folder.name}'})
    found.sort(key=lambda f: f.get('created') or 0, reverse=True)
    return found


def cmd_flow_list(args):
    def listed():
        flows = flow_list(args.repo, args.active)
        return {'repo': args.repo or common.git_root(), 'active_only': bool(args.active),
                'count': len(flows), 'flows': flows}
    run_flow_command(listed)

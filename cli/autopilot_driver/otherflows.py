"""The files of the other open flows in a checkout: a move of one flow leaves them there.

    each other open flow ──► its records ──► its files in this checkout ──┐
    this flow ─────────────► its records ──► its own files ──► taken out ─┴─► left: {file: flow}
                                                                               │
    `design start`, `run --new-worktree`, `AP place`, the implement question ◄─┘

Note: two flows can start in one checkout. Each one sees the new files of the other one as a change
since its own start (`worktree.session_changes`). So the driver asks the records which flow wrote a
file.

Rules:
- A flow is open while it is not `done` and no other flow took it over (`taken_over`). A stopped flow
  is open: `flow resume` goes on with it.
- These records name a file: the input plan and the plan of the SIMPLE story, also with its other
  date form; `plan_file` and `epic_file` of a session that works in this checkout; the design paths of
  flow.json; a backlog item that is a file of this checkout.
- The runner names a new plan only after the full plan review. Until then, `review_file` of the
  session counts: the supervisor saves it at the first review question (`review_prompt`).
- A file that this flow recorded too is its own, and so is the file that it starts with (`goes`).
- The backlog README holds the lines of all flows. It stays when another open flow has an item in
  this checkout. The caller then moves only the lines of its flow (`backlog.write_pending` with
  `source`, then `backlog.drop_lines`).
- A file that no flow recorded goes with the flow that moves first. The flow log names it.

Layer: it imports `backlog`, `common`, `flows`, `gitpath`, `guard`, `layout` and `simplestory`.
`designstart`, `runcmd`, `simpledecide` and `supervisor/prompts` import it.
"""
from pathlib import Path

from . import backlog, common, flows, gitpath, guard, layout, simplestory

DESIGNS = ('design', 'epic', 'accepted_design')  # the fields of flow.json with the path of the epic


def _is_open(info):
    return bool(info) and info.get('state') != flows.DONE and not info.get('taken_over')


def _name(repo, path):
    """path as Git names it in the checkout repo. None for no path and for one outside of repo."""
    rel = Path(layout.repo_relative(str(repo), str(path))) if path else None
    return None if rel is None or rel.is_absolute() else rel.as_posix()


def _session_files(repo):
    """{flow: the documents that its sessions in the checkout repo wrote}."""
    out, root = {}, common.state_root() / 'sessions'
    for sid, meta in guard.session_metas().items():
        if meta.get('flow') and gitpath.same(meta.get('repo'), repo):
            path = root / sid / 'state.json'
            if not path.exists():
                common.on_lost(path)
            state = common.read_dict(path)
            out.setdefault(meta['flow'], []).extend(
                (state.get('plan_file') or state.get('review_file'), state.get('epic_file')))
    return out


def _items(flow, repo):
    """The backlog items of the flow that are files of the checkout repo."""
    return [entry['file'] for entry in backlog.load_record(flow)['items'].values()
            if entry.get('file') and gitpath.same(entry.get('worktree'), repo)
            and (Path(repo) / entry['file']).is_file()]


def _documents(flow, info, repo):
    """The plans and the epic that the records of the flow name. A flow of another checkout has none
    here."""
    if not gitpath.same(info.get('repo'), repo):
        return []
    for path in (common.flow_dir(flow) / simplestory.RECORD, backlog.record_path(flow)):
        if not path.exists():
            common.on_lost(path)
    return [info.get('plan'), simplestory.saved_story(info).get('plan_file'),
            simplestory.plan_path(info), *((info.get(key) or {}).get('path') for key in DESIGNS)]


def left(flow, repo, goes=None):
    """{file: the flow that recorded it} of the files that a move of flow leaves in the checkout repo.
    goes: the plan or the epic that the flow starts with, absolute or relative to repo: it always
    goes. With no flow, only the plan of the run moves, so nothing is left."""
    if not flow:
        return {}
    written, out = _session_files(repo), {}

    def recorded(name, info):
        documents = [*_documents(name, info, repo), *written.get(name, ())]
        return {_name(repo, path) for path in documents} - {None}

    root = common.state_root() / 'flows'
    for folder in sorted(root.iterdir()) if root.is_dir() else ():
        other = folder.name
        info = flows.load_flow(other) if other != flow else None
        if not _is_open(info):
            continue
        names = recorded(other, info)
        items = _items(other, repo)
        for name in sorted(names.union(items, [backlog.NAV] if items else [])):
            out.setdefault(name, other)
    own = recorded(flow, flows.load_flow(flow) or {}).union(_items(flow, repo), [_name(repo, goes)])
    return {name: other for name, other in out.items() if name not in own}


def named(files):
    """The files of `left` with their flow, for one line of a log."""
    return ', '.join(f'{name} ({flow})' for name, flow in sorted(files.items()))

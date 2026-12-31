"""The commit count of a flow for its final report: the record `report_git` of flow.json.

After a merge, `<base>..<branch>` can be empty, and the clean-up removes the branch. So the driver
saves the count before that:

    flowclean.tidy (before the final request, at each end) ─┐
    flowclean.clean (before a removal) ─────────────────────┼─► save ─► report_git
    flow stop (the flow is `stopped`) ──────────────────────┘               │
                                                                            ▼
    report.flow_git ◄── shown ◄── an ended flow: report_git. Else: Git, as it is now
                                  an ended epic: Git, when it counts more commits

Note: `report_git` holds the branch, the base, the commit count, the diffstat line and the time. A
flow that goes on reads Git first, because its record can be of an earlier point. The chat can push
corrections to a `done` epic, so a larger count of Git wins there.

Rules:
- A failed read or a count of zero is no answer. It never replaces a saved count.
- A count of zero against the remote copy of the base says that the work is merged. Then the count of
  the local base is no answer too.
- `save` never raises: no end of a flow and no clean-up waits for the report.
- A flow that another flow took over saves nothing (`steps.owner_problem`) and reads no Git for its
  report: its record stays as it is, and the branch has the commits of the other flow too.
- The base is the local branch or its copy of the remote: the one that leaves fewer commits. The epic
  gate merges the base of the remote, and an older local branch would count the commits of others.

Layer: it imports `common`, `flows`, `place` and `steps`. `flowclean`, `flowcmd`, `report` and
`reportinput` import it.
"""
from . import common, flows, place, steps

FIELD = 'report_git'  # of flow.json
FACTS = ('branch', 'base', 'commits', 'diffstat')  # its fields beside the time `t`
ENDS = (flows.DONE, 'stopped')  # the states in which the record counts before Git


def work_of(info):
    """(branch, base) of the work of the flow: the integration branch of an epic, else the branch of
    the newest run. None when the flow has none of them."""
    epic = info.get('epic') or {}
    if epic.get('branch'):
        return epic['branch'], info.get('base_branch') or epic.get('base')
    runs = [s['session'] for s in flows.flow_sessions(info['flow']) if s['kind'] == 'run']
    if info.get('kind') == 'complex' or not runs:
        return None
    meta = common.read_json(common.state_root() / 'sessions' / runs[-1] / 'session.json')
    branch, _, base, _ = place.run_work(meta)
    return branch, base


def nearest(repo, branch, base, remote=None):
    """(commits, ref): how many commits the branch has over its base, and which ref of the base counts:
    the local branch or its copy of the remote, the one that leaves fewer commits. None with no answer
    or no commit."""
    if not (branch and base) or branch == base:
        return None
    counts, tracking = [], f"refs/remotes/{remote or 'origin'}/{base}"
    for ref in (base, tracking):
        code, out = common.run_quiet(['git', 'rev-list', '--count', f'{ref}..{branch}', '--'],
                                     cwd=repo, stderr=False)
        if code == 0 and out.isdigit():
            if int(out):
                counts.append((int(out), ref))
            elif ref == tracking:  # merged on the remote: an older local base counts too much
                return None
    return min(counts, key=lambda found: found[0]) if counts else None


def read(repo, branch, base, remote=None):
    """{branch, base, commits, diffstat} as Git has it now, or None with no answer or no commit."""
    found = nearest(repo, branch, base, remote)
    if found is None:
        return None
    commits, ref = found
    code, stat = common.run_quiet(['git', 'diff', '--shortstat', f'{ref}...{branch}', '--'],
                                  cwd=repo, stderr=False)
    return {'branch': branch, 'base': base, 'commits': commits,
            'diffstat': stat if code == 0 and stat else None}


def remote_of(info):
    """The remote that the flow publishes to, or None when no record names it."""
    return ((info.get('epic') or {}).get('remote') or (info.get('publish') or {}).get('remote'))


def save(flow):
    """Save the count of the flow. The caller holds no `flow.lock`."""
    try:
        info = flows.load_flow(flow)
        if info is None or steps.owner_problem(info):
            return
        work = work_of(info)
        found = read(info['repo'], *work, remote_of(info)) if work else None
        saved = info.get(FIELD) or {}
        if found and any(saved.get(key) != found[key] for key in FACTS):
            with flows.edit_flow(flow) as fresh:
                fresh[FIELD] = {**found, 't': common.now()}
    except (Exception, SystemExit):  # the report then reads Git, or says that it is not known
        pass


def shown(info, repo, branch, base):
    """The facts for the report: {branch, base, commits, diffstat}, or None when no record and no
    read gives a count. info: flow.json, or None for a run with no flow."""
    saved = (info or {}).get(FIELD) or {}
    if saved.get('branch') != branch:  # the count of another run
        saved = {}
    ended = bool(saved) and info.get('state') in ENDS
    # a flow that another one took over shows its record only: Git counts the other flow too
    if (not ended or info.get('epic')) and not (info and steps.owner_problem(info)):
        found = read(repo, branch, base, remote_of(info or {}))
        # after its end, only corrections of an epic add commits to the branch of the flow
        if found and (not ended or found['commits'] > saved['commits']):
            saved = found
    return {key: saved.get(key) for key in FACTS} if saved.get('commits') else None

"""Remove the worktree and the branches of merged work: a story, or the run of a simple flow.

Nothing goes that can hold work: a worktree with changes or untracked files, with a live
session of the flow or with this command inside it stays, and so does everything when the
remote branch has a commit that is not merged. The worktree goes without --force, then the
remote branch, then the local branch with -d. Each part is safe to run again, so a kill
between two of them is finished by the same command.

A side task of kind `worktree` (`side`) has its own clean-up, `remove_side`: only a `done` task,
the same checks of the folder, and a branch that no other branch holds a commit of stays. It
deletes the branch with `git update-ref -d <ref> <sha>`: Git fails the delete when the tip moved.
"""
import json
import os
from pathlib import Path

from . import common, prhost, side
from .backlog import same_path
from .flows import FlowError, edit_flow, flow_sessions, record_step, require_flow
from .gitlock import git_lock
from .ini import router_log_path
from .layout import inside
from .remotes import git_remote, remote_sha, view_argv
from .routerlog import KEPT_LOG
from .sideplace import branch_tip, unique_commits
from .steps import git, is_ancestor, owner_problem, require_step, tail, untracked_configs
from .worktree import RUNNER_PROGRESS, branch_owner, porcelain_paths, worktree_of

SHOWN = 5  # paths named in a reason
CLEANUP_POINTS = ('cleanup.removed', 'cleanup.pushed')  # test-only


def untracked(folder, name):
    return git(folder, 'ls-files', '--error-unmatch', '--', name)[0] != 0


def config_copies(source, folder, dirty):
    """The dirty files of folder that are untracked copies of a config of source, byte for byte:
    copy_configs made them, and they are no work of the story."""
    configs = set(untracked_configs(source))
    found = []
    for name in dirty:
        copy, original = Path(folder) / name, Path(source) / name
        if name in configs and untracked(folder, name) and copy.is_file() and copy.read_bytes() == original.read_bytes():
            found.append(name)
    return found


def sessions_in(flow, folder):
    """(entry of flow_sessions, session folder, its repo) of each session that works in folder."""
    for s in flow_sessions(flow):
        sdir = common.state_root() / 'sessions' / s['session']
        repo = (common.read_json(sdir / 'session.json', {}) or {}).get('repo')
        if repo and inside(repo, folder):
            yield s, sdir, repo


def keep_router_logs(flow, folder):
    """Copy the router log that lies inside folder to each session that wrote it: the removal of
    the worktree deletes the ignored log, and the report reads the models from it."""
    for _, sdir, repo in sessions_in(flow, folder):
        log = router_log_path(repo)
        if log and log.is_file() and inside(log, folder):
            common.atomic_write(sdir / KEPT_LOG, log.read_bytes())


def drop_copies(folder, names):
    """Delete the config copies before `git worktree remove`; the text of the first failure, or
    None. A locked or read-only file is a reason to keep the folder, not a crash."""
    for name in names:  # git worktree remove refuses untracked files
        try:
            (Path(folder) / name).unlink()
        except OSError as exc:
            return f'cannot delete {name}: {exc.strerror or exc}'
    return None


def folder_blockers(flow, repo, folder):
    """(reasons to keep the worktree folder, the files to delete before the removal: config
    copies and untracked runner logs)."""
    reasons = []
    alive = [s['session'] for s, _, _ in sessions_in(flow, folder) if s['alive']]
    if alive:
        reasons.append(f"a live session works in it ({', '.join(alive)})")
    try:
        here = os.getcwd()
    except OSError:
        here = None
    if here and inside(here, folder):
        reasons.append('this command runs inside it: run it from another folder')
    dirty = porcelain_paths(str(folder))
    copies = config_copies(repo, folder, dirty)
    # a repository with no ignore rule for the runner logs: they are no work of the story
    copies += [p for p in dirty if p.startswith(RUNNER_PROGRESS) and untracked(folder, p)]
    left = [p for p in dirty if p not in copies]
    if left:
        more = f' and {len(left) - SHOWN} more' if len(left) > SHOWN else ''
        reasons.append(f"it has changes or untracked files: {', '.join(left[:SHOWN])}{more}")
    return reasons, copies


def log_once(flow, kind, branch, text, reason):
    """One decision line of the clean-up of branch: a second try with the same result adds none."""
    folder = common.flow_dir(flow)
    if any(d.get('cleanup') == branch and d.get('text') == text
           for d in common.read_jsonl(folder / 'decisions.jsonl')):
        return
    common.log_decision(folder, kind=kind, by='autopilot', cleanup=branch, text=text,
                        reason=reason)


def remove_work(flow, repo, branch, recorded, remote, merged, home, label):
    """Remove the worktree of branch (recorded: its folder in flow.json), the remote branch and
    the local branch of label. merged(tip) says whether the remote tip is merged; home is the
    checkout that `git branch -d` runs in.

    Returns {removed (the worktree is gone), done (nothing is left), worktree, branch,
    remote_branch, local_branch ('deleted', 'gone' or 'kept'), kept: [reasons]}. It never
    raises for a refusal: the reasons are in the result and in one decision line.
    """
    registered = worktree_of(str(repo), branch)
    folder = registered or recorded
    out = {'removed': False, 'done': False, 'worktree': folder, 'branch': branch,
           'remote_branch': 'kept', 'local_branch': 'kept', 'kept': []}
    reasons, copies, tip = [], [], None
    has_local = git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] == 0
    if has_local and branch_owner(repo, branch) not in (flow, None):
        reasons.append(f'another flow owns the branch {branch}')
    if folder and Path(folder).is_dir():
        if same_path(folder, repo):
            reasons.append('it is the checkout of the flow')
        elif not registered:
            reasons.append(f'the folder does not have {branch} checked out')
        else:
            found, copies = folder_blockers(flow, repo, folder)
            reasons += found
    if remote:
        tip = remote_sha(repo, remote, branch)
        if tip is None:
            reasons.append(f'cannot read the branches of {remote}')
        elif tip and not merged(tip):
            reasons.append(f'the remote branch {remote}/{branch} has commits that are not merged '
                           f'({tip[:12]})')

    def keep():
        out['kept'] = reasons
        what = f'the worktree {folder} and the branch' if not out['removed'] else 'the branch'
        log_once(flow, 'recovery', branch, f"Kept {what} {branch} of {label}: "
                 f"{'; '.join(reasons)}", 'the clean-up removes nothing that can hold work; fix '
                 'the cause, then run the same command again')
        return out

    if reasons:
        return keep()
    if registered:
        keep_router_logs(flow, folder)
        failed = drop_copies(folder, copies)
        code, msg = (1, failed) if failed else git(repo, 'worktree', 'remove', registered,
                                                  timeout=120)
        if code != 0:
            reasons.append(failed or f'git worktree remove failed: {tail(msg)}')
            return keep()
    out['removed'] = True
    common.crash_point('cleanup.removed')
    if tip:
        # the lease: a branch that moved since the check stays
        code, msg = git(repo, 'push', f'--force-with-lease=refs/heads/{branch}:{tip}', remote,
                        '--delete', f'refs/heads/{branch}', timeout=300)
        if code != 0 and remote_sha(repo, remote, branch) != '':
            reasons.append(f'git push {remote} --delete {branch} failed: {tail(msg)}')
            return keep()
        out['remote_branch'] = 'deleted'
    else:
        out['remote_branch'] = 'gone'
    common.crash_point('cleanup.pushed')
    if not has_local:
        out.update(local_branch='gone', done=True)
        return out
    # without an upstream, -d asks only whether HEAD of home has the commits of the branch
    git(repo, 'branch', '--unset-upstream', branch)
    code, msg = git(home, 'branch', '-d', branch)
    if code == 0:
        out.update(local_branch='deleted', done=True)
        return out
    out['kept'] = [f'git branch -d refused: {tail(msg)}']
    log_once(flow, 'note', branch, f'Kept the local branch {branch} of {label}: git branch -d '
             'refused it', tail(msg))
    return out


def require_owned(flow):
    """FlowError when another flow has the epic now (`steps.owner_problem`). Under git_lock."""
    why = owner_problem(require_flow(flow))
    if why:
        raise FlowError(why)


def clean_story(flow, sid):
    """The clean-up of a merged story (design merge): its worktree and branches. Records
    worktree_removed in the step, and cleaned when nothing is left. It takes no lock: the caller
    holds git_lock."""
    info = require_flow(flow)
    step, epic, repo = require_step(info, sid), info.get('epic') or {}, info['repo']
    branch = step.get('branch')
    if not branch or step.get('cleaned'):
        return {'removed': bool(step.get('worktree_removed')), 'done': True, 'already': True,
                'branch': branch, 'kept': []}
    require_owned(flow)
    wt = epic.get('worktree')
    on_epic = bool(wt) and Path(wt).is_dir() and \
        git(wt, 'symbolic-ref', '-q', 'HEAD') == (0, f"refs/heads/{epic['branch']}")
    out = remove_work(flow, repo, branch, step.get('worktree'), epic.get('remote'),
                      lambda tip: is_ancestor(repo, tip, epic['branch']),
                      wt if on_epic else repo, f'story {sid}')
    if out['removed']:
        record_step(flow, sid, worktree_removed=True, cleaned=out['done'] or None)
    return out


def pr_state(repo, host, url):
    """(state: 'merged', 'open' or 'closed', head commit) of the pull request at url."""
    argv = view_argv(host, url, 'state,headRefOid')
    code, view = common.run_quiet(argv, cwd=str(repo), timeout=60, stderr=False)
    try:
        found = json.loads(view) if code == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not found.get('state'):
        raise FlowError(f'cannot look up the pull request {url} ({argv[0]} exit {code}): check '
                        'the network and the login of the tool, then run the same command again')
    state = str(found['state']).lower()
    state = 'open' if state == 'opened' else state
    return state, found.get('headRefOid' if host == 'github' else 'sha')


def clean_flow(flow):
    """`flow cleanup`: remove the side worktrees that are `done`, then the run worktree of a
    simple flow when its pull request is merged.

    A flow with side tasks gets the key `side` (one result for each worktree that was tried).
    When the run part has nothing to remove or cannot say (`FlowError`), such a flow still gets
    the side result with the key `run_error`; a flow with no side task gets the error as before.
    """
    require_flow(flow)
    sides = clean_sides(flow)
    has_tasks = bool(side.tasks_of(flow))
    try:
        out = clean_run(flow)
    except FlowError as exc:
        if not has_tasks:
            raise
        return {'flow': flow, 'side': sides, 'run_error': str(exc)}
    if has_tasks:
        out['side'] = sides
    return out


def clean_run(flow):
    """The run part of `flow cleanup`.

    A squash or rebase merge leaves no ancestor, so the remote branch also counts as merged
    when its tip is the head commit of the merged request.
    """
    info = require_flow(flow)
    if info.get('kind') == 'complex':
        raise FlowError(f'flow {flow} is complex: design merge removes the worktree of each story')
    run, published = info.get('run') or {}, info.get('publish') or {}
    branch = run.get('branch')
    if not branch:
        raise FlowError(f'flow {flow} has no run worktree: there is nothing to remove')
    if run.get('cleaned'):
        return {'flow': flow, 'removed': True, 'done': True, 'already': True, 'branch': branch,
                'kept': []}
    if not published.get('pr') or published.get('branch') != branch:
        raise FlowError(f'flow {flow} has no pull request of {branch}: publish the run first')
    repo, url = info['repo'], published['pr']
    with git_lock(flow):
        require_owned(flow)
        remote, remote_url = git_remote(repo, published.get('remote'))
        if not remote_url:
            raise FlowError(f'the remote {remote} of the pull request is gone: add it again')
        host, why = prhost.pr_tool(repo, remote_url)
        if why:
            raise FlowError(f'cannot ask for the state of {url}: {why}')
        state, head = pr_state(repo, host, url)
        if state != 'merged':
            return {'flow': flow, 'removed': False, 'done': False, 'branch': branch, 'pr': url,
                    'state': state, 'kept': [f'the pull request {url} is {state}, not merged']}
        base = published.get('base') or run.get('base')

        def merged(tip):
            return tip == head or any(
                git(repo, 'merge-base', '--is-ancestor', tip, ref)[0] == 0
                for ref in (f'refs/heads/{base}', f'refs/remotes/{remote}/{base}'))

        out = remove_work(flow, repo, branch, run.get('path'), remote, merged, repo,
                          'the run')
    if out['removed']:
        with edit_flow(flow) as info:
            info['run'].update(worktree_removed=True, **({'cleaned': True} if out['done'] else {}))
    return dict(out, flow=flow, pr=url, state=state)


# the worktrees of side tasks -----------------------------------------------------------------

def side_result(task, folder, **fields):
    work = task.get('work') or {}
    return {'id': task['id'], 'removed': False, 'done': False, 'worktree': folder,
            'branch': work.get('branch'), 'local_branch': 'kept', 'kept': [], **fields}


def side_reasons(flow, task, registered, folder):
    """([reasons to keep the worktree and the branch], [files to delete before the removal],
    the tip of the branch that the checks read, or None)."""
    work = task['work']
    repo, branch = work['repo'], work['branch']
    reasons, copies = [], []
    if registered and Path(registered).is_dir():
        if same_path(registered, require_flow(flow)['repo']):
            reasons.append('it is the checkout of the flow')
        elif same_path(registered, repo):
            reasons.append('it is the main checkout of the repository')
        else:
            reasons, copies = folder_blockers(flow, repo, registered)
    elif folder and Path(folder).is_dir():
        reasons.append(f'the folder does not have {branch} checked out')
    tip = branch_tip(repo, branch)
    if tip:
        try:
            unique = unique_commits(repo, branch, tip)
        except FlowError as exc:
            reasons.append(str(exc))
        else:
            if unique:
                reasons.append(f'the branch {branch} has {unique} commit(s) that no other branch '
                               f'holds ({tip[:12]})')
    return reasons, copies, tip


def remove_side(flow, task):
    """Remove the worktree and the local branch of a `done` side task of kind `worktree`.

    Returns {id, removed (the worktree folder is gone), done (nothing is left), worktree, branch,
    local_branch ('deleted', 'gone' or 'kept'), kept: [reasons]}; a task of another state or kind
    is not touched (done, nothing removed). It never raises for a refusal: the reasons are in the
    result and in one `recovery` decision line. A worktree folder that someone deleted by hand is
    no reason: its entry is pruned. The branch goes only when no other branch holds a commit of it
    and its tip is the one that the check read (`git update-ref -d` with that commit fails when the
    tip moved), so a branch with work never goes. Run it under `git_lock`; a second run after a
    kill finishes the job.
    """
    work = task.get('work') or {}
    if task.get('state') != 'done' or work.get('kind') != 'worktree' \
            or not (work.get('repo') and work.get('branch')):
        return side_result(task, work.get('path'), done=True)
    repo, branch, sid = work['repo'], work['branch'], task['id']
    if task.get('cleaned'):
        return side_result(task, work.get('path'), removed=True, done=True, already=True,
                           local_branch='gone')
    registered = worktree_of(repo, branch)
    stuck = False
    if registered and not Path(registered).is_dir():  # deleted by hand: drop its entry
        git(repo, 'worktree', 'prune')
        registered = worktree_of(repo, branch)
        stuck = bool(registered)
    folder = registered or work.get('path')
    reasons, copies, tip = side_reasons(flow, task, registered, folder)
    if stuck:
        reasons.insert(0, 'git worktree prune kept the entry of the missing folder')
    out = side_result(task, folder, removed=not stuck and not (folder and Path(folder).is_dir()))

    def keep():
        out['kept'] = reasons
        what = f'the worktree {folder} and the branch' if not out['removed'] else 'the branch'
        log_once(flow, 'recovery', branch, f'Kept {what} {branch} of side task {sid}: '
                 f"{'; '.join(reasons)}", 'the clean-up removes nothing that can hold work; fix '
                 'the cause, then run side clean again')
        return out

    if reasons:
        return keep()
    if registered:
        failed = drop_copies(folder, copies)
        code, msg = (1, failed) if failed else git(repo, 'worktree', 'remove', registered,
                                                  timeout=120)
        if code != 0:
            reasons.append(failed or f'git worktree remove failed: {tail(msg)}')
            return keep()
        out['removed'] = True
        common.crash_point('cleanup.side-removed')
    side.update_task(flow, sid, worktree_removed=True)
    if tip:
        # the lease: Git deletes the branch only while its tip is the commit that the check read
        code, msg = git(repo, 'update-ref', '-d', f'refs/heads/{branch}', tip)
        if code != 0 and branch_tip(repo, branch):
            reasons.append(f'the branch {branch} moved since the check: {tail(msg)}')
            return keep()
        out['local_branch'] = 'deleted' if code == 0 else 'gone'
    else:
        out['local_branch'] = 'gone'
    out['done'] = True
    side.update_task(flow, sid, cleaned=common.now())
    return out


def clean_side(flow, sid):
    """`side clean`: the clean-up of one task. Only a `done` task is cleaned. A task with no
    worktree of the driver (kind `none` or `dir`) has nothing to remove: it is never touched."""
    require_flow(flow)
    task = side.get(flow, sid)
    if task['state'] != 'done':
        raise FlowError(f"side task {sid} is {task['state']}: close it with side done first, "
                        'then clean it')
    work = task.get('work') or {}
    if work.get('kind') != 'worktree':
        return {'flow': flow, **side_result(task, work.get('path'), done=True),
                'note': 'nothing to remove: the task has no worktree of the driver'}
    with git_lock(flow):
        require_owned(flow)
        return {'flow': flow, **remove_side(flow, side.get(flow, sid))}


def clean_sides(flow):
    """The clean-up of every `done` task of kind `worktree` that is not cleaned yet, under the
    Git lock of the flow: the list of the results of `remove_side`."""
    def todo():
        return [t for t in side.tasks_of(flow).values() if t.get('state') == 'done'
                and (t.get('work') or {}).get('kind') == 'worktree' and not t.get('cleaned')]

    if not todo():
        return []
    with git_lock(flow):
        require_owned(flow)
        return [remove_side(flow, task) for task in todo()]

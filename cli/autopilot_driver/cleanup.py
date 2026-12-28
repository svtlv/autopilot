"""The clean-up of merged work of a flow: a story (`design merge`), the run of a simple flow and the
side tasks (`flow cleanup`, `side clean`). `removal.remove_work` does the removal, with its proof and
its checks. This module says for each kind which branch can hold the merged work, and it records the
end of the clean-up in the story, the run or the task.

    a story       the epic branch on the remote of the epic
    a run         the base of its request, or the head of its merged request
    a side task   in the repository of the flow: the epic branch, the run branch, the base, or the
                  branch that the task started from. In another repository: this last one only

A finished session can still hold a worktree. `release_story`, `release_side` and `clean_run` end it
(`placeuse.end_finished`) before they take a lock of Git: a resume can wait for this lock.
"""
from . import common, creation, placeuse, prhost, side
from .flows import FlowError, edit_flow, record_step, require_flow
from .gitlock import git_lock
from .remotes import git_remote
from .removal import CLEANUP_POINTS, remove_work  # noqa: F401  (the points of the kill tests)
from .steps import owner_problem, require_step


def require_owned(flow):
    """FlowError when another flow has the epic now (`steps.owner_problem`). Under git_lock."""
    why = owner_problem(require_flow(flow))
    if why:
        raise FlowError(why)


def release_story(flow, sid):
    """End the finished sessions in the worktree of a merged story (`placeuse.end_finished`), before
    `clean_story`. The caller holds no lock of Git."""
    step = require_step(require_flow(flow), sid)
    if step.get('state') == 'done' and not step.get('cleaned'):
        placeuse.end_finished(flow, step.get('worktree'))


def clean_story(flow, sid):
    """The clean-up of a merged story (design merge): its worktree and branches. Records
    worktree_removed in the step, and cleaned when nothing is left. It takes no Git lock: the caller
    holds git_lock."""
    info = require_flow(flow)
    step, epic = require_step(info, sid), info.get('epic') or {}
    branch = step.get('branch')
    if not branch or step.get('cleaned'):
        return {'removed': bool(step.get('worktree_removed')), 'done': True, 'already': True,
                'branch': branch, 'kept': []}
    require_owned(flow)
    out = remove_work(flow, info['repo'], branch, f'story {sid}', step.get('worktree'),
                      epic.get('remote'), [epic.get('branch')])
    if out['removed']:
        record_step(flow, sid, worktree_removed=True, cleaned=out['done'] or None)
    return out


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
    """The run part of `flow cleanup`. A squash or a rebase leaves no commit of the run in the base,
    so the head of the merged request counts too."""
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
    base = published.get('base') or run.get('base')
    placeuse.end_finished(flow, run.get('path'))
    with git_lock(flow):
        require_owned(flow)
        remote, remote_url = git_remote(repo, published.get('remote'))
        if not remote_url:
            raise FlowError(f'the remote {remote} of the pull request is gone: add it again')
        _, why = prhost.pr_tool(repo, remote_url)
        if why:
            raise FlowError(f'cannot ask for the state of {url}: {why}')
        try:
            request, why = prhost.merged_request(repo, remote, remote_url,
                                                 {'url': url, 'base': base})
        except prhost.PrLookupError as exc:
            raise FlowError(str(exc)) from None
        if request['state'] != 'merged':
            return {'flow': flow, 'removed': False, 'done': False, 'branch': branch, 'pr': url,
                    'state': request['state'], 'kept': [why]}
        out = remove_work(flow, repo, branch, 'the run', run.get('path'), remote, [base],
                          None if why else (url, request['head']))
    if out['removed']:
        with edit_flow(flow) as info:
            info['run'].update(worktree_removed=True, **({'cleaned': True} if out['done'] else {}))
    if why and out['kept']:
        out['kept'] = [why, *out['kept']]
    return dict(out, flow=flow, pr=url, state=request['state'])


# the worktrees of side tasks -----------------------------------------------------------------

def side_result(task, folder, **fields):
    work = task.get('work') or {}
    return {'id': task['id'], 'removed': False, 'done': False, 'worktree': folder,
            'branch': work.get('branch'), 'local_branch': 'kept', 'kept': [], **fields}


def has_worktree(task):
    """True for a `done` side task with a worktree of the driver that can still be there."""
    work = task.get('work') or {}
    return bool(task.get('state') == 'done' and work.get('kind') == 'worktree'
                and work.get('repo') and work.get('branch') and not task.get('cleaned'))


def side_targets(info, work):
    """The branches that can hold the merged work of a side task. In the repository of the flow: the
    epic branch, the run branch, the base and the branch that the task started from. In another
    one, only the last: the flow merges nothing there."""
    own = work.get(side.TARGET)
    if creation.repository(work['repo']) != creation.repository(info['repo']):
        return [own]
    epic, run = info.get('epic') or {}, info.get('run') or {}
    return [epic.get('branch'), run.get('branch'), epic.get('base'), run.get('base'),
            info.get('base_branch'), own]


def release_side(flow, task):
    """End the finished sessions in the worktree of a side task. The caller holds no lock of Git."""
    if has_worktree(task):
        work = task['work']
        entry = creation.Record(flow, work['repo'], work['branch']).entry() or {}
        placeuse.end_finished(flow, entry.get('folder') or work.get('path'))


def remove_side(flow, task):
    """Remove the worktree and the branches of a `done` side task of kind `worktree`.

    Returns the output of `remove_work` with the id of the task. A task of another state or kind is
    not touched (done, nothing removed). Run it under `git_lock`; a second run after a kill
    finishes the job.
    """
    work = task.get('work') or {}
    if not has_worktree(task):
        fields = {'removed': True, 'already': True, 'local_branch': 'gone'} \
            if task.get('cleaned') else {}
        return side_result(task, work.get('path'), done=True, **fields)
    info = require_flow(flow)
    remote = (info.get('epic') or {}).get('remote') or (info.get('publish') or {}).get('remote') \
        if creation.repository(work['repo']) == creation.repository(info['repo']) else None
    out = remove_work(flow, work['repo'], work['branch'], f"side task {task['id']}",
                      work.get('path'), remote, side_targets(info, work))
    if out['removed']:
        side.update_task(flow, task['id'], worktree_removed=True,
                         **({'cleaned': common.now()} if out['done'] else {}))
    return {'id': task['id'], **out}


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
    release_side(flow, task)
    with git_lock(flow):
        require_owned(flow)
        return {'flow': flow, **remove_side(flow, side.get(flow, sid))}


def clean_sides(flow):
    """The clean-up of every `done` task of kind `worktree` that is not cleaned yet, under the
    Git lock of the flow: the list of the results of `remove_side`."""
    def todo():
        return [task for task in side.tasks_of(flow).values() if has_worktree(task)]

    found = todo()
    if not found:
        return []
    for task in found:
        release_side(flow, task)
    with git_lock(flow):
        require_owned(flow)
        return [remove_side(flow, task) for task in todo()]

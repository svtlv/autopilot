"""The clean-up of one piece of merged work: a story (`design merge`) and a side task (`side clean`).
`removal.remove_work` does the removal, with its proof and its checks. This module says for each kind
which branch can hold the merged work, and it records the end of the clean-up in the story or the
task. `flowclean` cleans a whole flow.

    a story       the epic branch on the remote of the epic
    a side task   in the repository of the flow: the epic branch, the run branch or the base. In
                  another repository: the branch that the task started from

A finished session can still hold a worktree. `release_story` and `release_side` end it
(`placeuse.end_finished`) before they take a lock of Git: a resume can wait for this lock.
"""
from . import common, creation, placeuse, side
from .flows import FlowError, record_step, require_flow
from .gitlock import git_lock
from .removal import remove_work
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
    epic branch, the run branch and the base. In another one, only the branch that the task started
    from: the flow merges nothing there."""
    if creation.repository(work['repo']) != creation.repository(info['repo']):
        return [work.get(side.TARGET)]
    epic, run = info.get('epic') or {}, info.get('run') or {}
    published = info.get('publish') or {}  # a run in the checkout has its branch here only
    return [epic.get('branch'), run.get('branch'), published.get('branch'), epic.get('base'),
            run.get('base'), info.get('base_branch'), published.get('base')]


def side_start(work):
    """(commit, branch) that a side task started from. A tip that is still this commit holds no
    work of the task, so this branch can prove it (`removal`)."""
    return work.get('base_sha'), work.get(side.TARGET)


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
                      work.get('path'), remote, side_targets(info, work), side_start(work))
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

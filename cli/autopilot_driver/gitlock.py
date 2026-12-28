"""The Git locks of a flow: design merge, story publishes and story run launches. `places_lock` is the
one lock of all flows: the folders that the clean-up removes and that a side task takes. `clean_locks`
holds them with the lock of flow.json, for the clean-up of a whole flow."""
import contextlib

from . import common
from .flows import FlowError, launch_problem, load_flow, require_flow, step_id


def git_lock(flow, wait=None, stale=None):
    """One Git change of the integration branch at a time: worktrees, merges, the final PR."""
    return common.file_lock(common.flow_dir(flow, create=True) / 'git.lock', wait=wait,
                            stale=stale)


@contextlib.contextmanager
def idle_git_lock(flow):
    """git_lock without a wait: True while it is held here, False when a command holds it."""
    lock = git_lock(flow, wait=0)
    try:
        lock.__enter__()
    except common.LockTimeout:
        yield False
        return
    try:
        yield True
    finally:
        lock.__exit__(None, None, None)


def git_guard(flow):
    """The lock factory of a Git change of a single run or run --new-worktree: git_lock of a
    flow that has a flow.json, else no lock."""
    if flow and load_flow(flow) is not None:
        return lambda: git_lock(flow)
    return contextlib.nullcontext


def publish_lock(flow, step, wait=None, stale=None):
    """One publish or merge of a story at a time, so the recorded commit is the last pushed one.

    design merge takes it inside git_lock. A publish takes git_lock only to get this lock and to
    check the owner (`steps.owner_problem`), then it releases git_lock and keeps this one.
    """
    return common.file_lock(common.flow_dir(flow, create=True) / f'publish-{step_id(step)}.lock',
                            wait=wait, stale=stale)


def places_lock(wait=None):
    """One change of the work places of all flows at a time (`places.lock` of the state root).

    `side.start` holds it from the check of `--dir` or `--repo` until the task is in the record, and
    the clean-up holds it from its last look at the records to the end of the removal. So no task
    takes a folder that goes away. Take it after git_lock and publish_lock, and before the lock of a
    record (`flow.lock`, `side.lock`)."""
    return common.file_lock(common.state_root() / 'places.lock', wait=wait)


@contextlib.contextmanager
def clean_locks(flow):
    """git_lock, places_lock and `flow.lock`, in this order: flow.json for the removal of merged work.

    A requeue and a new question open a flow under `flow.lock`, so none comes during the removal. No
    lock is reentrant: the block writes flow.json with `creation.save`, never through `edit_flow`."""
    with git_lock(flow), places_lock(), \
            common.file_lock(common.flow_dir(flow) / 'flow.lock'):
        yield require_flow(flow)


def require_launch(flow, info=None):
    """FlowError for a pending or stopped flow.

    A command that changes Git calls it again while it holds git_lock: a `flow stop` can come
    during its network checks or its wait for the lock.
    """
    problem = launch_problem(flow, info)
    if problem:
        raise FlowError(problem)


@contextlib.contextmanager
def story_launch(flow, step):
    """Hold git_lock while the runner of a story starts; a merged story starts no run.

    So no run starts while design merge takes its story. A run that is no story of a flow
    (step None) takes no lock.
    """
    if step is None or load_flow(flow) is None:
        yield
        return
    with git_lock(flow):
        sid = step_id(step)
        if ((load_flow(flow) or {}).get('steps') or {}).get(sid, {}).get('state') == 'done':
            raise FlowError(f'story {sid} is done (merged): it starts no new run')
        yield

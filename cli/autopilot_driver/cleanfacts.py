"""The clean-up part of the final report: each branch of the flow with its worktree, is it gone, and
what the owner must do for the rest.

    `made` of flow.json (`creation`) ───► a branch with a creation record ─┐
    `unrecorded` of flow.json ──────────► a branch with none ──────────────┤
    the stories and the side tasks ─────► their states ────────────────────┤
                                                                           ▼
        `rows`      the field `cleanup`: one row for each branch, removed or kept
        `problems`  a row for each worktree or branch that stays in a `done` or stopped flow (class
                    `cleanup`)

Note: each fact comes from a record that the clean-up saved. This module reads no host and no Git, and
it writes nothing. So a later removal ends the row, and no row is in `retry`: a kept branch changes no
result and no draft state of the flow (`finalpr` never sees it).

Rules:
- Only a `done`, `stopping` or `stopped` flow has problems here. A paused or active flow keeps its files.
- Each worktree or branch that stays is a problem: also a story that waits for a requeue, and the result
  of a flow with the publish choice `push` or `off`.
- The one exception is the expected final work: the branch of the recorded final request that stays with
  the code `flowclean.REQUEST`, before the clean-up saw the merge (`flowreopen.saw_merge`).
- Each action has a command that the driver or Git accepts. The driver removes only what it can prove,
  so the owner looks at the commits first when a branch has no merge proof.
- After the merge of the final request, no action queues a story again.
- A row of side work holds its id and fixed text only: never a brief or a result.
- The branches that another flow took over are in the report of that flow.

Layer: it imports `backlog`, `cleanwatch`, `creation`, `endpass`, `flowclean`, `flowreopen`, `flows`,
`guard`, `removal`, `retry` and `side`. `reportfacts`, `reportwork`, `termhead` and `termtext` import it.
"""
from pathlib import Path
from shlex import quote
from typing import NamedTuple, Optional

from . import creation, endpass, flowclean, flowreopen, guard, removal, retry, side
from .backlog import same_path
from .cleanwatch import recorded_final
from .creation import EPIC, GONE, KEEP, REMOVED, RUN, SIDE, STORY
from .flows import DONE, STOP_STATES, requeue_command

CLASS = 'cleanup'  # the class of a problem of this module
KEPT, DELIVERABLE = 'kept', creation.DELIVERABLE  # the states of a row, beside REMOVED
SIDE_SUBJECT = 'side-'  # of a side task: `side-s1`, as the role of its route line
TAKEN = 'taken-over'  # a code of this module: the clean-up refuses the whole flow
# the parts of a branch, in the order of their removal
PARTS = {'worktree': 'the worktree', 'remote_branch': 'the remote branch',
         'local_branch': 'the local branch'}
# why a part stays: one fixed text for each reason code of `removal` and `flowclean`
REASONS = {
    flowclean.REQUEST: 'the final pull request or a requeue needs it',
    flowclean.OPEN: 'its work is not done',
    DELIVERABLE: 'it is the result of the flow: the publish choice opens no pull request',
    flowclean.CLOSED: 'the final pull request is closed with no merge',
    flowclean.NO_HOST: 'the last end of the flow makes no call of the host',
    removal.UNREAD: 'the driver could not read the host or a record',
    removal.NO_RECORD: 'no record says that the flow made it',
    removal.REUSED: 'the flow did not make it',
    removal.OTHER_OWNER: 'the branch does not have the owner mark of the flow',
    removal.CHECKOUT: 'it is in the checkout of the flow or in the main checkout',
    removal.ELSEWHERE: 'the branch is checked out in another folder',
    removal.OTHER_BRANCH: 'the folder does not have the branch checked out',
    removal.CHANGES: 'the worktree has changes or untracked files',
    removal.INSIDE: 'the clean-up ran inside the worktree',
    removal.UNMERGED: 'it has commits that are not merged',
    removal.NO_TARGET: 'no record says where its work goes',
    removal.MOVED: 'the branch moved during the clean-up',
    removal.SEVERAL: 'the remote has more than one push URL',
    removal.REPOINTED: 'the flow made it in a repository that the remote does not push to now',
    removal.INTERRUPTED: 'a delete of the branch was interrupted, and the branch that is there now can be '
                         'a new one',
    removal.SESSION: 'a live session works in the worktree',
    removal.USED: 'another flow or side task uses the worktree',
    removal.BUSY: 'another command held a lock',
    removal.FAILED: 'Git or the system refused the removal',
    TAKEN: 'another flow took over this flow',
}
NO_TRY = 'the clean-up did not come to its end'
NOT_ENDED = 'the flow did not end: it keeps its work'
# what the owner does for a reason code; the names are the ones of `words`. The default is `{again}`
BY_HAND = 'look at the commits with {log}. When nobody needs the work any more, run {remove}'
STEPS = {
    flowclean.CLOSED: 'open the pull request {url} again and run {again}. When you do not want it any '
                      'more, run {remove}',
    removal.UNREAD: 'run {again}: it says what it cannot read. Correct that, then run it again',
    removal.NO_RECORD: BY_HAND + ', then {again}',
    removal.REUSED: BY_HAND + ', then {again}',
    removal.OTHER_OWNER: BY_HAND + ', then {again}',
    removal.CHECKOUT: BY_HAND + ', then {again}',
    removal.NO_TARGET: BY_HAND + ', then {again}',
    removal.ELSEWHERE: 'find the folder with {list}, switch it to another branch, then run {again}',
    removal.OTHER_BRANCH: 'run {switch}, then {again}. When the folder is no worktree any more, move it '
                          'away first',
    removal.CHANGES: 'save or delete the changes that {status} shows, then run {again}',
    removal.INSIDE: 'go to a folder outside {folder}, then run {again}',
    removal.UNMERGED: 'look at the commits with {log}. When you need them, merge them into {target} and '
                      'run {again}. When you do not, run {remove}, then {again}',
    removal.SEVERAL: 'look at the branch at each URL that {urls} shows, and delete it by hand where nobody '
                     'needs it. Leave the remote one push URL, then run {again}',
    removal.REPOINTED: 'set the push URL of the remote back to the repository where the flow made the branch: '
                       'the log of the flow names it, and {urls} shows the one of now. Then run {again}',
    removal.INTERRUPTED: BY_HAND + ', then {again}',
    DELIVERABLE: 'look at the commits with {log} and take what you need. When nobody needs the branch '
                 'any more, run {remove}',
    removal.SESSION: 'wait for the end of the session, or run {stop}. Then run {again}',
    removal.USED: 'run {again}: it names the flow or the side task that uses the worktree. End that one, '
                  'then run it again',
    removal.FAILED: 'run {again}: it says why the removal failed. Correct that, then run it again',
    TAKEN: BY_HAND,
}
# the steps that no reason code gives alone: a story that waits, and a final branch with no request
REQUEUE = ('to go on with the story, run {queue}. When you do not want its work, look at the commits with '
           '{log}, then run {remove}')
PUBLISH = ('open the final pull request with {publish}. When you do not want the work, look at the commits '
           'with {log}, then run {remove}')
UNDER_WAY = ('running', 'merging')  # a requeue takes such a story only after it is `failed`


class Piece(NamedTuple):
    """One branch of the flow with its worktree, as the records have it."""
    kind: str
    id: str
    repo: str
    branch: str
    folder: Optional[str]
    remote: Optional[str]  # the remote that has the branch
    left: tuple  # the keys of PARTS that stay
    code: Optional[str]  # why they stay; None: nothing stays, or no clean-up came to its end
    proved: bool  # the clean-up saved a merge proof
    sessions: tuple = ()  # the live sessions in the worktree


# the records ---------------------------------------------------------------------------------

def pieces(info, tasks):
    """Each `Piece` of the flow, in the order of the records. tasks: `side.tasks_of`."""
    found = {}
    for entry in creation.entries(info):
        if creation.has_moved(info, entry['folder'], entry['branch']):
            continue
        saved, remote = entry.get('cleanup') or {}, (entry.get('remote') or {}).get('name')
        left = tuple(part for part in PARTS if saved.get(part) not in (REMOVED, GONE)
                     and (remote or part != 'remote_branch'))
        code = saved.get(KEEP) or next((saved[part] for part in left if saved.get(part)), None)
        found[entry['kind'], entry['id'], entry['branch']] = Piece(
            entry['kind'], entry['id'], entry['repo'], entry['branch'], entry['folder'], remote, left,
            _code(info, left, code), bool(saved.get('proof') or saved.get('remote_proof')),
            tuple(saved.get(creation.SESSIONS) or ()))
    for row in info.get(flowclean.UNRECORDED) or ():
        key, folder = (row['kind'], row['id'], row['branch']), row.get('folder')
        if key in found or creation.has_moved(info, folder, row['branch']):
            continue
        work = (tasks.get(row['id']) or {}).get('work') or {} if row['kind'] == SIDE else {}
        left = tuple(row['left']) if 'left' in row else (  # no try: nobody looked for the parts
            *(('worktree',) if folder and Path(folder).is_dir() else ()), 'local_branch')
        found[key] = Piece(*key[:2], work.get('repo') or info['repo'], row['branch'], folder,
                           row.get('remote'), left, _code(info, left, row.get('code')), False)
    return list(found.values())


def _code(info, left, code):
    return None if not left else TAKEN if info.get('taken_over') else code


def step_of(info, piece):
    """The story of the piece in flow.json; {} for other work."""
    return (info.get('steps') or {}).get(piece.id) or {} if piece.kind == STORY else {}


def is_final(info, piece):
    """True for the branch of the final request or of the current run."""
    return piece.kind in (EPIC, RUN) and piece.branch in flowclean.final_branches(info)


# the field `cleanup` -------------------------------------------------------------------------

def made_for(info, tasks, piece):
    """Why the flow made the branch: fixed words and ids."""
    if piece.kind == EPIC:
        return 'the integration branch of the epic'
    if piece.kind == STORY:
        return f'story {piece.id}'
    if piece.kind == SIDE:
        work = (tasks.get(piece.id) or {}).get('work') or {}
        return f"side task {piece.id} ({work.get('kind') or 'worktree'})"
    return 'the run of the flow' if is_final(info, piece) else 'an older run of the flow'


def is_merged(info, piece):
    """True, False, or None when no record says it."""
    if piece.code in (removal.UNMERGED, flowclean.REQUEST):
        return False
    if piece.proved:
        return True
    step = step_of(info, piece)
    return step.get('state') == 'done' if step else None


def reason(info, piece):
    """Why the piece stays, or None for a removed one."""
    if not piece.left:
        return None
    return REASONS.get(piece.code) or (NO_TRY if info.get('state') == DONE else NOT_ENDED)


def subject(piece):
    """The story id, `epic`, `simple` (a run) or `side-<id>`."""
    return f'{SIDE_SUBJECT}{piece.id}' if piece.kind == SIDE else piece.id


def rows(info):
    """The field `cleanup` of the report: {subject, made_for, branch, worktree, merged, state, left,
    reason}. state: REMOVED, KEPT or DELIVERABLE; left: the keys of PARTS that stay."""
    tasks = side.tasks_of(info['flow'])
    return [{'subject': subject(piece), 'made_for': made_for(info, tasks, piece),
             'branch': piece.branch, 'worktree': piece.folder, 'merged': is_merged(info, piece),
             'state': REMOVED if not piece.left else
             DELIVERABLE if piece.code == DELIVERABLE else KEPT,
             'left': list(piece.left), 'reason': reason(info, piece)}
            for piece in pieces(info, tasks)]


def saw_closed(info):
    """True when the last clean-up found the final request closed with no merge."""
    return any(piece.code == flowclean.CLOSED for piece in pieces(info, side.tasks_of(info['flow'])))


# the problems --------------------------------------------------------------------------------

def needs_owner(info, piece):
    """True when the piece stays in a `done` or stopped flow and it is not the expected final work: the
    branch that the recorded final request still needs."""
    if info.get('state') not in (DONE, *STOP_STATES) or not piece.left:
        return False
    final = recorded_final(info)
    expected = piece.kind in (EPIC, RUN) and piece.branch == final['branch'] and final['url']
    return not (expected and piece.code == flowclean.REQUEST and not flowreopen.saw_merge(info))


def words(info, tasks, piece):
    """The commands and names of the texts of STEPS."""
    flow, final, git = info['flow'], recorded_final(info), f'git -C {quote(piece.repo)}'
    epic, run = info.get('epic') or {}, info.get('run') or {}
    branch, folder = quote(piece.branch), quote(piece.folder or piece.repo)
    if piece.kind == SIDE and not same_path(piece.repo, info['repo']):
        target = ((tasks.get(piece.id) or {}).get('work') or {}).get(side.TARGET)
    else:
        target = None if flowreopen.saw_merge(info) or is_final(info, piece) \
            else epic.get('branch') or run.get('branch')
        target = target or final['base']
    logs, remove = [], []
    if 'local_branch' in piece.left or 'remote_branch' not in piece.left:
        logs.append(f'{git} log --oneline -n 20 {branch}')
    if 'remote_branch' in piece.left:  # it can have commits that the local branch does not have
        logs.append(f'{git} fetch {quote(piece.remote)} {branch}, then '
                    f'{git} log --oneline -n 20 FETCH_HEAD')
    if piece.code == removal.CHECKOUT or piece.kind == RUN and not piece.folder:
        if final['base']:  # a run in the checkout: Git deletes no branch that is checked out
            remove.append(f"git -C {folder} switch {quote(final['base'])}")
    elif 'worktree' in piece.left:
        remove.append(f'{git} worktree remove {folder}')
    if 'local_branch' in piece.left:
        remove.append(f'{git} branch -D {branch}')
    if 'remote_branch' in piece.left:
        remove.append(f'{git} push {quote(piece.remote)} --delete {branch}')
    again = f'AP side clean --flow {flow} --id {piece.id}' \
        if piece.kind == SIDE and piece.code == flowclean.CLOSED else f'AP flow cleanup --flow {flow}'
    return {'again': again, 'url': final['url'], 'folder': folder, 'target': target or 'its base',
            'remove': ', then '.join(remove), 'log': ', then '.join(logs),
            'list': f'{git} worktree list', 'status': f'git -C {folder} status --ignored',
            'urls': f"{git} remote get-url --push --all {quote(piece.remote or '')}",
            'switch': f'git -C {folder} switch {branch}',
            'close': f'AP side done --flow {flow} --id {piece.id}',
            'stop': ' and '.join(f'AP stop {quote(sid)}' for sid in piece.sessions)}


def queue_order(info, sid, found=None):
    """The ids of the stories to queue for the story sid, in order: first each failed or blocked one that
    it needs, because `flowreopen` refuses a story before them."""
    found, steps = [] if found is None else found, info.get('steps') or {}
    for dep in steps[sid].get('depends_on') or []:
        if dep not in found and (steps.get(dep) or {}).get('state') in flowreopen.HELD_UP:
            queue_order(info, dep, found)
    found.append(sid)
    return found


def waits_for_requeue(info, piece):
    """True for the work of a story that only a requeue goes on with."""
    step = step_of(info, piece)
    return bool(step) and piece.code in (None, flowclean.OPEN) and not flowreopen.saw_merge(info) \
        and step.get('state') != 'done'


def requeue_commands(info, sid):
    """The commands that queue the story sid again, after the ones that it needs."""
    flow = info['flow']
    found = [requeue_command(flow, one) for one in queue_order(info, sid)]
    if info['steps'][sid].get('state') in UNDER_WAY:
        found.insert(-1, f'AP design step {sid} --flow {flow} --state failed')
    return found


def has_no_request(info, piece):
    """True for the branch of a final request that the flow never opened."""
    return is_final(info, piece) and piece.code in (None, flowclean.REQUEST) \
        and not recorded_final(info)['url'] and not flowclean.deliverable(info)


def publish_command(info, piece):
    """The command that opens the missing final request of the piece, or None when a part of the branch
    that the publish needs is gone."""
    if 'local_branch' not in piece.left or piece.folder and 'worktree' not in piece.left:
        return None
    if piece.kind == EPIC:
        return f"AP design publish --flow {info['flow']}"
    run = endpass.newest_run(info)  # a run with no pid never started
    work = (guard.session_metas().get(run) or {}).get('worktree') or {}
    return f'AP publish {run}' if run and work.get('branch') in (None, piece.branch) else None


def step_text(info, tasks, piece):
    """The step of the owner for a piece that stays."""
    names = words(info, tasks, piece)
    if piece.kind == SIDE and piece.code != TAKEN:
        state = (tasks.get(piece.id) or {}).get('state')
        if state in ('running', 'ended', 'stopped'):
            wait = 'wait for the result of the side task, then ' if state == 'running' else ''
            return (wait + 'run {close}, then {again}').format(**names)
        if state != 'done':  # a kill stopped its start, or it has no record: no command closes it
            return STEPS[removal.NO_RECORD].format(**names)
        if piece.code == flowclean.CLOSED:  # `side clean` needs no request
            return 'run {again}'.format(**names)
    if waits_for_requeue(info, piece):
        return REQUEUE.format(queue=', then '.join(requeue_commands(info, piece.id)), **names)
    if has_no_request(info, piece):
        publish = publish_command(info, piece)
        return PUBLISH.format(publish=publish, **names) if publish else BY_HAND.format(**names)
    if piece.code == flowclean.REQUEST and not flowreopen.saw_merge(info):
        return BY_HAND.format(**names)  # the request of the flow is for another branch
    if piece.code == removal.SESSION and not piece.sessions:
        return 'wait until no session works in {folder}, then run {again}'.format(**names)
    return STEPS.get(piece.code, 'run {again}').format(**names)


def problem_id(subject_, branch):
    """The id of the problem row of a row of `rows`."""
    return f'{CLASS}:{subject_}:{branch}'


def problems(info):
    """A row of the form of `reportfacts.problem_rows` for each piece that needs the owner."""
    tasks, out = side.tasks_of(info['flow']), []
    for piece in filter(lambda one: needs_owner(info, one), pieces(info, tasks)):
        *first, last = [PARTS[part] for part in piece.left]
        parts = f"{', '.join(first)} and {last} of" if first else f'{last} of'
        out.append({
            'id': problem_id(subject(piece), piece.branch), 'class': CLASS,
            'subject': subject(piece), 'state': retry.OPEN,
            'what': f"{parts} {made_for(info, tasks, piece)} {'stay' if first else 'stays'}: "
                    f'{reason(info, piece)}',
            'names': [piece.branch, *([piece.folder] if 'worktree' in piece.left else [])],
            'tries': [], 'count': 0, 'skipped': '', 'solved_by': None,
            'action': step_text(info, tasks, piece)})
    return out

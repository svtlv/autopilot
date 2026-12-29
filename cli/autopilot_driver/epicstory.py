"""The virtual story `epic` (Story 14, Part B): the final pull request as the subject of a fix cycle.

The conductor fixes the failed checks and the merge conflict of a story with the decisions
`ci-failed` and `merge-conflict` (`conductfix`). The final pull request of an epic needs the same
two fixes, and no story of `steps` holds them. So the epic is one more story with the fixed id
`EPIC_ID`:

    conductor.json   stories['epic']: its record, with the `fix` cycle of each event
    flow.json        no entry in `steps`: a path that reads `steps` handles this id

The helpers below give such a path one answer for a story of `steps` and for the epic:

    is_epic        sid is the id of the epic
    worktree_of    the folder of the epic: the integration worktree (`epic.worktree`)
    head_of        the commit of `epic/<slug>` in that worktree
    step_of        the epic in the form of a step of `flow.json`: the worktree, the request (`pr`),
                   the commit that the checks must belong to (`published_sha`: the head of the
                   branch), and no `conflicts` (the host and the worktree hold the conflict)
    pushed_head    the commit of `epic/<slug>` on the remote
    ahead          has a branch on the remote a commit that `epic/<slug>` does not have?
    new_push       has the user pushed a commit to `epic/<slug>`?
    push_ends_conflict  has such a push the solution of the conflict with the base?
    pr_of          the final pull request, or None
    subject        the subject of a decision of the event: `ci-failed` has the story and the request,
                   `merge-conflict` the story
    facts          what the event text of a decision names: the request, the branch, its worktree, the
                   remote and the base, with the failed checks or the conflict files of the caller
    words          the words of a text for the user: `, the epic`, or `, story <id>`
    fixed          the check of a `merge-conflict` fix of the epic (below)
    epic_has       has `epic/<slug>` a commit?
    conflict_solved  has the epic the commit of its last conflict? `keep_conflict` saves the answer
                   before the clean-up removes the branch
    not_pushed     the reason class when the branch on the remote does not have a commit of a fix

The fix of a conflict of the epic is a merge of the base into `epic/<slug>` in the epic worktree
(never a rebase, never a force push, never a write to the base). `fixed` says it is done when:

    the worktree has no open merge  ──►  the base on the remote is in `epic/<slug>`  ──►  the
    remote branch has the commit of the local branch (the model pushed)

Note: each step reads the real state and changes none of it, except the fetch of the base into the
repository (the commit of the base must be there for the ancestor check). A lost network is
`lookup` (no result yet), never a wrong fix.

Layer: it imports `common`, `flows` and `remotes`. `simplestory`, `decidecheck`, `flowclean` and
`reportfacts` import it.
"""
import os
from pathlib import Path

from . import common, flows, remotes

EPIC_ID = 'epic'  # the story id of the final pull request in conductor.json
CONFLICT = 'conflict'  # of `epic` in flow.json: {commit, resolved}, from `keep_conflict`


def is_epic(sid):
    """True when sid is the id of the epic story."""
    return sid is not None and str(sid) == EPIC_ID


def worktree_of(info):
    """The integration worktree of the epic of this flow.json, or None."""
    return ((info or {}).get('epic') or {}).get('worktree') or None


def pr_of(info):
    """The final pull request of the epic of this flow.json, or None."""
    return ((info or {}).get('epic') or {}).get('pr') or None


def git(info, *argv, timeout=60):
    """(exit code, output) of git in the epic worktree; (None, '') when it is no folder."""
    wt = worktree_of(info)
    if not wt or not Path(wt).is_dir():
        return None, ''
    return common.run_quiet(['git', *argv], cwd=wt, timeout=timeout)


def head_of(info):
    """The commit of the integration branch in its worktree, or None."""
    branch = ((info or {}).get('epic') or {}).get('branch')
    code, out = git(info, 'rev-parse', f'refs/heads/{branch}') if branch else (None, '')
    return out.strip() or None if code == 0 else None


def pushed_head(info):
    """The commit of the integration branch on the remote: '' for no such branch, None when the
    remote gives no answer (or the epic has no worktree)."""
    epic, wt = (info or {}).get('epic') or {}, worktree_of(info)
    if not (wt and epic.get('branch') and epic.get('remote') and Path(wt).is_dir()):
        return None
    return remotes.remote_sha(wt, epic['remote'], epic['branch'])


def ahead(info, name):
    """True when the branch `name` on the remote (the base, or the epic branch) has a commit that the
    local `epic/<slug>` does not have. False too for no such branch on the remote. None when the
    remote gives no answer, or the epic has no worktree. It fetches only a new commit."""
    epic, wt = (info or {}).get('epic') or {}, worktree_of(info)
    branch, remote = epic.get('branch'), epic.get('remote')
    if not (wt and branch and remote and name and Path(wt).is_dir()):
        return None
    tip = remotes.remote_sha(wt, remote, name)
    if not tip:
        return None if tip is None else False

    def has():
        code = git(info, 'merge-base', '--is-ancestor', tip, f'refs/heads/{branch}')[0]
        return code == 0 if code in (0, 1) else None  # another code: the commit is not here

    found = has()
    if found is None:
        found = has() if remotes.fetch_pushed(wt, remote, name)[0] == 0 else None
    return None if found is None else not found


def new_push(info, known):
    """True when the user pushed to `epic/<slug>`: from a clone (`ahead`), or from the epic worktree
    (the remote has the local head, and it is not in known: the commits of the driver and of its
    models). known None: nobody knows them, so only a push from a clone counts."""
    if ahead(info, ((info or {}).get('epic') or {}).get('branch')):
        return True
    head = head_of(info)
    return bool(head) and known is not None and head not in known and head == pushed_head(info)


def push_ends_conflict(info, known=()):
    """True when a push of the user to `epic/<slug>` ended the conflict with the base. From a clone:
    the pushed commit has the local head and the base of the remote. From the epic worktree: the fix
    is complete (`fixed`), and the head is not in known (see `new_push`). A failed read and each other
    push give False. It fetches both branches."""
    epic, local, there = (info or {}).get('epic') or {}, head_of(info), pushed_head(info)
    if not (local and there):
        return False
    if there == local:
        return known is not None and local not in known and fixed(info)[0]
    wt, remote = worktree_of(info), epic['remote']
    base = (info or {}).get('base_branch') or epic.get('base')
    tip = remotes.remote_sha(wt, remote, base) if base else None
    if not tip or any(remotes.fetch_pushed(wt, remote, name)[0] != 0
                      for name in (base, epic['branch'])):
        return False
    return all(git(info, 'merge-base', '--is-ancestor', sha, there)[0] == 0 for sha in (local, tip))


def step_of(info):
    """The epic of this flow.json in the form of a step ({} fields are None): see the top."""
    epic = (info or {}).get('epic') or {}
    return {'title': epic.get('title'), 'worktree': worktree_of(info), 'branch': epic.get('branch'),
            'state': 'done' if (info or {}).get('state') == flows.DONE else 'running',
            'pr': pr_of(info), 'published_sha': head_of(info), 'merged_sha': None,
            'conflicts': None}


def subject(event, info):
    """The subject of a decision of the event for the epic: the story, and for `ci-failed` also the
    final pull request. The same value for each attempt, so a start finds its decision again."""
    return {'story': EPIC_ID, **({'pr': pr_of(info)} if event == 'ci-failed' else {})}


def facts(info, checks=None, conflicts=None):
    """The facts of the event text (`conductfix.event_text`): ids and names of the flow only.
    checks: {failed, total} of the failed checks; conflicts: the conflict files."""
    epic = (info or {}).get('epic') or {}
    return {'pr': pr_of(info), 'branch': epic.get('branch'), 'worktree': worktree_of(info),
            'remote': epic.get('remote'), 'base': (info or {}).get('base_branch') or epic.get('base'),
            'checks': checks, 'conflicts': conflicts}


def epic_has(info, sha):
    """True when `epic/<slug>` holds the commit sha. Each worktree has the branches of the
    repository, so this also works after the clean-up of the epic worktree."""
    branch, repo = (info.get('epic') or {}).get('branch'), info.get('repo')
    if not (sha and branch and repo and os.path.isdir(repo)):
        return False
    return common.run_quiet(
        ['git', 'merge-base', '--is-ancestor', sha, f'refs/heads/{branch}'], cwd=repo)[0] == 0


def conflict_solved(info, sha):
    """True when the epic has sha, the commit of its last conflict: in its branch now, or at the time
    of `keep_conflict`. A removed branch says nothing about the conflict."""
    kept = (info.get('epic') or {}).get(CONFLICT) or {}
    return bool(kept.get('commit') == sha and kept.get('resolved')) or epic_has(info, sha)


def keep_conflict(info, sha):
    """Put into info (flow.json, under its lock) if the epic has sha, the commit of its last conflict
    (None: it had none): True for a new fact. The clean-up calls it before it removes the branch."""
    kept = {'commit': sha, 'resolved': conflict_solved(info, sha)} if sha else None
    if not kept or info['epic'].get(CONFLICT) == kept:
        return False
    info['epic'][CONFLICT] = kept
    return True


def words(sid):
    """The words that name story sid after a comma in a text for the user."""
    return ', the epic' if is_epic(sid) else f', story {sid}'


def not_pushed(info, sha):
    """The reason class of a `ci-failed` fix of the epic whose commit sha the host cannot check:
    `checks` when the branch on the remote does not have it (the model did not push), `lookup` when
    the remote cannot be read. None when the remote has it, also below a newer commit, and when the
    remote has no such branch: then the request says what happened."""
    epic = (info or {}).get('epic') or {}
    branch, remote, wt = epic.get('branch'), epic.get('remote'), worktree_of(info)
    if not (wt and branch and remote and Path(wt).is_dir()):
        return None
    tip = remotes.remote_sha(wt, remote, branch)
    if tip in ('', sha):
        return None
    if tip is None or remotes.fetch_pushed(wt, remote, branch)[0] != 0:
        return 'lookup'
    return None if git(info, 'merge-base', '--is-ancestor', sha, tip)[0] == 0 else 'checks'


def fixed(info):
    """(ok, reason class) of a `merge-conflict` fix of the epic: see the top. The classes are those
    of `decidecheck`: `no-merge` (a merge is open, the base is not in the branch, the branch is not
    pushed) and `lookup` (the remote cannot be read: no result yet)."""
    epic = (info or {}).get('epic') or {}
    branch, remote = epic.get('branch'), epic.get('remote')
    base = (info or {}).get('base_branch') or epic.get('base')
    wt = worktree_of(info)
    if not (wt and branch and remote and base and Path(wt).is_dir()):
        return False, 'no-merge'
    if git(info, 'rev-parse', '-q', '--verify', 'MERGE_HEAD')[0] == 0:
        return False, 'no-merge'  # the merge of the base is still open
    tip = remotes.remote_sha(wt, remote, base)
    if tip is None or (tip and remotes.fetch_pushed(wt, remote, base)[0] != 0):
        return False, 'lookup'  # no network: the base is not read yet
    if not tip or git(info, 'merge-base', '--is-ancestor', tip, f'refs/heads/{branch}')[0] != 0:
        return False, 'no-merge'
    there, local = remotes.remote_sha(wt, remote, branch), head_of(info)
    if there is None:
        return False, 'lookup'
    return (True, None) if local and there == local else (False, 'no-merge')

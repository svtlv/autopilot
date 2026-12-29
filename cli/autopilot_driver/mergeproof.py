"""The proof that the work of one commit is merged. The clean-up of merged work removes nothing
without it, because a removal of a branch cannot be undone.

    the tip ─► is in a target, as the host has it now ────────────► ANCESTOR
            ─► is in the head of the merged request of the work ──► REQUEST (a squash or a rebase)
            ─► has each commit in one of them, by its patch ID ───► PATCH (a cherry-pick)
            ─► none of these ─────────────────────────────────────► no proof: the work stays

Rules:
- A proof holds for one exact commit. The caller proves the local tip and the remote tip.
- A target is a branch as the remote has it now. `HEAD` of a checkout and a local base can be old, so
  they prove nothing. Only a repository with no remote uses its local branch.
- `git cherry` leaves out merge commits, and a merge commit can hold work of its own: the resolution
  of a conflict. So each merge commit outside the target needs its own proof: Git merges its two
  parents again with no conflict and gets the same tree. An octopus merge and a Git with no
  `merge-tree --write-tree` (older than 2.38) give no proof.
- What nobody can read now is `Unread`, never "merged" and never "not merged".
- A target branch can lose the work after the proof (a force push). So a proof counts later only after
  a new look at its target (`still_holds`). The head of a merged request does not change.

Layer: it imports `common` and `remotes` only. `cleanup` imports it.
"""
from . import common
from .remotes import fetch_pushed, git_remote, remote_read

ANCESTOR, REQUEST, PATCH = 'ancestor', 'request', 'patch'


class Unread(RuntimeError):
    """The host or Git cannot say it now: a later try can."""


def _git(repo, *argv, timeout=120):
    """(exit code, stdout) of a Git command whose output is parsed; stderr comes on a failure."""
    return common.run_quiet(['git', *argv], cwd=str(repo), timeout=timeout, stderr='on-failure')


def has_commit(repo, sha):
    return _git(repo, 'cat-file', '-e', f'{sha}^{{commit}}')[0] == 0


def local_tip(repo, branch):
    """The commit of the local branch, '' for no such branch. Unread when Git cannot say it."""
    code, out = _git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')
    if code not in (0, 1):  # 1: `-q` found no such branch
        raise Unread(f'Git cannot read the branch {branch}')
    return out.strip() if code == 0 else ''


def remote_of(repo, recorded=None):
    """The remote that holds the branches of repo (recorded: the one of the record), or None for a
    repository with no remote. Unread when the recorded remote is gone."""
    name, url = git_remote(repo, recorded)
    if name and not url:
        raise Unread(f'the remote {name} is gone: add it again')
    return name


def host_tip(repo, remote, branch, url=None):
    """The commit of branch on the remote now, with its history in repo; '' for no such branch.
    url: read this push URL of the remote, also when its name means another one now."""
    sha, _ = remote_read(repo, remote, branch, url)
    if sha is None:
        raise Unread(f'cannot read the branches of {remote}')
    if sha and not has_commit(repo, sha):
        fetch_pushed(repo, remote, branch, url=url)
        if not has_commit(repo, sha):
            raise Unread(f'cannot fetch {branch} of {remote}')
    return sha


def targets(repo, remote, branches, url=None):
    """([(branch, commit)], problem): the branches that can hold the work, as the remote has them.
    With no remote, the local branches. A branch that is not there is no target. problem: the text
    of the first one that nobody can read now, or None. url: see `host_tip`."""
    found, problem = [], None
    for branch in dict.fromkeys(filter(None, branches)):
        try:
            sha = host_tip(repo, remote, branch, url) if remote else local_tip(repo, branch)
        except Unread as exc:
            problem = problem or str(exc)
            continue
        if sha:
            found.append((branch, sha))
    return found, problem


def holds(repo, commit, tip):
    """True when commit has tip in its history."""
    return _git(repo, 'merge-base', '--is-ancestor', tip, commit)[0] == 0


def same_merge(repo, sha, parents):
    """True when Git makes the merge commit sha again from its two parents, with no conflict."""
    if len(parents) != 2:
        return False
    code, tree = _git(repo, 'merge-tree', '--write-tree', '--no-messages', *parents)
    return code == 0 and _git(repo, 'rev-parse', '--verify', '-q', f'{sha}^{{tree}}') \
        == (0, tree.strip())


def same_patches(repo, target, tip):
    """True when target has the patch of each commit of tip that it does not hold."""
    code, out = _git(repo, 'cherry', target, tip)
    if code != 0 or any(not line.startswith('- ') for line in out.splitlines() if line.strip()):
        return False
    code, out = _git(repo, 'rev-list', '--merges', '--parents', tip, f'^{target}')
    return code == 0 and all(same_merge(repo, sha, parents) for sha, *parents
                             in (line.split() for line in out.splitlines() if line.strip()))


def prove(repo, tip, found, request=None):
    """The proof that the work of the commit tip is merged, or None: {by, target, commit}.

    found: the list of `targets`. request: (URL, head commit) of the merged request of this work,
    which the caller checked (`prhost.merged_request`)."""
    for branch, commit in found:
        if holds(repo, commit, tip):
            return {'by': ANCESTOR, 'target': branch, 'commit': commit}
    if request and holds(repo, request[1], tip):
        return {'by': REQUEST, 'target': request[0], 'commit': request[1]}
    for branch, commit in (*found, *((request,) if request else ())):
        if same_patches(repo, commit, tip):
            return {'by': PATCH, 'target': branch, 'commit': commit}
    return None


def still_holds(repo, remote, proof, url=None):
    """True while the target of an earlier proof has the work, False when it lost it, and None when
    the target branch is gone. Unread when nobody can read it now. url: see `host_tip`."""
    target = proof['target']
    if ':' in target:  # the URL of a merged request: no branch name has a colon
        return True
    now = host_tip(repo, remote, target, url) if remote else local_tip(repo, target)
    return holds(repo, now, proof['commit']) if now else None

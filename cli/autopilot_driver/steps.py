"""Design steps in Git: step worktrees, the final PR and the helpers of the epic branch.

`design start` (designstart) and the merge of a story (`design merge`, epicmerge) take their
helpers from here.
"""
import re
import shutil
import subprocess
from pathlib import Path

from . import common, creation, journal, prhost
from .common import now
from .backlog import README, land_items
from .designmove import complete, take_back
from .flowdone import FINAL, READY, close_epic, done_merges, opened_draft
from .flows import (
    FlowError, edit_flow, record_step, require_flow, run_flow_command, set_step, step_id)
from .gitlock import git_lock, require_launch
from .layout import BACKLOG_DIR
from .place import REPO_CONFIGS, change_type, sibling_path
from .remotes import (
    git_remote, remote_host, remote_read, remote_sha, repo_url, safe_url, url_hostname)
from .worktree import branch_owner, porcelain_paths, without_runner, worktree_of

EPIC_PREFIX = 'epic/'
DESIGN_WORKTREE_STEPS = ('reserve', 'worktree', 'record')
DESIGN_PUBLISH_POINTS = ('design-publish.pushed', 'design-publish.opened',
                         'design-publish.recorded')  # test-only
SLUG_LIMIT = 40  # characters of a story title in its branch name
SHOWN = 5  # file names in a refusal
NAV = f'{BACKLOG_DIR}/{README}'


def tail(text):
    return ((text or '').strip().splitlines() or ['?'])[-1][:300]


def git(cwd, *argv, timeout=60):
    return common.run_quiet(['git', *argv], cwd=str(cwd), timeout=timeout)


def git_ok(cwd, *argv, timeout=60, what=None):
    code, out = git(cwd, *argv, timeout=timeout)
    if code != 0:
        raise FlowError(f"{what or 'git ' + argv[0]} failed in {cwd}: {tail(out)}")
    return out


def slugify(text, limit=SLUG_LIMIT):
    return re.sub(r'[^a-z0-9]+', '-', str(text or '').lower()).strip('-')[:limit].rstrip('-')


def design_slug(rel):
    """The slug of a design file: docs/designs/20261201-digest.md gives digest."""
    stem = Path(rel).stem
    return slugify(re.sub(r'^[\d-]+', '', stem) or stem, limit=80) or 'epic'


def epic_lock(repo):
    """One new epic branch at a time in a repository: the flows of it share the branch names."""
    return common.file_lock(common.git_common_dir(repo) / 'autopilot-epic.lock')


def require_epic(info):
    epic = info.get('epic') or {}
    if not epic.get('branch') or not epic.get('worktree'):
        raise FlowError(f"flow {info.get('flow')} has no integration branch: run design start "
                        'first')
    why = owner_problem(info)
    if why:
        raise FlowError(why)
    require_owner(info, epic['branch'])
    return epic


def owner_problem(info):
    """Why the flow of info changes no branch of its epic any more, or None: another flow took it
    over (`taken_over`), or the epic branch or the branch of a story that is not done has the owner
    mark of another flow. A caller that writes reads it while it holds git_lock: a takeover
    (`flow rebuild`) holds that lock too."""
    flow, taker = info.get('flow'), info.get('taken_over')
    if taker:
        return (f'the flow {taker} took over flow {flow}, which changes nothing any more: '
                f'continue the flow {taker}')
    epic = (info.get('epic') or {}).get('branch')
    if not epic:
        return None
    open_ = [s.get('branch') for s in (info.get('steps') or {}).values() if s.get('state') != 'done']
    for branch in filter(None, [epic, *open_]):
        owner = branch_owner(info['repo'], branch)
        if owner and owner != flow:
            return (f'the branch {branch} belongs to the flow {owner} now: flow {flow} changes '
                    f'nothing on it; continue the flow {owner}')
    return None


def require_owner(info, branch):
    """FlowError when branch is gone, or was deleted and made again since this flow made it."""
    if branch_owner(info['repo'], branch) != info['flow']:
        raise FlowError(f"the branch {branch} is not the one that flow {info['flow']} made (it "
                        'was deleted, or made again): start a new flow with an epic of another '
                        'slug for the remaining work')


def require_checkout(wt, branch):
    """FlowError unless the integration worktree wt has branch checked out.

    The merge, the table commit and the backlog commit go to its HEAD, but the push sends
    branch.
    """
    if git(wt, 'symbolic-ref', '-q', 'HEAD') != (0, f'refs/heads/{branch}'):
        raise FlowError(f'the integration worktree {wt} does not have {branch} checked out: '
                        f'switch it back (git -C "{wt}" switch {branch}), or run design start '
                        'again when the folder is gone, then repeat this command')


def require_step(info, sid):
    step = (info.get('steps') or {}).get(sid)
    if step is None:
        raise FlowError(f"flow {info.get('flow')} has no story {sid}; its stories: "
                        f"{', '.join(info.get('steps') or {}) or 'none'}")
    return step


def is_ancestor(folder, sha, branch):
    return git(folder, 'merge-base', '--is-ancestor', sha, f'refs/heads/{branch}')[0] == 0


def publish_access(repo, recorded=None):
    """The remote and the signed-in pull request tool of repo; FlowError when one is missing.

    Every story merge needs a pull request, so a COMPLEX flow starts only with both. recorded
    is the remote of an epic that started before: a second start stays on it.
    """
    remote, url = git_remote(repo, recorded)
    if recorded and not url:
        raise FlowError(f'the remote {recorded} of the epic is gone: add it again '
                        f'(git remote add {recorded} <url>)')
    if not remote:
        raise FlowError('the repository has no git remote: every story goes through a pull '
                        'request; add one (git remote add origin <url>) and start again')
    host = remote_host(url, repo)
    tool = prhost.TOOLS.get(host)
    if not tool:
        raise FlowError(f'no pull request support for {safe_url(url)}: autopilot opens '
                        'pull requests with gh (GitHub) or glab (GitLab)')
    if not shutil.which(tool):
        raise FlowError(f'{tool} is not installed: install it and log in ({tool} auth login), '
                        'because every story goes through a pull request')
    hostname = url_hostname(repo_url(url, repo) or url)  # an SSH alias gives its real host
    code, out = common.run_quiet([tool, 'auth', 'status'] +
                                 (['--hostname', hostname] if hostname else []), timeout=30)
    if code != 0:
        where = f' to {hostname}' if hostname else ''
        raise FlowError(f'{tool} is not logged in{where}: run "{tool} auth login" and start '
                        f'again ({tail(out)})')
    return {'remote': remote, 'url': url, 'host': host, 'tool': tool, 'hostname': hostname}


def untracked_configs(source):
    """The repository configs (and runner scripts) of source that Git does not track."""
    source = Path(source)
    names = [n for n in REPO_CONFIGS if (source / n).is_file()]
    scripts = source / '.ralphex' / 'scripts'
    if scripts.is_dir():
        names += sorted(p.relative_to(source).as_posix() for p in scripts.rglob('*')
                        if p.is_file())
    return [n for n in names if git(source, 'ls-files', '--error-unmatch', '--', n)[0] != 0]


class HeldWorktree(FlowError):
    """The worktree has a change that is not committed, or Git cannot say that it has none."""


def dirty_files(wt):
    """The files of the worktree with changes that are not committed. The files of the runner and
    the untracked copies of the repository configs are no change. HeldWorktree when `git status`
    fails."""
    own = set(untracked_configs(wt))
    try:
        paths = porcelain_paths(str(wt), strict=True)
    except (OSError, subprocess.SubprocessError) as exc:
        said = getattr(exc, 'stderr', None)
        why = prhost.error_line(said if isinstance(said, str) and said else str(exc), 160)
        raise HeldWorktree(f'git status failed in {wt}: {why}')
    return [p for p in without_runner(paths) if p not in own]


def refuse_dirty(wt, rule):
    """HeldWorktree when the epic worktree has a change that a merge or a publish could take or
    lose. rule: the text of the reason."""
    dirty = dirty_files(wt)
    if dirty:
        names = ', '.join(dirty[:SHOWN]) + (', ...' if len(dirty) > SHOWN else '')
        raise HeldWorktree(f'the epic worktree {wt} has changes that are not committed ({names}): '
                           f'{rule}; commit or remove them')


def copy_configs(source, target, keep=False):
    """Copy the untracked configs of source into the worktree target (no commit). keep: a file
    that the target has stays as it is. FlowError before a write through a symbolic link of the
    target, or into a folder at the path of the file (the copy would go into it): the branch can
    hold a link that leads out of the worktree."""
    copied = []
    for name in untracked_configs(source):
        src, dst = Path(source) / name, Path(target) / name
        if dst.is_file() and (keep or dst.read_bytes() == src.read_bytes()):
            continue
        parts = Path(name).parts
        if dst.is_dir() or any(Path(target, *parts[:n]).is_symlink()
                               for n in range(1, len(parts) + 1)):
            raise FlowError(f'the config {name} is not copied to {target}: its path there is a '
                            'folder or has a symbolic link; remove it')
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append(name)
    return copied


def live_worktree(repo, branch):
    """The folder of the worktree of branch, or None (no worktree, or its folder is gone)."""
    existing = worktree_of(str(repo), branch)
    return str(Path(existing)) if existing and Path(existing).is_dir() else None


def add_worktree(repo, branch, target, start, record):
    """(path, reused): the worktree of branch, or a new one (a new branch from start). record: the
    creation record of the branch (`creation.Record`)."""
    existing = worktree_of(str(repo), branch)
    if existing and Path(existing).is_dir():  # Git lists C:/x on Windows: the form of a new one
        record.found(Path(existing))
        return str(Path(existing)), True
    if existing:  # the folder was deleted by hand: forget it and make the worktree again
        git(repo, 'worktree', 'prune')
    has = git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] == 0
    path, n = Path(target), 2
    while path.exists():
        path = Path(f'{target}-{n}')
        n += 1
    argv = ['worktree', 'add', str(path), branch] if has else \
        ['worktree', 'add', '-b', branch, str(path), start]
    with record.adding(path, new=not has):
        git_ok(repo, *argv, timeout=120, what='git worktree add')
    return str(path), False


def commit_paths(folder, paths, message):
    """Commit the paths that have changes in folder; the new commit, or None when none changed.

    A file of the runner folders is never taken.
    """
    dirty = set(porcelain_paths(str(folder)))
    paths = [p for p in without_runner(dict.fromkeys(paths)) if p in dirty]
    if not paths:
        return None
    git_ok(folder, 'add', '--', *paths)
    # Git on Windows can list a file as changed whose content is the committed one (only its
    # line ends or its times differ): then nothing is staged, and a commit would fail
    if git(folder, 'diff', '--cached', '--quiet', '--', *paths)[0] == 0:
        return None
    git_ok(folder, 'commit', '-q', '--only', '-m', message, '--', *paths, timeout=120,
           what='git commit')
    return git(folder, 'rev-parse', 'HEAD')[1]


def commit_on(folder, before, message):
    """{'commit': sha} when HEAD of folder is the commit of message right on top of before, else
    None: the check of a journal commit step (a kill after the commit, before its marker)."""
    if not before:
        return None
    code, out = git(folder, 'log', '--no-show-signature', '-1', '--format=%H %P%n%s', 'HEAD')
    lines = out.splitlines() if code == 0 else []
    if len(lines) == 2 and lines[0].split()[1:] == [before] and lines[1] == message:
        return {'commit': lines[0].split()[0]}
    return None


def begin_op(ops, kind, key=None, **kw):
    """journal.begin of a design operation; a journal error is a FlowError of the command."""
    try:
        return journal.begin(ops, kind, key, **kw)
    except journal.JournalError as exc:
        raise FlowError(str(exc))


def push_branch(flow, folder, remote, branch):
    """Push branch when the remote does not have its commit; True when it pushed. Never forced."""
    local = git_ok(folder, 'rev-parse', f'refs/heads/{branch}')
    there = remote_sha(folder, remote, branch)
    if there == local:
        creation.on_remote(flow, folder, remote, branch, there)
        return False
    code, out = creation.push(flow, folder, remote, branch, f'refs/heads/{branch}', local, there)
    if code != 0:
        raise FlowError(f'git push failed (never forced): {prhost.error_line(out, 200)} '
                        f'(branch {branch})')
    return True


def read_text(path):
    return Path(path).read_bytes().decode('utf-8', errors='replace')


def write_text(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        fh.write(text)


def own_worktree(flow, repo, branch, target, start, record):
    """add_worktree for a branch that flow owns: with its owner mark, also on a branch that is
    there, and its creation record."""
    with creation.owner_mark(flow, repo, branch):
        return add_worktree(repo, branch, target, start, record)


def check_epic_branch(flow, repo, remote, branch):
    """FlowError when branch exists and this flow did not make it.

    Epics of different dates can have the same slug: a shared branch would put this design
    into the work and the open pull request of the other epic.
    """
    if branch_owner(repo, branch) == flow:
        return
    there = remote_sha(repo, remote, branch)
    if there is None:
        raise FlowError(f'cannot read the branches of {remote}: check the network and the '
                        'login, then start again')
    local = git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] == 0
    if local or there:
        raise FlowError(f"the branch {branch} exists already {'here' if local else 'on ' + remote}"
                        ' and this flow did not make it (an epic with the same slug): give the '
                        'epic file another slug and ask the design-review question again, or '
                        'delete the branch when that epic is finished')


def check_story_branch(flow, repo, branch, recorded):
    """FlowError when the story branch exists and is not the one of this flow.

    The branch of this flow has its owner mark, or no mark and a record in flow.json (recorded:
    the branch of the story there). A new epic with the slug of an earlier one gives the same
    story branch names, so a branch that was left behind would bring its work into this epic.
    """
    if git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] != 0:
        return
    owner = branch_owner(repo, branch)
    if owner == flow or (owner is None and recorded == branch):
        return
    wt = live_worktree(repo, branch)
    used = f' (first remove its worktree {wt})' if wt else ''
    raise FlowError(f'the branch {branch} exists already and this flow did not make it (an epic '
                    f'with the same slug): rename it (git branch -m {branch} <new-name>), or '
                    f'delete it when nobody needs its work{used} (git branch -D {branch}), then '
                    'run design worktree again')


class BranchGone(FlowError):
    """The branch of a removed worktree is gone, so nothing can make the worktree again."""


def revive_worktree(flow, repo, path, branch, owned=False):
    """Make the removed worktree path of branch again from the branch, with the repository
    configs. owned: the branch must have the owner mark of the flow (the epic branch); else a
    branch with no mark counts too. A folder that is there stays as it is. BranchGone when the
    branch is gone; FlowError when it is of another flow or Git does not make the worktree."""
    with git_lock(flow):
        require_launch(flow)
        if git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] != 0:
            raise BranchGone(f'the branch {branch} of the removed worktree {path} is gone')
        owner = branch_owner(repo, branch)
        if owner != flow and (owned or owner is not None
                              and not creation.on_borrowed_branch(flow, repo, branch)):
            raise FlowError(f'the branch {branch} is not the one of flow {flow}: the worktree '
                            f'{path} is not made again')
        record = creation.Record(flow, repo, branch)
        record.settle()  # a kill can have come after the last `git worktree add`
        if not Path(path).is_dir():
            git(repo, 'worktree', 'prune')  # forgets only a worktree with no folder
            with record.adding(path, new=False):
                git_ok(repo, 'worktree', 'add', str(path), branch, timeout=120,
                       what='git worktree add')
        copy_configs(repo, path, keep=True)


def step_names(info, sid):
    """(branch, worktree folder) of a story: {type}/<slug>-<id>-<title> in <Design-title>-<id>."""
    epic, step = info['epic'], info['steps'][sid]
    title = step.get('title') or f'story {sid}'
    branch = f"{change_type(title)}/{epic['slug']}-{sid}-{slugify(title) or 'story'}"
    return branch, sibling_path(info['repo'], branch, {'summary': f"{epic['title']}-{sid}"})


def open_step(flow, sid):
    """`design worktree`: reserve a story and its slot, then make its branch and worktree.

    One journaled operation (kind design-worktree, key the story id, in the flow's ops/ folder;
    DESIGN_WORKTREE_STEPS). reserve queues the story to planning: it checks the dependencies
    and the slots under the flow lock. worktree makes the branch from the current epic/<slug>
    under git_lock, with the owner mark of the flow first, and record keeps both in flow.json.
    An existing branch of another epic is refused (check_story_branch). A refused or failed
    create ends the journal and queues the story again. A story in planning gets its worktree
    again (reused when it exists).
    """
    sid = step_id(sid)
    info = require_flow(flow)
    require_launch(flow, info)
    epic = require_epic(info)
    require_step(info, sid)
    ops = journal.ops_dir(flow=flow)
    with journal.op_lock(ops, 'design-worktree', sid):
        info = require_flow(flow)
        step = require_step(info, sid)
        state = step.get('state') or 'queued'
        if state not in ('queued', 'planning') and \
                not (ops / f'design-worktree-{sid}.json').exists():
            raise FlowError(f'story {sid} is {state}: design worktree takes a queued story (queue '
                            f'a failed or blocked one again with design step {sid} --state queued)')
        branch, target = step_names(info, sid)
        branch, target = step.get('branch') or branch, step.get('worktree') or target
        repo = info['repo']
        j = begin_op(ops, 'design-worktree', sid,
                     params={'branch': branch, 'base': epic['branch']},
                     steps=DESIGN_WORKTREE_STEPS,
                     data={'reused': bool(live_worktree(repo, branch))})

        def reserve():
            set_step(flow, sid, 'planning', reason='design worktree: the story starts')
            return {'from': 'queued'}

        def reserved():
            planning = require_step(require_flow(flow), sid).get('state') == 'planning'
            return {'from': 'planning'} if planning else None

        def head(wt):
            return {'worktree': wt, 'forked_from': git(wt, 'rev-parse', 'HEAD')[1]}

        def there():
            wt = live_worktree(repo, branch)
            return head(wt) if wt else None

        try:
            j.step('reserve', reserve, check=reserved)
            with git_lock(flow):
                require_launch(flow)
                # before the step: its check accepts any worktree of the branch
                check_story_branch(flow, repo, branch, step.get('branch'))
                creating = creation.Record(flow, repo, branch, creation.STORY, sid)
                made = j.step('worktree', lambda: head(own_worktree(
                    flow, repo, branch, target, epic['branch'], creating)[0]), check=there)
                creating.found(made['worktree'])  # the check found it, after a kill or a reuse
                configs = copy_configs(repo, made['worktree'])
        except Exception as exc:  # the slot is free again: the story waits for a new try
            reserved_here = j.mark('reserve') is not None
            j.finish()  # first: a kill before the queue change leaves a story in planning
            if reserved_here:
                set_step(flow, sid, 'queued', reason=f'design worktree failed: {exc}')
            raise

        def record():
            record_step(flow, sid, branch=branch, worktree=made['worktree'], base=epic['branch'],
                        forked_from=made['forked_from'])
            return {}

        j.step('record', record)
        resumed = j.resumed
        j.finish()
    wt = made['worktree']
    return {'flow': flow, 'step': sid, 'state': 'planning', 'branch': branch, 'worktree': wt,
            'base': epic['branch'], 'forked_from': made['forked_from'],
            'reused': j.data['reused'], 'configs': configs,
            'next': f'cd {wt} and plan the story there: plan --flow {flow} --step {sid}',
            **({'resumed': True} if resumed else {})}


def epic_body(info):
    """The default description of the final pull request: the epic and its story table."""
    epic = info['epic']
    rows = ['| Story | Title | State | PR |', '|---|---|---|---|']
    for sid, step in (info.get('steps') or {}).items():
        rows.append(f"| {sid} | {step.get('title') or ''} | {step.get('state') or 'queued'} | "
                    f"{step.get('pr') or '—'} |")
    return (f"Epic `{epic.get('path')}`: {epic.get('title')}.\n\n" + '\n'.join(rows) +
            '\n\n(autopilot design publish)\n')


def publish_epic(flow, body=None, title=None, close=True, draft=False):
    """`design publish`: the final pull request from epic/<slug> into the flow's base branch.

    It opens as a draft while a story is not done, and a reused draft becomes ready when
    every story is done. A closed or merged request of the branch counts too, also by hand
    (`prhost.existing_pr`), and the result names one that blocks a new request (`request_state`,
    `request_url`, `request_step`). close false is the mode of the conductor. draft, of the
    conductor only: a problem of the flow is open and body lists it. Then the request opens as a
    draft (as a normal one when the host has no drafts), and a reused draft stays one. The field
    `final` of flow.json says what the driver opened (`flowdone.opened_draft`). The stored backlog
    items of stories that did not merge are written and committed first. With every story done,
    the design moves to the completed folder before the push (designmove). The base is the
    recorded one; it must be on the remote, and an open request of the branch must go into it. No
    journal: a rerun after a kill (DESIGN_PUBLISH_POINTS, designmove.MOVE_POINTS) finds the moved
    design, the push (push_branch checks the remote) and the request (open_pr looks it up), so it
    moves the design once, pushes once and opens one request. With every story done and its
    request open, the flow is done (flowdone), unless close is false: the conductor (Story 14)
    closes the flow itself, only when the request can merge (`conductepic`). The request is looked
    up and created inside `prhost.final_request`, so a create that a killed command left at work
    ends first.

    The request is saved with an empty `epic.proof`, and then one read of it must prove it
    (`prhost.proof`): the proof is saved. With no proof, the result has `proof_problem`, and the
    flow is not done. All of this runs inside git_lock, so no story merge comes between.
    """
    with prhost.final_request(flow) as watch, git_lock(flow):  # the operation lock first
        info = require_flow(flow)
        epic = require_epic(info)
        wt, branch, remote = epic['worktree'], epic['branch'], epic['remote']
        base = info.get('base_branch') or epic.get('base')
        require_checkout(wt, branch)
        take_back(wt, info['design']['path'])
        if not close:  # under the lock: a file can change after the look of the conductor
            refuse_dirty(wt, 'the conductor publishes the epic only from a clean worktree')
        landed = land_items(flow, wt, steps=info.get('steps') or {})
        # A failed commit leaves the landed items `merged` but untracked: a retry lands nothing
        # new, so it also takes every dirty file of the backlog folder.
        left = [p for p in porcelain_paths(str(wt))
                if close and p.startswith(f'{BACKLOG_DIR}/')]  # the conductor: its own files only
        files = [i['file'] for i in landed] + left
        written = [i for i in landed if i['written']] or [p for p in left if p != NAV]
        message = (f'docs(backlog): add {len(written)} item(s) of stories that did not merge'
                   if written else 'docs(backlog): update the navigation')
        backlog = commit_paths(wt, [NAV] + files, message)
        there, why = remote_read(wt, remote, base)
        if there is None:  # the server error line comes first: the conductor keeps the start only
            raise FlowError(f'cannot read the branches of {remote}: '
                            f'{prhost.error_line(why, 160)}: check the network and the login, '
                            'then publish again')
        if not there:
            raise FlowError(f'the base branch {base} is not on {remote}: the final pull request '
                            f'goes only into it; push it (git push -u {remote} {base}) and '
                            'publish again')
        waiting = [k for k, s in info['steps'].items() if s.get('state') != 'done']
        wanted = draft or bool(waiting)
        design = None if waiting else complete(flow, info)
        info = require_flow(flow)  # with the new path of the design
        pushed = push_branch(flow, wt, remote, branch)
        common.crash_point('design-publish.pushed')  # a rerun finds the push and the request
        _, url = git_remote(wt, remote)  # the request goes where the branch was pushed
        head = git_ok(wt, 'rev-parse', f'refs/heads/{branch}')  # the pushed commit
        try:
            made = prhost.open_pr(
                wt, url, branch, base, title or epic.get('title') or branch,
                body or epic_body(info), wanted, strict=True, flow=flow, commit=head,
                normal=not close, final=True, watch=watch)
        except (prhost.BaseMismatch, prhost.PrLookupError) as exc:
            raise FlowError(str(exc))
        pr, skipped = made.pop('pr'), made.pop('skipped')
        if pr and not wanted and pr.get('draft'):  # reused: opened while a story was not done
            if (info.get(FINAL) or {}).get('url') == pr['url']:
                # before the call. Only the command of the owner is the decision of a person
                with edit_flow(flow) as saved:
                    saved[FINAL]['state'] = READY if close else None
            skipped = prhost.mark_ready(wt, remote_host(url, wt), pr['url'])
            pr['draft'] = bool(skipped)
        common.crash_point('design-publish.opened')
        done, unproved = False, None
        if pr:
            with edit_flow(flow) as info:
                # the conductor: a request that stays a draft is no publish, so a later try runs
                stays = not close and not wanted and bool(pr.get('draft'))
                info['epic'].update(pr=pr['url'], published_at=now(), proof={},
                                   published_all=not waiting and not stays,
                                   published_waiting=None if stays else waiting)
                if wanted and not close:
                    opened_draft(info, pr)
            common.crash_point('design-publish.recorded')  # the flow is not done with no proof
            proof, unproved = prhost.proof(wt, remote_host(url, wt), pr['url'], base, head,
                                           done_merges(info), epic.get('remote'))
            if proof:
                with edit_flow(flow) as info:
                    info['epic']['proof'] = proof
                    done = close and not waiting and close_epic(info)
    return {**made, 'flow': flow, 'epic': branch, 'base': base, 'pushed': pushed, 'pr': pr,
            'skipped': skipped, 'not_done': waiting, 'flow_done': done, 'design': design,
            'draft': bool(pr.get('draft')) if pr else bool(waiting),
            'backlog': {'items': landed, 'commit': backlog},
            **({'proof_problem': unproved} if unproved else {})}


def cmd_design_worktree(args):
    run_flow_command(open_step, args.flow, args.step)


def cmd_design_publish(args):
    try:
        body = Path(args.body_file).read_text(encoding='utf-8') if args.body_file else None
    except OSError as exc:
        common.die(f'cannot read --body-file: {exc}')
    run_flow_command(publish_epic, args.flow, body=body, title=args.title)

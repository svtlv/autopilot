"""`flow rebuild`: bring a COMPLEX flow back when the state folder and its mirror are lost, or let a
new flow take over the integration branch of an old one.

The Git branches hold what a new record needs: the epic branch has the accepted design and the
merge commit of each finished story, and a story branch has its plan.

    old flow ─► owner rules ─► first own commit and design ─► story records ─► base and request
    ─► transfer under the locks ─► flow.json ─► conductor.json ─► conductor

Note: each check and each read comes before the first write. The old flow is the one with
`taken_over` equal to this flow (a call after a kill), else the owner of the epic branch. For an
owner with no record, it is the flow with `taken_over` equal to that owner: the takeover of the
owner is not complete, so only the owner can go on.

The first own commit (`first_own_commit`) is on the first-parent line of the epic branch, with no
merge commit. For each design with the slug of the branch: the oldest commit of `design start`
at or after the commit that added the design, else that commit. The newest result wins.

The transfer keeps this order: `taken_over` into the old record, the owner marks of the story
branches, the owner mark of the epic branch with its worktree, the new flow.json. It holds the
epic lock of the repository, git_lock of the old flow and each story publish lock of the old flow,
with no wait. A kill in it is completed by the next call of the same flow. A kill after the write
of flow.json leaves no conductor record or no conductor: a second call writes a missing record and
starts a conductor that nothing runs.

The creation records (`creation`): the old record gets the list `moved` with `taken_over`, each
folder and branch that the new flow takes. The new flow copies the entries `made` of these branches.
It has no flow.json yet, so its entries wait in `made-intent.json`: a kill after the epic worktree
is made loses no record. The new flow.json takes them, and then the file goes.

Rules:
- A paused or stopped old flow needs `--take-over`, which only the owner asks for. Each other old
  flow with a record is refused. An owner with no record does not block.
- The base: `--base`, the base of the old record, the one base of all kept requests. The current
  branch is no default.
- The request: the recorded one (`requests` or `epic.pr`), else the host (`prhost.epic_requests`).
- An unreadable host or a base that is not certain writes nothing.
- No story runs in the main checkout: an epic or story branch that is checked out there refuses.
"""
import contextlib
import os
import posixpath
import re
import subprocess
import time
from pathlib import Path

from . import (
    changecheck, common, conductlaunch, conductover, conductrec, creation, flowcmd, prhost)
from .common import now
from .design import blob_hash, check_design
from .designstart import ACCEPTED, SUBJECT, parsed
from .epicmerge import committed_bytes, trailer_commit
from .flows import (
    FlowError, edit_flow, flow_file, load_flow, ready_steps, require_flow, run_flow_command,
    start_flow)
from .gitlock import git_lock, publish_lock
from .layout import DESIGNS_COMPLETED, DESIGNS_DIR, plans_dir
from .place import sibling_path
from .plancheck import parse_plan
from .steps import (
    EPIC_PREFIX, copy_configs, design_slug, epic_lock, git, git_ok, is_ancestor, live_worktree,
    own_worktree, owner_problem, publish_access, step_names)
from .takeover import (
    taken_by, read_old, check_owner, recorded_request, recorded_base, base_and_request)
from .worktree import branch_owner, owner_key, porcelain_paths

PR_RE = re.compile(r' \((https?://[^()\s]+)\)$')  # the end of a merge subject of design merge


def main_checkout(cwd=None):
    """The root of the main checkout of the repository around cwd."""
    code, out = common.run_quiet(['git', 'worktree', 'list', '--porcelain'], cwd=cwd)
    first = out.splitlines()[0] if code == 0 and out else ''
    if not first.startswith('worktree '):
        raise FlowError('not inside a git repository: run flow rebuild in the repository')
    root = common.git_root(first[len('worktree '):])
    if not root:
        raise FlowError('the repository has no main checkout (it is bare)')
    return root


def live_owner(repo, branch, flow, taken=None):
    """The other flow that owns branch and has a record, or None. taken: the flow that this call
    takes over, which is accepted."""
    owner = branch_owner(repo, branch)
    if not owner or owner in (flow, taken) or not common.FLOW_ID_RE.fullmatch(owner):
        return None
    return owner if load_flow(owner) else None


def in_main(folder, repo):
    """True when folder is the main checkout repo. No story runs there."""
    return Path(folder).resolve() == Path(repo).resolve()


def main_busy(branch, repo, base):
    return FlowError(f'{branch} is checked out in the main checkout {repo}: switch it to '
                     f'{base}, then run flow rebuild again')


def holds(repo, folder, branch):
    """True when folder is the worktree of branch in the repository repo."""
    live = live_worktree(repo, branch)
    try:
        return bool(live) and os.path.samefile(live, folder)
    except OSError:
        return False


def free_folder(info, sid):
    """The folder where the conductor can make the worktree of a story that has none: the one of
    `step_names`, else the first free one with a number. Another branch can be in a used one."""
    target = str(step_names(info, sid)[1])
    path, n = Path(target), 2
    while path.exists():
        path, n = Path(f'{target}-{n}'), n + 1
    return str(path)


def has_branch(repo, branch):
    return git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{branch}')[0] == 0


def find_epic(flow, repo, epic=None):
    """The epic branch of the flow: the named one, else the one with its owner mark."""
    if epic:
        if not epic.startswith(EPIC_PREFIX) or not has_branch(repo, epic):
            raise FlowError(f'{epic} is not a local {EPIC_PREFIX}<slug> branch (make it from the '
                            f'remote one: git branch {epic} <remote>/{epic})')
        return epic
    listing = git_ok(repo, 'for-each-ref', '--format=%(refname)', f'refs/heads/{EPIC_PREFIX}')
    found = [b for b in (r[len('refs/heads/'):] for r in listing.splitlines())
             if branch_owner(repo, b) == flow]
    if len(found) != 1:
        what = f"the branches {', '.join(found)} name" if found else 'no epic branch names'
        raise FlowError(f'{what} the flow {flow} as the owner: name the branch with '
                        f'--epic {EPIC_PREFIX}<slug>')
    return found[0]


def touched(repo, ref, kinds, path):
    """(commit, subject) of each commit of the first-parent line of ref, with no merge commit, that
    does one of kinds (A, M, D) to path, newest first."""
    out = parsed(repo, '-c', 'log.follow=false', '-c', 'log.showRoot=true', 'log',
                 '--no-show-signature', '--first-parent', '--no-merges', '--no-renames',
                 f'--diff-filter={kinds}', '--format=%H%x1f%s', ref, '--', path)
    return [tuple(line.split('\x1f', 1)) for line in out.splitlines()]


def first_own_commit(repo, branch):
    """(the first own commit of the epic branch, the path of its design at the branch tip). A design
    can be on the base before `design start`, so the commit that adds the file is not enough."""
    slug, ref = branch[len(EPIC_PREFIX):], f'refs/heads/{branch}'
    tip = parsed(repo, 'ls-tree', '-r', '-z', '--name-only', ref, '--', DESIGNS_DIR).split('\0')
    paths = {p for p in tip if p.endswith('.md') and design_slug(p) == slug
             and posixpath.dirname(p) in (DESIGNS_DIR, DESIGNS_COMPLETED)}
    if not paths:
        raise FlowError(f'{branch} has no design file with the slug {slug} in {DESIGNS_DIR}/ or '
                        f'{DESIGNS_COMPLETED}/')
    line = parsed(repo, 'rev-list', '--first-parent', ref).split()  # the newest first
    at = {sha: n for n, sha in enumerate(line)}
    best = None
    for name in sorted({posixpath.basename(p) for p in paths}):
        new, done = f'{DESIGNS_DIR}/{name}', f'{DESIGNS_COMPLETED}/{name}'
        back = {sha for sha, _ in touched(repo, ref, 'D', done)}  # a move back adds it again
        added = next((sha for sha, _ in touched(repo, ref, 'A', new) if sha not in back), None)
        starts = [sha for sha, subject in touched(repo, ref, 'AM', new)
                  if subject.startswith(SUBJECT) and (added is None or at[sha] <= at[added])]
        found = starts[-1] if starts else added
        if found and (best is None or at[found] < at[best[0]]):
            best = found, new if new in paths else done
    if not best:
        raise FlowError(f'{branch} has no commit of its own that adds its design: no commit of '
                        f'design start and no commit that adds a design with the slug {slug}')
    return best


def merge_commits(repo, first, branch):
    """The first-parent commits of the epic from its first own commit on, oldest first, as
    (sha, parents, time, subject)."""
    code, parent = git(repo, 'rev-parse', '--verify', '-q', f'{first}^')
    out = git_ok(repo, 'log', '--no-show-signature', '--first-parent', '--reverse',
                 '--format=%H%x1f%P%x1f%ct%x1f%s', f'refs/heads/{branch}',
                 *([f'^{parent}'] if code == 0 else []))
    return [(sha, parents.split(), int(t), subject)
            for sha, parents, t, subject in (line.split('\x1f', 3) for line in out.splitlines())]


def tasks_of(data):
    """The task sections of the bytes of a plan file, or of None."""
    return parse_plan((data or b'').decode('utf-8', errors='replace'))[0]


def listed_bytes(repo, name, branch):
    """The committed bytes of a plan that the diff of the branch lists. The branch has it, so no
    bytes means that Git failed (a timeout): a FlowError, never a plan with no work."""
    data = committed_bytes(repo, name, f'refs/heads/{branch}')
    if data is None:
        shown = changecheck.shown_text(name, repo)  # a file name can hold a secret
        raise FlowError(f'git cannot read {shown} of the branch {branch}: try again')
    return data


def story_plans(repo, epic, branch, wt):
    """({plan path: its task sections}, True when a plan that is gone, or that has an uncommitted
    edit, has ticked boxes in its commit) of the plans of a story branch.

    Only the plans of the story count: those that the branch adds or changes since its fork from
    the epic, and the uncommitted ones of its worktree. docs/plans/completed/ is below the plans
    folder, so it counts too. A plan that is gone from the worktree is no plan of the story. Its
    committed ticks show that work started, also after an edit that takes them away. A rename
    that is not committed leaves one plan, not two, also when only the case of its name changes. A
    move out of the plans folder, or a new name that is gone, leaves a plan that is gone.
    A `git status` that fails, or a committed plan that Git cannot read, is a FlowError: it can
    hide a plan or its work.
    """
    plans = plans_dir(repo)[0]
    if Path(plans).is_absolute():
        return {}, False
    fork = git_ok(repo, 'merge-base', f'refs/heads/{epic}', f'refs/heads/{branch}')
    listing = parsed(repo, 'diff', '--name-only', '--no-renames', '--diff-filter=AM', '-z', fork,
                     f'refs/heads/{branch}', '--', plans)
    names = [p for p in listing.split('\0') if p.endswith('.md')]
    committed = set(names)
    renamed = {}
    try:  # of a rename, only the new path is a changed one
        changed = porcelain_paths(wt, strict=True, renamed=renamed) if wt else []
    except (OSError, subprocess.SubprocessError) as exc:
        raise FlowError(f'git status failed in {wt}, so a plan can be hidden: try again '
                        f'({common.one_line(exc)})') from exc
    scanned = [n for n in changed if n.startswith(f'{plans}/') and n.endswith('.md')]
    names += scanned
    dirty = set(changed)
    # where case does not count, the old name of a case-only rename is still a file. The old name
    # stays when its new name is out of the plans folder or gone: it is the only trace of the plan
    moved = {old for old, new in renamed.items() if new in scanned and (Path(wt) / new).is_file()}
    names = [n for n in names if n in dirty or n not in moved]
    found, lost = {}, False
    for name in dict.fromkeys(names):
        gone = bool(wt) and not (Path(wt) / name).is_file()
        if gone and name not in committed:
            continue
        data = (Path(wt) / name).read_bytes() if name in dirty and not gone \
            else listed_bytes(repo, name, branch)
        tasks = tasks_of(data)
        if gone:
            lost = lost or any(task['done'] for task in tasks)
            continue
        found[name] = tasks
        if name in dirty:  # the edit can take ticks away: the committed ones still count
            before = [name, *(old for old, new in renamed.items() if new == name)]
            lost = lost or any(
                task['done'] for old in before if old in committed
                for task in tasks_of(listed_bytes(repo, old, branch)))
    return found, lost


def story_plan(repo, epic, branch, wt):
    """(plan path or None, True when a plan has ticked boxes, the plans when there are several)
    of a story branch. A plan is a file with task sections: a file with none counts only when it
    is the one file. With several plans, no rule says which one is the work of the story, so
    none is taken: a complete one would hide the open tasks of another."""
    found, lost = story_plans(repo, epic, branch, wt)
    tasked = [name for name, tasks in found.items() if tasks]
    several = tasked if len(tasked) > 1 else []
    names = tasked or list(found)
    started = lost or any(task['done'] for tasks in found.values() for task in tasks)
    return names[0] if len(names) == 1 else None, started, several


def story_record(flow, repo, stub, sid, first, commits, notes, old=None):
    """The step record of one story, from its merge commit or its branch. old: the record of the
    flow that this call takes over: its branches are of this epic."""
    step = dict(stub['steps'][sid], state='queued')
    recorded = (((old or {}).get('steps') or {}).get(sid) or {}).get('branch')
    branch = recorded if recorded and has_branch(repo, recorded) else step_names(stub, sid)[0]
    epic = stub['epic']['branch']
    wt = live_worktree(repo, branch) if has_branch(repo, branch) else None
    merged = next((c for c in reversed(commits)
                   if len(c[1]) > 1 and c[3].startswith(f'Merge story {sid}:')), None)
    other = live_owner(repo, branch, flow, old and old['flow']) if has_branch(repo, branch) else None
    if merged:
        sha, parents, when, subject = merged
        pr = PR_RE.search(subject)
        table = trailer_commit(repo, sha, sid, tip=f'refs/heads/{epic}')
        step.update(state='done', published_sha=parents[1], merged_at=when,
                    merged_sha=table or sha, **({'pr': pr.group(1)} if pr else {}))
        if other:  # the branch name is used again: it is not the work of this story
            step['worktree_removed'] = True
            return step
        step['branch'] = branch
        step.update({'worktree': wt} if wt else {'worktree_removed': True})
        return step
    if not has_branch(repo, branch):
        return step
    # a branch of this epic starts from it, so it has the first own commit of the epic
    if other or not is_ancestor(repo, first, branch):
        notes.append(f'story {sid} stays queued: the branch {branch} is not of this epic')
        return step
    plan, started, several = story_plan(repo, epic, branch, wt)
    if several:  # `running`: the conductor asks, and no new plan session adds one more
        # the report shows this note, and a file name can hold a secret
        names = changecheck.safe_reason(', '.join(several), repo)
        notes.append(f'story {sid} has several plans: {names}')
    # with no worktree, the conductor makes it from the branch at this path
    step.update(state='running' if started or several else 'planning', branch=branch, base=epic,
                forked_from=git_ok(repo, 'merge-base', f'refs/heads/{epic}',
                                   f'refs/heads/{branch}'),
                worktree=wt or free_folder(stub, sid), **({'plan': plan} if plan else {}))
    if not wt:
        notes.append(f'story {sid} has no worktree of {branch}')
    return step


@contextlib.contextmanager
def old_locks(old, sids):
    """git_lock and each story publish lock of the flow old, with no wait: a command of it can
    hold one, and `design start` of a flow takes the epic lock inside its git_lock. stale 0: the
    lock of an exited process, such as a killed flow rebuild, is free."""
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(git_lock(old, wait=0, stale=0))
            for sid in sids:
                stack.enter_context(publish_lock(old, sid, wait=0, stale=0))
        except common.LockTimeout as exc:
            raise FlowError(f'a command of flow {old} works now: run flow rebuild again when it '
                            f'ends ({exc})') from None
        yield


def check_again(flow, old, take_over, repo, branch, tip):
    """Under the locks of the old flow: it is as it was read, and no create of its request runs."""
    other = old['flow']
    fresh = require_flow(other)
    check_owner(flow, fresh, take_over)
    why = prhost.final_request_blocker(other)
    if why:
        raise FlowError(why)
    if recorded_request(fresh, branch) != recorded_request(old, branch) \
            or recorded_base(fresh) != recorded_base(old) \
            or git_ok(repo, 'rev-parse', f'refs/heads/{branch}') != tip:
        raise FlowError(f'flow {other} or {branch} changed meanwhile: run flow rebuild again')


def moved_places(repo, branch, old, found):
    """[{git_dir, branch, folder}] of each branch that the new flow takes: the epic branch and the
    branch of each story in found. folder: its worktree now, else the one of the record old, and not
    the free folder that a story with no worktree gets (`free_folder`)."""
    stories = old.get('steps') or {}
    rows = [(branch, live_worktree(repo, branch) or (old.get('epic') or {}).get('worktree'))]
    rows += [(step['branch'], live_worktree(repo, step['branch'])
              or (stories.get(sid) or {}).get('worktree'))
             for sid, step in found.items() if step.get('branch')]
    git_dir = creation.repository(repo)
    return [{'git_dir': git_dir, 'branch': name, 'folder': folder} for name, folder in rows]


def mark_taken(old, flow, branch, moved):
    """`taken_over` and `moved` (`moved_places`) of the old record in one write, with one line in
    its decision log."""
    with edit_flow(old) as info:
        info['taken_over'] = flow
        had = info.get('moved') or []  # a call after a kill
        info['moved'] = had + [row for row in moved if row not in had]
    folder = common.flow_dir(old)
    if not any(d.get('taken_over') == flow for d in common.read_jsonl(folder / 'decisions.jsonl')):
        common.log_decision(folder, kind='decision', by='autopilot', taken_over=flow,
                            text=f'flow {flow} took over the integration branch {branch}: this '
                                 'flow changes nothing more',
                            reason='the owner moved the epic with flow rebuild')


def log_rebuild(flow, info):
    """The one recovery decision of a rebuild; a run after a kill adds it when it is missing."""
    folder = common.flow_dir(flow)
    done = info.get('rebuilt')
    if not done or any(d.get('rebuilt') for d in common.read_jsonl(folder / 'decisions.jsonl')):
        return
    common.log_decision(folder, kind='recovery', by='autopilot', restored=True, rebuilt=True,
                        text=done['text'], reason=done['reason'])


def place_worktrees(flow):
    """Give a started story with no worktree path its path, where the conductor makes it again.
    A CLI older than 1.3.0 rebuilt a flow with no such path, or with the main checkout."""
    with edit_flow(flow) as info:
        repo = info['repo']
        for sid, step in info['steps'].items():
            branch, wt = step.get('branch'), step.get('worktree')
            if not branch or step['state'] == 'queued' or conductover.ended(step):
                continue
            # a saved path stays when its worktree has the branch, or nothing is there yet
            if wt and not in_main(wt, repo) and (holds(repo, wt, branch) or not Path(wt).exists()):
                continue
            wt = live_worktree(repo, branch)
            if wt and in_main(wt, repo):
                raise main_busy(branch, repo, info['epic']['base'])
            step['worktree'] = wt or free_folder(info, sid)


def write_record(flow, info):
    """The conductor record of the rebuilt flow, when it has none yet: the stage `stories` and
    all story records in one atomic write. A started story with no record is one that the
    conductor skips, so the flow would never end. A story whose `design merge` by hand did not
    end, or stopped on a conflict, gets the stage `merge`. A queued story gets no record: it
    starts when it is ready."""
    if (conductrec.read(flow) or {}).get('stage') is None:
        place_worktrees(flow)
    with conductrec.edit(flow) as rec:
        if rec['stage'] is not None:
            return
        stories = {}
        for sid, step in info['steps'].items():
            if step['state'] == 'done':
                stories[sid] = dict(conductrec.story(None, sid), stage='ended')
            elif step['state'] in ('running', 'planning'):
                stories[sid] = dict(conductrec.story(None, sid), stage='worktree',
                                    plan_file=step.get('plan'), rebuilt=True)
            elif step['state'] != 'queued' and not conductover.ended(step):
                stories[sid] = dict(conductrec.story(None, sid), stage='merge',
                                    plan_file=step.get('plan'), run_session=step.get('session'))
        rec.update(state='running', stage='stories', step='stories', stories=stories)
        common.crash_point('rebuild.record')


def start_conductor(flow):
    """Start the conductor of the rebuilt flow; its start result."""
    common.crash_point('rebuild.conductor')
    return flowcmd.start_conductor(flow, 'complex', conductlaunch.REBUILD)


def finish_rebuild(flow, info):
    """What a second call does for a rebuild that a kill stopped: the conductor record when the
    flow has none, then the conductor when the record is not final and no conductor lives. The
    result keys to add."""
    if info.get('state') != 'active' or not info.get('rebuilt') or owner_problem(info):
        return {}  # another flow can have the branches now: it gets no second conductor
    write_record(flow, info)
    rec = conductrec.read(flow)
    if rec['state'] in conductrec.FINAL or conductrec.alive(rec) or conductrec.locked(flow):
        return {}
    return {'conductor': start_conductor(flow)}


def rebuild_flow(flow, epic=None, base=None, cwd=None, take_over=False):
    """`flow rebuild`: restore the flow from the mirror, else write it again from its branches.
    take_over: the owner lets this flow take the epic of a paused or stopped flow."""
    if not common.FLOW_ID_RE.fullmatch(flow or ''):
        raise FlowError(f'bad flow id: {flow!r}')
    path = flow_file(flow)
    had = path.exists()
    info = load_flow(flow)  # a lost record comes back from the mirror here
    if info:
        log_rebuild(flow, info)
        creation.drop_draft(flow)  # a kill can have come before its delete
        return {'flow': flow, 'source': 'state' if had else 'mirror', 'rebuilt': False,
                **finish_rebuild(flow, info)}
    if had:
        raise FlowError(f'{path} cannot be read: move it away, then run flow rebuild again')
    repo = main_checkout(cwd)
    with epic_lock(repo):
        out = from_branches(flow, repo, epic, base, take_over)
    return dict(out, conductor=start_conductor(flow))  # the conductor takes the epic lock too


def from_branches(flow, repo, epic, asked, take_over):
    taken = taken_by(repo, flow)
    old, source = read_old(taken) if taken else (None, None)
    of_old = ((old or {}).get('epic') or {}).get('branch')
    branch = find_epic(flow, repo, epic or of_old)
    if old and branch != of_old:
        raise FlowError(f'flow {flow} takes over the branch {of_old} of flow {taken}, not '
                        f'{branch}: name --epic {of_old}, or no --epic')
    if not old:
        owner = branch_owner(repo, branch)
        if owner and owner != flow and common.FLOW_ID_RE.fullmatch(owner):
            old, source = read_old(owner)
            if not old:  # a kill stopped the takeover of owner after its owner mark
                before = taken_by(repo, owner)
                old, source = read_old(before) if before else (None, None)
    old_id = old['flow'] if old else None
    if old:
        check_owner(flow, old, take_over)
    other = live_owner(repo, branch, flow, old_id)
    if other:
        raise FlowError(f'the branch {branch} belongs to the flow {other}: continue that flow '
                        f'(flow next --flow {other})')
    if old:  # before the first read of the host
        why = prhost.final_request_blocker(old_id)
        if why:
            raise FlowError(why)
    tip = git_ok(repo, 'rev-parse', f'refs/heads/{branch}')
    first, rel = first_own_commit(repo, branch)
    data = committed_bytes(repo, rel, f'refs/heads/{branch}')
    check = check_design(rel, data)
    if check['verdict'] != 'ready':
        raise FlowError(f'the design {rel} on {branch} is not ready: '
                        + '; '.join(check['problems']))
    access = publish_access(repo, ((old or {}).get('epic') or {}).get('remote'))
    slug = branch[len(EPIC_PREFIX):]
    title = check['title'] or slug
    record = {'branch': branch, 'slug': slug, 'path': rel, 'remote': access['remote'],
              'host': access['host'], 'title': title}
    stub = {'repo': repo, 'epic': record,
            'steps': {s['id']: {'title': s['title'], 'depends_on': s['depends_on']}
                      for s in check['steps']}}
    commits = merge_commits(repo, first, branch)
    notes = []
    found = {sid: story_record(flow, repo, stub, sid, first, commits, notes, old)
             for sid in stub['steps']}
    base, request = base_and_request(repo, access, branch, first, old, source, asked)
    wt = live_worktree(repo, branch)
    if wt and in_main(wt, repo):
        raise main_busy(branch, repo, base)
    here = git(repo, 'branch', '--show-current')[1].strip()
    if here in [step_names(stub, sid)[0] for sid in found] \
            + [step.get('branch') for step in found.values()]:
        raise main_busy(here, repo, base)

    sids = sorted({*found, *((old or {}).get('steps') or {})})
    with old_locks(old_id, sids) if old else contextlib.nullcontext():
        if old:
            check_again(flow, old, take_over, repo, branch, tip)
            moved = moved_places(repo, branch, old, found)
            mark_taken(old_id, flow, branch, moved)
            common.crash_point('rebuild.taken')
            creation.adopt(flow, repo, old, [row['branch'] for row in moved])
        for step in found.values():
            if step.get('branch') and has_branch(repo, step['branch']):
                git_ok(repo, 'config', owner_key(step['branch']), flow)
        common.crash_point('rebuild.stories')
        wt = own_worktree(flow, repo, branch, sibling_path(repo, branch, {'summary': title}),
                          base, creation.Record(flow, repo, branch, creation.EPIC, draft=True))[0]
        copy_configs(repo, wt, keep=True)
        common.crash_point('rebuild.epic')
        record.update(worktree=wt, base=base)
        extra = {}
        if request:  # an empty proof: the flow is not done before a proof of this request
            extra['requests'] = {branch: dict(
                prhost.request_entry(branch, request['base'], request['url']),
                source=request['source'])}
            record.update(pr=request['url'], proof={}, published_all=False)
        blob = blob_hash(data)
        states = ', '.join(f'{sid} {step["state"]}' for sid, step in found.items())
        rebuilt = {
            'text': f'rebuilt flow {flow} from the branches: {branch} into {base}, stories: '
                    f'{states}' + (f", taken over from flow {old_id}" if old else '')
                    + (f", final request {request['url']} from the {request['source']}"
                       if request else '')
                    + (f" ({'; '.join(notes)})" if notes else ''),
            'reason': ('the owner moved the epic to this flow' if old
                       else 'the state folder and the mirror had no flow record')
                      + '. The accepted revision is now the committed epic blob '
                        f'{blob[:12]}: it holds the story table, so it differs from the first '
                        'approved blob'}
        common.atomic_write(common.flow_dir(flow, create=True) / ACCEPTED, data)
        start_flow('complex', f'rebuilt: {title}', repo, base_branch=base, flow=flow, record={
            'stage': 'steps', 'epic': dict(record, started=now()), 'steps': found,
            'design': {'path': rel, 'file': str((Path(wt) / rel).resolve()),
                       'title': check['title']},
            'accepted_design': {'path': rel, 'blob': blob, 'by': 'rebuild', 'qid': None,
                                't': now(), 't_iso': time.strftime('%Y-%m-%dT%H:%M:%S')},
            'rebuilt': rebuilt, creation.FIELD: creation.read_draft(flow), **extra})
        common.crash_point('rebuild.flow')
        creation.drop_draft(flow)
    info = require_flow(flow)
    log_rebuild(flow, info)
    write_record(flow, info)
    return {'flow': flow, 'source': 'branches', 'rebuilt': True, 'epic': branch, 'base': base,
            'worktree': wt, 'design': rel, 'took_over': old_id,
            'request': request and request['url'],
            'steps': {sid: step['state'] for sid, step in info['steps'].items()},
            'ready': ready_steps(info), 'notes': notes}


def cmd_flow_rebuild(args):
    run_flow_command(rebuild_flow, args.flow, args.epic, args.base, take_over=args.take_over)

"""`flow rebuild`: bring a COMPLEX flow back when the state folder and its mirror are lost, or let a
new flow take over the integration branch of an old one.

The Git branches hold what a new record needs: the epic branch has the accepted design and the
merge commit of each finished story, and a story branch has its plan.

    old flow ─► owner rules ─► first own commit and design ─► story records ─► base and request
    ─► transfer under the locks ─► flow.json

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
with no wait. A kill in it is completed by the next call of the same flow.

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
"""
import contextlib
import posixpath
import re
import time
from pathlib import Path

from . import common, creation, mirror, prhost
from .common import now
from .design import blob_hash, check_design
from .designstart import ACCEPTED, SUBJECT, parsed
from .epicmerge import committed_bytes, trailer_commit
from .flowdone import INCOMPLETE
from .flows import (
    DONE, FlowError, edit_flow, flow_file, load_flow, ready_steps, requeue_command, require_flow,
    run_flow_command, start_flow)
from .gitlock import git_lock, publish_lock
from .layout import DESIGNS_COMPLETED, DESIGNS_DIR, plans_dir
from .place import sibling_path
from .plancheck import parse_plan
from .remotes import fetch_pushed, remote_read
from .steps import (
    EPIC_PREFIX, copy_configs, design_slug, epic_lock, git, git_ok, is_ancestor, live_worktree,
    own_worktree, publish_access, step_names)
from .worktree import branch_owner, owner_key, porcelain_paths

PR_RE = re.compile(r' \((https?://[^()\s]+)\)$')  # the end of a merge subject of design merge
WAIT_STATES = {'pausing': 'paused', 'stopping': 'stopped'}  # the state that a takeover waits for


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


def taken_by(repo, flow):
    """The flow that flow takes over already: its record in the state folder or the mirror has
    `taken_over` equal to flow. None when there is none."""
    git_dir = common.git_common_dir(repo)
    found = mirror.mirrored_flows(git_dir) if git_dir else {}
    for path in (common.state_root() / 'flows').glob('*/flow.json'):
        found[path.parent.name] = common.read_json(path)
    return next((name for name, info in sorted(found.items())
                 if name != flow and common.FLOW_ID_RE.fullmatch(name) and isinstance(info, dict)
                 and info.get('taken_over') == flow), None)


def read_old(old):
    """(record, 'record' or 'mirror') of the flow old, or (None, None) with no record."""
    had = flow_file(old).exists()
    info = load_flow(old)  # a lost record comes back from the mirror here
    return (info, 'record' if had else 'mirror') if info else (None, None)


def done_text(old):
    """Why no flow takes over the done flow of the record old."""
    other = old['flow']
    if old.get('result') != INCOMPLETE:
        return f'flow {other} is done: its work is complete. Start a new flow for more work'
    open_ = [sid for sid, step in (old.get('steps') or {}).items() if step.get('state') != 'done']
    commands = ', '.join(requeue_command(other, sid) for sid in open_) \
        or f'AP design step <sid> --flow {other} --state queued'
    return (f'flow {other} is done with an incomplete result, and no flow takes it over: queue '
            f'its work again ({commands})')


def check_owner(flow, old, take_over):
    """FlowError unless flow can take the epic over from the flow of the record old."""
    other, state, taker = old['flow'], old.get('state') or 'active', old.get('taken_over')
    if taker == flow:
        return  # a call after a kill completes the transfer
    if taker:
        raise FlowError(f'the flow {taker} took over flow {other}: continue the flow {taker}, or '
                        f'run flow rebuild --flow {taker} again to complete it')
    if state == DONE:
        raise FlowError(done_text(old))
    if state in ('paused', 'stopped'):
        if not take_over:
            raise FlowError(f'the epic belongs to flow {other}, which is {state}: continue it with '
                            f'flow resume --flow {other}. Only when the owner asks for a takeover, '
                            'add --take-over')
        return
    if state in WAIT_STATES:
        raise FlowError(f'the epic belongs to flow {other}, which is still {state}: run flow '
                        f'rebuild again when flow status --flow {other} says {WAIT_STATES[state]}')
    raise FlowError(f'the epic belongs to flow {other}: continue that flow (flow next --flow '
                    f'{other}), or stop it (flow stop --flow {other}) and then run flow rebuild '
                    'with --take-over')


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


def ticked(text):
    """True when a task section of the plan has a ticked box."""
    return any(task['done'] for task in parse_plan(text)[0])


def story_plan(repo, epic, branch, wt):
    """(plan path or None, True when a plan has ticked boxes) of a story branch.

    Only the plans of the story count: those that the branch adds or changes since its fork from
    the epic, and the uncommitted ones of its worktree. docs/plans/completed/ is below the plans
    folder, so it counts too.
    """
    plans = plans_dir(repo)[0]
    if Path(plans).is_absolute():
        return None, False
    fork = git_ok(repo, 'merge-base', f'refs/heads/{epic}', f'refs/heads/{branch}')
    listing = parsed(repo, 'diff', '--name-only', '--no-renames', '--diff-filter=AM', '-z', fork,
                     f'refs/heads/{branch}', '--', plans)
    texts = {p: None for p in listing.split('\0') if p.endswith('.md')}
    if wt:
        for name in porcelain_paths(wt):
            if name.startswith(f'{plans}/') and name.endswith('.md') and (Path(wt) / name).is_file():
                texts[name] = (Path(wt) / name).read_bytes()
    for name, data in texts.items():
        data = committed_bytes(repo, name, f'refs/heads/{branch}') if data is None else data
        if data is not None and ticked(data.decode('utf-8', errors='replace')):
            return name, True
    return next(iter(texts), None), False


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
    plan, started = story_plan(repo, epic, branch, wt)
    step.update(state='running' if started else 'planning', branch=branch, base=epic,
                forked_from=git_ok(repo, 'merge-base', f'refs/heads/{epic}',
                                   f'refs/heads/{branch}'),
                **({'plan': plan} if plan else {}), **({'worktree': wt} if wt else {}))
    if not wt:
        notes.append(f'story {sid} has no worktree of {branch}')
    return step


def recorded_request(old, branch):
    """(url, base) of the final request in the record old, or (None, None)."""
    entry = ((old or {}).get('requests') or {}).get(branch) or {}
    url = entry.get('url') or ((old or {}).get('epic') or {}).get('pr')
    return (url, entry.get('base')) if url else (None, None)


def recorded_base(old):
    return old and (old.get('base_branch') or (old.get('epic') or {}).get('base'))


def host_requests(repo, access, branch, first):
    """`prhost.epic_requests` of the branch, after a fetch of it: the heads of the requests."""
    remote = access['remote']
    sha, why = remote_read(repo, remote, branch)
    if sha is None:
        raise FlowError(f'cannot read the branches of {remote}: {prhost.error_line(why, 160)}: '
                        'check the network and the login, then run flow rebuild again')
    if sha:  # with no branch on the remote, the local one holds the work
        code, out = fetch_pushed(repo, remote, branch)
        if code != 0:
            raise FlowError(f'git fetch of {branch} failed: {prhost.error_line(out, 160)}: run '
                            'flow rebuild again')
    try:
        return prhost.epic_requests(repo, access['host'], branch, access['url'], first, remote)
    except prhost.PrLookupError as exc:
        raise FlowError(str(exc))


def base_and_request(repo, access, branch, first, old, source, asked):
    """(base, the request {'url', 'base', 'source'} or None) of the flow. FlowError when the base
    is not certain or the host cannot be read."""
    url, into = recorded_request(old, branch)
    known = recorded_base(old)
    found = host_requests(repo, access, branch, first) if asked or not url else []
    if asked:
        if known and asked != known:
            raise FlowError(f"--base {asked} differs from the base {known} of flow {old['flow']}: "
                            f'name --base {known}, or no --base')
        wrong = next((r for r in found if r['state'] == 'open' and r['base'] != asked), None)
        if wrong:
            raise FlowError(f"--base {asked} differs from the base {wrong['base']} of the open "
                            f"request {wrong['url']}: change its base or close it, or name "
                            f"--base {wrong['base']}")
    base = asked or known
    if not base:
        bases = sorted({r['base'] for r in found if r['base']})
        if len(bases) != 1:
            what = f"the requests of {branch} name the bases {', '.join(bases)}" if bases \
                else f'no record and no request of {branch} names a base'
            raise FlowError(f'{what}: name the branch that the epic goes into with --base B')
        base = bases[0]
    if base.startswith(EPIC_PREFIX) or not has_branch(repo, base):
        raise FlowError(f'cannot take {base} as the base branch: name the branch that the epic '
                        'goes into with --base B')
    if url:
        return base, {'url': url, 'base': into or base, 'source': source}
    # an open request first, else the newest one: a closed one then blocks a new one
    pick = next((r for r in reversed(found) if r['state'] == 'open'), found[-1] if found else None)
    return base, pick and {'url': pick['url'], 'base': pick['base'], 'source': 'host'}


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
    branch of each story in found. folder: its worktree now, else the one of the record old."""
    stories = old.get('steps') or {}
    rows = [(branch, live_worktree(repo, branch) or (old.get('epic') or {}).get('worktree'))]
    rows += [(step['branch'], step.get('worktree') or (stories.get(sid) or {}).get('worktree'))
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
        return {'flow': flow, 'source': 'state' if had else 'mirror', 'rebuilt': False}
    if had:
        raise FlowError(f'{path} cannot be read: move it away, then run flow rebuild again')
    repo = main_checkout(cwd)
    with epic_lock(repo):
        return from_branches(flow, repo, epic, base, take_over)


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
    if wt and Path(wt).resolve() == Path(repo).resolve():
        raise FlowError(f'{branch} is checked out in the main checkout {repo}: switch it to '
                        f'{base}, then run flow rebuild again')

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
        common.crash_point('rebuild.recorded')
        creation.drop_draft(flow)
    info = require_flow(flow)
    log_rebuild(flow, info)
    return {'flow': flow, 'source': 'branches', 'rebuilt': True, 'epic': branch, 'base': base,
            'worktree': wt, 'design': rel, 'took_over': old_id,
            'request': request and request['url'],
            'steps': {sid: step['state'] for sid, step in info['steps'].items()},
            'ready': ready_steps(info), 'notes': notes}


def cmd_flow_rebuild(args):
    run_flow_command(rebuild_flow, args.flow, args.epic, args.base, take_over=args.take_over)

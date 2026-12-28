"""The rules of a takeover by `flow rebuild`: which old flow a new flow can take over, and the base
and the final pull request that the new flow gets.

    taken_by, read_old ─► check_owner ─► base_and_request

Note: each function only reads. It reads the records, Git and the host. `rebuild` makes each write.

Layer: it imports `common`, `flowdone`, `flows`, `mirror`, `prhost`, `remotes` and `steps`. Only
`rebuild` imports it.
"""
from . import common, mirror, prhost
from .flowdone import INCOMPLETE
from .flows import DONE, FlowError, flow_file, load_flow, requeue_command
from .remotes import fetch_pushed, remote_read
from .steps import EPIC_PREFIX, git

WAIT_STATES = {'pausing': 'paused', 'stopping': 'stopped'}  # the state that a takeover waits for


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
    if base.startswith(EPIC_PREFIX) or git(repo, 'rev-parse', '--verify', '-q', f'refs/heads/{base}')[0] != 0:
        raise FlowError(f'cannot take {base} as the base branch: name the branch that the epic '
                        'goes into with --base B')
    if url:
        return base, {'url': url, 'base': into or base, 'source': source}
    # an open request first, else the newest one: a closed one then blocks a new one
    pick = next((r for r in reversed(found) if r['state'] == 'open'), found[-1] if found else None)
    return base, pick and {'url': pick['url'], 'base': pick['base'], 'source': 'host'}

"""The records of the publish of a SIMPLE flow in flow.json.

    publish.push_run ──► intend_simple      final_create: the branch of a request, before its create
                     ──► record_simple      publish: the request, with an empty `proof`
                     ──► prove_simple       publish.proof (`prhost.proof`): the flow can be done
                     ──► record_no_request  no_request: why the run has no request

A run with no flow, or of a complex flow, has none of these records (`simple_flow`).
"""
from . import common, prhost
from .common import die
from .flows import FlowError, edit_flow, load_flow
from .remotes import repo_url


def record_simple(flow, **published):
    """Record the pull request of a simple flow in flow.json (`publish`): flow cleanup asks for
    its state. `draft` is there when this publish wants a draft: the end of the flow keeps it.
    `ready` is there when it wants one and the request is not a draft.
    `stayed_draft` is there when it wants none and the request is a draft (`finalpr.clear` removes
    it). A complex flow and a flow without flow.json record nothing: False."""
    if simple_flow(flow) is None:
        return False
    try:
        with edit_flow(flow) as info:
            info['publish'] = published
            info.pop('no_request', None)
    except (FlowError, common.LockTimeout) as exc:
        die(f'published, but could not record it in flow.json: {exc}')
    return True


def simple_flow(flow):
    """flow.json of the SIMPLE flow of a run (also one in triage), or None: a run with no flow, or
    of a complex flow. Only such a flow has the records of `record_simple`."""
    info = load_flow(flow) if flow else None
    return None if info is None or info.get('kind') == 'complex' else info


def intend_simple(flow, folder, host, branch, url, base):
    """Save the branch and the repository of a final request before its create (`final_create` of
    flow.json): a kill can come after the host made the request and before `prhost.remember`. The
    repository is the one of the push URL, with no login (`repo_url`)."""
    if simple_flow(flow) is None:
        return
    try:
        with edit_flow(flow) as info:
            info['final_create'] = {'branch': branch, 'base': base, 'host': host,
                                    'repo': repo_url(url, folder)}
    except (FlowError, common.LockTimeout) as exc:
        die(f'pushed, but could not record the publish in flow.json: {exc}')


def other_final_request(flow, folder, branch, url, base):
    """The result that stops a new request of branch, or None. A SIMPLE flow has one final request,
    also when a newer run works on another branch. The caller asks only when branch has no request
    to use (`prhost.existing_pr`), so one that the owner opened on the host is used.

    With no recorded request, the branch of the last create (`intend_simple`) is looked up in the
    repository of that create, also when the push URL or the branch is now another one. A request
    of it is recorded. The caller holds `prhost.final_request`, so no create
    still runs. PrLookupError when the host cannot be read."""
    info = simple_flow(flow) or {}
    recorded = info.get('requests') or {}
    found = next(((name, entry['url']) for name, entry in recorded.items()
                  if name != branch and entry.get('url')), None)
    last = info.get('final_create') or {}
    # the same branch in the same repository has no request: the caller just looked
    if not found and last and (last['branch'], last['repo']) != (branch, repo_url(url, folder)):
        made = prhost.find(flow, folder, last['host'], last['branch'], last['repo'])
        if made:
            found = last['branch'], made['url']
            try:
                prhost.remember(flow, last['branch'], last['base'], made['url'])
            except (FlowError, common.LockTimeout) as exc:
                die(f'pushed, but could not record the pull request in flow.json: {exc}')
    if not found:
        return None
    other, request = found
    step = (f'put the work of {branch} into {other}, or open the pull request of {branch} into '
            f'{base} on the host, then run the publish command again')
    if other == branch:  # found in the repository of the last create
        step = ('set the push URL of the remote back to the repository of that request, then run '
                'the publish command again')
    # the URL comes first: the conductor keeps only the start of a long message
    return {'skipped': f'no new pull request: {request} of {other} is the final pull request of '
                       f'the flow: {step}', 'request_url': request, 'request_step': step}


def record_no_request(flow, branch, mode, reason, step=None):
    """Record why the run of a SIMPLE flow ends with no request (`no_request` of flow.json) for the
    final report: the branch that has the work, the publish mode, the reason and the step of the
    owner (None: none). A recorded request removes it. It is not `publish`, so it changes no rule
    of the end of the flow."""
    if simple_flow(flow) is None:
        return
    try:
        with edit_flow(flow) as info:
            info['no_request'] = {'branch': branch, 'mode': mode, 'reason': reason, 'step': step}
    except (FlowError, common.LockTimeout) as exc:
        die(f'could not record the publish in flow.json: {exc}')


def prove_simple(flow, folder, host, url, base, head):
    """Read the final request at url once and save its proof into the `publish` record of the
    SIMPLE flow (`prhost.proof`): None, or why there is no proof."""
    found, why = prhost.proof(folder, host, url, base, head)
    if found:
        try:
            with edit_flow(flow) as info:
                if (info.get('publish') or {}).get('pr') == url:
                    info['publish']['proof'] = found
        except (FlowError, common.LockTimeout) as exc:
            die(f'published, but could not record it in flow.json: {exc}')
    return why

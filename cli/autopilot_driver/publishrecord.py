"""The records of the publish of a SIMPLE flow in flow.json.

    publish.push_run ──► record_simple      publish: the request, with an empty `proof`
                     ──► prove_simple       publish.proof (`prhost.proof`): the flow can be done
                     ──► record_no_request  no_request: why the run has no request

A run with no flow, or of a complex flow, has none of these records (`simple_flow`).
"""
from . import common, prhost
from .common import die
from .flows import FlowError, edit_flow, load_flow


def record_simple(flow, **published):
    """Record the pull request of a simple flow in flow.json (`publish`): flow cleanup asks for
    its state. `draft` is there when this publish wants a draft: the end of the flow keeps it.
    `ready` is there when it wants one and the request is not a draft. A
    complex flow and a flow without flow.json record nothing."""
    info = load_flow(flow)
    if info is None or info.get('kind') == 'complex':
        return
    try:
        with edit_flow(flow) as info:
            info['publish'] = published
            info.pop('no_request', None)
    except (FlowError, common.LockTimeout) as exc:
        die(f'published, but could not record it in flow.json: {exc}')


def simple_flow(flow):
    """flow.json of the SIMPLE flow of a run (also one in triage), or None: a run with no flow, or
    of a complex flow. Only such a flow has the records of `record_simple`."""
    info = load_flow(flow) if flow else None
    return None if info is None or info.get('kind') == 'complex' else info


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

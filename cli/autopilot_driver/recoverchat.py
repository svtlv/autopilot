"""The items of `flow recover` that the chat does itself.

`recover.plan` gives each function the part of the flow itself (a `recover.Part` with no story):
the chat runs the command of each item, so no worker takes part.

    switch_item     the account switch: a call of the chat moves the sessions that are left
    queue_item      the queue answers that a kill stopped
    wake_item       a `flow wake` that a kill stopped
    side_items      each side task (`side`) with a result that no chat relayed (action `side`), and
                    each `running` task with no sign of life (a blocked item). Both read the
                    record and write nothing: `side.seen_state` sees a settled result file. The
                    field `side` of the blocked item tells `recoverask` to ask no question
    decision_items  each lost decision model (a session of kind decide): `AP resume <session>`,
                    or a blocked item when its inbox holds a stop request that a kill cut.
                    A decision model that ended gets no item: the driver reads its result

Layer: below `recover`, which imports it; it never imports `recover`.
"""
from . import common, guard, side
from .sessions import session_lost


def items(data, chat):
    """The items of the chat, in this order: the switch, the queue, the wake-up, the side tasks,
    then the lost decision models."""
    found = [switch_item(data, chat), queue_item(data, chat), wake_item(data, chat),
             *side_items(data, chat), *decision_items(data, chat)]
    return [x for x in found if isinstance(x, dict)]


def queue_item(data, chat):
    """The item of the queue answers that a kill stopped: any call of the queue delivers them."""
    stopped = [op for op in data.ops if op['kind'] == 'answer' and not op['running']]
    if not stopped:
        return None
    bad = next((op for op in stopped if op.get('error')), None)
    if bad:
        return chat.finish(bad)
    return chat.item('finish-op', data.info.get('stage'), 'a kill stopped the answer of '
                     f"{', '.join(op['key'] for op in stopped)}", f'AP question list --flow {data.flow}')


def switch_item(data, chat):
    """The item of the account switch: a call of the chat moves the sessions that are left."""
    why = data.switch.due(data.ops)
    if not why:
        return None
    return chat.item('finish-op', data.info.get('stage'), why,
                     f'AP flow next --flow {data.flow} --timeout 0')


def wake_item(data, chat):
    """The item of a `flow wake` that a kill stopped: the chat runs the same command again."""
    op = next((op for op in data.ops if op['kind'] == 'wake' and not op['running']
               and not op.get('error')), None)
    if not op:
        return None
    return chat.item('finish-op', data.info.get('stage'), 'a kill stopped the record of a wake-up',
                     f"AP flow wake --flow {data.flow} --at {(op.get('params') or {}).get('at')}")


def side_items(data, chat):
    """One item for each side task that needs the chat, oldest first, with fixed text and ids only.
    An `ended` task (also a `running` one with a settled result file) that is not `done`: the chat
    shows the result to the user, then closes the task. A `running` task past `side.STALE_S`: a
    blocked item, because only the host knows whether the subagent lives. Other states give none.
    It writes nothing."""
    found = []
    flow, stage = data.flow, data.info.get('stage')
    for sid, task in side.tasks_of(flow).items():
        if side.seen_state(flow, task) == 'ended':
            found.append(chat.item(
                'side', stage, f'side task {sid} has a result that no chat relayed: show it to the '
                f'user, then close it with AP side done --flow {flow} --id {sid}',
                f'AP side show --flow {flow} --id {sid}'))
        elif side.stale(flow, task):
            minutes = int((common.now() - side.last_sign(flow, task)) // 60)
            found.append(chat.block(stage, (
                f'side task {sid} is running with no sign of life for {minutes} min\n'
                'Check the subagent with the host. When it is lost, ask the user whether to start '
                f'the task again or to close it with AP side done --flow {flow} --id {sid} '
                '--result-file FILE.'), side=sid))
    return found


def decision_items(data, chat):
    """The item of each lost decision model (data.decisions): the chat resumes it once. A stop
    request in its inbox (an `AP stop` that a kill cut) blocks the item: `AP resume` would start
    a new session with no stop, so the user decides."""
    found = []
    for s in data.decisions:
        if not session_lost(s['st']):
            continue
        why = f"decision model {s['session']} is lost (its supervisor is gone)"
        if guard.stop_request(s['dir']):
            found.append(chat.block(data.info.get('stage'), (
                f"{why} and its inbox holds a stop request\nAsk the user. Run AP resume "
                f"{s['session']} only when the user wants this decision model to go on."),
                session=s['session'], resume=f"AP resume {s['session']}"))
        else:
            found.append(chat.item('resume', data.info.get('stage'), why,
                                   f"AP resume {s['session']}", session=s['session']))
    return found

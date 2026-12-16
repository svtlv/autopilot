"""The flow watcher lease of a terminal (`flow watch`): its owner id, and who holds the lease.

A chat holds `flows/<flow>/watcher.json` with its chat id, or with no id. A terminal holds it with
the owner `terminal:<pid>`. It has no tab and no agent, so no wake line goes to it, and it never
writes the `owner`, `tab` or `agent` of `flow.json`: the chat of the flow stays in charge of it.

Layer: this module imports `common` and `flows` only.
"""
import os

from . import common
from .flows import watcher_state

PREFIX = 'terminal:'
CHAT, TERMINAL = 'chat', 'terminal'


def owner_id():
    """The lease owner of a terminal watcher in this process."""
    return f'{PREFIX}{os.getpid()}'


def is_terminal(owner):
    """True for the lease owner of a terminal watcher."""
    return str(owner or '').startswith(PREFIX)


def same_lease(held, me):
    """True when the lease `held` is the lease `me`: the same process and the same owner. One
    process can hold both a chat watch and a terminal watch, so the pid alone is not enough."""
    return bool(held.get('pid')) and (held['pid'], held.get('owner')) == (me['pid'], me['owner'])


def lost(held, me):
    """True when another watcher took the lease `held` from `me`, also when its watch ended since:
    a chat ends its watch with each report and starts the next one."""
    return bool(held) and held.get('owner') != me['owner']


def holder(flow):
    """Who has the watcher lease of a flow: {kind, owner, live}. The kind is `chat` or `terminal`,
    or None with no lease. A watch that ended keeps its owner, with `live` false."""
    lease = common.read_json(common.flow_dir(flow) / 'watcher.json')
    if not isinstance(lease, dict):
        return {'kind': None, 'owner': None, 'live': False}
    owner = lease.get('owner')
    return {'kind': TERMINAL if is_terminal(owner) else CHAT, 'owner': owner,
            'live': watcher_state(flow)['watched']}


def go_on_text(flow, info):
    """What the user does with a flow that nobody watches, for a desktop notice. info: flow.json,
    or None for a session with no flow. A flow that only a terminal watched has no chat to open."""
    if info and not any(info.get(key) for key in ('owner', 'tab', 'agent')) \
            and holder(flow)['kind'] == TERMINAL:
        return f'Run autopilot flow watch --flow {flow}.'
    return 'Open the chat that runs it.'


def attach_text(who):
    """The line of a terminal that takes the lease from a live watcher. who: a `holder`."""
    by = f"Another terminal ({who['owner']})" if who['kind'] == TERMINAL else 'A chat'
    return f'{by} watched this flow. This terminal takes the watch over.'


def takeover_text(flow, who, reader=TERMINAL):
    """The text for a watcher that lost the lease to `who` (a `holder`). reader: the kind of the
    watcher that lost it, so the text names the command that takes the lease back."""
    by = f"a terminal ({who['owner']})" if who['kind'] == TERMINAL else 'a chat'
    if reader == CHAT:
        return (f'flow {flow}: {by} watches it now. Stop the watch loop here. To take the flow '
                f'back, run AP flow next --flow {flow}')
    by = by.replace('a terminal', 'another terminal')
    return (f'flow {flow}: {by} watches it now. This watch ends, and the flow goes on.\n'
            f'To take it back, run autopilot flow watch --flow {flow}')

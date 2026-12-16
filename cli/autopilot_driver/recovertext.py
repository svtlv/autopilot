"""The `flow recover` command and its plain text (`recover_text`): a block of lines for each item
of `recover.plan`, which finds what to do.

Before the plan, `repaired_plan` makes the one write of `flow recover`: a decision model of 2.2.1
whose job names a gone plugin path gets a new `job.md` and starts again (`decide.repair_flow`).
`flow wake --fire` prints the same plan (`wakecmd`).
"""
from . import decide
from .common import die, emit
from .flows import FlowError
from .recover import plan


def recover_text(out):
    """The result as short plain text: a block of lines for each item."""
    head = f"flow {out['flow']} · {out['kind']} · stage {out['stage']}"
    if not out['items']:
        return f"{head} · nothing to recover: {out['why']}"
    lines = [f"{head} · {len(out['items'])} to recover"]
    for n, i in enumerate(out['items'], 1):
        lines.append(f"{n}. {i['action'].upper()} {i['story'] + ' ' if i['story'] else ''}"
                     f"({i['stage']}): {i['why']}")
        if i['action'] == 'blocked':
            lines += [f'   {line}' for line in i['user_step'].splitlines()]
            continue
        if i['folder']:
            lines.append(f"   in the folder: {i['folder']}")
        lines.append(f"   run here: {i['command']}")
    return '\n'.join(lines)


def repaired_plan(flow):
    """`recover.plan` after the repair of the decisions of 2.2.1: a repaired one needs no item."""
    decide.repair_flow(flow)
    return plan(flow)


def cmd_flow_recover(args):
    """flow recover: one action for each lost session and operation of a flow."""
    try:
        out = repaired_plan(args.flow)
    except FlowError as exc:
        die(str(exc))
    if args.json:
        emit(out)
        return
    print(recover_text(out))

"""The final report as the user gets it: the text of `report --flow ID --text` and `--group`, which the
terminal watcher prints too. The reports of the flows that ran in the same time belong together
(`flowgroup`).

    restore the lost records ──► endpass.look ──► the group ──► one report for each flow
          (each flow of the         (the named      │
           repository)               flow only)     └─► a flow that still runs: its name only

Rules:
- `endpass.look` can start a process that publishes work. So only the flow that the user names gets it.
  The records of each other flow are only restored and read.
- A flow whose records cannot make a report gives one short line, and the other reports go on.
- `report --group` saves the end of each flow that it showed in full (`flowdone.save_shown`), after the
  print. `mark-reported --group` marks these flows only. A flow with no end (it runs, or it is paused)
  and a flow with the short line are not in this record.

Layer: it imports `common`, `endpass`, `flowdone`, `flowgroup`, `flows`, `mirror`, `report`, `termreport`
and `termtext`. `cli` and `termwatch` import it.
"""
from . import common, endpass, flowdone, flowgroup, flows, mirror, report, termreport
from .termtext import TITLE_LIMIT, cell

SEPARATOR = '\n---\n\n'  # between two reports, with empty lines: else Markdown makes a heading


# --- the text

def unfinished_line(flow):
    """The stories of `flowgroup.unfinished` with the command that queues one again, or ''. The command
    is code: Markdown reads `<id>` as markup."""
    left = flowgroup.unfinished(flow)
    if not left:
        return ''
    names = ', '.join(f"{cell(sid, None)} ({cell(state) or 'queued'})"
                      for sid, state in left.items())
    return (f'\nThe epic ended, but these stories are not done: {names}. Correct the cause, then '
            f"queue a story again: `{flows.requeue_command(flow, '<id>')}`\n")


def running_line(running):
    """One line that names the flows that still run, or '' for none."""
    names = [f'{cell(s.flow, None)} ({cell(s.title or s.flow, TITLE_LIMIT)})' for s in running]
    return f"**Still running:** {', '.join(names)}" if names else ''


def one_report(flow, note=''):
    """(the whole report of one flow, the end that it shows), or (one short line, None) when its records
    cannot make it. note: a line for the place below the result. The end is `flowdone.end_key`, from
    before the report: an end that comes meanwhile is a later one, and nobody saw it."""
    info, why = flows.load_flow(flow), 'no readable flow.json'
    if info is not None:
        try:
            key = flowdone.end_key(info)
            return (termreport.render(report.report_data(flow), info, note) + unfinished_line(flow),
                    key)
        except (Exception, SystemExit) as exc:
            why = type(exc).__name__
    return (f'The records of the flow {cell(flow, None)} cannot make a report ({why}). To look at '
            f'it, run autopilot report --flow {cell(flow, None)}\n'), None


def reports(flow, whole=None):
    """(the complete text of the final report of the flow, {flow: end} of each flow that the text shows in
    full and that has an end). whole: True for each flow of its group that does not run (`--group`), False
    for this flow only (`--text`), and None for the one that the line at the end names
    (`flowgroup.is_whole`). FlowError: nobody knows the flow."""
    if flows.load_flow(flow) is None and flow not in flowgroup.session_folders():
        flows.require_flow(flow)  # it raises
    mirror.restore_lost(flow)  # first: the look reads conductor.json
    endpass.look(flow)  # before the read: a flow that this look ends shows as done
    group = flowgroup.members(flow)
    if whole is None:
        whole = flowgroup.is_whole(flow, group)
    if whole and len(group) > 1:
        found = {s.flow: one_report(s.flow) for s in group if not s.runs}
        running = running_line(s for s in group if s.runs)
        parts = [part for part, _ in found.values()] + ([f'{running}\n'] if running else [])
    else:
        found = {flow: one_report(flow, running_line(
            s for s in group if s.runs and s.flow != flow))}
        parts = [found[flow][0]]
    return (termreport.CHAT_COMMAND_RE.sub('autopilot ', SEPARATOR.join(parts)),
            {name: key for name, (_, key) in found.items() if key})


def text(flow, whole=None):
    """The text of `reports`, for a caller that marks no other flow."""
    return reports(flow, whole)[0]


# --- the command

def add_parser(sub):
    """Add the command `report` to the subcommands of the driver."""
    s = sub.add_parser('report')
    s.add_argument('session', nargs='?')
    s.add_argument('--flow')
    form = s.add_mutually_exclusive_group()
    form.add_argument('--text', action='store_true',
                      help='print the final report of the flow as Markdown, not as JSON')
    form.add_argument('--group', action='store_true',
                      help='as --text, for each flow of the repository that ran in the same time')
    s.set_defaults(fn=cmd_report)


def cmd_report(args):
    """Print the report: the JSON of `report.report_data`, or its text."""
    if not (args.text or args.group):
        report.cmd_report(args)
        return
    if args.session or not args.flow:
        common.die('--text and --group need --flow ID and no session')
    try:
        found, ends = reports(args.flow, args.group)
    except (flows.FlowError, common.LockTimeout) as exc:
        common.die(str(exc))
    print(found, end='', flush=True)
    if args.group:  # after the print: a kill before it marks no report that nobody saw
        flowdone.save_shown(args.flow, ends)

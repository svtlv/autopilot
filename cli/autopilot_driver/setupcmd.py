"""`autopilot setup`: the commands of the terminal setup and their parsers.

cli.build_parser calls add_parsers. `setup check` is here; `models`, `user` and `repo` come with
their own handlers, and the bare `setup` is the guide for a terminal. No output holds a key.
"""
import sys

from . import common, setupdeps, setupmodels


def render_check(result):
    """The short text of `setup check`."""
    lines = [f"case: {result['case']}", f"executor: {result['executor']}",
             f"models: {result['models'] or 'not chosen (use --models agrouter|fixed)'}"]
    for choice in result['choices']:
        lines.append(f"{choice['label']}: {'ready' if choice['ready'] else 'not ready'}")
        lines += [f"  missing {row['item']}: {row['fix']}" for row in choice['missing']]
    lines.append('tools:')
    for row in result['tools']:
        state = 'ok' if row['ok'] else 'missing or not usable'
        lines.append(f"  {row['name']}: {state}" + (f" ({row['fix']})" if row['fix'] else ''))
    ralphex = result['ralphex']
    lines.append(f"ralphex: {'ok' if ralphex['ok'] else 'needs an install or an upgrade'}"
                 + (f" ({ralphex['fix']})" if ralphex['fix'] else ''))
    lines += [f"  {row['scope']} {row['path']}: {row['state']}" for row in result['configs']]
    lines += [f"open: {entry['text']}: {entry['fix']}" for entry in result['items']]
    lines += [f'model problem: {text}' for text in result['model_problems']]
    return '\n'.join(lines)


def cmd_check(args):
    result = setupdeps.check(common.git_root(), args.executor, args.models)
    if args.json:
        common.emit(result)
    else:
        print(render_check(result))


def cmd_guide(args):
    # a stub: the guide for a terminal comes in task 6 of the plan
    print('the guide comes in task 6 of this plan; use a subcommand (autopilot setup check)',
          file=sys.stderr)
    sys.exit(2)


def cmd_setup(args):
    getattr(args, 'handler', cmd_guide)(args)


def add_parsers(sub):
    s = sub.add_parser('setup', description=(
        'The terminal setup. It checks the dependencies and writes the repository configs. It '
        'installs nothing and never asks for, reads or prints a key. With no subcommand it is '
        'the guide for a terminal.'))
    s.set_defaults(fn=cmd_setup)
    inner = s.add_subparsers(dest='setup_cmd')
    c = inner.add_parser('check', description=(
        'Check the dependencies and the state of the configs. It installs nothing. With '
        '--models, the router items count (agrouter) or do not count (fixed); without it, the '
        'present choice of the repository counts.'))
    c.add_argument('--executor', choices=setupmodels.EXECUTORS)
    c.add_argument('--models', choices=setupmodels.CHOICES)
    c.add_argument('--json', action='store_true', help='print one JSON object and nothing else')
    c.set_defaults(handler=cmd_check)

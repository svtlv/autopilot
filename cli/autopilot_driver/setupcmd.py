"""`autopilot setup`: the commands of the terminal setup and their parsers.

cli.build_parser calls add_parsers. `check`, `models`, `user` and `repo` are here, each with its
handler; the bare `setup` is the guide for a terminal. No output holds a key.
"""
import sys

from . import classifier, common, setupdeps, setupmodels, setupwrite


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


def models_view(executor, models):
    """The values of each choice for one executor or for both: `{executor: {choice: values}}`."""
    out = {}
    for name in ([executor] if executor else setupmodels.EXECUTORS):
        row = setupmodels.for_executor(name)
        shown = {'agrouter': {'phases': {key: ':' for key in setupmodels.PHASE_KEYS}},
                 'fixed': {'phases': row['phases'], 'decision': row['decision'],
                           'review': row['review']}}
        out[name] = {choice: shown[choice] for choice in setupmodels.CHOICES
                     if models in (None, choice)}
    return out


def render_models(result):
    lines = [f"{row['label']}: {row['needs']}" for row in result['choices']]
    for executor, choices in result['executors'].items():
        for choice, values in choices.items():
            lines.append(f'{executor} / {choice}:')
            lines += [f'  {key} = {value}' for key, value in values['phases'].items()]
            if 'decision' in values:
                lines.append(f"  [decision] {executor}_model = {values['decision']}")
                lines += [f'  {key} = {value}' for key, value in values['review'].items()]
    return '\n'.join(lines)


def cmd_models(args):
    result = {'choices': [{'name': name, 'label': setupmodels.LABELS[name],
                           'needs': setupmodels.NEEDS[name]} for name in setupmodels.CHOICES],
              'executors': models_view(args.executor, args.models)}
    if args.json:
        common.emit(result)
    else:
        print(render_models(result))


def render_repo(result):
    lines = [f"{row['state']}: {row['path']}" for row in result['files']]
    lines += [f'  {key} = {value}' for key, value in result['values'].items()]
    lines += [f'missing {row["item"]}: {row["fix"]}' for row in result['missing']]
    if result['alternative']:
        lines.append(f"or use fixed models: {result['alternative']}")
    lines += [f'model problem: {text}' for text in result.get('model_problems', [])]
    lines.append(result['note'])
    return '\n'.join(lines)


def cmd_repo(args):
    classifier_name = args.classifier or None
    try:
        result = setupwrite.write_repo(common.git_root(), args.executor, args.models,
                                       classifier_name, args.replace)
    except setupwrite.Refusal as refusal:
        if args.json:
            common.emit({'ok': False, 'error': refusal.error, 'text': refusal.text})
        else:
            print(f'{refusal.error}: {refusal.text}', file=sys.stderr)
        sys.exit(2)
    if args.json:
        common.emit(result)
    else:
        print(render_repo(result))
    if not result['ok']:
        sys.exit(1)


def cmd_user(args):
    result = setupwrite.user_state(common.git_root(), args.init)
    if args.json:
        common.emit(result)
        return
    print(f"{result['path']}: {'present' if result['exists'] else 'missing'}"
          + (' (created)' if result['created'] else ''))
    print('\n'.join(f"  {row['scope']} {row['path']}: {'present' if row['exists'] else 'missing'}"
                    for row in result['layers']))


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
    m = inner.add_parser('models', description=(
        'Print the two model choices and the values that each writes for one executor or both.'))
    m.add_argument('--executor', choices=setupmodels.EXECUTORS)
    m.add_argument('--models', choices=setupmodels.CHOICES)
    m.add_argument('--json', action='store_true', help='print one JSON object and nothing else')
    m.set_defaults(handler=cmd_models)
    r = inner.add_parser('repo', description=(
        'Write the repository configs of the model choice. A new repository needs --models. An '
        'existing one keeps its choice; --replace changes it. Choice 2 (fixed) writes no router '
        'file. No key is read, asked for or printed.'))
    r.add_argument('--executor', choices=setupmodels.EXECUTORS, required=True)
    r.add_argument('--models', choices=setupmodels.CHOICES)
    r.add_argument('--classifier', choices=classifier.PROVIDERS,
                   help='the classifier provider of choice 1 (agrouter)')
    r.add_argument('--replace', action='store_true',
                   help='change the present choice; rewrite the model, command and executor keys')
    r.add_argument('--json', action='store_true', help='print one JSON object and nothing else')
    r.set_defaults(handler=cmd_repo)
    u = inner.add_parser('user', description=(
        'Show the autopilot config of the user and its layers. --init writes the commented '
        'template when the file is missing; it never overwrites a file.'))
    u.add_argument('--init', action='store_true')
    u.add_argument('--json', action='store_true', help='print one JSON object and nothing else')
    u.set_defaults(handler=cmd_user)

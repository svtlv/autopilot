"""`autopilot setup`: the commands of the terminal setup and their parsers.

cli.build_parser calls add_parsers. `check`, `models`, `user` and `repo` are here, each with its
handler; the bare `setup` is the guide for a terminal (`guide`). No output holds a key.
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


COMMAND_LIST = (
    ('autopilot setup', 'the guide for a terminal (it asks questions on stdin)'),
    ('autopilot setup check [--executor claude|codex] [--models agrouter|fixed] [--json]',
     'check the dependencies and the configs; it installs nothing'),
    ('autopilot setup models [--executor claude|codex] [--models agrouter|fixed] [--json]',
     'print the two model choices and the values that each writes'),
    ('autopilot setup repo --executor claude|codex [--models agrouter|fixed] '
     '[--classifier typesafe|openai] [--replace] [--json]',
     'write the repository configs of the model choice'),
    ('autopilot setup user [--init] [--json]', 'show the autopilot config of the user'),
)
YES = ('y', 'yes')
ASKS = 3


class GuideEnd(Exception):
    """The guide stops with this exit code and text (no write happens after it)."""

    def __init__(self, text, code=0):
        super().__init__(text)
        self.text = text
        self.code = code


def is_terminal():
    """True when stdin is a terminal. The one patch point of the tests."""
    return sys.stdin.isatty()


def ask(prompt):
    """One answer line from stdin, in lower case. The end of the input ends the guide."""
    print(prompt, end=' ', flush=True)
    line = sys.stdin.readline()
    if not line:
        print()
        raise GuideEnd('The input ended. Run `autopilot setup` again.', 2)
    return line.strip().lower()


def ask_pick(prompt, answers, default=None):
    """Ask until the answer is a key of `answers` (or empty with a default)."""
    for _ in range(ASKS):
        answer = ask(prompt)
        if not answer and default:
            return default
        if answer in answers:
            return answers[answer]
        print(f'Answer with one of: {", ".join(answers)}.')
    raise GuideEnd('No valid answer. Run `autopilot setup` again.', 2)


def show_choices():
    for name in setupmodels.CHOICES:
        print(f'  {setupmodels.LABELS[name]}')
        print(f'     {setupmodels.NEEDS[name]}')
    return {**{str(i): n for i, n in enumerate(setupmodels.CHOICES, 1)},
            **{n: n for n in setupmodels.CHOICES}}


def pick_choice(repo):
    """`(models, replace)`: the present choice of an existing repository, else the question."""
    present = setupdeps.present_choice(repo)
    if present is None:
        print('Choose how the models are set:')
        return ask_pick('Your choice (1 or 2)?', show_choices()), False
    print(f'This repository already uses the choice "{present}".')
    other = next(name for name in setupmodels.CHOICES if name != present)
    if ask(f'Change it to "{other}"? This rewrites the model, command and executor keys '
           f'(--replace). yes/no [no]:') in YES:
        return other, True
    return present, False


def print_missing(rows):
    for row in rows:
        print(f"  missing {row['item']}: {row['fix']}")


def guide(repo):
    """The guide for a terminal. Raises `GuideEnd` when it stops."""
    if not repo:
        raise GuideEnd('setup needs a Git repository: run it inside one (git init)', 2)
    result = setupdeps.check(repo)
    print(render_check(result))
    executor = ask_pick('Which executor? claude or codex [claude]:',
                        {name: name for name in setupmodels.EXECUTORS}, 'claude')
    models, replace = pick_choice(repo)
    missing = next(row['missing'] for row in result['choices'] if row['name'] == models)
    if missing:
        print(f'The choice "{models}" is not ready. It needs:')
        print_missing(missing)
        offer = f'autopilot setup repo --executor {executor} --models fixed --replace'
        if ask('Use fixed models instead (no Agrouter and no key)? yes/no [no]:') not in YES:
            raise GuideEnd('Nothing is written. Fix the missing items, then run `autopilot '
                           f'setup` again. Or run `{offer}`.')
        models, replace = 'fixed', replace or setupdeps.present_choice(repo) is not None
    print(render_models({'choices': [], 'executors': models_view(executor, models)}))
    if ask('Write the configs? yes/no [no]:') not in YES:
        raise GuideEnd('Nothing is written. Run `autopilot setup` again to continue.')
    try:
        written = setupwrite.write_repo(repo, executor, models, None, replace)
    except setupwrite.Refusal as refusal:
        raise GuideEnd(f'{refusal.error}: {refusal.text}', 2)
    print(render_repo(written))
    user = setupwrite.user_state(repo)
    print(f"user config: {user['path']} ({'present' if user['exists'] else 'missing'}; "
          'create it with `autopilot setup user --init`)')
    if not written['ok']:
        raise GuideEnd('The written model values have a problem: see above.', 1)
    if written['missing']:  # the confirmed write found a gap that the first check did not show
        raise GuideEnd('The configs are written, but the choice is not ready. Fix the missing '
                       'items above (or use fixed models), then run `autopilot flow start '
                       '--task "<your task>"`.')
    final = setupdeps.check(repo, executor, models)  # the first check had no chosen executor
    if not final['ok']:
        print('The chosen setup is not ready:')
        for entry in final['items']:
            print(f"  open {entry['text']}: {entry['fix']}")
        if not final['ralphex']['ok']:
            print(f"  open ralphex: {final['ralphex']['fix'] or 'see `autopilot setup check`'}")
        raise GuideEnd('The configs are written. Fix the open items above, then run `autopilot '
                       'setup check` and `autopilot flow start --task "<your task>"`.', 1)
    raise GuideEnd('Next: autopilot flow start --task "<your task>"')


def cmd_guide(args):
    if not is_terminal():
        print('`autopilot setup` is a guide that needs a terminal. Use these commands:')
        for command, text in COMMAND_LIST:
            print(f'  {command}\n      {text}')
        sys.exit(2)
    try:
        guide(common.git_root())
    except GuideEnd as end:
        print(end.text, file=sys.stderr if end.code else sys.stdout)
        sys.exit(end.code)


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

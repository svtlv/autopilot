"""The dependency check of `autopilot setup check`.

`check(repo, executor, models)` builds the one object that the command prints: the tools, the
needed commands of Ralphex, the state of the configs, the open items of the setup gate and what
each of the two model choices still lacks. It reuses the rules of `gate`, `tools` and
`capabilities`; it copies none. It installs nothing, starts only `--version` runs and reads no
key: `classifier.state` gives a boolean.
"""
import os
from concurrent.futures import ThreadPoolExecutor

from . import capabilities, classifier, gate, resumematch, setupmodels, timing, tools, updates
from .common import CLI_NAMES, ROUTER
from .findcli import find_cli
from .ini import cli_config_paths, ini_active, router_config_paths

# the commands of Ralphex that setup needs. A key of the first list that fails makes
# `ralphex.ok` false (the upgrade command goes into `ralphex.fix`); the second list is advice
# for an epic and never changes `ok`
RALPHEX_REQUIRED = ('plan_review', 'session_resume')
RALPHEX_ADVICE = ('design',)
# the tools of the list: (name in the output, name of the command)
TOOL_NAMES = (('ralphex', CLI_NAMES[0]), ('git', 'git'), ('gh', 'gh'), ('claude', 'claude'),
              ('codex', 'codex'))
CHOICE_KEYS = ('claude_command', 'codex_command', 'executor')


def present_choice(repo):
    """'agrouter' or 'fixed' for a repository whose `.ralphex/config` sets a runner key, else None.

    A file that holds only the commented template has made no choice yet.
    """
    if not repo or not cli_config_paths(repo)[-1].exists():
        return None
    text = cli_config_paths(repo)[-1].read_text(encoding='utf-8', errors='replace')
    if not any(key in CHOICE_KEYS for _, key, _ in ini_active(text)):
        return None
    return 'agrouter' if gate.router_needed(repo) else 'fixed'


def tool_rows(repo, executor, models):
    """{name: row of `tools.row`} for the tools of the list, and `agrouter`."""
    host = tools.machine(repo, os.environ)
    names = TOOL_NAMES + (('agrouter', ROUTER),)

    def probe(entry):
        name, key = entry
        result = tools.runner_check(host, True) if name == 'ralphex' else tools.check(
            key, host, True, tools.CODEX_MIN if name == 'codex' else None)
        return name, tools.row('autopilot', key, result, host, name)

    with ThreadPoolExecutor(max_workers=len(names)) as pool:  # each probe is a `--version` run
        rows = dict(pool.map(probe, names))
    required = {'ralphex': True, 'git': True, 'gh': False, 'claude': executor == 'claude',
                'codex': executor == 'codex', 'agrouter': models == 'agrouter'}
    for name, found in rows.items():
        found['required'] = required[name]
    return rows


def tool_ok(row):
    return bool(row['found']) and row['starts'] is not False and row['fits'] is not False


def public_row(name, row):
    ok = tool_ok(row)
    return {'name': name, 'found': bool(row['found']), 'version': row['version'],
            'required': row['required'], 'ok': ok, 'fix': None if ok else row['install']}


def ralphex_state(repo, cfg, executor, row):
    """{path, version, plan_review, design, session_resume, review_resume, ok, fix}."""
    cli = find_cli()
    found = bool(cli) and tool_ok(row)
    version = updates.tool_info(cli)['version'] if cli else None
    state = {
        'path': row['path'], 'version': version,
        'plan_review': capabilities.runner_has_plan_review(cli) if found else None,
        'design': capabilities.runner_has_design(cli) if found else None,
        'session_resume': resumematch.session_resume(updates.runner_version(version))
        if found else 'unknown',
    }
    state['review_resume'] = capabilities.review_resume(
        updates.runner_version(version), cfg, executor, repo)['resumes'] if found else None
    failed = [key for key in RALPHEX_REQUIRED if state[key] in (False, 'no')]
    state['ok'] = found and not failed
    state['fix'] = None if state['ok'] else row['install']
    return state


def key_fix(provider):
    """The existing key step. It never reads, asks for or prints a key."""
    return (f'run `autopilot classifier --provider {provider}`, then set the key on the line '
            'that it names')


def router_row(repo):
    """The row of agrouter (one `--version` run), with the same fields as `tool_rows`."""
    host = tools.machine(repo, os.environ)
    return tools.row('autopilot', ROUTER, tools.check(ROUTER, host, True), host, 'agrouter')


def router_missing(repo, row=None, provider=None):
    """What choice 1 lacks: the agrouter install and the classifier key, as `{item, fix}` rows.

    The key row appears only when no key is set (a boolean from `classifier.state`). provider:
    the one that a write selects and no file names yet.
    """
    state = classifier.state(repo, provider_arg=provider)
    missing = []
    row = row or router_row(repo)
    if not tool_ok(row):
        missing.append({'item': ROUTER, 'fix': row['install'] or row['note'] or row['link']})
    if not state['key_set']:
        missing.append({'item': 'classifier_key', 'fix': key_fix(state['provider'])})
    return missing


def choice_rows(rows, repo):
    """The rows of the two choices: {name, label, needs, ready, missing}."""
    lacks = {'agrouter': router_missing(repo, rows['agrouter']), 'fixed': []}
    return [{'name': name, 'label': setupmodels.LABELS[name], 'needs': setupmodels.NEEDS[name],
             'ready': not lacks[name], 'missing': lacks[name]} for name in setupmodels.CHOICES]


def config_rows(repo, cfg, routed):
    """The repository configs with their state, then the files of the user."""
    found = [{'path': path, 'scope': 'repository', 'state': state}
             for path, state in gate.repo_config_states(repo, cfg, routed).items()] if repo else []
    user = [gate.config_paths(repo)[0], timing.global_autopilot_config()]
    if routed:
        user.append(router_config_paths(repo)[0])
    return found + [{'path': str(path), 'scope': 'user',
                     'state': 'present' if path.exists() else 'missing'} for path in user]


def check(repo, executor=None, models=None):
    """The `setup check` object of "The Setup Command List" in driver.md.

    executor: `claude` or `codex`, else the one of the effective runner config. models: the
    choice, else the present one of the repository, else None: the items then follow the shared
    dependencies only (no router item), and `choices` still show what each choice lacks.
    """
    cfg = gate.effective_config(repo)
    cfg['executor'] = executor = executor or cfg.get('executor') or 'claude'
    models = models or present_choice(repo)
    routed = models == 'agrouter'
    rows = tool_rows(repo, executor, models)
    ralphex = ralphex_state(repo, cfg, executor, rows['ralphex'])
    items = gate.required_items(repo, executor, routed=routed)
    problems = capabilities.spec_problems(
        executor, cfg, capabilities.router_catalog(repo)[0] if executor == 'codex' else None)
    configs = config_rows(repo, cfg, routed)
    partial = any(row['state'] == 'partial' for row in configs)
    # what does not stop new work: the issues that the doctor report also counts
    advice = bool(problems or partial or not ralphex['ok'] or gate.readable_secret_files(repo)
                  or gate.change_items(repo, routed)[1])
    listed = [public_row(name, row) for name, row in rows.items()
              if name != 'agrouter' or models == 'agrouter']
    return {'ok': not items and ralphex['ok'],
            'case': gate.setup_case(items, gate.configured(repo), advice),
            'executor': executor, 'models': models, 'choices': choice_rows(rows, repo),
            'tools': listed, 'ralphex': ralphex, 'configs': configs, 'items': items,
            'model_problems': problems}

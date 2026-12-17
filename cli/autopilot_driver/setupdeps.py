"""The dependency check of `autopilot setup check`.

`check(repo, executor, models)` builds the one object that the command prints: the tools, the
needed commands of Ralphex, the state of the configs, the open items of the setup gate and what
each of the two model choices still lacks. It reuses the rules of `gate`, `tools` and
`capabilities`; it copies none. It installs nothing, starts only `--version` runs and reads no
key: `classifier.state` gives a boolean.
"""
import os
from concurrent.futures import ThreadPoolExecutor

from . import (capabilities, classifier, gate, resumematch, setupmodels, timing, toolcheck, tools,
               updates)
from .common import CLI_NAMES, ROUTER
from .ini import cli_config_paths, ralphex_items, read_config, router_config_paths, unquote

# the commands of Ralphex that setup needs. A key of the first list that fails makes
# `ralphex.ok` false (the upgrade command goes into `ralphex.fix`); the second list is advice
# for an epic and never changes `ok`
RALPHEX_REQUIRED = ('plan_review', 'session_resume')
RALPHEX_ADVICE = ('design',)
# the tools of the list: (name in the output, name of the command)
TOOL_NAMES = (('ralphex', CLI_NAMES[0]), ('git', 'git'), ('gh', 'gh'), ('claude', 'claude'),
              ('codex', 'codex'))
CHOICE_KEYS = ('claude_command', 'codex_command', 'executor')
# an active model key also marks a choice: a file with only `plan_model = opus:high` is a fixed one
MODEL_KEYS = (*setupmodels.PHASE_KEYS, 'codex_model', 'codex_reasoning_effort')


def present_choice(repo):
    """'agrouter' or 'fixed' for a repository whose `.ralphex/config` sets a runner key, else None.

    A file that holds only the commented template has made no choice yet.
    """
    if not repo or not cli_config_paths(repo)[-1].exists():
        return None
    try:  # the bounded reader: a link to a pipe or a device never blocks the command
        text = read_config(cli_config_paths(repo)[-1])
    except (OSError, ValueError):
        return None
    # ralphex reads `key: value` and a [DEFAULT] section too
    if not any(item[2] is None and (item[3] in CHOICE_KEYS or item[3] in MODEL_KEYS and
                                    unquote(item[4] or '').strip())
               for item in ralphex_items(text)):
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
    """True for a tool that the safe lookup found, that starts and that fits. A check with no
    answer (a timeout) is no. A tool that is only in the repository or the current folder has no
    path: it never counts and never starts."""
    return bool(row['path']) and row['starts'] is True and row['fits'] is not False


def probe_items(repo, cfg, rows, items, executor, routed):
    """The items for a needed tool that the safe lookup cannot use or that fails its probe.

    The gate looks a file up with `shutil.which` only. The check uses the safe lookup and also
    starts the file, so a tool that is only in the repository, that does not start, that times
    out or that is older than its minimum is open, and `ok` is false. Codex takes over for a
    Claude that does not work only when the Codex fallback itself can run.
    """
    wanted = {'git': 'git', 'agent': executor, 'agrouter': 'agrouter' if routed else None}
    out = []
    for item_name, tool in wanted.items():
        row = rows.get(tool)
        if not row or tool_ok(row) or any(i['item'] == item_name for i in items):
            continue
        if item_name == 'agent' and capabilities.custom_command(repo, cfg, executor):
            continue  # the gate accepted the command of the user: the standard CLI is not used
        # the Codex fallback runs the standard CLI that works, or the command of the user
        if item_name == 'agent' and executor == 'claude' and \
                (tool_ok(rows['codex']) or capabilities.custom_command(repo, cfg, 'codex')) and \
                capabilities.executor_state(repo, cfg, 'codex', (True, None),
                                            fallback=True)[0] is not False:
            continue  # Codex takes over for a Claude that does not work
        why = ('only a file of the repository or the current folder was found'
               if not row['path'] else 'its version does not fit' if row['fits'] is False else
               'it does not start' if row['starts'] is False else 'its check gave no answer')
        out.append(gate.item(item_name, f'{tool} does not work: {why}',
                             row['install'] or gate.SETUP))
    return out


def public_row(name, row):
    ok = tool_ok(row)
    return {'name': name, 'found': bool(row['path']), 'version': row['version'],
            'required': row['required'], 'ok': ok, 'fix': None if ok else row['install']}


def ralphex_state(repo, cfg, executor, row):
    """{path, version, plan_review, design, session_resume, review_resume, ok, fix}."""
    found = tool_ok(row)
    cli = row['path'] if found else None  # the file of the safe lookup, never a file of the repository
    # the version runs get the PATH of the check: no folder that the lookup skips
    env = toolcheck.child_env(tools.machine(repo, os.environ)) if found else None
    version = updates.tool_info(cli, env)['version'] if cli else None
    state = {
        'path': row['path'], 'version': version,
        'plan_review': capabilities.runner_has_plan_review(cli, env) if found else None,
        'design': capabilities.runner_has_design(cli, env) if found else None,
        'session_resume': resumematch.session_resume(updates.runner_version(version))
        if found else 'unknown',
    }
    state['review_resume'] = capabilities.review_resume(
        updates.runner_version(version), cfg, executor, repo)['resumes'] if found else None
    # a required command that is not positive fails: an unreadable version gives no proof
    failed = [key for key in RALPHEX_REQUIRED if state[key] not in (True, 'yes')]
    state['ok'] = found and not failed
    state['fix'] = None if state['ok'] else row['install']
    return state


def key_fix(provider):
    """The existing key step. It never reads, asks for or prints a key.

    A provider that is not one of `classifier.PROVIDERS` comes from repository text: it never
    goes into the command.
    """
    option = f' --provider {provider}' if provider in classifier.PROVIDERS else ''
    return (f'run `autopilot classifier{option}`, then set the key on the line that it names')


def router_row(repo):
    """The row of agrouter (one `--version` run), with the same fields as `tool_rows`."""
    host = tools.machine(repo, os.environ)
    return tools.row('autopilot', ROUTER, tools.check(ROUTER, host, True), host, 'agrouter')


def router_missing(repo, row=None, provider=None):
    """What choice 1 lacks: the agrouter install and the classifier key, as `{item, fix}` rows.

    The key row appears only when no key is set (a boolean from `classifier.state`). provider:
    the one that a write selects and no file names yet.
    """
    missing = []
    row = row or router_row(repo)
    if not tool_ok(row):
        missing.append({'item': ROUTER, 'fix': row['install'] or row['note'] or row['link']})
    try:
        state = classifier.state(repo, provider_arg=provider)
    except (OSError, ValueError) as error:  # a config that is a pipe, too large or not readable
        # one bad file must not stop the report of both choices: it is an open item of choice 1
        missing.append({'item': 'classifier_key',
                        'fix': f'an Agrouter config cannot be read ({error}): correct or '
                               'replace that file'})
        return missing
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


def catalog_of(repo, executor):
    """The router model catalog for the Codex checks, or None. A config that cannot be read
    (a pipe, too large) gives no catalog: it never stops the report."""
    if executor != 'codex':
        return None
    try:
        return capabilities.router_catalog(repo)[0]
    except (OSError, ValueError):
        return None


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
    items += probe_items(repo, cfg, rows, items, executor, routed)
    problems = capabilities.spec_problems(executor, cfg, catalog_of(repo, executor))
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

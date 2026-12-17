"""The repository write of `autopilot setup repo`, and the file of `autopilot setup user`.

`write_repo(repo, executor, models, classifier, replace)` applies the choice rules, then writes
the configs of the choice:

- a new repository (no `.ralphex/config`) needs `models`: `Refusal('models_needed')`.
- an existing repository keeps its present choice (`setupdeps.present_choice`). The other value
  needs `replace`: `Refusal('choice_exists')`. The same holds for an executor that differs from the
  active `executor` key of the file: `Refusal('executor_exists')`. `replace` rewrites the model,
  command and executor keys only (`REPLACE_KEYS`); a key that has an active value stays without it.
- choice 2 (`fixed`) writes `.ralphex/config` and `.autopilot/config` from the full commented
  templates (a partial file is merged and keeps its values). It writes no router file, no
  wrapper and no key. The model names come from `setupmodels` (the data file) and from nothing else.
- choice 1 (`agrouter`) writes the routed recipe of `config-recipes.md`: `.ralphex/config`,
  `.autopilot/config`, the Codex wrapper and `.agrouter/config`. It calls the code behind
  `config-init`, `install-wrapper` and `set-docs`. Without agrouter the file that needs its
  template is `pending`; the rest is written, and `missing` and `alternative` say what to do.

The write holds `ini.config_lock`, uses `configfile.write_atomic` and puts a comment line above
each key that setup sets. No function here reads, asks for or prints a key.
"""
import os
from pathlib import Path

from . import (capabilities, common, configfile, docsconfig, gate, setupdeps, setupmodels,
               templates, timing)
from . import classifier as router_classifier
from .ini import (cli_config_paths, config_lines, config_lock, ini_items, ini_set, ralphex_items,
                  read_config, setting_spans, unquote)

COMMENT = 'set by `autopilot setup` (fixed models)'
ROUTED_COMMENT = 'set by `autopilot setup` (agrouter)'
# the keys that `--replace` rewrites: the model, the command and the executor keys
REPLACE_KEYS = (*setupmodels.PHASE_KEYS, *setupmodels.REVIEW_KEYS,
                *(f'{name}_model' for name in setupmodels.EXECUTORS), 'claude_command',
                'claude_args', 'codex_command', 'executor', 'external_review_tool',
                'codex_sandbox', 'pass_claude_md')
CLAUDE_ARGS = '--dangerously-skip-permissions --output-format stream-json --verbose'
# the keys of the fixed recipe that no executor row changes
COMMON_KEYS = {'claude_command': 'claude', 'claude_args': CLAUDE_ARGS, 'codex_command': 'codex',
               'wait_on_limit': '15m'}
EXECUTOR_KEYS = {
    'claude': {'executor': 'claude', 'pass_claude_md': 'false', 'codex_sandbox': 'read-only',
               'external_review_tool': 'codex'},
    'codex': {'executor': 'codex', 'pass_claude_md': 'true', 'codex_sandbox': 'danger-full-access',
              'codex_timeout_ms': '3600000'},
}
# the keys of the routed recipe that no executor row changes: the router runs every call, so the
# four phase keys are `:` and the Codex model keys are empty (agrouter chooses model and effort)
ROUTED_KEYS = {'claude_command': 'agrouter', 'wait_on_limit': '15m',
               **{key: ':' for key in setupmodels.PHASE_KEYS},
               **{key: '' for key in setupmodels.REVIEW_KEYS}}
ROUTED_CLAUDE_ARGS = f'exec claude -- {CLAUDE_ARGS}'
LIMIT_OLD, LIMIT_NEW = "You've hit your usage limit", 'hit your usage limit'
# the keys of `.agrouter/config` that the routed recipe sets (the long context keys are for the
# TypeSafe classifier and a repository that passes docs)
ROUTER_PREFIX = ('cli.codex.availability.limits', 'error_prefix', '"ERROR: agrouter: "')
LONG_CONTEXT = (('classifier.typesafe', 'long_context', 'true'),
                ('classifier.typesafe', 'request_tokens', '128000'),
                ('classifier.typesafe', 'bytes_per_token', '2.5'), ('agrouter', 'timeout', '120s'))
DEFAULT_PROVIDER = router_classifier.PROVIDERS[0]
DOC_FILES = (('AGENTS.md', 'CLAUDE.md'), ('README.md',))


class Refusal(Exception):
    """A refusal with a stable error name (`models_needed`, `choice_exists` or `executor_exists`)."""

    def __init__(self, error, text):
        super().__init__(text)
        self.error = error
        self.text = text


def choice_for(repo, models, replace=False):
    """The choice that the write uses, or a `Refusal` of the choice rules."""
    present = setupdeps.present_choice(repo)
    if models is None:
        if present is None:
            raise Refusal('models_needed', 'a new repository needs a model choice: pass '
                          '--models agrouter (Agrouter chooses the model for each step) or '
                          '--models fixed (fixed models, no Agrouter and no key)')
        return present
    if present and present != models and not replace:
        raise Refusal('choice_exists', f'this repository already uses the choice "{present}"; '
                      f'pass --replace to change it to "{models}"')
    return models


def check_executor(repo, executor, replace):
    """Refuse an executor that differs from the active `executor` key of the repository file.

    Without `replace` the old `executor` key would stay, and the result would name an executor
    that the file does not hold.
    """
    path = cli_config_paths(repo)[-1]
    if replace or not path.exists():
        return
    # as ralphex reads it: `key: value`, quotes and a [DEFAULT] section count, the last line wins
    try:  # the bounded reader: a link to a pipe or a device never blocks the command
        text = read_config(path)
    except (OSError, ValueError) as error:
        common.die(f'{path} cannot be read as a config file: {error}')
    values = [unquote(value).strip() for _, _, sec, key, value in ralphex_items(text)
              if sec is None and key == 'executor']
    present = values[-1] if values else None
    if present and present != executor:
        # the value is repository text: only a name of a known executor is shown, never another
        shown = f'the executor "{present}"' if present in EXECUTOR_KEYS else 'another executor'
        raise Refusal('executor_exists', f'this repository already uses {shown}; '
                      f'pass --replace to change it to "{executor}"')


def fixed_keys(executor):
    """{section: [(key, value)]} of the fixed recipe: the model keys come from the data file."""
    row = setupmodels.for_executor(executor)
    ralphex = dict(COMMON_KEYS)
    ralphex.update(row['phases'])
    ralphex.update(row['review'])
    ralphex.update(EXECUTOR_KEYS[executor])
    return {'ralphex': ralphex, 'autopilot': {f'{executor}_model': row['decision']}}


def replace_lines(text, spans, line, comment):
    """text with the last setting of `spans` (all its lines) replaced by `line`, and the comment
    lines above it unless they are there already."""
    lines = config_lines(text)
    start, end, _ = spans[-1]
    notes = [f'# {c}'.rstrip() for c in comment.splitlines()] if comment else []
    if lines[max(0, start - len(notes)):start] == notes:
        notes = []
    lines[start:end] = [*notes, line]
    return '\n'.join(lines)


def apply_keys(path, keys, replace, comment=COMMENT, force=(), tool=None):
    """Set `keys`, a list of `(section, key, value)`, in the file `path`.

    A key with an active value stays, unless `replace` is set and the key is in REPLACE_KEYS, or
    the key is in `force`. A key that has the value already is not written again. The runner
    file (tool `ralphex`) is read as ralphex reads it: `key: value`, a quoted value and a
    [DEFAULT] section count, and the line that holds the setting is replaced in place. Return
    True when the text changed.
    """
    text = path.read_text(encoding='utf-8')
    before = text
    items = ralphex_items if tool == 'ralphex' else ini_items
    for section, key, value in keys:
        spans = setting_spans(text, section, key, items)
        # ralphex reads a quoted value as its text; the autopilot and router readers keep the
        # quotes, so a quoted value there is not the requested one
        current = (unquote(spans[-1][2]) if tool == 'ralphex' else spans[-1][2]).strip() \
            if spans else None
        replaces = (replace and key in REPLACE_KEYS) or key in force
        if spans and (current == value or (current and not replaces)):
            continue
        if spans:  # in place: ini_set would edit the first section of a repeated one
            text = replace_lines(text, spans, f'{key} = {value}'.rstrip(), comment)
        else:
            text = ini_set(text, key, value, section, comment)
    if text != before:
        configfile.write_atomic(path, text)
    return text != before


def triples(section, keys):
    return [(section, key, value) for key, value in keys.items()]


def stay_inside(repo, path):
    """Stop when `path`, with its links followed, is not inside the repository.

    The repository text is untrusted: a link in it could send a write to a file of the user. The
    atomic write follows a link, so the check comes first.
    """
    root, real = (os.path.normcase(os.path.realpath(p)) for p in (repo, path))
    try:
        inside = os.path.commonpath([root, real]) == root
    except ValueError:  # another drive
        inside = False
    if not inside:
        common.die(f'{path} links to a file outside the repository: setup writes no file there. '
                   'Replace the link with a plain file, or edit the target by hand.')


def check_destinations(repo, models):
    """Stop before the first write when a file of the choice links to a file outside the
    repository, or when the merge of a partial file would refuse it (a secret in a committed
    file): a refusal later would leave a partial setup."""
    tools = ['ralphex', 'autopilot'] + (['agrouter'] if models == 'agrouter' else [])
    for tool in tools:
        path = Path(repo) / templates.CONFIG_DEST[tool]
        stay_inside(repo, path)
        refusal = templates.merge_would_refuse(path, tool) if path.exists() else None
        if refusal:  # a secret of a partial file: the merge refuses it, after an earlier write
            common.die(refusal)
    if models == 'agrouter':
        for name in templates.wrapper_names(False):
            stay_inside(repo, Path(repo) / '.ralphex/scripts' / name)


def write_file(repo, tool, keys, replace, comment=COMMENT, extra=None, force=()):
    """Make or merge one file of the repository and set `keys`. Return `(path, state)`.

    extra: a function of the text of the made file that returns more `(section, key, value)`
    entries (the values that come from the template).
    """
    path = Path(repo) / templates.CONFIG_DEST[tool]
    stay_inside(repo, path)
    try:
        made = templates.write_config_file(path, tool, merge=True)
    except templates.ConfigRefused as error:
        common.die(str(error))
    if extra:
        keys = keys + extra(path.read_text(encoding='utf-8'))
    changed = apply_keys(path, keys, replace, comment, force, tool)
    state = 'created' if made['created'] and not made.get('merged') and not made.get('backup') \
        else 'updated' if made['created'] or changed else 'kept'
    return templates.CONFIG_DEST[tool], state


def written_values(repo, executor):
    """`(values, problems)`: the model values of the written config and their spec problems."""
    cfg = gate.effective_config(repo)
    cfg['executor'] = executor
    values = {key: cfg.get(key, '') for key in (*setupmodels.PHASE_KEYS, *setupmodels.REVIEW_KEYS)}
    return values, capabilities.spec_problems(executor, cfg)


def write_fixed(repo, executor, replace):
    keys = fixed_keys(executor)
    files = [write_file(repo, 'ralphex', triples(None, keys['ralphex']), replace),
             write_file(repo, 'autopilot', triples('decision', keys['autopilot']), replace)]
    values, problems = written_values(repo, executor)
    decision = timing.autopilot_config('decision', repo).get(f'{executor}_model', '')
    values[f'[decision] {executor}_model'] = decision
    return files, values, problems


def routing_docs(repo):
    """The docs of the routing: the agent instruction file (AGENTS.md, else CLAUDE.md) and README.md."""
    return [next(name for name in names if (Path(repo) / name).is_file())
            for names in DOC_FILES if any((Path(repo) / name).is_file() for name in names)]


def kept_args_docs(repo, docs):
    """The `--doc` list for `claude_args` of the routed write.

    A routed `claude_args` that has docs already (`set-docs` or an earlier setup) keeps them:
    `--replace` changes the models and the executor, not the routing docs. Otherwise `docs`.
    """
    path = Path(repo) / templates.CONFIG_DEST['ralphex']
    try:
        spans = setting_spans(read_config(path), None, 'claude_args', ralphex_items)
    except (OSError, ValueError):
        return docs
    current = unquote(spans[-1][2]).strip() if spans else ''
    return docsconfig.claude_docs(current) or docs if ' -- ' in current else docs


def limit_patterns(text):
    """`codex_limit_patterns` of the runner template, with the shorter usage-limit pattern.

    The router's Codex quota line then counts as a limit (wait and retry), not as an error.
    Return no entry when the template has no such key.
    """
    found = templates.parse_template(text).get('', {'keys': {}})['keys'].get('codex_limit_patterns')
    if not found:
        return []
    value = found['value'].replace(LIMIT_OLD, LIMIT_NEW)
    if LIMIT_NEW not in value:
        value = f'{value},{LIMIT_NEW}' if value else LIMIT_NEW
    return [(None, 'codex_limit_patterns', value)]


def write_wrapper(repo, docs):
    """The wrapper files of the repository: `(rows, codex_command)`. Existing files stay.

    A retry after a partial install (one file of the Windows pair) writes the missing file only.
    """
    names = templates.wrapper_names(False)
    scripts = Path(repo) / '.ralphex/scripts'
    for name in names:
        stay_inside(repo, scripts / name)
    try:
        made = templates.install_wrapper_at(repo, docs, [], missing_only=True)
    except templates.WrapperRefused as error:
        common.die(str(error))
    rows = [(path, 'created' if path in made['written'] else 'kept') for path in made['files']]
    return rows, made['codex_command']


def router_keys(provider, docs):
    """The `(section, key, value)` entries of `.agrouter/config` of the routed recipe."""
    keys = [('agrouter', 'classifier_provider', provider), ROUTER_PREFIX]
    if provider == DEFAULT_PROVIDER and docs:
        keys += list(LONG_CONTEXT)
    return keys


def write_routed(repo, executor, classifier, replace):
    """The routed files. Return `(files, values, problems, missing, provider)`."""
    docs = routing_docs(repo)
    provider = classifier or router_classifier.state(repo)['repo_provider'] or DEFAULT_PROVIDER
    if provider not in router_classifier.PROVIDERS:
        # the name of the repository file is untrusted text (a key may sit in it): never print it
        provider = DEFAULT_PROVIDER
    row = setupdeps.router_row(repo)
    router_path = Path(repo) / templates.CONFIG_DEST['agrouter']
    pending = templates.config_state(router_path, 'agrouter') != 'full' \
        and not setupdeps.tool_ok(row)
    wrapper, command = write_wrapper(repo, docs)
    ralphex = dict(ROUTED_KEYS, codex_command=command,
                   claude_args=docsconfig.with_docs(ROUTED_CLAUDE_ARGS, kept_args_docs(repo, docs)),
                   **EXECUTOR_KEYS[executor])
    files = [write_file(repo, 'ralphex', triples(None, ralphex), replace, ROUTED_COMMENT,
                        extra=limit_patterns),
             write_file(repo, 'autopilot', [], replace, ROUTED_COMMENT), *wrapper]
    if pending:
        files.append((templates.CONFIG_DEST['agrouter'], 'pending'))
    else:
        files.append(write_file(repo, 'agrouter', router_keys(provider, docs), replace,
                                ROUTED_COMMENT,
                                force=('classifier_provider',) if classifier else ()))
    values, problems = written_values(repo, executor)
    return files, values, problems, setupdeps.router_missing(repo, row, provider), provider


def write_repo(repo, executor, models=None, classifier=None, replace=False):
    """The result of `setup repo`: see "The Setup Command List" in driver.md.

    Raises `Refusal` for the choice rules. A problem with a written model spec gives
    `ok: false` (the caller exits 1). A repository that is not a Git folder is an error.
    """
    if not repo or not Path(repo).is_dir():
        common.die('setup repo needs a Git repository: run it inside one (git init)')
    try:
        # one lock from the first check to the end of the write: a second command cannot change
        # the choice or the executor between the checks and the write
        with config_lock(repo):
            return write_locked(repo, executor, models, classifier, replace)
    except common.LockTimeout as error:
        common.die(str(error))


def write_locked(repo, executor, models, classifier, replace):
    """The body of `write_repo`; the caller holds `config_lock`."""
    models = choice_for(repo, models, replace)
    check_executor(repo, executor, replace)
    check_destinations(repo, models)
    missing, alternative, provider = [], None, None
    if models == 'agrouter':
        files, values, problems, missing, provider = write_routed(repo, executor, classifier,
                                                                  replace)
        if missing:
            alternative = f'autopilot setup repo --executor {executor} --models fixed --replace'
        note = ('Agrouter chooses the model for each step. The key stays in the global router '
                'config or in the environment: setup never reads or prints it.')
        if missing:
            note += ' Something is missing: see `missing`. Choice 2 needs neither.'
    else:
        files, values, problems = write_fixed(repo, executor, replace)
        note = ('Fixed models: no router file and no key. The models are in .ralphex/config '
                'and [decision] of .autopilot/config.')
    changed = any(state not in ('kept', 'pending') for _, state in files)
    result = {'ok': not problems, 'executor': executor, 'models': models, 'classifier': provider,
              'changed': changed, 'files': [{'path': path, 'state': state} for path, state in files],
              'values': values, 'missing': missing, 'alternative': alternative, 'note': note}
    if problems:
        result['model_problems'] = problems
    return result


def user_file(init):
    """`(path, created)` of the autopilot config of the user; `init` writes the template once."""
    path = timing.global_autopilot_config()
    created = False
    if init and not path.exists():
        created = templates.write_config_file(path, 'autopilot')['created']
    return path, created


def user_state(repo, init=False):
    """The result of `setup user`: the path, the layers (global then repository) and `created`."""
    path, created = user_file(init)
    layers = [{'path': str(layer), 'scope': 'user' if layer == path else 'repository',
               'exists': layer.exists()} for layer in timing.autopilot_config_paths(repo)]
    return {'ok': True, 'path': str(path), 'exists': path.exists(), 'created': created,
            'layers': layers}

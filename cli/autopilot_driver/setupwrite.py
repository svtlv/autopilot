"""The repository write of `autopilot setup repo`, and the file of `autopilot setup user`.

`write_repo(repo, executor, models, classifier, replace)` applies the choice rules, then writes
the configs of the choice:

- a new repository (no `.ralphex/config`) needs `models`: `Refusal('models_needed')`.
- an existing repository keeps its present choice (`setupdeps.present_choice`). The other value
  needs `replace`: `Refusal('choice_exists')`. `replace` rewrites the model, command and
  executor keys only (`REPLACE_KEYS`); a key that has an active value stays without it.
- choice 2 (`fixed`) writes `.ralphex/config` and `.autopilot/config` from the full commented
  templates (a partial file is merged and keeps its values). It writes no router file, no
  wrapper and no key. The model names come from `setupmodels` (the data file) and from nothing else.

The write holds `ini.config_lock`, uses `configfile.write_atomic` and puts a comment line above
each key that setup sets. No function here reads, asks for or prints a key.
"""
from pathlib import Path

from . import capabilities, common, configfile, gate, setupdeps, setupmodels, templates, timing
from .ini import config_lock, ini_active, ini_set

COMMENT = 'set by `autopilot setup` (fixed models)'
# the keys that `--replace` rewrites: the model, the command and the executor keys
REPLACE_KEYS = (*setupmodels.PHASE_KEYS, *setupmodels.REVIEW_KEYS, 'claude_command',
                'claude_args', 'codex_command', 'executor', 'external_review_tool',
                'codex_sandbox', 'pass_claude_md')
CLAUDE_ARGS = '--dangerously-skip-permissions --output-format stream-json --verbose'
# the keys of the fixed recipe that no executor row changes
COMMON_KEYS = {'claude_command': 'claude', 'claude_args': CLAUDE_ARGS, 'codex_command': 'codex',
               'wait_on_limit': '15m'}
EXECUTOR_KEYS = {
    'claude': {'codex_sandbox': 'read-only', 'external_review_tool': 'codex'},
    'codex': {'executor': 'codex', 'pass_claude_md': 'true', 'codex_sandbox': 'danger-full-access',
              'codex_timeout_ms': '3600000'},
}
AGROUTER_STUB = 'choice 1 (agrouter) comes in task 5 of this plan; use --models fixed for now'


class Refusal(Exception):
    """A refusal with a stable error name (`models_needed` or `choice_exists`)."""

    def __init__(self, error, text):
        super().__init__(text)
        self.error = error
        self.text = text


def choice_for(repo, models):
    """The choice that the write uses, or a `Refusal` of the choice rules."""
    present = setupdeps.present_choice(repo)
    if models is None:
        if present is None:
            raise Refusal('models_needed', 'a new repository needs a model choice: pass '
                          '--models agrouter (Agrouter chooses the model for each step) or '
                          '--models fixed (fixed models, no Agrouter and no key)')
        return present
    if present and present != models:
        raise Refusal('choice_exists', f'this repository already uses the choice "{present}"; '
                      f'pass --replace to change it to "{models}"')
    return models


def fixed_keys(executor):
    """{section: [(key, value)]} of the fixed recipe: the model keys come from the data file."""
    row = setupmodels.for_executor(executor)
    ralphex = dict(COMMON_KEYS)
    ralphex.update(row['phases'])
    ralphex.update(row['review'])
    ralphex.update(EXECUTOR_KEYS[executor])
    return {'ralphex': ralphex, 'autopilot': {f'{executor}_model': row['decision']}}


def apply_keys(path, section, keys, replace):
    """Set `keys` in the file `path` (a key with an active value stays unless `replace`).
    Return True when the text changed."""
    text = path.read_text(encoding='utf-8')
    before = text
    active = {(sec or None, key): value for sec, key, value in ini_active(text)}
    for key, value in keys.items():
        current = active.get((section, key))
        if current and not (replace and key in REPLACE_KEYS):
            continue
        text = ini_set(text, key, value, section, COMMENT)
    if text != before:
        configfile.write_atomic(path, text)
    return text != before


def write_file(repo, tool, section, keys, replace):
    """Make or merge one file of the repository and set `keys`. Return `(path, state)`."""
    path = Path(repo) / templates.CONFIG_DEST[tool]
    try:
        made = templates.write_config_file(path, tool, merge=True)
    except templates.ConfigRefused as error:
        common.die(str(error))
    changed = apply_keys(path, section, keys, replace)
    state = 'created' if made['created'] and not made.get('merged') and not made.get('backup') \
        else 'updated' if made['created'] or changed else 'kept'
    return templates.CONFIG_DEST[tool], state


def effective(repo, executor):
    """The runner settings of the repository, with the executor of the write."""
    cfg = gate.effective_config(repo)
    cfg['executor'] = executor
    return cfg


def write_fixed(repo, executor, replace):
    keys = fixed_keys(executor)
    try:
        with config_lock(repo):
            files = [write_file(repo, 'ralphex', None, keys['ralphex'], replace),
                     write_file(repo, 'autopilot', 'decision', keys['autopilot'], replace)]
    except common.LockTimeout as error:
        common.die(str(error))
    cfg = effective(repo, executor)
    problems = capabilities.spec_problems(executor, cfg)
    values = {key: cfg.get(key, '') for key in (*setupmodels.PHASE_KEYS, *setupmodels.REVIEW_KEYS)}
    decision = timing.autopilot_config('decision', repo).get(f'{executor}_model', '')
    values[f'[decision] {executor}_model'] = decision
    return files, values, problems


def write_repo(repo, executor, models=None, classifier=None, replace=False):
    """The result of `setup repo`: see "The Setup Command List" in driver.md.

    Raises `Refusal` for the choice rules. A problem with a written model spec gives
    `ok: false` (the caller exits 1). A repository that is not a Git folder is an error.
    """
    if not repo or not Path(repo).is_dir():
        common.die('setup repo needs a Git repository: run it inside one (git init)')
    models = choice_for(repo, models)
    if models == 'agrouter':
        common.die(AGROUTER_STUB, 2)
    files, values, problems = write_fixed(repo, executor, replace)
    changed = any(state != 'kept' for _, state in files)
    result = {'ok': not problems, 'executor': executor, 'models': models, 'classifier': None,
              'changed': changed, 'files': [{'path': path, 'state': state} for path, state in files],
              'values': values, 'missing': [], 'alternative': None,
              'note': 'Fixed models: no router file and no key. The models are in .ralphex/config '
                      'and [decision] of .autopilot/config.'}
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

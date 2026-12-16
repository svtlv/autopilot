"""The two model choices of `autopilot setup` and the table of the fixed models.

- `CHOICES`: `agrouter` (choice 1, recommended) and `fixed` (choice 2, no router and no key).
- `LABELS` and `NEEDS`: the one source of the text of both choices. The guide, `setup models` and
  the setup skill show it from here.
- `table()`: the data file `data/fixed-models.json` (`resources.read_text`), checked on load.
- `for_executor(executor)`: the fixed values of one executor: `phases` (the four phase keys),
  `decision` (the value of the `[decision]` key) and `review` (`codex_model` and
  `codex_reasoning_effort`, for the external review that runs on Codex).
- `belongs(executor, spec)` and `split_spec(spec)`: the family check of a `model[:effort]` spec.

A later change of a model name is a data change: edit the JSON file only. A name of the wrong
family, or a missing file, fails at once with `ModelTableError` (a packaging error shows early).

Layer: imports `resources` and `patterns` only.
"""
import json

from . import patterns, resources

CHOICES = ('agrouter', 'fixed')
EXECUTORS = ('claude', 'codex')
FILE = 'fixed-models.json'
PHASE_KEYS = ('plan_model', 'design_model', 'task_model', 'review_model')
REVIEW_KEYS = ('codex_model', 'codex_reasoning_effort')

LABELS = {
    'agrouter': '1. Agrouter chooses the model for each step (recommended)',
    'fixed': '2. Fixed models, no Agrouter and no key',
}
NEEDS = {
    'agrouter': 'Needs agrouter and a classifier key.',
    'fixed': 'Needs no router and no key.',
}


class ModelTableError(ValueError):
    """The table of the fixed models is missing, or a name in it does not fit its executor."""


def split_spec(spec):
    """`model[:effort]` as `(model, effort)`; each part is stripped and may be empty."""
    model, _, effort = (spec or '').partition(':')
    return model.strip(), effort.strip()


def belongs(executor, spec):
    """True when the model part of `spec` fits the family of `executor` (`claude` or `codex`).
    An empty model (the `:` of a routed phase key) fits: the host or the router chooses."""
    model, _ = split_spec(spec)
    if not model:
        return True
    own, other = ((patterns.CLAUDE_FAMILY, patterns.CODEX_FAMILY) if executor == 'claude'
                  else (patterns.CODEX_FAMILY, patterns.CLAUDE_FAMILY))
    return bool(own.search(model)) and not other.search(model)


def table():
    """The checked table, `{executor: {phases, decision, review}}`."""
    try:
        data = json.loads(resources.read_text(FILE))
    except OSError as error:
        raise ModelTableError(f'the data file {FILE} of the CLI is missing: {error}') from error
    except ValueError as error:
        raise ModelTableError(f'the data file {FILE} is not valid JSON: {error}') from error
    check(data)
    return data


def check(data):
    """Raise `ModelTableError` with a clear text when `data` breaks the shape or the families."""
    if not isinstance(data, dict):
        raise ModelTableError(f'{FILE} must hold one object')
    for executor in EXECUTORS:
        row = data.get(executor)
        if not isinstance(row, dict):
            raise ModelTableError(f'{FILE} has no entry for the executor "{executor}"')
        phases, review = row.get('phases'), row.get('review')
        if not isinstance(phases, dict) or sorted(phases) != sorted(PHASE_KEYS):
            raise ModelTableError(f'{FILE} "{executor}" needs the phase keys {", ".join(PHASE_KEYS)}')
        if not isinstance(review, dict) or sorted(review) != sorted(REVIEW_KEYS):
            raise ModelTableError(f'{FILE} "{executor}" needs the review keys {", ".join(REVIEW_KEYS)}')
        for key, spec in list(phases.items()) + [('decision', row.get('decision'))]:
            if not isinstance(spec, str) or not split_spec(spec)[0]:
                raise ModelTableError(f'{FILE} "{executor}" {key} must be a model[:effort] text')
            if not belongs(executor, spec):
                raise ModelTableError(f'{FILE} "{executor}" {key} = {spec} names a model that '
                                      f'the {executor} executor cannot run')
        if not belongs('codex', review['codex_model']) or not review['codex_model']:
            raise ModelTableError(f'{FILE} "{executor}" codex_model = {review["codex_model"]} '
                                  'is not a Codex model')


def for_executor(executor):
    """The fixed values of one executor; `ModelTableError` for an unknown executor."""
    if executor not in EXECUTORS:
        raise ModelTableError(f'unknown executor "{executor}": use claude or codex')
    return table()[executor]

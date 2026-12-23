"""The retry rule of each step of a flow: the limits of `[limits]` in the autopilot config.

    step key in config -> shipped step value -> common key in config -> common default

The user file and the repository file are first merged key by key, and the repository file
wins. A bad value counts as no value, also when it replaces a good value of the user file. So
the search goes on. Each bad or unknown key is listed, and a flow gets one note for it. No note
holds a value.
"""
import re
from pathlib import Path

from . import common
from .ini import ini_active, is_secret_key, names_secret, read_config, redact
from .timing import autopilot_config_paths, global_autopilot_config, parse_duration

SECTION = 'limits'
STEPS = ('decision', 'fix', 'runner', 'ci', 'no_checks', 'host', 'publish', 'worktree', 'record',
         'plan', 'design', 'run', 'agent', 'agent_exit', 'conductor', 'network', 'login', 'usage',
         'answer')
FIELDS = ('retries', 'retry_delay', 'wait')  # also the three common keys
STORY_STARTS = 'story_decision_starts'  # a budget of all decision starts of one story
TIMES = ('retry_delay', 'wait')  # these fields hold seconds; the others hold a count

HOUR = 3600
DEFAULTS = {'retries': 2, 'retry_delay': 300, 'wait': 1800, STORY_STARTS: 40}
# only where the common value does not fit; a shipped value wins over a common key of the user
SHIPPED = {
    'decision': {'retries': 1, 'wait': 2400},
    'fix': {'retry_delay': 0},
    'ci': {'retries': 0, 'wait': 4 * HOUR},
    'no_checks': {'retries': 0, 'wait': 300},
    'host': {'retries': 30, 'retry_delay': 60},
    'run': {'retries': 5},
    'agent': {'wait': 4 * HOUR},
    'agent_exit': {'wait': 600},
    'conductor': {'retries': 5},
    'network': {'retries': 0, 'wait': 24 * HOUR},
    'login': {'retries': 0, 'wait': 24 * HOUR},
    'usage': {'retries': 0, 'wait': 24 * HOUR},
    'answer': {'retries': 0, 'wait': 24 * HOUR},
}
RANGES = {'retries': (0, 50), 'retry_delay': (0, 24 * HOUR), 'wait': (60, 168 * HOUR),
          STORY_STARTS: (1, 200)}
REASONS = {'retries': 'not a whole number from 0 to 50',
           'retry_delay': 'not a time from 0 to 24h',
           'wait': 'not a time from 1m to 168h',
           STORY_STARTS: 'not a whole number from 1 to 200'}
UNKNOWN = 'unknown key'
UNREADABLE = 'the file cannot be read'
# each key of [limits] and the field that says what its value is
KEYS = {STORY_STARTS: STORY_STARTS, **{field: field for field in FIELDS},
        **{f'{step}_{field}': field for step in STEPS for field in FIELDS}}

# parse_duration also takes `-5m` and `5mwrong`, so the complete value must match first
DURATION_RE = re.compile(r'\d+|(?:\d+(?:\.\d+)?(?:h|ms|m|s))+', re.ASCII)
COUNT_RE = re.compile(r'\d+', re.ASCII)
VALUE_CHARS = 32
KEY_CHARS = 60
PLAIN_KEY_RE = re.compile(r'[\w.-]+', re.ASCII)


def parse(field, text):
    """The number of a value of field (a count, or seconds), or None for a value that is not
    complete or is outside the range."""
    text = text.strip().lower()
    pattern = DURATION_RE if field in TIMES else COUNT_RE
    if len(text) > VALUE_CHARS or not pattern.fullmatch(text):
        return None
    number = parse_duration(text) if field in TIMES else int(text)
    low, high = RANGES[field]
    return number if low <= number <= high else None


def shown_key(key):
    """A key that the driver does not know, as a note can show it: one short line, no secret.

    A line such as `api_key: <key>=1` reaches the driver with the secret inside the key.
    """
    key = ''.join(c if c.isprintable() else '?' for c in common.one_line(key))
    if not PLAIN_KEY_RE.fullmatch(key) and (names_secret(key) or is_secret_key(key)):
        return '<set>'
    return (redact('', key) or '')[:KEY_CHARS]


def entries(path):
    """{key: value} of the [limits] of one file; {} for no file, None for one that cannot be
    read."""
    try:
        text = read_config(path)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return {key: value for section, key, value in ini_active(text) if section == SECTION}


def read(repo):
    """(values, bad) of the user file and of the config of the repository `repo` (None: no
    repository file, never the one of the current folder).

    values: {key: (number, `user file` or `repository file`)} of each good key.
    bad: [(key, file, reason)] of each bad or unknown key; no value is in it.
    """
    values, bad = {}, []
    paths = autopilot_config_paths(repo) if repo else [global_autopilot_config()]
    for label, path in zip(('user file', 'repository file'), paths):
        found = entries(path)
        if found is None:
            bad.append((f'[{SECTION}]', label, UNREADABLE))
            continue
        for key, text in found.items():
            field = KEYS.get(key)
            if field is None:
                bad.append((shown_key(key), label, UNKNOWN))
                continue
            number = parse(field, text)
            if number is None:
                bad.append((key, label, REASONS[field]))
                values.pop(key, None)  # the later file has the say: its bad value is no value
            else:
                values[key] = (number, label)
    return values, bad


def pick(values, step, field):
    """(value, source) of one step and one field from the values of `read`. The source is
    `user file`, `repository file`, `shipped` or `default`."""
    if f'{step}_{field}' in values:
        return values[f'{step}_{field}']
    if field in SHIPPED.get(step, {}):
        return SHIPPED[step][field], 'shipped'
    return values.get(field) or (DEFAULTS[field], 'default')


def lookup(step, field, repo, flow=None):
    """(value, source) of one step and one field (FIELDS). With a flow, each bad or unknown key
    gets its note."""
    values, bad = read(repo)
    note_bad(flow, bad)
    return pick(values, step, field)


def story_start_limit(repo, flow=None):
    """(value, source) of `story_decision_starts`, with the notes of `lookup`."""
    values, bad = read(repo)
    note_bad(flow, bad)
    return values.get(STORY_STARTS) or (DEFAULTS[STORY_STARTS], 'default')


def flow_info(flow):
    """flow.json of the flow, or None for no flow. `flows` is above this module."""
    if not flow or not common.FLOW_ID_RE.fullmatch(flow):
        return None
    path = common.flow_dir(flow) / 'flow.json'
    if not path.exists():
        common.on_missing(path.parent)  # a lost state folder: the mirror brings it back
    info = common.read_json(path)
    return info if isinstance(info, dict) else None


def note_bad(flow, bad):
    """One note in the flow log for each key, file and reason of bad, also for a later check, a
    restart or a second process."""
    if not bad or flow_info(flow) is None:
        return
    folder = common.flow_dir(flow)
    with common.file_lock(folder / 'limits.lock'):
        seen = {tuple(d['limit']) for d in common.read_jsonl(folder / 'decisions.jsonl')
                if isinstance(d.get('limit'), list)}
        for item in bad:
            if item in seen:
                continue
            seen.add(item)
            key, label, reason = item
            common.log_decision(folder, kind='note', by='autopilot',
                                text=f'limits: {key} in the {label}: {reason}',
                                reason='the driver does not use it', limit=list(item))


def main_checkout(folder):
    """The main checkout of the repository around folder; folder itself when Git cannot say.
    None for no folder: never the current one."""
    if not folder:
        return None
    common_dir = common.git_common_dir(folder)
    return str(common_dir.parent) if common_dir and common_dir.name == '.git' else str(folder)


def repo_of(flow, meta=None):
    """The repository whose config holds the limits: the `repo` of flow.json. With no flow, the
    `source_repo` of the session (its meta), else its main checkout. So a story worktree never
    sets its own limits."""
    info = flow_info(flow)
    if info and info.get('repo'):
        return info['repo']
    meta = meta or {}
    return meta.get('source_repo') or main_checkout(meta.get('repo'))

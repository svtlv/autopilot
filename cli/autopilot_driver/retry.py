"""The retry rule of each step of a flow: the limits of `[limits]` in the autopilot config, the
count of the tries and the problem record.

    step key in config -> shipped step value -> common key in config -> common default

The user file and the repository file are first merged key by key, and the repository file
wins. A bad value counts as no value, also when it replaces a good value of the user file. So
the search goes on. Each bad or unknown key is listed, and a flow gets one note for it. No note
holds a value.

The tries are in `flows/<flow>/retry.json`, one entry for each step, subject and cause. A cause
is a stable id (a commit, a session, a decision or a question), never a time or a pid. Each try
has an id, so a second call after a kill counts nothing twice.

    start ──► trying ──► failed ──► waiting ──► ready ──► start
                 │          └─────► spent (no retry left, or a fatal failure)
                 └──► done (success)

The entry holds only facts: the times and the ids. Each read computes the state from the limits
of now, so a new count or time applies at the next read, and the used count stays.

A problem is a set of notes in the flow log with the key `problem`; the notes of one id are
joined, and the newest number wins. A note is first saved in retry.json as pending, then
appended, then the pending mark goes. So a kill loses no note and `flush` writes no second copy.
"""
import contextlib
import json
import re
from pathlib import Path

from . import ciwait, common
from .ini import SECRET_ARG, ini_active, is_secret_key, names_secret, read_config
from .timing import autopilot_config_paths, fmt_duration, global_autopilot_config, parse_duration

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
# the keys that some code reads now. A story that builds a step adds its keys here; `doctor` and
# the config template say that each other key has no effect yet
EFFECTIVE = ('retries', 'retry_delay', 'wait', STORY_STARTS, 'decision_retries',
             'decision_retry_delay', 'decision_wait', 'fix_retries', 'fix_retry_delay',
             'runner_retries', 'runner_retry_delay', 'runner_wait', 'ci_wait', 'no_checks_wait',
             'host_retries', 'host_retry_delay', 'record_retries', 'record_retry_delay',
             'plan_retries', 'design_retries', 'run_retries', 'conductor_retries')
# the keys that the config template shows, each with its reason. A step with no row here has no
# value of its own: it uses the common keys
ABOUT = {
    'retries': 'new tries after the first try, for a step with no value of its own',
    'retry_delay': 'time between two tries',
    'wait': 'longest time of one try',
    STORY_STARTS: 'all decision starts of one story, because each start costs money',
    'decision_retries': 'new starts of the decision model for one event',
    'decision_retry_delay': 'time before a new start of the decision model',
    'decision_wait': 'longest time of one start of the decision model; applies at the next start',
    'fix_retries': 'new attempts to correct failed checks or a conflict',
    'fix_retry_delay': 'time before the next attempt; 0s: it starts at once',
    'runner_retries': 'new starts of a CI job that got no runner or was cancelled',
    'runner_retry_delay': 'time before a new start of such a CI job',
    'runner_wait': 'longest time that a CI job waits for a runner in one try',
    'ci_retries': 'no second wait for the checks of one commit',
    'ci_wait': 'longest time until all checks of one commit end, with the runner tries in it',
    'no_checks_retries': 'no second wait for the first check',
    'no_checks_wait': 'longest time until the first check of a commit starts',
    'host_retries': 'CI reads from the host that can fail in a row',
    'host_retry_delay': 'time between two reads after an error of the host',
    'record_retries': 'new tries to read a lost decision record, and for each wait of its recovery',
    'record_retry_delay': 'time between two tries to read a lost decision record',
    'plan_retries': 'restarts of one plan session; the flag --max-restarts wins',
    'design_retries': 'restarts of one design session; the flag --max-restarts wins',
    'run_retries': 'restarts of one run session, which is long; the flag --max-restarts wins',
    'agent_wait': 'longest time of an agent process with no sign of work',
    'agent_exit_wait': 'longest time of an agent process after the end of its session',
    'conductor_retries': 'new starts of a conductor that makes no progress',
    'network_retries': 'no second wait for a lost network',
    'network_wait': 'longest wait for a lost network',
    'login_retries': 'no second wait for an expired login',
    'login_wait': 'longest wait for an expired login',
    'usage_retries': 'no second wait for a usage limit',
    'usage_wait': 'longest wait for a usage limit',
    'answer_retries': 'no second wait for an answer',
    'answer_wait': 'longest wait for an answer to a question with no timer',
}

# parse_duration also takes `-5m` and `5mwrong`, so the complete value must match first
DURATION_RE = re.compile(r'\d+|(?:\d+(?:\.\d+)?(?:h|ms|m|s))+', re.ASCII)
COUNT_RE = re.compile(r'\d+', re.ASCII)
VALUE_CHARS = 32
KEY_CHARS = 60
PLAIN_KEY_RE = re.compile(r'[\w.-]+', re.ASCII)

TRIES_FILE = 'retry.json'
LOCK = 'retry.lock'
OPEN, SOLVED = 'open', 'solved'  # the states of a problem
NAME_CHARS = 200  # one name or text of a problem note
MAX_NAMES = 50
# `name=value` or `name: value` inside a line, and the login of a URL
ASSIGN_RE = re.compile(r'''([A-Za-z_][\w.-]*)(["']?\s*[=:]\s*)("[^"]*"|'[^']*'|[^\s"',;&]+)''')
LOGIN_RE = re.compile(r'(\w+://)[^/\s@]+@')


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
    """A key that the driver does not know, as a note can show it: one short line, no secret. A
    line such as `api_key: <key>=1` reaches the driver with the secret inside the key."""
    key = ''.join(c if c.isprintable() else '?' for c in common.one_line(key))
    if not PLAIN_KEY_RE.fullmatch(key) and (names_secret(key) or is_secret_key(key)):
        return '<set>'
    return SECRET_ARG.sub(r'\1<set>', key)[:KEY_CHARS]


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


def value_of(values, key):
    """(value, source) of one key of KEYS from the values of `read`. A common key and the budget
    of a story have no shipped value."""
    field = KEYS[key]
    if key == field:
        return values.get(key) or (DEFAULTS[key], 'default')
    return pick(values, key[:-len(field) - 1], field)


def show(key, number):
    """The value of a key as a config line writes it."""
    if KEYS[key] not in TIMES:
        return str(number)
    return fmt_duration(number) if number else '0s'


def rows(repo):
    """[{key, value, source}] of each effective key, for the report. It writes no note."""
    values, _bad = read(repo)
    found = ((key, *value_of(values, key)) for key in EFFECTIVE)
    return [{'key': key, 'value': show(key, n), 'source': source} for key, n, source in found]


def bad_line(key, label, reason):
    """The text of one bad or unknown key; no value is in it."""
    return f'limits: {key} in the {label}: {reason}'


def noted(repo, flow):
    """The values of `read`. With a flow, each bad or unknown key gets its note."""
    values, bad = read(repo)
    note_bad(flow, bad)
    return values


def lookup(step, field, repo, flow=None):
    """(value, source) of one step and one field (FIELDS). With a flow, each bad or unknown key
    gets its note."""
    return pick(noted(repo, flow), step, field)


def limit(step, field, flow):
    """The number of `lookup` for a step of the flow, from the config of its repository."""
    return lookup(step, field, repo_of(flow), flow)[0]


def ci_limits(flow):
    """The `ciwait.Limits` of a CI wait of the flow, with the notes of `lookup`."""
    values = noted(repo_of(flow), flow)
    return ciwait.Limits(*(pick(values, step, field)[0] for step, field in (
        ('host', 'retries'), ('host', 'retry_delay'), ('no_checks', 'wait'), ('ci', 'wait'))))


def base_limit(flow):
    """The new heads of the final request that come only from its base: the common key `retries`,
    with the notes of `lookup`. It is no step, so it has no key of its own."""
    return value_of(noted(repo_of(flow), flow), 'retries')[0]


def story_start_limit(repo, flow=None):
    """(value, source) of `story_decision_starts`, with the notes of `lookup`."""
    return value_of(noted(repo, flow), STORY_STARTS)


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
            common.log_decision(folder, kind='note', by='autopilot', text=bad_line(*item),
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
    `limits_repo` of the session (its meta), else its `source_repo`, else its main checkout. So a
    story worktree never sets its own limits."""
    info = flow_info(flow)
    if info and info.get('repo'):
        return info['repo']
    meta = meta or {}
    return meta.get('limits_repo') or meta.get('source_repo') or main_checkout(meta.get('repo'))


def restart_limit(meta):
    """The restarts that a runner session may use now: the number in `max_restarts` (its
    `--max-restarts` flag, or an old session), else `<retry_step>_retries` of the config."""
    step = meta.get('retry_step')
    if step and meta.get('max_restarts') is None:
        flow = meta.get('flow')
        return lookup(step, 'retries', repo_of(flow, meta), flow)[0]
    return int(meta.get('max_restarts', 5))


def clean(text):
    """text as a problem note can hold it: one short line with no secret."""
    line = ''.join(c if c.isprintable() else '?' for c in common.one_line(text))
    line = LOGIN_RE.sub(r'\1<set>@', SECRET_ARG.sub(r'\1<set>', line))
    line = ASSIGN_RE.sub(lambda m: f'{m[1]}{m[2]}<set>' if is_secret_key(m[1]) else m[0], line)
    return line[:NAME_CHARS]


def _load(folder):
    """retry.json of the flow folder; a lost one comes back from the state mirror first."""
    path = folder / TRIES_FILE
    if not path.exists():
        common.on_missing(folder)  # the whole flow folder was lost
        if not path.exists():
            common.on_lost(path)
    data = common.read_json(path)
    data = data if isinstance(data, dict) else {}
    data.setdefault('entries', {})
    data.setdefault('pending', {})
    return data


def _save(folder, data):
    common.write_json(folder / TRIES_FILE, data)


def _notes(folder):
    return [d['problem'] for d in common.read_jsonl(folder / 'decisions.jsonl')
            if isinstance(d.get('problem'), dict)]


def _joined(notes):
    """{id: the note with the newest number}."""
    out = {}
    for note in notes:
        if note['number'] >= out.get(note['id'], note)['number']:
            out[note['id']] = note
    return out


def _append(folder, note):
    common.log_decision(folder, kind='note', by='autopilot',
                        text=f"problem {note['state']}: {note['id']}", reason=note['what'],
                        problem=note)


def _flush(folder, data):
    """Append each pending note that the log does not have yet, then remove its mark."""
    if not data['pending']:
        return
    written = {(note['id'], note['number']) for note in _notes(folder)}
    for pid, note in list(data['pending'].items()):
        if (pid, note['number']) not in written:
            _append(folder, note)
        del data['pending'][pid]
        _save(folder, data)


def flush(flow):
    """Complete each problem note that a kill stopped. Each operation and each pass of the
    conductor calls it."""
    folder = common.flow_dir(flow)
    if _load(folder)['pending']:  # no lock for the usual case: nothing to do
        with common.file_lock(folder / LOCK):
            _flush(folder, _load(folder))


@contextlib.contextmanager
def _edit(flow):
    """retry.json under its lock, with no pending note; a change is written at the end."""
    folder = common.flow_dir(flow, create=True)
    with common.file_lock(folder / LOCK):
        data = _load(folder)
        _flush(folder, data)
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            _save(folder, data)


def _limits(flow, step):
    """(retries, retry_delay, wait) of the step now."""
    values = noted(repo_of(flow), flow)
    return tuple(pick(values, step, field)[0] for field in FIELDS)


def _view(entry, limits):
    """The state of an entry with these limits:

    new, trying (`over`: the try ran past `wait`), waiting (until `next`), ready, spent or done.
    """
    retries, delay, wait = limits
    tries = entry['tries']
    last = tries[-1] if tries else None
    now, at = common.now(), None
    if entry['done']:
        state = 'done'
    elif entry['fatal']:
        state = 'spent'
    elif last is None:
        state = 'new'
    elif last['failed'] is None:
        state = 'trying'
    elif len(tries) > retries:  # N retries permit N + 1 tries
        state = 'spent'
    else:
        at = last['failed'] + delay
        state = 'waiting' if at > now else 'ready'
    return {'state': state, 'used': len(tries), 'retries': retries,
            'started': entry['started'], 'tries': [t['t'] for t in tries], 'next': at,
            'over': state == 'trying' and now - last['t'] >= wait}


def _new_entry(step, subject, cause):
    return {'step': step, 'subject': subject, 'cause': cause, 'started': None, 'tries': [],
            'next': None, 'fatal': False, 'done': False}


def _change(flow, step, subject, cause, change, create=True):
    """Run change(entry) on the entry of (step, subject, cause) under the lock; the view after
    it. With create false, a missing entry is not made."""
    if step not in STEPS:
        raise ValueError(f'unknown step: {step}')
    limits = _limits(flow, step)
    key = f'{step}|{subject}|{cause}'
    with _edit(flow) as data:
        entry = data['entries'].get(key)
        if entry is None:
            entry = _new_entry(step, subject, cause)
            if not create:
                return _view(entry, limits)
            data['entries'][key] = entry
        change(entry)
        view = _view(entry, limits)
        entry['next'] = view['next']
    return view


def _try_of(entry, try_id):
    return next((t for t in entry['tries'] if t['id'] == try_id), None)


def _add_try(entry, try_id, t):
    item = {'id': try_id, 't': t, 'failed': None}
    entry['tries'].append(item)
    if entry['started'] is None:
        entry['started'] = t
    return item


def start(flow, step, subject, cause, try_id, earlier=()):
    """Count a try. The same try_id again counts nothing. earlier: the ids of the tries that
    were made before the entry existed; they count, with no time, only for a new entry."""
    def change(entry):
        if _try_of(entry, try_id):
            return
        if not entry['tries']:
            entry['tries'] += [{'id': old, 't': None, 'failed': common.now()}
                               for old in earlier if old != try_id]
        _add_try(entry, try_id, common.now())
        entry.update(done=False, fatal=False)
    return _change(flow, step, subject, cause, change)


def _fail(entry, try_id):
    item = _try_of(entry, try_id) or _add_try(entry, try_id, common.now())
    if item['failed'] is None:  # a second call keeps the first time
        item['failed'] = common.now()


def failed(flow, step, subject, cause, try_id):
    """Record a failed try; the view says `spent`, or `waiting` or `ready` for a new try."""
    return _change(flow, step, subject, cause, lambda entry: _fail(entry, try_id))


def reopen(flow, step, subject, cause, try_id):
    """The try runs again (a resume): its next failure has its own time."""
    def change(entry):
        item = _try_of(entry, try_id)
        if item:
            item['failed'] = None
    return _change(flow, step, subject, cause, change, create=False)


def fatal(flow, step, subject, cause, try_id=None):
    """Record a failure that no new try can change: no more tries. With no try_id, no try
    was made."""
    def change(entry):
        if try_id is not None:
            _fail(entry, try_id)
        entry['fatal'] = True
    return _change(flow, step, subject, cause, change)


def forget(flow, step, subject, cause, try_id):
    """Remove a try that a repair replaced: it counts nothing."""
    def change(entry):
        entry['tries'] = [t for t in entry['tries'] if t['id'] != try_id]
    return _change(flow, step, subject, cause, change, create=False)


def check(flow, step, subject, cause):
    """The view of the entry with the limits of now; it makes no entry."""
    return _change(flow, step, subject, cause, lambda entry: None, create=False)


def succeed(flow, step, subject, cause):
    """Record the success of the entry."""
    return _change(flow, step, subject, cause, lambda entry: entry.update(done=True),
                   create=False)


def tried(flow, step, causes):
    """The keys of the entries of the step with one of these causes. It takes no lock."""
    return [key for key, entry in _load(common.flow_dir(flow))['entries'].items()
            if entry['step'] == step and entry['cause'] in causes]


def clear(flow, keys):
    """Remove these entries: a later failure of the same cause counts from the start."""
    with _edit(flow) as data:
        for key in keys:
            data['entries'].pop(key, None)


def problems(flow):
    """{id: the newest note} of each problem of the flow."""
    flush(flow)
    return _joined(_notes(common.flow_dir(flow)))


def _record(flow, pid, make):
    """Write the note make(the newest note of pid, or None) with the next number; make gives
    None for no note. Returns the newest note."""
    with _edit(flow) as data:  # it completes the pending notes first
        folder = common.flow_dir(flow)
        old = _joined(_notes(folder)).get(pid)
        fields = make(old)
        if fields is None:
            return old
        note = {**fields, 'number': old['number'] + 1 if old else 1}
        data['pending'][pid] = note
        _save(folder, data)
        common.crash_point('retry.pending')
        _append(folder, note)
        common.crash_point('retry.noted')
        del data['pending'][pid]
        _save(folder, data)
    return note


def problem(flow, cls, subject, cause, what, names=(), tries=(), skipped='', action=None):
    """Record the open problem `<cls>:<subject>:<cause>`. No note when the newest one is open
    with the same tries.

    what: a fixed class of what happened; names: the checks or files; tries: the time of each
    try; skipped: the work that did not run; action: the one action of the owner, with its
    command or link.
    """
    pid = f'{cls}:{subject}:{cause}'
    fields = {'id': pid, 'state': OPEN, 'class': cls, 'subject': subject, 'cause': cause,
              'what': clean(what), 'names': [clean(n) for n in list(names)[:MAX_NAMES]],
              'tries': list(tries), 'count': len(tries), 'skipped': clean(skipped),
              'action': clean(action) if action else None}
    return _record(flow, pid, lambda old: None if old and (old['state'], old['tries']) == (
        OPEN, fields['tries']) else fields)


def solved(flow, pid, by):
    """Record that the problem pid is solved, and by what; no note for an unknown or a solved
    one."""
    return _record(flow, pid, lambda old: {**old, 'state': SOLVED, 'solved_by': clean(by)}
                   if old and old['state'] == OPEN else None)

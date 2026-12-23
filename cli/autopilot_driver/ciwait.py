"""The checks of the pull or merge request that a CI wait of the conductor waits for.

**The result of a commit.** `judge` reads nothing and stores nothing: it takes one read of the host
(`cihost.read` and `cihost.rules`), the recorded commit and the limits, and gives an `Outcome`.
`after_read` puts it into the CI record of the commit and counts the failed reads in a row.

| Result | When | Merge |
|---|---|---|
| `passed` | each check permits the merge | yes |
| `skipped` | the host ran no check, and it accepts that | yes |
| `none` | no check and no required check, `no_checks` after the start | yes |
| `merged`, `closed` | the request is not open any more | `merged` only |
| `failed` | a check failed, also one that is not required | no |
| `unavailable` | a required check got no runner, or was cancelled | no |
| `unfinished` | a required check did not end inside `wait` | no |
| `skip-refused` | the host does not accept a skipped required check | no |
| `unknown` | another head at the end of `wait` (`other-head`), or no answer of the host | no |

Rules of `judge`:
- With no failed check, each check that runs, waits or can get a runner keeps the wait. With a
  failed check, only a check that runs keeps it: a correction makes a new commit.
- `wait` ends only a read that the host answered. A host with no answer ends in `unknown` after
  `retries` + 1 failed reads in a row. A read with no network counts nothing.
- A failed job that its project permits (GitLab `allow_failure`) is no failure here.
- The lists name each check that is skipped, unavailable, unfinished or permitted, also with a
  result that merges. For the checks that failed, there is only a count (`failed`).

**The sum of the checks.** `look_up` and `advance` read only the sum of all checks:

    GitHub   gh pr view URL --json state,statusCheckRollup,mergeable,mergeStateStatus,headRefOid
    GitLab   glab mr view N --repo PROJECT --output json: its state, pipeline and merge state

No model call. The caller keeps the `checks` of its CI record: {polled, errors, result,
failed, total, merge}. `result` is None while the checks run. Then it does not change again:

    passed, failed   every check ended
    manual           a GitLab pipeline that waits for a manual job
    closed, merged   the request is not open any more
    none             no checks `no_checks` after the start of the wait
    unknown          `retries` + 1 lookups in a row failed; one with no network does not count

The caller gives these limits (`Limits`, from `retry.ci_limits`): this module reads no config.
After a lookup with an error, the next one comes `delay` later, else POLL_S later.

`merge` is what the host says of the merge of an open request (`cihost.merge_state`): `clean` (no
conflict), `conflict`, or `unknown` (the host has not computed it). A host runs no checks for a
request that has a conflict, so a `none` of a request that had one proves nothing. With `strict`,
`advance` takes `none` only with a merge state that is not `unknown`: an `unknown` counts as a
lookup with no answer, so a host that never answers ends in `unknown`, as for a failed lookup. A
request that the host still calls `conflict` is no wait: `design merge` finds its conflict by Git.

`head` is the commit that the host shows as the head of the request (when it says one): the final
pull request of an epic reads it, so the checks of an older commit never count.

No text holds the error output of the tool. Only the lists of an `Outcome` hold names of checks.
Each name went through the `clean` of the caller (`retry.clean`: `retry` is above this module).

Layer: above `cihost` (one request, its checks and its rules), below `retry` and `conductci`.
"""
import json
import os
import shutil
from typing import NamedTuple, Optional

from . import common
from .cihost import (
    CANCELLED, FAILED, NO_RUNNER, PASSED, QUEUED, RUNS, SKIPPED, URL_RE, head_of, merge_state)
from .remotes import remote_host, view_argv


def _test_seconds(name):
    """The seconds of a test override, or None: then the limit of the config counts."""
    value = os.environ.get(name)
    return None if value is None else float(value)


POLL_S = float(os.environ.get('AUTOPILOT_CI_POLL_S', 60))  # between two lookups; for tests only
ERROR_POLL_S = _test_seconds('AUTOPILOT_CI_POLL_S')  # wins over `Limits.delay`
NO_CHECKS_S = _test_seconds('AUTOPILOT_CI_NONE_S')  # wins over `Limits.no_checks`
LOOKUP_TIMEOUT_S = 30  # `flow next` waits for the lookup
MERGEABLE = ('passed', 'skipped', 'none', 'merged')  # after these the next step is the merge
# the cause of `unknown`, and of a read with no result
OTHER_HEAD, NO_ANSWER = 'other-head', 'no-answer'
FIELDS = 'state,statusCheckRollup,mergeable,mergeStateStatus,headRefOid'  # what gh puts in its JSON
GOOD = ('SUCCESS', 'NEUTRAL', 'SKIPPED')  # a GitHub conclusion or commit state that passed
PIPELINE = {'success': 'passed', 'skipped': 'passed', 'failed': 'failed', 'canceled': 'failed',
            'manual': 'manual'}  # every other GitLab pipeline status still runs


class Limits(NamedTuple):
    """The limits of one CI wait: `host_retries`, `host_retry_delay`, `no_checks_wait` and
    `ci_wait`."""
    retries: int  # the new lookups after a lookup with an error
    delay: float  # between two lookups after an error
    no_checks: float  # from the start of the wait until no checks is a result
    wait: float  # from the start of the wait until each check has its result


class Outcome(NamedTuple):
    """What one read of the host says of the recorded commit. Each list holds {name, required} of
    its checks, and it is empty while `result` is None."""
    result: Optional[str] = None  # None: the wait goes on
    cause: str = ''  # OTHER_HEAD or NO_ANSWER
    skipped: tuple = ()
    unavailable: tuple = ()  # no runner took the check, or it was cancelled
    unfinished: tuple = ()  # the check runs or waits, or a required name has no check
    permitted: tuple = ()  # the check failed, and its project permits that
    failed: int = 0  # the failed checks that no project permits
    total: int = 0


def lookup_argv(url, folder=None):
    """The command that reads the request at url, or None for a host with no support."""
    host = remote_host(url, folder)
    return view_argv(host, url, FIELDS) if host else None


def problem(url, folder=None):
    """Why the driver cannot wait for the checks of url, or None."""
    if not URL_RE.fullmatch(url):
        return ('a CI wait needs the URL of one pull or merge request, with no user, password or '
                'query in it')
    argv = lookup_argv(url, folder)
    if not argv:
        return f'cannot read the checks of {url}: its host is not GitHub or GitLab'
    if not shutil.which(argv[0]):
        return f'cannot read the checks of {url}: install {argv[0]} and log in'
    return None


def look_up(url, folder=None):
    """{result, failed, total, merge, head} of the request at url now (`pending`: the checks run), or
    None when the lookup failed. `merge` (`merge_state`) is there for an open request only."""
    argv = lookup_argv(url, folder)
    if not argv:
        return None
    code, out = common.run_quiet(argv, cwd=folder, timeout=LOOKUP_TIMEOUT_S, stderr=False)
    try:
        found = json.loads(out) if code == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, dict) or not found.get('state'):
        return None
    state = str(found['state']).lower()
    if state in ('merged', 'closed'):
        return {'result': state}
    seen = read_pipeline(found) if argv[0] == 'glab' else read_rollup(found)
    if seen is None:
        return None
    head = head_of(found, argv[0])
    return dict(seen, merge=merge_state(found, argv[0]), **({'head': head} if head else {}))


def check_state(item):
    """'pending', 'passed' or 'failed' of one entry of statusCheckRollup. A check run has a
    status and then a conclusion; a commit status has a state."""
    status = item.get('status')
    if status:
        if str(status).upper() != 'COMPLETED':
            return 'pending'
        verdict = str(item.get('conclusion')).upper()
    else:
        verdict = str(item.get('state')).upper()
        if verdict in ('PENDING', 'EXPECTED'):
            return 'pending'
    return 'passed' if verdict in GOOD else 'failed'


def read_rollup(found):
    """The result of the checks of an open GitHub request, or None for an unreadable list."""
    rows = found.get('statusCheckRollup') or []
    if not isinstance(rows, list):
        return None
    states = [check_state(row) for row in rows if isinstance(row, dict)]
    if not states:
        return {'result': 'none'}
    if 'pending' in states:
        return {'result': 'pending'}
    failed = states.count('failed')
    return {'result': 'failed', 'failed': failed, 'total': len(states)} if failed \
        else {'result': 'passed'}


def read_pipeline(found):
    """The result of the pipeline of an open GitLab request."""
    pipeline = found.get('head_pipeline') or found.get('pipeline')
    if not isinstance(pipeline, dict) or not pipeline.get('status'):
        return {'result': 'none'}
    return {'result': PIPELINE.get(str(pipeline['status']).lower(), 'pending')}


def group_of(check, spent):
    """The list of `Outcome` for a check that did not pass (`failed`: the count), or None. A check
    that ended with no runner has no result of its own, so it is never a failure."""
    if check.state == PASSED:
        return None
    if check.state == FAILED:
        return 'permitted' if check.permitted else 'failed'
    if check.state == SKIPPED:
        return 'skipped'
    lost = check.state in (CANCELLED, NO_RUNNER) or (check.state == QUEUED and check in spent)
    return 'unavailable' if lost else 'unfinished'


def judge(seen, rules, sha, age, limits, clean, spent=(), strict=False):
    """The Outcome of one read of the host for the commit sha, `age` seconds after the start of its
    wait.

    seen, rules: a `cihost.Read` and its `cihost.Rules`, None for a failed read. clean: makes the
    name of a check safe for a record. spent: the checks of seen that get no runner any more.
    strict: the request had a conflict, so no checks count only with a merge state that is known."""
    late = age >= limits.wait
    if seen is None:
        return Outcome(cause=NO_ANSWER)
    if seen.state != 'open':
        return Outcome(seen.state)
    if not sha or seen.head != sha:
        return Outcome('unknown' if late else None, OTHER_HEAD)
    if rules is None:
        return Outcome(cause=NO_ANSWER)
    if not seen.checks and not rules.missing:
        if not none_due(age, limits):
            return Outcome()
        if strict and seen.merge == 'unknown':
            return Outcome('unknown' if late else None, NO_ANSWER)
        return Outcome('none')
    lists = {key: [] for key in ('failed', 'permitted', 'skipped', 'unavailable', 'unfinished')}
    lists['unfinished'] += [{'name': clean(name), 'required': True} for name in rules.missing]
    can_run = False  # a check that ended with no runner can get one more
    for check, required in zip(seen.checks, rules.required):
        group = group_of(check, spent)
        if group:
            lists[group].append({'name': clean(check.name), 'required': required})
        can_run = can_run or (group == 'unavailable' and check not in spent)
    failed = len(lists.pop('failed'))
    holds = any(check.state == RUNS for check in seen.checks) if failed \
        else can_run or lists['unfinished']
    if holds and not late:
        return Outcome()

    def needs(key):
        return any(row['required'] for row in lists[key])

    if failed:
        result = 'failed'
    elif needs('unavailable'):
        result = 'unavailable'
    elif needs('unfinished'):
        result = 'unfinished'
    elif needs('skipped') and not rules.skip:
        if rules.skip is None and not late:
            return Outcome()  # the host has not computed yet if it accepts the skip
        result = 'skip-refused'
    else:
        result = 'skipped' if len(lists['skipped']) == len(seen.checks) else 'passed'
    return Outcome(result, failed=failed, total=len(seen.checks),
                   **{key: tuple(rows) for key, rows in lists.items()})


def after_read(entry, seen, rules, sha, now, limits, clean, spent=(), network=True):
    """The CI record `entry` of the commit sha after one read of the host at `now`. The fields of
    the Outcome, `polled`, `offline`, `errors` and `merge` are new; `t` (the start of the wait),
    `strict` and each other field stay. For the parameters, see `judge`.

    network: False for a read that failed because the network was off: then only `polled` and
    `offline` are new."""
    if not network:
        return {**entry, 'polled': now, 'offline': True}
    out = judge(seen, rules, sha, now - entry['t'], limits, clean, spent,
                strict=bool(entry.get('strict')))
    errors = 0
    if out.cause == NO_ANSWER:
        errors = (entry.get('errors') or 0) + 1
        if errors > limits.retries:
            out = out._replace(result='unknown')
    lists = {key: list(value) if isinstance(value, tuple) else value
             for key, value in out._asdict().items()}
    return {**entry, **lists, 'polled': now, 'offline': False, 'errors': errors,
            'merge': seen.merge if seen else 'unknown'}


def none_due(age, limits):
    """True when no checks is a result, `age` seconds after the start of the wait."""
    return age >= (limits.no_checks if NO_CHECKS_S is None else NO_CHECKS_S)


def poll_due(record, now, limits):
    """True when the CI record needs a lookup: one each POLL_S until it has a result, the first
    one POLL_S after its start, because the checks of a new push start late. While the record
    holds errors, the time between two lookups is `limits.delay`."""
    checks = record.get('checks') or {}
    last = checks.get('polled') or record.get('t') or 0
    wait = POLL_S
    if checks.get('errors'):
        wait = limits.delay if ERROR_POLL_S is None else ERROR_POLL_S
    return not checks.get('result') and now - last >= wait


def advance(record, seen, now, limits, network=True, strict=False):
    """The `checks` of record after one lookup (seen: of look_up, None when it failed). network:
    False when the network was off: the failed lookup is no error. strict: the request had a
    conflict, so a `none` counts only with a merge state that is not `unknown`; else it is a lookup
    with no answer (the same count as a failed lookup)."""
    checks = {'polled': now, 'errors': 0, 'result': None}
    late = none_due(now - (record.get('t') or 0), limits)
    unsure = bool(strict and seen and seen['result'] == 'none' and late
                  and seen.get('merge', 'unknown') == 'unknown')
    if seen is None or unsure:
        checks['errors'] = ((record.get('checks') or {}).get('errors') or 0) + bool(network)
        if checks['errors'] > limits.retries:
            checks['result'] = 'unknown'
    elif seen['result'] == 'pending' or (seen['result'] == 'none' and not late):
        pass  # the checks run, or the host has not started them yet
    else:
        checks.update(seen)
    return checks

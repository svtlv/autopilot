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
| `unknown` | another head at the end of `wait` (`other-head`), no answer of the host, or no network for `network_wait` (`no-network`) | no |

Rules of `judge`:
- With no failed check, each check that runs, waits or can get a runner keeps the wait. With a
  failed check, only a check that runs keeps it: a correction makes a new commit.
- `wait` ends only a read that the host answered. A host with no answer ends in `unknown` after
  `retries` + 1 failed reads in a row. A read with no network counts no failed read. `cicommit`
  ends a lost network after `network_wait` (`no-network`).
- A failed job that its project permits (GitLab `allow_failure`) is no failure here.
- The lists name each check: `passed`, `failures`, skipped, unavailable, unfinished and permitted
  (a failed check that its project permits), also with a result that merges. `failed` is the count
  of `failures`.

**The merge state.** `merge` is what the host says of the merge of an open request
(`cihost.merge_state`): `clean` (no conflict), `conflict`, or `unknown` (the host has not computed
it). A host runs no checks for a request that has a conflict, so a `none` of a request that had one
proves nothing. With `strict`, a `none` counts only with a state that is not `unknown`. With
`with_state` (the final request of an epic), this is the rule for each result that permits the merge.
Such an `unknown` is a failed read (`merge-unknown`), so a host that never says it ends in `unknown`.
A request that the host still calls `conflict` is no wait: the merge finds its conflict by Git. A
required check with no row still waits here. `conductend` then finds the conflict of a story with a
trial merge in Git, and it starts the conflict fix with no `design merge`.

The caller gives the limits (`Limits`, from `retry.ci_limits`): this module reads no config. After a
failed read, the next one comes `delay` later, else POLL_S later.

No text holds the error output of the tool. Only the lists of an `Outcome` hold names of checks.
Each name went through the `clean` of the caller (`retry.clean`: `retry` is above this module).

Layer: above `cihost` (one request, its checks and its rules), below `retry` and `cicommit`.
"""
import os
from typing import NamedTuple, Optional

from .cihost import CANCELLED, FAILED, NO_RUNNER, PASSED, QUEUED, RUNS, SKIPPED


def _test_seconds(name):
    """The seconds of a test override, or None: then the limit of the config counts."""
    value = os.environ.get(name)
    return None if value is None else float(value)


POLL_S = float(os.environ.get('AUTOPILOT_CI_POLL_S', 60))  # between two lookups; for tests only
ERROR_POLL_S = _test_seconds('AUTOPILOT_CI_POLL_S')  # wins over `Limits.delay`
NO_CHECKS_S = _test_seconds('AUTOPILOT_CI_NONE_S')  # wins over `Limits.no_checks`
MERGEABLE = ('passed', 'skipped', 'none', 'merged')  # after these the next step is the merge
# no check failed, and nothing permits the merge: only the user can change that
NO_PROOF = ('closed', 'unavailable', 'unfinished', 'skip-refused', 'unknown')
# the cause of `unknown`, and of a read with no result
OTHER_HEAD, NO_ANSWER, NO_MERGE_STATE = 'other-head', 'no-answer', 'merge-unknown'
NO_NETWORK = 'no-network'  # the network was off for `network_wait` (`cicommit`)
FAILED_READ = (NO_ANSWER, NO_MERGE_STATE)  # the causes that count as a failed read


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
    cause: str = ''  # OTHER_HEAD, NO_ANSWER or NO_MERGE_STATE
    passed: tuple = ()  # the host says that the check passed
    failures: tuple = ()  # the check failed, and its project does not permit that
    skipped: tuple = ()
    unavailable: tuple = ()  # no runner took the check, or it was cancelled
    unfinished: tuple = ()  # the check runs or waits, or a required name has no check
    permitted: tuple = ()  # the check failed, and its project permits that
    failed: int = 0  # the failed checks that no project permits
    total: int = 0


def group_of(check, spent):
    """The list of `Outcome` for a check. A check that ended with no runner has no result of its
    own, so it is never a failure."""
    if check.state == PASSED:
        return 'passed'
    if check.state == FAILED:
        return 'permitted' if check.permitted else 'failures'
    if check.state == SKIPPED:
        return 'skipped'
    lost = check.state in (CANCELLED, NO_RUNNER) or (check.state == QUEUED and check in spent)
    return 'unavailable' if lost else 'unfinished'


def judge(seen, rules, sha, age, limits, clean, spent=(), strict=False, with_state=False):
    """The Outcome of one read of the host for the commit sha, `age` seconds after the start of its
    wait.

    seen, rules: a `cihost.Read` and its `cihost.Rules`, None for a failed read. clean: makes the
    name of a check safe for a record. spent: the checks of seen that get no runner any more.
    strict: the request had a conflict, so no checks count only with a merge state that is known.
    with_state: each result that permits the merge needs a merge state that is known."""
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
        if (strict or with_state) and seen.merge == 'unknown':
            return Outcome('unknown' if late else None, NO_MERGE_STATE)
        return Outcome('none')
    lists = {key: [] for key in (
        'passed', 'failures', 'permitted', 'skipped', 'unavailable', 'unfinished')}
    lists['unfinished'] += [{'name': clean(name), 'required': True} for name in rules.missing]
    can_run = False  # a check that ended with no runner can get one more
    for check, required in zip(seen.checks, rules.required):
        group = group_of(check, spent)
        lists[group].append({'name': clean(check.name), 'required': required})
        can_run = can_run or (group == 'unavailable' and check not in spent)
    failed = len(lists['failures'])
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
    elif with_state and seen.merge == 'unknown':
        return Outcome(cause=NO_MERGE_STATE)
    else:
        result = 'skipped' if len(lists['skipped']) == len(seen.checks) else 'passed'
    return Outcome(result, failed=failed, total=len(seen.checks),
                   **{key: tuple(rows) for key, rows in lists.items()})


def after_read(entry, seen, rules, sha, now, limits, clean, spent=(), network=True,
               with_state=False):
    """The CI record `entry` of the commit sha after one read of the host at `now`. The fields of
    the Outcome, `polled`, `offline`, `errors`, `merge` and, after a read with an answer, `review`
    (an approval is missing) are new; `t` (the start of the wait), `strict` and each other field
    stay. A read of another head says nothing of this commit: its merge state is `unknown`, and
    `review` stays. For the parameters, see `judge`.

    network: False for a read that failed because the network was off: then only `polled` and
    `offline` are new."""
    if not network:
        return {**entry, 'polled': now, 'offline': True}
    out = judge(seen, rules, sha, now - entry['t'], limits, clean, spent,
                strict=bool(entry.get('strict')), with_state=with_state)
    errors = 0
    if out.cause in FAILED_READ:
        errors = (entry.get('errors') or 0) + 1
        if errors > limits.retries:
            out = out._replace(result='unknown')
    lists = {key: list(value) if isinstance(value, tuple) else value
             for key, value in out._asdict().items()}
    mine = seen is not None and out.cause != OTHER_HEAD
    review = {'review': seen.review} if mine else {}  # else what the host said of this commit stays
    return {**entry, **lists, **review, 'polled': now, 'offline': False, 'errors': errors,
            'merge': seen.merge if mine else 'unknown'}


def none_due(age, limits):
    """True when no checks is a result, `age` seconds after the start of the wait."""
    return age >= (limits.no_checks if NO_CHECKS_S is None else NO_CHECKS_S)


def next_poll(entry, limits):
    """The time of the next read of the CI record of a commit: POLL_S after the last one, and the
    first one POLL_S after its start, because the checks of a new push start late. While the record
    holds errors, the time between two reads is `limits.delay`."""
    last = entry.get('polled') or entry.get('t') or 0
    if not entry.get('errors'):
        return last + POLL_S
    return last + (limits.delay if ERROR_POLL_S is None else ERROR_POLL_S)


def poll_due(entry, now, limits):
    """True when the CI record of a commit needs a read: it has no result, and `next_poll` came."""
    return not entry.get('result') and now >= next_poll(entry, limits)

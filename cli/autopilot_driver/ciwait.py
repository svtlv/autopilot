"""The checks of the pull or merge request that a CI wait of the conductor waits for.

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

`merge` is what the host says of the merge of an open request (`merge_state`): `clean` (no
conflict), `conflict`, or `unknown` (the host has not computed it). A host runs no checks for a
request that has a conflict, so a `none` of a request that had one proves nothing. With `strict`,
`advance` takes `none` only with a merge state that is not `unknown`: an `unknown` counts as a
lookup with no answer, so a host that never answers ends in `unknown`, as for a failed lookup. A
request that the host still calls `conflict` is no wait: `design merge` finds its conflict by Git.

`head` is the commit that the host shows as the head of the request (when it says one): the final
pull request of an epic reads it, so the checks of an older commit never count.

No text holds the name of a check or the error output of the tool.

Layer: above `remotes`, below `conductci`.
"""
import json
import os
import re
import shutil
from typing import NamedTuple

from . import common
from .remotes import remote_host, view_argv


def _test_seconds(name):
    """The seconds of a test override, or None: then the limit of the config counts."""
    value = os.environ.get(name)
    return None if value is None else float(value)


POLL_S = float(os.environ.get('AUTOPILOT_CI_POLL_S', 60))  # between two lookups; for tests only
ERROR_POLL_S = _test_seconds('AUTOPILOT_CI_POLL_S')  # wins over `Limits.delay`
NO_CHECKS_S = _test_seconds('AUTOPILOT_CI_NONE_S')  # wins over `Limits.no_checks`
LOOKUP_TIMEOUT_S = 30  # `flow next` waits for the lookup
MERGEABLE = ('passed', 'none', 'merged')  # after these a story merge is the next step
FIELDS = 'state,statusCheckRollup,mergeable,mergeStateStatus,headRefOid'  # what gh puts in its JSON
UNKNOWN_GITLAB = ('checking', 'unchecked', 'preparing', 'cannot_be_merged_recheck')
# one request, with no user, password, query or fragment: it goes to the tool and the reports
URL_RE = re.compile(r'https?://[^\s/?#@]+(?:/[^\s/?#]+)+/(?:pull|-/merge_requests)/\d+/?')
GOOD = ('SUCCESS', 'NEUTRAL', 'SKIPPED')  # a GitHub conclusion or commit state that passed
PIPELINE = {'success': 'passed', 'skipped': 'passed', 'failed': 'failed', 'canceled': 'failed',
            'manual': 'manual'}  # every other GitLab pipeline status still runs


class Limits(NamedTuple):
    """The limits of one CI wait: `host_retries`, `host_retry_delay` and `no_checks_wait`."""
    retries: int  # the new lookups after a lookup with an error
    delay: float  # between two lookups after an error
    no_checks: float  # from the start of the wait until no checks is a result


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


def head_of(found, tool):
    """The commit that the host shows as the head of the request, or '' when it says none."""
    refs = found.get('diff_refs') if isinstance(found.get('diff_refs'), dict) else {}
    head = (found.get('sha') or refs.get('head_sha')) if tool == 'glab' else found.get('headRefOid')
    return head if isinstance(head, str) and re.fullmatch(r'[0-9a-fA-F]{7,64}', head) else ''


def merge_state(found, tool):
    """What the host says of the merge of an open request: `clean` (it merges with no conflict),
    `conflict` or `unknown` (the host has not computed it yet, or says nothing). found: the JSON
    of the lookup; tool: `gh` or `glab`. GitHub reads `mergeable` and `mergeStateStatus`
    (`DIRTY` is a conflict); GitLab reads `has_conflicts` and `detailed_merge_status`."""
    if tool == 'glab':
        flag = found.get('has_conflicts')
        detail = str(found.get('detailed_merge_status') or found.get('merge_status')
                     or '').lower()
        if flag is True or detail in ('conflict', 'cannot_be_merged'):
            return 'conflict'
        return 'unknown' if detail in UNKNOWN_GITLAB or (flag is None and not detail) else 'clean'
    mergeable = str(found.get('mergeable') or '').upper()
    status = str(found.get('mergeStateStatus') or '').upper()
    if mergeable == 'CONFLICTING' or status == 'DIRTY':
        return 'conflict'
    return 'clean' if mergeable == 'MERGEABLE' and status != 'UNKNOWN' else 'unknown'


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
    late = now - (record.get('t') or 0) >= (limits.no_checks if NO_CHECKS_S is None
                                            else NO_CHECKS_S)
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

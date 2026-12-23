"""Is the final pull request of an epic ready to merge? (Story 14, change c4.)

`read(url, folder, sha, record, limits)` makes at most one lookup of the request (`ciwait.look_up`:
the checks, the merge state and the head commit, in one call) and gives one verdict:

    ready      the request is open, the host says `clean` (no conflict), and the checks of the head
               `sha` passed or the repository has no checks the driver can read (`conductci.no_wait`:
               no request, no support for the host, no `gh` or `glab`), or the request is merged
    conflict   the host says that the request conflicts with the base
    failed     the checks of the head failed
    wait       not known yet; no failure and no question. `why`: `checks-run`, `merge-unknown`
               (the host has not computed the merge state), `older-commit` (a new head: the old
               checks and any `none` read before it do not count; or the host shows another
               commit) or `offline` (no network)
    user       only the user can act: `closed`, `manual` (a manual job) or `unknown` (the lookups
               failed `limits.retries` + 1 times in a row: a login problem, a missing right)

Note: the host runs no checks for a request that has a conflict, so a `none` proves nothing then.
A `none` counts as "no checks" only with the merge state `clean` (`ciwait.advance` with `strict`),
and only `limits.no_checks` after the start of the record. `ready` needs the state `clean` also for
a `passed`: a merge state that is still `unknown` is read again `limits.delay` later, and each such
lookup counts as one with no answer: after `limits.retries` new ones the verdict is `user`
(`unknown`). The caller gives the limits of the flow (`retry.ci_limits`): `read` gets no flow ID.

The record is the CI record of `conductci` ({url, t, checks, sha}); the caller keeps the `ci` of
the verdict (the whole wait: a conductor that starts again goes on with it). A record of another
request or another commit is dropped for a new one (`conductci.new`) and the verdict is `wait`: the
first lookup of a new head comes POLL_S later, as the checks of a push start late. The verdict
holds no name of a check and no output of the tool: `kind`, `why` fixed words, `detail` (the reason
of `conductci.no_wait`, with the URL of the request only) and `ci`.

Layer: it imports `ciwait`, `common`, `conductci` and `netwait`. Its caller is `conductend`.
"""
import os

from . import ciwait, common, conductci, netwait

READY, CONFLICT, FAILED, WAIT, USER = 'ready', 'conflict', 'failed', 'wait', 'user'
FINAL_USER = ('closed', 'manual', 'unknown')  # results that only the user can end
NEEDS_CLEAN = ('passed', 'none')  # results that count only with the merge state `clean`


def sync_due(synced, head, now):
    """True when the base is to go into the epic branch again: no sync is known, the branch has
    another head than the one that was synced (a fix was pushed), or POLL_S passed since the sync.
    synced: {head, t} of the last sync that ended with the base in the branch, or None."""
    synced = synced or {}
    return not head or synced.get('head') != head or now - (synced.get('t') or 0) >= ciwait.POLL_S


def verdict(kind, why, ci, detail=''):
    return {'kind': kind, 'why': why, 'ci': ci, 'detail': detail}


def current(record, url, sha):
    """True when the record belongs to this request and to the head sha (None: any head)."""
    return bool(record) and record.get('url') == url and not conductci.stale(record, sha)


def reopen(record):
    """The record with no result when its result needs the state `clean` and the state is not known
    (`unknown`): the next lookup decides. A `conflict` stays: it is the answer."""
    checks = record.get('checks') or {}
    if checks.get('result') in NEEDS_CLEAN and checks.get('merge') not in ('clean', 'conflict'):
        return {**record, 'checks': {**checks, 'result': None}}
    return record


def look(record, url, folder, sha, limits):
    """(record, why) after the lookup that is due: one call of the host. why: '' or the reason of a
    lookup with no answer and no error: `offline`, or `older-commit` (the host shows a head that is
    not sha: it lags, or the branch moved)."""
    seen = ciwait.look_up(url, folder if folder and os.path.isdir(folder) else None)
    network, why = seen is not None or netwait.online(url), ''
    if seen and sha and seen.get('head') and seen['head'] != sha:
        seen, network, why = None, False, 'older-commit'
    checks = ciwait.advance(record, seen, common.now(), limits, network, strict=True)
    if seen and seen.get('merge'):
        checks['merge'] = seen['merge']  # also while the checks run: a conflict needs no result
    if checks.get('result') in NEEDS_CLEAN and checks.get('merge') not in ('clean', 'conflict'):
        # `reopen` drops this result at the next pass, so the lookup counts as one with no answer:
        # a host that never computes the merge state ends at the user, as for a `none`
        checks['errors'] = ((record.get('checks') or {}).get('errors') or 0) + bool(network)
        if checks['errors'] > limits.retries:
            checks['result'] = 'unknown'
    return {**record, 'checks': checks}, why or ('offline' if seen is None and not network else '')


def judge(record, why=''):
    """The verdict of the checks that the record holds."""
    checks = record.get('checks') or {}
    result, merge = checks.get('result'), checks.get('merge')
    if result in FINAL_USER:
        return verdict(USER, result, record)
    if result == 'merged':
        return verdict(READY, 'merged', record)
    if merge == 'conflict':
        return verdict(CONFLICT, 'conflict', record)
    if result == 'failed':
        return verdict(FAILED, 'failed', record)
    if result in NEEDS_CLEAN:
        if merge == 'clean':
            return verdict(READY, 'passed' if result == 'passed' else 'no-checks', record)
        return verdict(WAIT, 'merge-unknown', record)
    return verdict(WAIT, why or 'checks-run', record)


def read(url, folder, sha, record, limits):
    """The verdict for the request at url, for the head sha of its branch. folder: the epic
    worktree, for the tool. record: the CI record of the last pass, or None. limits: the
    `ciwait.Limits` of the flow."""
    reason = conductci.no_wait(url, folder)
    if reason:  # the driver cannot read the checks: it knows of none, as for a story
        return verdict(READY, 'no-checks', record, reason)
    if not current(record, url, sha):
        return verdict(WAIT, 'older-commit', conductci.new(url, sha))
    record, why = reopen(record), ''
    if ciwait.poll_due(record, common.now(), limits):
        record, why = look(record, url, folder, sha, limits)
    return judge(record, why)

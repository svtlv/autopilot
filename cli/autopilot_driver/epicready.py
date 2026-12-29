"""Is the final pull request of an epic ready to merge? (Story 14, change c4.)

`read(flow, url, folder, sha, ci)` makes at most one read of the request (`cicommit.look`, with the
CI record of the head commit) and gives one verdict:

    ready      the request is open, the host says `clean` (no conflict), and the result of the head
               `sha` permits the merge, or the request is merged
    conflict   the host says that the request conflicts with the base
    failed     the checks of the head failed
    wait       not known yet; no failure and no question. `why`: `checks-run`, `merge-unknown`
               (the host has not computed the merge state), `older-commit` (a new head, or the host
               shows another commit) or `offline` (no network)
    user       only the user can act (`ciwait.NO_PROOF`): `closed`, `unavailable`, `unfinished`,
               `skip-refused` or `unknown`. `conductepic` writes the problem and asks

Note: a story, the check of a fix and this gate use one record for a commit. So `ci_wait` starts one
time for each head, and the runner tries count one time. A missing `gh` or `glab` is a failed read,
as for a story: it ends in `unknown`, never in `ready`.

A result that permits the merge needs the state `clean`. A state that is still `unknown` is a failed
read (`cicommit.reopen`). With a conflict, the host runs no checks, so `conflict` comes before each
result that a missing check gives.

The caller keeps the field `ci` of the verdict ({url, t, sha}). A field of another request or another
commit is dropped for a new one (`conductci.renew`), and the verdict is `wait`: the first read of a
new head comes POLL_S later, as the checks of a push start late. `t` says since when the gate waits:
a conflict or a result with no proof that was read before it does not count.

The verdict holds no output of the tool and no name of a check. `why` is a fixed word, and `entry` is
the CI record of the commit.

`prove` reads the request one more time before the end of the flow: it is `ready` only with a proof
(`prhost.proof`) of the request for the head of the epic branch.

`last_read` reads the conflict and the checks one more time before the end of the flow. It never uses
the stored result (`fresh` of `cicommit.look`). A read with no answer is `wait` with `no-answer`, and
the stored result is gone, so the next pass reads the host again.

Layer: it imports `cicommit`, `ciwait`, `conductci`, `epicstory`, `flowdone`, `prhost` and
`remotes`. `conductepic`, `conductepicend`, `conductepicask` and `mergedrequest` import it.
"""
from . import cicommit, ciwait, conductci, epicstory, flowdone, prhost
from .remotes import remote_host

READY, CONFLICT, FAILED, WAIT, USER = 'ready', 'conflict', 'failed', 'wait', 'user'
WHY = {'none': 'no-checks'}  # the word of a result that is not the result itself


def sync_due(synced, head, now):
    """True when the base is to go into the epic branch again: no sync is known, the branch has
    another head than the one that was synced (a fix was pushed), or POLL_S passed since the sync.
    synced: {head, t} of the last sync that ended with the base in the branch, or None."""
    synced = synced or {}
    return not head or synced.get('head') != head or now - (synced.get('t') or 0) >= ciwait.POLL_S


def current(ci, url, sha):
    """True when the field `ci` is of this request and of the head sha."""
    return bool(ci) and (ci.get('url'), ci.get('sha')) == (url, sha)


def judge(entry):
    """(kind, why) of the CI record of the head."""
    result, cause = entry['result'], entry['cause']
    if result == 'merged':
        return READY, result
    if result in ('closed', 'unknown'):
        return USER, result
    if result is None and entry['offline']:
        return WAIT, 'offline'
    if cause == ciwait.OTHER_HEAD:  # the merge state is of another commit too
        return WAIT, 'older-commit'
    if entry['merge'] == 'conflict':
        return CONFLICT, 'conflict'
    if result == 'failed':
        return FAILED, result
    if result in ciwait.NO_PROOF:
        return USER, result
    if result:
        return READY, WHY.get(result, result)
    return WAIT, cause if cause == ciwait.NO_MERGE_STATE else 'checks-run'


def prove(info, url, sha):
    """The proof of the final request at url for the head sha of the epic branch, before the end of
    the flow: (READY, the proof), (WAIT, why) for a failed read or an older head, or (USER, why) for
    a request that does not agree. info: flow.json."""
    wt, epic = epicstory.worktree_of(info), info.get('epic') or {}
    base = info.get('base_branch') or epic.get('base')
    found, why = prhost.proof(wt, remote_host(url, wt), url, base, sha,
                              flowdone.done_merges(info), epic.get('remote'))
    if found:
        return READY, found
    return (WAIT if prhost.temporary(why) else USER), why


def read(flow, url, folder, sha, ci):
    """The verdict {kind, why, ci, entry} for the request at url and the head sha of its branch.
    folder: the epic worktree, for the tool. ci: the field `ci` of the story `epic`, or None."""
    if not sha or not current(ci, url, sha):
        ci = conductci.renew(flow, epicstory.EPIC_ID, url, sha, strict=True) if sha else ci
        return {'kind': WAIT, 'why': 'older-commit', 'ci': ci, 'entry': None}
    entry = cicommit.look(flow, epicstory.EPIC_ID, url, sha, folder, strict=True, since=ci['t'],
                          with_state=True)
    kind, why = judge(entry)
    return {'kind': kind, 'why': why, 'ci': ci, 'entry': entry}


def last_read(flow, url, folder, sha, ci):
    """The verdict of `read` from one new read of the host, for a head that is `ready`. It counts no
    try and sends no request. No answer is (WAIT, `no-answer`) with no `entry`. ci: the field `ci` of
    the `ready` verdict."""
    entry = cicommit.look(flow, epicstory.EPIC_ID, url, sha, folder, strict=True, since=ci['t'],
                          with_state=True, fresh=True)
    kind, why = judge(entry) if entry else (WAIT, ciwait.NO_ANSWER)
    return {'kind': kind, 'why': why, 'ci': ci, 'entry': entry}

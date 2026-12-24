"""The CI wait of a story in the conductor (Story 12): the checks of its pull request.

`conductend` calls it for a story whose run is published. No worker and no model waits:

    no_wait ──► a reason: the story goes on with no CI wait (the caller logs the reason)
        │ None
        ▼
    begin: the record `ci` of the story, {url, t, checks}
        │
        ▼
    poll, once in each pass ──► None: no lookup is due, or the checks run
        │ the checks have a result
        ▼
    passed, none, merged        the merge can follow (`ciwait.MERGEABLE`)
    failed                      the checks need a fix
    manual, closed, unknown     the user must look
        │
        └─► reset: a new record for a new head of the branch, or for `Try again` ──► poll

Note: one call of `poll` makes at most one lookup, and `ciwait` says when the next one is due. So
a pass of the conductor never waits for the checks.

Rules:
- The record of the story holds the whole wait: the start (`t`), the last lookup, the errors in a
  row and the result. A conductor that starts again goes on with it.
- A result does not change again: `poll` gives it with no new lookup until `reset`.
- A failed lookup with no network is no error (`netwait.online`).
- The record holds no name of a check and no output of the tool (`ciwait`).
- The record holds the published commit (`sha`) at its start. `conductend` merges only that commit:
  a later publish goes back to a new wait (`recheck`).
- Only the checks of that commit count. When the host shows another head, the lookup is `pending`,
  and the record keeps that head (`other_head`): the host lags, or somebody pushed.
- A `passed` is kept in the stage progress (`tests`) only when the host showed the same commit. A
  later wait for the same commit and the same request takes it (`wait_for`); `reset` does not.
- A story with an active merge conflict (`flowdone.conflicted`, also after a requeue) reads its
  checks `strict`: a `none` counts only with a merge state that is not `unknown`, because the host
  runs no checks for a request with a conflict.

Layer: it imports `ciwait`, `common`, `conductrec`, `flowdone`, `netwait` and `retry`. Its
caller is `conductend`.
"""
import os

from . import ciwait, common, conductrec, flowdone, netwait, retry

NO_REQUEST = 'the story has no pull request'
NO_URL = 'the driver cannot read the URL of its pull request'


def no_wait(url, folder=None):
    """Why the story goes on with no CI wait, or None when the driver can read the checks of url:
    no request, no support for its host, or no `gh` or `glab`. The text goes to the flow log."""
    if not url:
        return NO_REQUEST
    if not ciwait.URL_RE.fullmatch(url):
        return NO_URL
    return ciwait.problem(url, folder)


def new(url, sha=None):
    """A new record `ci` for the request at url: the first lookup comes POLL_S from now. sha: the
    published commit that the checks belong to (the merge takes no other one)."""
    return {'url': url, 't': common.now(), 'checks': None, 'sha': sha}


def passed(story, url, sha):
    """True when the kept result of the story says that the checks of the commit sha passed in the
    request at url."""
    tests = story['progress'].get('tests') or {}
    return bool(url and sha) and tests == tests_of(url, sha)


def tests_of(url, sha):
    """The entry `tests` of the stage progress: the checks of the commit sha passed."""
    return {'sha': sha, 'pr': url, 'result': 'passed'}


def wait_for(story, url, sha):
    """A new record `ci` for the published commit sha. It has its result at once when the checks of
    this commit passed before in the same request."""
    record = new(url, sha)
    if passed(story, url, sha):
        record['checks'] = {'polled': common.now(), 'errors': 0, 'result': 'passed'}
    return record


def other_head(record):
    """The head of the request that the last lookup found in place of the commit of the record, or
    None."""
    checks = (record or {}).get('checks') or {}
    return checks.get('head') if not checks.get('result') else None


def stale(record, sha):
    """True when the record belongs to another published commit than sha (both are known): its
    result is of the old commit, so a failure in it needs no fix."""
    return bool(sha and (record or {}).get('sha') and record['sha'] != sha)


def checked(story, step):
    """True when the CI record of the story belongs to the published commit and request of its step.
    The stage `merge` comes only after the checks of the record passed, so these checks passed."""
    record, sha = story['ci'] or {}, step.get('published_sha')
    return bool(sha) and (record.get('sha'), record.get('url')) == (sha, step.get('pr'))


def merge_ci(step, story, on_host):
    """(found, ci): the CI record that `design merge` compares with the published commit. A story
    with an active conflict (`flowdone.conflicted`) and a published commit that is not the one that
    conflicted (a push or a new run repaired it) merges only after the checks of that commit passed
    (`checked`), with no checks to wait for (`no_wait`), or when the epic on the host has the commit
    (`on_host`, a call): then found is True, and ci is None. Else found is False, and the caller
    starts the checks again."""
    if not flowdone.conflicted(step):
        return True, story['ci']
    if checked(story, step):
        return True, story['ci']
    return bool(no_wait(step.get('pr'), step.get('worktree')) or on_host()), None


def start(flow, sid, url, sha=None):
    """Write a new record `ci`. The story record."""
    return conductrec.update_story(flow, sid, ci=new(url, sha))


def begin(flow, sid, url, sha=None):
    """Start the CI wait of story sid for the request at url, once: a record of the same URL stays
    as it is, also after a later publish (the merge compares its `sha`). sha: the published commit
    of a new record. The story record."""
    story = conductrec.story(conductrec.read(flow), sid)
    return story if (story['ci'] or {}).get('url') == url else start(flow, sid, url, sha)


def reset(flow, sid, sha=None):
    """Start the wait again for the same request: the result and the errors of the old head do not
    count. sha: the published commit now. A story with no record stays as it is. The story
    record."""
    story = conductrec.story(conductrec.read(flow), sid)
    return start(flow, sid, story['ci']['url'], sha) if story['ci'] else story


def poll(flow, sid, story, folder=None, strict=False):
    """The result of the checks, or None while they run; `begin` made the record of the story.

    folder: the worktree of the story, for the tool. A lookup that is due runs first, and its
    `checks` go to the record. strict: the story had a merge conflict. The host runs no checks
    for a request with a conflict, so a `none` counts only when the same lookup shows a merge
    state that is not `unknown` (`ciwait.advance`). Checks of another head than the commit of the
    record are `pending` (`other_head`)."""
    record = story['ci']
    if (record.get('checks') or {}).get('result'):
        return record['checks']['result']  # no read of the config for a wait that ended
    limits = retry.ci_limits(flow)
    if ciwait.poll_due(record, common.now(), limits):
        url = record['url']
        seen = ciwait.look_up(url, folder if folder and os.path.isdir(folder) else None)
        network = seen is not None or netwait.online(url)
        head, sha, fields = (seen or {}).get('head'), record.get('sha'), {}
        if head and sha and head != sha:
            seen = {'result': 'pending'}
        checks = ciwait.advance(record, seen, common.now(), limits, network, strict)
        if head and sha and head != sha:
            checks['head'] = head
        elif head and head == sha and checks['result'] == 'passed':
            fields['progress'] = conductrec.stage_progress(story, tests=tests_of(url, sha))
        record = conductrec.update_story(flow, sid, ci={**record, 'checks': checks},
                                         **fields)['ci']
    return (record.get('checks') or {}).get('result')

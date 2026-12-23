"""The CI wait of a story in the conductor (Story 12): the checks of its published commit.

`conductend` calls it for a story whose run is published. No worker and no model waits:

    new: the field `ci` of the story, {url, sha, t}
        │
        ▼
    poll, once in each pass ──► the CI record of the commit (`cicommit.look`), result None: wait
        │ the commit has a result
        ▼
    passed, skipped, none, merged       the merge can follow (`ciwait.MERGEABLE`)
    failed                              the checks need a fix
    each other result                   no proof: `conductend` blocks the story
        │
        ▼ no other work is left
    last_read: one more read of the same commit, for a story with no proof

Note: one call of `poll` makes at most one read of the host, and `ciwait` says when the next one is
due. So a pass of the conductor never waits for the checks.

Rules:
- The CI record of the commit (`commits[sha]` of `conductor.json`) holds the whole wait: its start,
  the errors, the runner tries and the result. A conductor that starts again goes on with it.
- The field `ci` of the story says which commit and request the story waits for, and since when
  (`t`). `begin`, `renew` and `reset` write a new one. A failure that was read before `t` does not
  count: a fix can change the checks of the same commit. The end `ci_wait` never starts again.
- No request, a URL that nobody can read, a host with no support and a missing `gh` or `glab` are
  failed reads. They end in `unknown`, which permits no merge.
- `merge_ci` gives the proof of a merge: the record of the published commit and its request. A later
  publish has another commit, so it needs its own wait.
- A story that had a merge conflict reads its checks `strict`: a `none` counts only with a merge
  state that is not `unknown`, because the host runs no checks for a request with a conflict.
- Only `Try again` of the owner starts the wait of a commit again (`reset`).

`no_wait` is for `epicready` only: the gate of the final request has its own record in the field `ci`
of the story `epic`, {url, t, sha, checks}.

Layer: it imports `cicommit`, `ciwait`, `common`, `conductrec` and `flows`. Its callers are
`conductend`, `conductepic` and `epicready`.
"""
from . import cicommit, ciwait, common, conductrec, flows

NO_REQUEST = 'the story has no pull request'
NO_URL = 'the driver cannot read the URL of its pull request'


def no_wait(url, folder=None):
    """Why the driver cannot read the checks of url, or None: no request, no support for its host, or
    no `gh` or `glab`. The text goes to the flow log."""
    if not url:
        return NO_REQUEST
    if not ciwait.URL_RE.fullmatch(url):
        return NO_URL
    return ciwait.problem(url, folder)


def new(url, sha=None):
    """A new field `ci` for the request at url. sha: the published commit that the checks belong to
    (the merge takes no other one)."""
    return {'url': url, 't': common.now(), 'checks': None, 'sha': sha}


def renew(flow, sid, url, sha, strict=False):
    """`new` for a story that waits for its published commit again. The caller replaces the old field
    with it. So the commit gets its record first: with none, it takes the start of its wait from the
    old field (an older driver, `cicommit.started`)."""
    cicommit.load(flow, sid, url, sha, strict)
    return new(url, sha)


def stale(record, sha):
    """True when the record belongs to another published commit than sha (both are known): its
    result is of the old commit, so a failure in it needs no fix."""
    return bool(sha and (record or {}).get('sha') and record['sha'] != sha)


def merge_ci(flow, step):
    """The CI record of the published commit when it permits the merge of the story, else None. The
    driver read the checks of this commit for this request."""
    entry = conductrec.commit(conductrec.read(flow), step.get('published_sha'))
    proof = entry and entry['url'] == step.get('pr') and entry['result'] in ciwait.MERGEABLE
    return entry if proof else None


def start(flow, sid, url, sha=None):
    """Write a new field `ci`. The story record."""
    return conductrec.update_story(flow, sid, ci=new(url, sha))


def begin(flow, sid, url, sha=None):
    """Start the CI wait of story sid for the request at url, once: a field of the same URL stays
    as it is, also after a later publish (the merge compares the commit). sha: the published commit
    of a new field. The story record."""
    story = conductrec.story(conductrec.read(flow), sid)
    same = story['ci'] and story['ci'].get('url') == url
    return story if same else start(flow, sid, url, sha)


def reset(flow, sid, sha=None, owner=True):
    """`Try again`: read the checks of the same request again. sha: the published commit now. owner:
    the user gave this answer, so the wait of the commit and its runner tries start again. The
    answer of a timer keeps them. A story with no field `ci` stays as it is. The story record."""
    story = conductrec.story(conductrec.read(flow), sid)
    if not story['ci']:
        return story
    url = story['ci']['url']
    if owner and sha:  # first: a kill after it repeats the reset
        cicommit.reset(flow, sid, url, sha)
    return start(flow, sid, url, sha)


def poll(flow, sid, story, step, strict=False):
    """The CI record of the commit that the story waits for, after at most one read of the host. Its
    `result` is None while the wait goes on. step: the story in flow.json. strict: the story had a
    merge conflict."""
    ci = story['ci']
    sha = ci.get('sha') or step.get('published_sha')  # an older driver saved no commit
    return cicommit.look(flow, sid, ci['url'], sha, step.get('worktree'), strict, since=ci['t'])


def last_read(flow, sid, step):
    """The CI record of the commit of a story with no proof, after its last look: one forced read. The
    mark `last_look` of the step says that it is done. None: the look has no result yet, because the
    network is off, or because the checks run again inside `ci_wait`. Then the caller comes again."""
    sha = step['no_proof']
    entry = conductrec.commit(conductrec.read(flow), sha)
    if entry and step.get('last_look'):
        return entry
    # a wait that goes on again has its own time for the next read
    force = not entry or bool(entry['result']) or not entry['polled']
    entry = cicommit.look(flow, sid, step.get('pr'), sha, step.get('worktree'), force=force)
    common.crash_point('last-look.read')
    if entry['offline'] or not entry['result']:
        return None
    flows.record_step(flow, sid, last_look=True, unless=lambda now: now.get('no_proof') != sha)
    common.crash_point('last-look.marked')
    return entry

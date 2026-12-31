"""The CI record of one commit, and the runner tries of its jobs.

The CI wait of a story, the check of a fix and the gate of the final request read the checks of a
commit through one record: `commits[sha]` of `conductor.json` (`conductrec.COMMIT_DEFAULTS`).

    look ─► is a read due? ─► read the host ─► runner tries ─► result of the commit ─► save
              │ no             (cihost)        (this module)   (ciwait.after_read)
              └─► the record as it is

Note: one call of `look` waits for nothing. It reads the request one time, and it reads the jobs
again only directly before a cancel.

**The record.** The time `ci_wait` starts one time for a commit (`t`). A restart of the conductor, a
new story record, a new request for the same commit and a forced read keep it. Only `reset` (`Try
again` of the owner) starts it again. A result does not change until `reset` or a forced read. One
exception: a result that permits no merge is read again when its caller waits since a later time
(`since`). A fix can change the checks with no new commit, as when a job runs again.

The final request of an epic also needs the merge state of the host (`with_state`). A result that
permits its merge is not final while this state is not `clean` or `conflict` (`reopen`). Each such
read counts as a failed read, so a host that never says the state ends in `unknown`.

**A fresh read** (`fresh`) is the last look at the final request before the end of the flow. It is a
forced read that never uses the stored result:

    fresh read ─┬─ an answer ──► its result is saved, also None while checks run
                └─ no answer ──► the stored result goes, the counters stay, `look` gives None

Note: no answer is a lost network, a failed read or another head. The read counts no failure. So the
next normal reads count them, and a host that never answers ends in `unknown`.

**The runner tries.** A try is: a job gets a runner. The step `runner` of `retry` counts it. The
subject is the story, the cause is the commit with a hash of the run and the job name, and the id is
the number of the try. The number grows only when the driver asks the host to start the job again.

| The host shows | What the driver does |
|---|---|
| A job in the queue for `runner_wait` | It cancels the job. In the last try it leaves the job in the queue: a runner can still come |
| A job that ended with no runner, or cancelled | It counts the failed try one time, then starts the job again after `runner_retry_delay` |
| No try left, or a refused request | The check is `unavailable` (`spent` of `ciwait.judge`), with a problem record |
| The check passed later | The problem is `solved` |

GitHub cancels a whole run only. So the driver cancels a run only when each open job of it waits for
a runner that long. It starts one job of a run in each read, after the run ended. GitLab cancels and
starts one job alone. No request goes out in these cases: a check failed (a fix makes a new commit),
`ci_wait` ended, a forced read. A check with no job of the host gets no try.

**A merged request** permits the merge of a commit only with proof that its merged head is that
commit or contains it (`of_merged`). A head that surely lacks it reads as `closed`. No head, or a
head that Git cannot compare after a fetch, is a failed read. So no unchecked commit is merged.

**A kill.** Before each request, the record gets an intent: {op, job, try, shown, refused}. `shown`
is what the host showed then: the attempt of the GitHub run, or the id of the GitLab job.

    save the intent ─► count the try ─► send the request ─► save the answer
                    ▲                                    ▲
             cicommit.intent                     cicommit.requested

Note: these are the two crash points. The next read of the host decides. When the host shows the
effect, the intent goes away with no request. Else the same request goes out with the same try number.
A refused request counts only when that read shows no effect.

**The history of a job.** The record of a job keeps what the report needs: its cleaned name, how it
ended last (`result`) and the time of each try (`tries`). `retry.json` loses the tries at a reset,
so the record holds its own copy. A reset moves the copy to `earlier`.

Layer: above `cihost`, `ciwait`, `conductrec`, `flows`, `netwait`, `prhost` and `retry`; below
`conductci`, `decidecheck` and `epicready`.
"""
import hashlib
import os

from . import cihost, ciwait, common, conductrec, flows, netwait, prhost, retry
from .cihost import CANCELLED, FAILED, NO_RUNNER, OPEN, PASSED, QUEUED
from .remotes import git_remote, remote_host

STEP = 'runner'  # the step of the retry rule, and the class of its problem
LOST = (NO_RUNNER, CANCELLED)  # the job ended with no result of its own
CANCEL, RETRY = 'cancel', 'retry'  # the operations of an intent
# the runner tries of one job
JOB = {'try': 1,         # the number of its try
       'queued': None,   # [job id, time]: since when the driver sees this job in the queue
       'counted': None,  # the ended job whose failure was counted last (`Runners.ended`)
       'intent': None,   # the open request
       'refused': False,  # the host refused a request for good
       'done': False,    # a runner took the job, and it passed or failed
       'name': None,     # the cleaned name of the job
       'result': None,   # `passed` or `failed`: how the job ended; None while it waits for a runner
       'tries': [],      # the time of each try of this wait. Assign a new list: `dict(JOB)` shares it
       'earlier': []}    # the time of each try of the waits before a reset


def look(flow, sid, url, sha, folder=None, strict=False, force=False, since=None,
         with_state=False, fresh=False):
    """The CI record of the published commit sha of the story sid, after at most one read of its
    request at url.

    folder: the worktree of the story, for the tool. strict: the request had a conflict
    (`ciwait.judge`); the record keeps it. force: read now, also after a final result; it counts no
    try and sends no request. A forced read with no answer keeps the stored result, and one that finds
    another head keeps a result that permits no merge. since: a stored result that permits no merge
    counts only when it was read after this time. with_state: a result
    that permits the merge needs the merge state of the host too (`reopen`). fresh: a forced read
    that never uses the stored result: None when it got no answer, and then the record has no result
    ("A fresh read"). The field `offline` of the record says that this read found no network
    (`lost_network`). A URL that is no request is a failed read."""
    entry = load(flow, sid, url, sha, strict)
    old = (entry['polled'] or 0) < (since or 0)
    if old:
        entry['lost'] = None  # a new wait gives a lost network its own start
    # the next read that is due decides, and it saves the record
    if old and entry['result'] not in (None, *ciwait.MERGEABLE):
        entry['result'] = None
    if fresh:
        entry, force = no_result(entry), True
    elif with_state:
        entry = reopen(entry, old)
    if entry['result'] and not force:
        return entry  # no read of the config for a wait that ended
    limits, now = retry.ci_limits(flow), common.now()
    if not force and not ciwait.poll_due(entry, now, limits):
        return entry
    folder = folder if folder and os.path.isdir(folder) else None
    seen = cihost.read(url, folder)
    if seen is not None and seen.state == 'merged':
        seen = of_merged(flow, seen, url, sha, folder)
    mine = seen is not None and seen.state == 'open' and seen.head == sha
    rules = cihost.rules(url, seen, folder) if mine else None
    answered = rules is not None if mine else seen is not None
    spent = ()
    if rules is not None:
        runners = Runners(flow, sid, url, sha, folder, entry, now)
        spent = runners.follow(seen.checks, now - entry['t'] >= limits.wait, force)
    readable = cihost.URL_RE.fullmatch(url or '')  # with no URL, the network has no part in it
    found = ciwait.after_read(entry, seen, rules, sha, now, limits, retry.clean, spent,
                              network=answered or not readable or netwait.online(url),
                              with_state=with_state)
    says_nothing = found['cause'] in ciwait.FAILED_READ or (
        found['cause'] == ciwait.OTHER_HEAD and entry['result'] not in ciwait.MERGEABLE)
    if force and entry['result'] and says_nothing:
        found = {**entry, **{key: found[key] for key in ('polled', 'offline', 'errors')}}
    found = lost_network(flow, entry, found, now) if found['offline'] else {**found, 'lost': None}
    silent = fresh and (found['offline'] or found['cause'] in (*ciwait.FAILED_READ, ciwait.OTHER_HEAD))
    if silent:  # no try of the host: only the next normal reads count and end the wait
        found.update(result=None, errors=entry['errors'])
    waits = not (found['result'] or found['offline']) and found['cause'] in ciwait.FAILED_READ
    found['next'] = ciwait.next_poll(found, limits) if waits else None
    saved = conductrec.update_commit(flow, sha, found)
    if waits:  # a host retry has no entry in the retry rule, so its note is here
        retry.note_next(flow, 'host', sid, sha, found['next'])
    return None if silent else saved


def no_result(entry):
    """The record with nothing of the last answer: no result, no cause, no names of checks and no
    merge state. The start, the failed reads, the lost network and the runner tries stay."""
    return {**entry, **{key: conductrec.COMMIT_DEFAULTS[key]
                        for key in (*ciwait.Outcome._fields, 'merge')}}


def of_merged(flow, seen, url, sha, folder):
    """The read `seen` of a merged request for the commit sha: `merged` only with proof that the
    merged head is sha or contains it, and `closed` when it surely lacks sha. None, a failed read:
    the host shows no head, or Git cannot compare it, also after a fetch. folder: where Git runs,
    else the repository of the flow."""
    if sha and seen.head == sha:
        return seen
    info = flows.load_flow(flow) or {}
    folder = folder or info.get('repo')
    if not (sha and seen.head and folder and os.path.isdir(folder)):
        return None
    has = prhost.ancestry(folder, seen.head, sha)
    if has is None:  # the host can keep a head that no branch has any more
        remote = git_remote(folder, (info.get('epic') or {}).get('remote'))[0]
        try:
            if remote:
                prhost.fetch_head(folder, remote_host(url, folder), remote,
                                  {'url': url, 'head': seen.head})
                has = prhost.ancestry(folder, seen.head, sha)
        except prhost.PrLookupError:
            return None
    if has is None:
        return None
    return seen if has else cihost.Read('closed')


def lost_network(flow, entry, found, now):
    """The record `found` of a read with no network; `entry` is the record before it. `lost` keeps
    the start of the loss. `network_wait` after it, the cause is `no-network`, and a commit with no
    result gets `unknown`: only the user can go on then. A time of more than `retry.GAP_S` between
    two reads is sleep, so it does not count."""
    lost = entry.get('lost')
    if lost is None:
        lost = now
    elif now - entry['polled'] > retry.GAP_S:
        lost += now - entry['polled']
    found = {**found, 'lost': lost}
    if now - lost >= retry.limit('network', 'wait', flow):
        found.update(result=found['result'] or 'unknown', cause=ciwait.NO_NETWORK)
    return found


def reopen(entry, old):
    """The record for a caller that needs the merge state of the host. old: the last read is older than
    the wait of the caller, so its `conflict` does not count: a fix can end a conflict with no new
    commit. A result that permits the merge with a state that is not known counts as a failed read."""
    if old and entry['merge'] == 'conflict':
        return {**entry, 'result': None, 'merge': 'unknown'}
    if entry['result'] in ciwait.MERGEABLE and entry['result'] != 'merged' \
            and entry['merge'] == 'unknown':
        return {**entry, 'result': None, 'cause': ciwait.NO_MERGE_STATE,
                'errors': entry['errors'] + 1}
    return entry


def load(flow, sid, url, sha, strict):
    """The record of the commit for the request at url. A new one takes the start of an older `ci`
    record of the story. Another request has other rules, so it keeps only the start and the
    tries."""
    rec = conductrec.read(flow)
    entry = conductrec.commit(rec, sha)
    if entry and entry['url'] == url and (entry['strict'] or not strict):
        return entry
    if entry is None:
        entry = {'url': url, 't': started(rec, sid, url, sha)}
    elif entry['url'] != url:
        entry = {'url': url, **{key: entry[key] for key in ('t', 'strict', 'jobs')}}
    entry['strict'] = bool(strict or entry.get('strict'))
    return conductrec.update_commit(flow, sha, entry)


def started(rec, sid, url, sha):
    """The start of the wait of a commit with no record: the `t` of the `ci` record of the story, when
    a driver with no commit records began it for this commit and request, else now. A `ci` record
    with no `sha` is of the published commit. Its result is no proof, so it does not count."""
    old = conductrec.story(rec, sid)['ci'] or {}
    same = old.get('url') == url and (old.get('sha') or sha) == sha
    return (old.get('t') if same else None) or common.now()


def reset(flow, sid, url, sha):
    """`Try again` of the owner: the wait of the commit and its runner tries start again. A job keeps
    its place in the record, so its problem can still be solved. Returns the new record."""
    old = conductrec.commit(conductrec.read(flow), sha) or {'strict': False, 'jobs': {}}
    for key, job in old['jobs'].items():
        # the retry rule is the source: copy its times before the tries go away
        job['tries'] = retry.check(flow, STEP, sid, f'{sha}:{key}')['tries'] or job.get('tries', [])
        for number in range(1, job['try'] + 1):
            retry.forget(flow, STEP, sid, f'{sha}:{key}', str(number))
    return conductrec.update_commit(flow, sha, new_record(url, old))


def new_record(url, old):
    """The CI record of a reset, from the record `old` of the commit: the wait of the request at url
    starts now, and each job of old keeps its place with new tries. It also keeps its name, its
    result and the times of its earlier tries. It writes nothing."""
    jobs = {key: {**JOB, 'name': job.get('name'), 'result': job.get('result'),
                  'earlier': [*job.get('earlier', []), *job.get('tries', [])]}
            for key, job in old['jobs'].items()}
    return {'url': url, 't': common.now(), 'strict': old['strict'], 'jobs': jobs}


def key_of(check):
    """The key of the tries of a job. A new start gives the job a new id, so the id is not in it. Two
    jobs of one run with the same name share their tries."""
    return hashlib.sha256(f'{check.run}\n{check.name}'.encode()).hexdigest()[:16]


class Runners:
    """The runner tries of the jobs of one commit, for one read of its checks."""

    def __init__(self, flow, sid, url, sha, folder, entry, now):
        self.flow, self.sid, self.url, self.sha = flow, sid, url, sha
        self.folder, self.entry, self.now = folder, entry, now
        self.github = cihost.host_of(url, folder).tool == 'gh'
        self.wait = retry.limit(STEP, 'wait', flow)
        self.views = {}  # check: the `retry` view of its job; only a check in the queue or lost

    def follow(self, checks, late, force):
        """The checks that get no runner any more. It counts the tries, sends the requests that are
        due and writes the problem records. late: `ci_wait` ended."""
        with_job = [check for check in checks if check.job]
        for check in with_job:
            if check.state in (QUEUED, *LOST):
                self.views[check] = retry.check(*self.where(check)) if force else self.count(check)
            else:
                self.took_runner(check)
        failed = any(check.state == FAILED and not check.permitted for check in checks)
        if not (force or late or failed):
            groups = {}
            for check in with_job:
                groups.setdefault(self.place(check), []).append(check)
            for group in groups.values():
                self.ask(group)
        for check, view in self.views.items():
            if self.job(check):  # a forced read makes no record
                self.job(check)['tries'] = view['tries']
        spent = {check for check, view in self.views.items() if view['state'] == 'spent'}
        for check in () if force else spent:
            self.problem(check)
        return spent

    # one job --------------------------------------------------------------------------------------

    def job(self, check):
        """The tries of the job of check in the record, None for a job that never waited."""
        return self.entry['jobs'].get(key_of(check))

    def where(self, check):
        """The entry of the job in the retry rule."""
        return self.flow, STEP, self.sid, f'{self.sha}:{key_of(check)}'

    def place(self, check):
        """What one request is about: a run of GitHub, or a job of GitLab."""
        return check.run if self.github else check.job

    def shown(self, check):
        """The number that grows when the host starts the job again."""
        return check.attempt if self.github else int(check.job)

    def ended(self, check):
        """The identity of an ended job. GitHub copies an ended job into the next attempt of its run
        with a new id, and the copy keeps the two times."""
        return [check.started, check.ended] if self.github else [check.job]

    def count(self, check):
        """The view of the try of a job that is in the queue or lost, after the failure of the try is
        counted one time."""
        job = self.entry['jobs'].setdefault(key_of(check), dict(JOB))
        job.update(name=retry.clean(check.name), result=None)
        where, number = self.where(check), str(job['try'])
        queued = check.state == QUEUED
        new_place = queued and (job['queued'] or [None])[0] != check.job
        if new_place or job['done']:  # the host or a person started the job: its try is open again
            retry.forget(*where, number)
            job.update(refused=False, done=False)
        if new_place:
            job['queued'] = [check.job, self.now]
        view = retry.start(*where, number)
        if queued:
            last = view['used'] > view['retries']
            return retry.failed(*where, number) if last and self.waited(check) else view
        if job['counted'] != self.ended(check):
            job['counted'] = self.ended(check)
            return retry.failed(*where, number)
        if view['over'] and not job['intent']:  # the host took the request, but it started nothing
            return retry.failed(*where, number)
        return view

    def waited(self, check):
        """True when the job is in the queue for `runner_wait`, as the driver saw it."""
        job = self.job(check)
        return bool(job and check.state == QUEUED and job['queued']
                    and job['queued'][0] == check.job
                    and self.now - job['queued'][1] >= self.wait)

    def took_runner(self, check):
        """The job needs no try now. The record keeps how it ended. When it passed, its problem is
        solved."""
        job = self.job(check)
        if not job or check.state not in (PASSED, FAILED):
            return
        job.update(name=retry.clean(check.name), result=check.state)
        if job['done']:
            return
        view = retry.succeed(*self.where(check))
        if check.state == PASSED:
            retry.solved(self.flow, ':'.join((STEP, *self.where(check)[2:])),
                         'the CI job passed')
        job.update(intent=None, done=True, tries=view['tries'])

    def problem(self, check):
        what = 'the host refused a request for a CI job with no runner' if self.job(check)['refused'] \
            else 'a CI job got no runner, or it was cancelled'
        retry.problem(self.flow, STEP, *self.where(check)[2:], what, names=[check.name],
                      tries=self.views[check]['tries'], skipped='this CI job',
                      action=f'make a runner available and start the job again: {self.url}')

    # the requests ---------------------------------------------------------------------------------

    def ask(self, group):
        """At most one request for the jobs of one place."""
        for check in group:
            if (self.job(check) or JOB)['intent'] and not self.settle(check, group):
                return
        if any(check.state in OPEN for check in group):
            first = next((check for check in group if check.state == QUEUED
                          and self.views[check]['state'] != 'spent'), None)
            if first and self.may_cancel(group):
                self.send(CANCEL, first, self.job(first)['try'])
            return
        first = next((check for check in group
                      if check in self.views and self.views[check]['state'] == 'ready'), None)
        if first:
            self.send(RETRY, first, self.job(first)['try'] + 1)

    def settle(self, check, group):
        """End the open intent of a job, or send its request again. True: the intent ended."""
        job = self.job(check)
        intent = job['intent']
        if intent['op'] == CANCEL:
            effect = check.state != QUEUED or check.job != intent['job']
            possible = self.may_cancel(group)
        else:
            effect = check.state not in LOST or self.shown(check) > intent['shown']
            possible = True
        if not effect and not intent['refused'] and possible:
            self.send(intent['op'], check, intent['try'])
            return False
        job['intent'] = None
        if not effect and intent['refused']:
            job['refused'] = True
            self.views[check] = retry.fatal(*self.where(check), str(intent['try']))
        return True

    def may_cancel(self, group):
        """True when each open job of the group waits for a runner for `runner_wait`. A cancel then
        stops no job that runs."""
        return all(self.waited(check) for check in group if check.state in OPEN)

    def still_waits(self, check):
        """True when a new read of the host shows the same: `may_cancel`, and the job in the queue."""
        seen = cihost.read(self.url, self.folder)
        if seen is None or seen.head != self.sha:
            return False
        group = [item for item in seen.checks if item.job and self.place(item) == self.place(check)]
        return self.may_cancel(group) and any(
            (item.job, item.state) == (check.job, QUEUED) for item in group)

    def send(self, op, check, number):
        """Send one request for the job of check, in the order that a kill needs."""
        if op == CANCEL and not self.still_waits(check):
            return  # the next read decides; an intent that is open stays open
        job = self.job(check)
        job.update({'try': number, 'intent': {'op': op, 'job': check.job, 'try': number,
                                              'shown': self.shown(check), 'refused': False}})
        conductrec.update_commit(self.flow, self.sha, self.entry)
        common.crash_point('cicommit.intent')
        self.views[check] = retry.start(*self.where(check), str(number))
        request = cihost.cancel if op == CANCEL else cihost.retry
        answer = request(self.url, check, self.folder)
        common.crash_point('cicommit.requested')
        job['intent']['refused'] = answer == cihost.REFUSED  # `look` saves it with the result

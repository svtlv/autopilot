"""The pull and merge requests on the host (gh or glab): look up, open, change the draft state and
the text, and the record of each request in `flow.json`.

`remember` keeps the identity of a request in `requests[<branch>]` of flow.json. `find` reads
this record before anybody opens a request, so a closed or merged request is not opened again.
`newer_merged` finds a request that the owner merged after the recorded one (`mergedrequest`).
`final_request` is the one guarded create of the final request of a flow: a create that a kill
left at work ends before anybody looks the request up again.
`proof` says from one read if a request proves the end of a flow: only then the flow is done.
`merged_request` reads the recorded request of merged work: its head commit is a merge proof of the
clean-up (`mergeproof`).
`temporary` says which error of the host or of Git can end with time.
"""
import contextlib
from datetime import datetime
import json
import math
import re
import shutil
from urllib.parse import quote, urlsplit

from . import cihost, common, journal, remotes
from .flows import FlowError, edit_flow, load_flow
from .ini import scrub
from .remotes import fetch_ref, remote_host, repo_args, repo_url, safe_url, view_argv

FINAL_KIND = 'final-request'  # the journal of the guarded create (`final_request`)
TOOLS = {'github': 'gh', 'gitlab': 'glab'}
# the fixed start of the error of a failed read of `find`: `temporary` is true for it
LOOKUP_FAILED = 'cannot read the requests of the branch'
NO_PROOF = 'no proof of the final pull request'  # the start of the text of a wrong `proof`
NO_ANSWER = 'no answer to the create of the pull request'  # a lost or late one: it can still open
NO_RESULT = 'the create command gave no result'  # a signal, or no URL and no error text
NO_ANSWER_RE = re.compile(
    r'context deadline exceeded|Client\.Timeout|i/o timeout|\bEOF\b|connection reset|broken pipe|'
    r'(?:read|write) tcp |http2: |stream error: |end of JSON input|'  # Go: after the call went out
    + re.escape(common.TIMED_OUT) + '|' + re.escape(NO_RESULT), re.IGNORECASE)
TEMPORARY_RE = re.compile(
    r'\bHTTP(?:/[\d.]+)? 5\d\d\b|returned error: 5\d\d\b'
    r'|Something went wrong while executing your query|Bad Gateway|Service Unavailable'
    rf'|Gateway Timeout|Internal Server Error|{LOOKUP_FAILED}|{NO_ANSWER}', re.IGNORECASE)
# the error of a host with no draft requests (gh), and of an old gh or glab with no such option
NO_DRAFTS = ('Draft pull requests are not supported', 'unknown flag: --draft',
             'unknown flag: --undo')
# the step of the owner for a closed final request: a publish by hand opens no new one
REOPEN = 'open the pull request again on the host'
# the state words of gh and glab; a `locked` merge request is one that GitLab merges now
STATES = {'open': 'open', 'opened': 'open', 'locked': 'open', 'merged': 'merged',
          'closed': 'closed'}
GH_FIELDS = 'url,state,baseRefName,isDraft,headRefOid'
STAMP_RE = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)')


class BaseMismatch(ValueError):
    """An open pull request of the head branch goes into another base than the recorded one."""


class PrLookupError(RuntimeError):
    """The lookup of a pull or merge request failed: whether one exists is not known."""


def temporary(text):
    """True for an error of the host or of Git that can end with time (a server error)."""
    return bool(TEMPORARY_RE.search(text or ''))


def error_line(text, most=None):
    """The line of an output that says why, with no secret: the first temporary one, else the last
    line. A line longer than most keeps its start and its end: Git puts the status of the server
    at the end, and `temporary` must still find it."""
    lines = [line.strip() for line in (text or '').splitlines() if line.strip()]
    line = scrub(next((line for line in lines if temporary(line)), lines[-1] if lines else '?'))
    if most and len(line) > most:
        half = (most - 3) // 2
        line = f'{line[:half]}...{line[-half:]}'
    return line


def no_drafts(text):
    """True for the error of a host or a tool that has no draft requests."""
    return any(mark in (text or '') for mark in NO_DRAFTS)


def refusal(text):
    """The line of a failed command that says why, with no secret. The line about drafts comes first:
    the usage text of an old tool can follow it."""
    said = next((line for line in (text or '').splitlines() if no_drafts(line)), None)
    return (scrub(said or '') or error_line(text))[:300]


def open_pr_of(folder, host, branch, url):
    """The open pull or merge request of branch: {'url', 'base', 'draft'}, or None when the
    lookup worked and found none. PrLookupError when the lookup failed: then it is not known
    whether one exists, so no new request may be opened.

    Both hosts list the open requests of the head branch (GitLab: `mr view BRANCH` also matches
    closed and merged requests). A request from a fork with the same branch name does not count.
    """
    if host == 'github':
        argv = ['gh', 'pr', 'list', '--head', branch, '--state', 'open', '--json',
                'url,state,baseRefName,isDraft,isCrossRepository']
    else:
        argv = ['glab', 'mr', 'list', '--source-branch', branch, '--output', 'json']
    argv += repo_args(url, folder)
    # a notice of the tool on stderr must not break the JSON
    code, view = common.run_quiet(argv, cwd=folder, timeout=60, stderr=False)
    try:
        found = json.loads(view) if code == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, list):
        said = scrub(((view or '').splitlines() or ['no list'])[-1])[:200]
        raise PrLookupError(
            f'cannot look up the open pull request of {branch} ({argv[0]} exit {code}: '
            f'{said}): check the network and the login of the tool, then run the same command again')
    for item in found:
        if isinstance(item, dict) and not forked(host, item):
            request = request_of(host, item)
            if request['state'] == 'open':
                return {key: request[key] for key in ('url', 'base', 'draft')}
    return None


def forked(host, item):
    """True for a request from a fork: its branch is not the branch of this repository."""
    if host == 'github':
        return bool(item.get('isCrossRepository'))
    return item.get('source_project_id') != item.get('target_project_id')


def read_host(folder, what, argv, kind):
    """The JSON value (of type kind) that the command argv prints; PrLookupError when it fails. what:
    the branch or the request that it reads."""
    code, out = common.run_quiet(argv, cwd=folder, timeout=60, stderr='on-failure')
    try:
        found = json.loads(out) if code == 0 else None
    except ValueError:
        found = None
    if not isinstance(found, kind):
        # `what` comes last: the conductor keeps only the start of a long message
        raise PrLookupError(
            f'{LOOKUP_FAILED}: {error_line(out)[:160]} ({argv[0]} exit {code}); {what}: check the '
            'network and the login of the tool, then run the same command again')
    return found


def request_of(host, item):
    """One request of the answer of gh or glab: {'url', 'base', 'draft', 'state', 'head'}."""
    github = host == 'github'
    state = str(item.get('state') or '').lower()
    return {'url': item.get('url' if github else 'web_url'),
            'base': item.get('baseRefName' if github else 'target_branch'),
            'draft': bool(item.get('isDraft') if github
                          else item.get('draft') or item.get('work_in_progress')),
            'state': STATES.get(state, state),
            'head': item.get('headRefOid' if github else 'sha')}


def epoch(stamp):
    """The time of a host such as `2026-11-10T09:36:25.217Z` in epoch seconds, or None."""
    found = STAMP_RE.fullmatch(str(stamp or ''))
    if not found:
        return None
    zone = '+0000' if found.group(2) == 'Z' else found.group(2).replace(':', '')
    return datetime.strptime(found.group(1) + zone, '%Y-%m-%dT%H:%M:%S%z').timestamp()


def listed(folder, host, branch, url):
    """Each request of branch in each state, with no fork: [(request, time of its start)]."""
    github = host == 'github'
    if github:
        argv = ['gh', 'pr', 'list', '--head', branch, '--state', 'all', '--json',
                GH_FIELDS + ',isCrossRepository,createdAt']
    else:
        argv = ['glab', 'mr', 'list', '--source-branch', branch, '--all', '--output', 'json']
    found = read_host(folder, f'branch {branch}', argv + repo_args(url, folder), list)
    return [(request_of(host, item), epoch(item.get('createdAt' if github else 'created_at')))
            for item in found if isinstance(item, dict) and not forked(host, item)]


def find(flow, folder, host, branch, url):
    """The request of branch that a publish of flow has to respect, or None when there is none:
    {'url', 'base', 'draft', 'state' ('open', 'merged' or 'closed'), 'head'}.

    The recorded request comes first, in each state. When it is not open, an open request of
    the branch takes its place. With no record, an open request comes first, then the newest
    closed or merged one that opened after the start of the flow. PrLookupError when the host
    cannot be read: then nobody may open a request.
    """
    info = load_flow(flow) or {}
    record = (info.get('requests') or {}).get(branch) or {}
    recorded = None
    if record.get('url'):
        item = read_host(folder, f'branch {branch}', view_argv(host, record['url'], GH_FIELDS), dict)
        recorded = request_of(host, item)
        recorded['url'] = recorded['url'] or record['url']
        if recorded['state'] == 'open':
            return recorded
    others = listed(folder, host, branch, url)
    opened = next((request for request, _ in others if request['state'] == 'open'), None)
    if opened or recorded:
        return opened or recorded
    # `epoch` has whole seconds (gh gives no more), so the start of the flow has them too
    start = math.floor(info['created']) if info.get('created') is not None else None
    later = [(at, request) for request, at in others
             if at is not None and start is not None and at >= start]
    return max(later, key=lambda pair: pair[0])[1] if later else None


def newer_merged(flow, folder, host, branch, url, base, recorded):
    """The newest merged request of branch into base that opened after the one at recorded, or None.
    The start of flow is the limit when the host does not list that one. PrLookupError: see `find`."""
    others = listed(folder, host, branch, url)
    since = next((at for request, at in others if request['url'] == recorded), None)
    if since is None:
        created = (load_flow(flow) or {}).get('created')
        since = math.inf if created is None else math.floor(created)  # whole seconds, as in `find`
    later = [(at, request) for request, at in others if at is not None and at >= since
             and request['url'] != recorded and request['state'] == 'merged'
             and request['base'] == base]
    return max(later, key=lambda pair: pair[0])[1] if later else None


def request_entry(branch, base, url):
    """The record of the request of branch in `requests` of flow.json."""
    number = url.rstrip('/').rsplit('/', 1)[-1]
    return {'url': url, 'number': int(number) if number.isdigit() else None,
            'branch': branch, 'base': base}


def remember(flow, branch, base, url):
    """Record the request of branch in flow.json; nothing for a run with no flow.json. A recorded
    request removes `no_request`, the reason of a run with none."""
    if load_flow(flow) is None:
        return
    with edit_flow(flow) as info:
        info.setdefault('requests', {})[branch] = request_entry(branch, base, url)
        info.pop('no_request', None)


def epic_requests(folder, host, branch, url, first, remote):
    """The requests of the epic branch, in each state, whose head is the commit first or comes
    after it, oldest first. So a request of another branch that had the same name does not count.
    The caller fetched the branch before. PrLookupError when the host cannot be read."""
    found = []
    for request, at in listed(folder, host, branch, url):
        fetch_head(folder, host, remote, request)
        later = ancestry(folder, request['head'], first)
        if later is None:  # only a sure answer can drop a request: a closed one must count
            raise PrLookupError(f"Git cannot compare the head of {request['url']} with "
                                f'{first[:12]}: run the same command again')
        if later:
            found.append((at or 0, request))
    return [request for _, request in sorted(found, key=lambda pair: pair[0])]


def fetch_head(folder, host, remote, request):
    """Take the head of the request from remote when the repository does not have it: the host can
    keep a commit that no branch has any more. PrLookupError when it cannot: else a closed request
    would not count."""
    head = request['head']
    if not head:  # its history is not known: a closed request must not drop out
        raise PrLookupError(f"the host gives no head commit of {request['url']}: look at the "
                            'request on the host, then run the same command again')
    def here():
        return common.run_quiet(['git', 'cat-file', '-e', f'{head}^{{commit}}'], cwd=folder)[0] == 0

    if here():
        return
    number = request['url'].rstrip('/').rsplit('/', 1)[-1]
    kind = 'pull' if host == 'github' else 'merge-requests'
    code, out = fetch_ref(folder, remote, f'refs/{kind}/{number}/head')
    if code != 0:
        raise PrLookupError(f"cannot read the head of {request['url']}: {error_line(out, 160)}: "
                            'check the network and the login, then run the same command again')
    if not here():  # the request moved after the lookup: the fetch gave another head
        raise PrLookupError(f"the head of {request['url']} changed and {head[:12]} is not here: "
                            'run the same command again')


def final_request_blocker(flow):
    """Why no flow can take over the final request of flow now, or None: the journal of its guarded
    create (`final_request`) cannot be read, or the create of a killed command still runs."""
    path = journal.path_of(common.flow_dir(flow) / 'ops', FINAL_KIND)
    if not path.exists():
        return None
    record = common.read_json(path)
    if not isinstance(record, dict):
        return f'{path} cannot be read: it is kept for a manual check'
    live = journal.Journal(path, record, resumed=True).live_children()
    if live:
        return (f"{', '.join(live)} of the final pull request of flow {flow} still runs: wait until "
                'it ends, then run the same command again')
    return None


def pr_tool(folder, url):
    """(host, None) when the request tool of the remote's host is installed; else (host, why)."""
    host = remote_host(url, folder)
    tool = TOOLS.get(host)
    if not tool or not shutil.which(tool):
        return host, (f'pushed only: install and log in to {tool} to open the pull request'
                      if tool else f'pushed only: no pull request support for {safe_url(url)}')
    return host, None


def reuse_pr(existing, branch, base, strict=False):
    """The result of an open request that is reused; strict: BaseMismatch for another base."""
    if strict and existing.get('base') != base:
        raise BaseMismatch(
            f"the open pull request {existing.get('url')} of {branch} goes into "
            f"{existing.get('base')}, not into {base}: change its base to {base} or close it")
    return {'url': existing['url'], 'created': False, 'base': existing.get('base'),
            **({'draft': True} if existing.get('draft') else {})}


@contextlib.contextmanager
def final_request(flow):
    """The guard of the one final request of flow, for each path that can open it: lookup and create
    run inside. It yields `watch` for `open_pr` and `create_pr`, or None for a run with no flow.json.

    It holds the operation lock of the journal `final-request` in flows/<flow>/ops/ and waits for
    the `pr-create` that a killed command of any path left at work. The caller then looks the
    request up and creates one only when there is none, and it records the request inside. The
    journal stays while such a child runs, or while a stopped run can have a request with no
    record (`journal.until_recorded`). Take it before git_lock (`journal.op_lock`). FlowError
    when the child still runs after the wait, or when the journal cannot be read.
    """
    if not flow or load_flow(flow) is None:
        yield None
        return
    folder = journal.ops_dir(flow=flow)
    with journal.op_lock(folder, FINAL_KIND):
        try:
            journal.path_of(folder, FINAL_KIND)  # a lost local file: resume it
            record = journal.begin(folder, FINAL_KIND)
            record.wait_orphans()
        except journal.JournalError as exc:
            raise FlowError(f'no create of the final pull request: {exc}') from None
        with journal.until_recorded(record) as watch:
            yield watch


def create_pr(folder, host, url, branch, base, title, body, draft, normal=False, watch=None):
    """Open a new pull or merge request of branch into base: (pr, skipped reason). normal: a host or a
    tool with no draft requests gets a normal one in place of the draft. watch: of
    `final_request`, it stores the `pr-create` child of the final request."""
    def create():
        pr, skipped = _create(folder, host, url, branch, base, title, body, draft)
        if normal and draft and not pr and no_drafts(skipped):
            return _create(folder, host, url, branch, base, title, body, False)
        return pr, skipped

    return watch(create) if watch else create()


def _create(folder, host, url, branch, base, title, body, draft):
    if host == 'github':
        argv = ['gh', 'pr', 'create', '--base', base, '--head', branch, '--title', title,
                '--body', body] + (['--draft'] if draft else [])
    else:
        argv = ['glab', 'mr', 'create', '--source-branch', branch, '--target-branch', base,
                '--title', title, '--description', body, '--yes'] + (['--draft'] if draft else [])
    argv += repo_args(url, folder)
    # a labelled child: a kill leaves it at work, and the rerun of a journal waits for it
    code, msg = common.run_quiet(argv, cwd=folder, timeout=120, label='pr-create')
    link = re.findall(r'https?://\S+', msg or '')
    if code != 0 or not link:
        why = refusal(msg) if code is None or code > 0 and msg else f'{NO_RESULT} (exit {code})'
        lost = [bool(temporary(t) or NO_ANSWER_RE.search(t or '')) for t in (msg, why)]
        return None, f"pull request not created: {f'{NO_RESULT}: ' if lost == [1, 0] else ''}{why}"
    return {'url': link[-1], 'created': True, 'draft': draft, 'base': base}, None


def ancestry(folder, head, commit):
    """True when the head of a request is commit or comes after it, False when it does not, and
    None when Git cannot tell (an error or a time limit)."""
    if not head:
        return False
    if head == commit:
        return True
    code = common.run_quiet(['git', 'merge-base', '--is-ancestor', commit, head], cwd=folder)[0]
    return code == 0 if code in (0, 1) else None


def has_commit(folder, head, commit):
    """`ancestry` for a caller that refuses on each doubt: False when Git cannot tell."""
    return ancestry(folder, head, commit) is True


def existing_pr(flow, folder, host, branch, url, base, commit=None, strict=False,
                final=False):
    """The request of branch that a publish has to respect: (pr, None) to use it, (None, None)
    when a new one may open, (None, blocked) when no new one may open. PrLookupError when the
    host cannot be read.

    With no commit (a story or a run with no flow, published by hand) only an open request
    counts. With the pushed commit (the conductor, and each publish of a final request), the
    request of `find` counts in each state: an open one is used, a merged one is used when its
    head has the commit, and a closed one or a merged one without it blocks. strict (the requests
    of a design): BaseMismatch for an open request into another base.
    final (the one final request of a flow): the owner acts on the host, not with a publish by
    hand. A merged request into another base blocks when strict or final: base does not have its
    work.
    blocked: {'skipped' (the reason), 'request_state', 'request_url'}, and for a final request
    'request_step' (the step of the owner).
    """
    found = open_pr_of(folder, host, branch, url) if commit is None \
        else find(flow, folder, host, branch, url)
    if not found:
        return None, None
    state = found.get('state', 'open')  # `open_pr_of` gives only open requests
    if state == 'open':
        return reuse_pr(found, branch, base, strict), None
    what = f'is {state}'
    step = REOPEN if final else 'open it again, or run the publish command by hand'
    if state == 'merged':
        if not has_commit(folder, found['head'], commit):
            what = f'is merged without the commit {commit[:12]}'
        elif (strict or final) and found['base'] != base:
            what = f"is merged into {found['base']}, not into {base}"
        else:
            return reuse_pr(found, branch, base), None
        # a merged request cannot open again: `find` takes the new open one in its place
        step = f'open a new request of {branch} into {base} on the host, then run the publish ' \
            'command again' if final else 'run the publish command by hand'
    # the URL comes first: the conductor keeps only the start of a long message
    return None, {'skipped': f"no new pull request: {found['url']} of {branch} {what}: {step}",
                  'request_state': state, 'request_url': found['url'],
                  **({'request_step': step} if final else {})}


def open_pr(folder, url, branch, base, title, body, draft, strict=False, flow=None, commit=None,
            normal=False, final=False, watch=None):
    """Open (or reuse) the pull request of branch into base: {'pr', 'skipped'}, and for a request
    that blocks a new one also 'request_state' and 'request_url' (and 'request_step').

    The request of branch is looked up first on both hosts (`existing_pr`, with its flow, commit,
    strict and final). The request that is used or opened is recorded at once (`remember`). normal
    and watch: see `create_pr`. A final request is opened inside `final_request`.

    A create of a final request with no URL can still open one, so a second look follows it.
    PrLookupError when that look fails, when it finds none after a create with no answer
    (`NO_ANSWER_RE`, or a server error: the host can show it later), or when an earlier create left
    no record (`watch.unseen`) and this one opens none, also with no request tool: the journal of
    the guard then stays, and the next publish looks again.
    """
    host, why = pr_tool(folder, url)
    if why:
        if watch and watch.unseen:
            raise PrLookupError('an earlier publish can have opened a pull request that has no '
                                f'record, and the driver cannot look for it: {why}')
        return {'pr': None, 'skipped': why}
    pr, blocked = existing_pr(flow, folder, host, branch, url, base, commit, strict, final)
    if blocked:
        return {'pr': None, **blocked}
    skipped = None
    if not pr:
        pr, skipped = create_pr(folder, host, url, branch, base, title, body, draft, normal,
                                watch)
        if not pr and final:  # a time limit or a lost answer: ask the host before the journal ends
            try:
                pr, blocked = existing_pr(flow, folder, host, branch, url, base, commit, strict,
                                          final)
            except PrLookupError as exc:
                raise PrLookupError(f'{exc}; the create said: {skipped}') from None
            if blocked:
                return {'pr': None, **blocked}
            if pr:  # the first look found none, so this create opened it
                pr, skipped = dict(pr, created=True, draft=bool(pr.get('draft'))), None
            elif watch and watch.unseen or NO_ANSWER_RE.search(skipped or '') or temporary(skipped):
                # the conductor keeps the start of the text: the cause of the create comes early
                cause = error_line(skipped.removeprefix('pull request not created: '), 80)
                raise PrLookupError(f'{NO_ANSWER}: {cause}: the host shows no request yet, so run '
                                    'the same command again')
    if pr:
        remember(flow, branch, base, pr['url'])
    return {'pr': pr, 'skipped': skipped}


def mark_ready(folder, host, url):
    """Take the open request at url out of draft: None, or why it stays a draft."""
    return set_draft(folder, host, url, False)


def set_draft(folder, host, url, draft):
    """Make the open request at url a draft, or take it out of draft: None, or why it did not
    change."""
    # the URL names the repository too; glab takes only the number, so the repository is apart
    argv = ['gh', 'pr', 'ready', url, *(['--undo'] if draft else [])] if host == 'github' else \
        ['glab', 'mr', 'update', url.rstrip('/').rsplit('/', 1)[-1],
         '--draft' if draft else '--ready', '--repo', url.split('/-/')[0]]
    code, msg = common.run_quiet(argv, cwd=folder, timeout=60)
    if code == 0:
        return None
    return ('the pull request does not become a draft: ' + refusal(msg) if draft
            else 'the pull request stays a draft: ' + error_line(msg, 300))


def request_at(folder, host, url):
    """The request at url now: the fields of `request_of`, and its `text`. PrLookupError when the host
    cannot be read."""
    item = read_host(folder, f'request {url}', view_argv(host, url, GH_FIELDS + ',body'), dict)
    return {**request_of(host, item),
            'text': item.get('body' if host == 'github' else 'description') or ''}


def merged_request(folder, remote, url, record):
    """The recorded request of work that may be merged: (request, None) when its head commit proves a
    merge, or (request, why). The merge proof of the clean-up reads the head; it is in folder then.

    record: {'url', 'base'}. url: the push URL of the remote of the record. The request is merged
    into the recorded base, it has the recorded URL, it is one of the repository of the remote and it
    comes from no fork. PrLookupError when the host cannot be read.
    """
    host, wanted = remote_host(url, folder), record['url']
    item = read_host(folder, f'request {wanted}',
                     view_argv(host, wanted, GH_FIELDS + ',isCrossRepository'), dict)
    found = request_of(host, item)
    if not found['state']:
        raise PrLookupError(f'{LOOKUP_FAILED}: the host gives no state of {wanted}: run the same '
                            'command again')
    if found['state'] != 'merged':
        return found, f"the pull request {wanted} is {found['state']}, not merged"
    if found['base'] != record['base']:
        return found, (f"the pull request {wanted} is merged into {found['base']}, not into "
                       f"{record['base']}")
    repo = urlsplit((repo_url(url, folder) or '').lower())
    known, shown = (cihost.host_of(one, folder) for one in (wanted, found['url']))
    if not known or not shown or forked(host, item) \
            or [known.name.lower(), known.project.lower(), known.number] \
            != [shown.name.lower(), shown.project.lower(), shown.number] \
            or (known.name.lower(), known.project.lower()) != (repo.hostname, repo.path.strip('/')):
        return found, f'the pull request {wanted} is no request of a branch of {remote}'
    fetch_head(folder, host, remote, found)
    return found, None


def proof(folder, host, url, base, head, merged=None, remote=None):
    """The proof of the final request at url, from one read of it: (proof, None), or (None, why).

    The request is open or merged, it goes into base, its head is head (the checked commit), and
    head holds each commit of merged: {story id: `merged_sha` of a done story}. A done story with
    no commit gives no proof. The proof is {'url', 'base', 'head', 'stories'}.
    `temporary` is true for why of a failed read, and of an open request whose head is an ancestor
    of head (the host can show it for a short time after a push). Each other why is a problem for
    the owner. The head of a merged request never moves: an epic (merged) accepts an older head
    when only the merges of the base came after it (`remotes.only_base_merges`, with its remote), and
    checks the stories against it.
    """
    merged = dict(merged or {})
    try:
        item = read_host(folder, f'request {url}', view_argv(host, url, GH_FIELDS), dict)
    except PrLookupError as exc:
        return None, str(exc)
    found = request_of(host, item)
    shown, why = found['head'] or '', None
    if found['state'] not in ('open', 'merged'):
        why = f"it is {found['state'] or 'in no known state'}"
    elif found['base'] != base:
        why = f"it goes into {found['base']}, not into {base}"
    elif shown != head:
        older = has_commit(folder, head, shown) if shown else False
        if older and found['state'] == 'open':
            return None, (f'{LOOKUP_FAILED}: the host still shows the older head {shown[:12]} of '
                          f'{url}, not {head[:12]}: run the same command again')
        only = older and merged and remotes.only_base_merges(folder, remote, base, shown, head)
        if only is None:
            return None, (f'{LOOKUP_FAILED}: cannot read the base {base} of {remote} for {url}: '
                          'run the same command again')
        if only:
            head = shown  # what the host merged
        else:
            why = f"its head is {shown[:12] or 'not known'}, not the checked commit {head[:12]}"
    if why is None:
        unmerged = [sid for sid, sha in merged.items() if not sha]
        missing = unmerged or [sid for sid, sha in merged.items()
                               if not has_commit(folder, head, sha)]
        if not missing:
            return {'url': url, 'base': base, 'head': head, 'stories': merged}, None
        why = ('these done stories have no merged commit' if unmerged
               else 'its head does not have the merge of these stories') + f": {', '.join(missing)}"
    return None, f'{NO_PROOF} {url}: {why}: look at the request on the host'


def set_text(folder, url, text):
    """Replace the whole text of the request at url: None, or why the host did not take it. It uses the
    API: the edit command of an old gh also reads the project boards, which GitHub removed."""
    place = cihost.host_of(url, folder)
    if place is None:
        return f'no request of a known host is at {safe_url(url)}'
    if place.tool == 'gh':
        path, field, method = f'repos/{place.project}/pulls/{place.number}', 'body', 'PATCH'
    else:
        project = quote(place.project, safe='')
        path, field, method = (f'projects/{project}/merge_requests/{place.number}', 'description',
                               'PUT')
    status, out = cihost.call(place, path, '-f', f'{field}={text}', method=method)
    return None if status == 200 \
        else 'the text of the pull request did not change: ' + error_line(out, 300)

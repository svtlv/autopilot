"""The host interface of the CI wait: one request and its CI jobs, in the same form for GitHub
(`gh`) and GitLab (`glab`). No model call and no state file: each function asks the host now.

    read(url)          the state of the request, its merge state, head and base, and each check
    rules(url, seen)   which checks are required, the required names with no check, the skip rule
    cancel, retry      one request to the host for a job: `accepted`, `temporary` or `refused`

A check has one state:

| State | GitHub job | GitLab job |
|---|---|---|
| `queued` (waits for a runner) | `queued` with no runner | `pending` with no runner |
| `waits` (for something else) | `waiting`, `pending`, `requested` | `created`, `manual`, ... |
| `runs` | `in_progress` | `preparing`, `running`, `canceling` |
| `no-runner` (ended) | `cancelled`, no runner, no steps | `canceled` or stuck, never started |
| `passed`, `failed`, `skipped`, `cancelled` | the conclusion | the status |

A state that this module does not know is `waits`: it never permits a merge.

Rules:
- `read` and `rules` give None for a failed read: an error of the tool, an answer with another form,
  or a job of another commit, run, pipeline or project. A caller never takes None as "no checks".
- A GitHub `runner_id` of 0, null or none means no runner. `started_at` is no proof of a runner.
- A commit status, and a check of another app, has no job: `cancel` and `retry` refuse it.
- A check is required when one source of the host says so, or when the host does not say it.
- The text of the host is data: a caller cleans a check name before it stores or shows it.

Layer: above `remotes`, below `ciwait`.
"""
import json
import re
from typing import NamedTuple, Optional
from urllib.parse import quote, urlsplit

from . import common
from .remotes import remote_host, view_argv

QUEUED, WAITS, RUNS = 'queued', 'waits', 'runs'  # the check is open
PASSED, FAILED, SKIPPED = 'passed', 'failed', 'skipped'
CANCELLED, NO_RUNNER = 'cancelled', 'no-runner'
OPEN = (QUEUED, WAITS, RUNS)
ACCEPTED, TEMPORARY, REFUSED = 'accepted', 'temporary', 'refused'  # the answer to a request

CALL_TIMEOUT_S = 30  # one call of the tool
PER_PAGE, MAX_PAGES = 100, 50  # a longer list is a failed read
# one request, with no user, password, query or fragment: it goes to the tool and the reports
URL_RE = re.compile(r'https?://[^\s/?#@]+(?:/[^\s/?#]+)+/(?:pull|-/merge_requests)/\d+/?')
SHA_RE = re.compile(r'[0-9a-fA-F]{7,64}')
UNKNOWN_GITLAB = ('checking', 'unchecked', 'preparing', 'cannot_be_merged_recheck')

# what gh puts in its JSON. `url` holds the present name of a repository that was renamed
FIELDS = ('state,statusCheckRollup,mergeable,mergeStateStatus,headRefOid,baseRefName,url,'
          'reviewDecision')
NO_APPROVAL = ('review_required', 'changes_requested', 'not_approved', 'requested_changes')
JOB_URL = re.compile(r'https?://([^/]+)/([^/]+/[^/]+)/actions/runs/(\d+)/(?:attempts/\d+/)?job/(\d+)')
CONCLUSIONS = {'success': PASSED, 'neutral': PASSED, 'skipped': SKIPPED, 'cancelled': CANCELLED}
# one line with no quote: a Windows command file cuts an argument at a line end
QUERY = ('query($owner:String!,$name:String!,$number:Int!,$after:String){'
         'repository(owner:$owner,name:$name){pullRequest(number:$number){'
         'baseRef{refUpdateRule{requiredStatusCheckContexts}} '
         'commits(last:1){nodes{commit{oid statusCheckRollup{contexts(first:100,after:$after){'
         'pageInfo{hasNextPage endCursor} nodes{__typename '
         '... on CheckRun{name isRequired(pullRequestNumber:$number) '
         'checkSuite{app{databaseId}}} '
         '... on StatusContext{context isRequired(pullRequestNumber:$number)}}}}}}}}}}')
NO_RULESETS = 'upgrade to github'  # the 403 of a private repository whose plan has no rulesets
# the types of a branch rule that ask for no check. Each other type can hold a merge for a check
# that it does not name
NO_CHECK_RULES = frozenset((
    'branch_name_pattern', 'commit_author_email_pattern', 'commit_message_pattern',
    'committer_email_pattern', 'copilot_code_review', 'creation', 'deletion',
    'file_extension_restriction', 'file_path_restriction', 'max_file_path_length', 'max_file_size',
    'merge_queue', 'non_fast_forward', 'pull_request', 'repository_create', 'repository_delete',
    'repository_name', 'repository_transfer', 'repository_visibility', 'required_linear_history',
    'required_signatures', 'tag_name_pattern', 'update'))

GITLAB_JOBS = {'preparing': RUNS, 'running': RUNS, 'canceling': RUNS, 'success': PASSED,
               'failed': FAILED, 'skipped': SKIPPED, 'canceled': CANCELLED}
PIPELINE = 'pipeline'  # the name of the check that stands for a whole GitLab pipeline


class Check(NamedTuple):
    """One check of the head of the request."""
    name: str
    state: str
    job: str = ''      # the id of its job, '' for a check with no job of the host
    run: str = ''      # the GitHub run or the GitLab pipeline of the job
    project: str = ''  # where the job runs: `owner/name`, or the id of a GitLab project
    attempt: int = 0   # the attempt of the GitHub run, when the job was read
    started: str = ''
    ended: str = ''
    permitted: bool = False  # a GitLab job with `allow_failure`: its failure holds no merge


class Read(NamedTuple):
    """One read of a request. A closed one has its `state` only, a merged one its `head` too."""
    state: str  # `open`, `closed` or `merged`
    merge: str = 'unknown'  # `merge_state`
    head: str = ''  # '' when the host shows none: then no check was read
    base: str = ''
    checks: tuple = ()
    status: str = ''   # GitHub: `mergeStateStatus`; GitLab: the status of the pipeline
    project: str = ''  # the repository of the request, as in `Check.project`
    review: bool = False  # the host says that an approval is missing


class Rules(NamedTuple):
    """What the target branch asks of the checks of one `Read`."""
    required: tuple  # one bool for each check of the read, in the same order
    missing: tuple   # the required names that have no check yet
    skip: Optional[bool]  # the host accepts a skipped required check; None: it does not say yet


class Host(NamedTuple):
    """The tool and the place of one request."""
    tool: str
    name: str     # the host name, for `--hostname`
    project: str  # the path of the repository in the URL
    number: str
    folder: Optional[str]


class ReadError(Exception):
    """The host gave no answer that this module can use. text: the output of the tool, which no
    caller stores or shows."""

    def __init__(self, text=''):
        super().__init__('the host cannot be read')
        self.text = text


# the calls ----------------------------------------------------------------------------------------

def host_of(url, folder=None):
    """The Host of the request at url, or None: no URL of one request, or no support for its host."""
    if not url or not URL_RE.fullmatch(url):
        return None
    kind, parts = remote_host(url, folder), urlsplit(url)
    if not kind:
        return None
    project, number = re.fullmatch(r'/(.+?)/(?:pull|-/merge_requests)/(\d+)/?', parts.path).groups()
    return Host('gh' if kind == 'github' else 'glab', parts.hostname, project, number, folder)


def call(host, path, *fields, method='GET'):
    """(HTTP status, output) of one API call: 200 for each success, 0 when no HTTP answer came."""
    argv = [host.tool, 'api', '--hostname', host.name, '-X', method, path, *fields]
    code, out = common.run_quiet(argv, cwd=host.folder, timeout=CALL_TIMEOUT_S, stderr='on-failure')
    if code == 0:
        return 200, out
    found = re.findall(r'\bHTTP (\d{3})\b', out or '')
    return int(found[-1]) if found else 0, out or ''


def parse(status, out):
    """The JSON of a call that succeeded; ReadError for each other one."""
    try:
        if status == 200:
            return json.loads(out)
    except ValueError:
        pass
    raise ReadError(out)


def get(host, path):
    """The JSON object at path."""
    found = parse(*call(host, path))
    if not isinstance(found, dict):
        raise ReadError()
    return found


def pages(host, path, key=None, **fields):
    """Every item of the list at path, from all its pages. key: the field of the answer that holds the
    list. fields: more parameters of the query."""
    items = []
    for page in range(1, MAX_PAGES + 1):
        query = {**fields, 'per_page': PER_PAGE, 'page': page}
        found = parse(*call(host, path, *(x for k, v in query.items() for x in ('-f', f'{k}={v}'))))
        if key:
            found = found.get(key) if isinstance(found, dict) else None
        if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
            raise ReadError()
        items += found
        if len(found) < PER_PAGE:
            return items
    raise ReadError()


def id_of(value):
    """An id of the host as text, '' for each other value: it goes into the path of a call."""
    text = str(value or '')
    return text if re.fullmatch('[0-9]+', text) else ''


# the request --------------------------------------------------------------------------------------

def read(url, folder=None):
    """The Read of the request at url now, or None for a failed read."""
    host = host_of(url, folder)
    if not host:
        return None
    argv = view_argv('github' if host.tool == 'gh' else 'gitlab', url, FIELDS)
    code, out = common.run_quiet(argv, cwd=folder, timeout=CALL_TIMEOUT_S, stderr=False)
    try:
        found = parse(200 if code == 0 else 0, out)
        if not isinstance(found, dict) or not found.get('state'):
            return None
        state = str(found['state']).lower()
        if state in ('closed', 'merged'):
            return Read(state, head=head_of(found, host.tool) if state == 'merged' else '')
        return read_github(host, found) if host.tool == 'gh' else read_gitlab(host, found)
    except ReadError:
        return None


def head_of(found, tool):
    """The commit that the host shows as the head of the request, or '' when it says none."""
    refs = found.get('diff_refs') if isinstance(found.get('diff_refs'), dict) else {}
    head = (found.get('sha') or refs.get('head_sha')) if tool == 'glab' else found.get('headRefOid')
    return head if isinstance(head, str) and SHA_RE.fullmatch(head) else ''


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


def review_missing(found, tool):
    """True when the host says an approval is missing. GitLab shows one reason only."""
    value = found.get('detailed_merge_status' if tool == 'glab' else 'reviewDecision')
    return str(value).lower() in NO_APPROVAL


# GitHub -------------------------------------------------------------------------------------------

def read_github(host, found):
    """The Read of an open pull request. The jobs of a run are read only for a check that is open or
    cancelled: the list of the request does not say if a runner took it."""
    present = host_of(str(found.get('url') or ''))
    repo = present.project if present else host.project
    head, rows = head_of(found, 'gh'), found.get('statusCheckRollup') or []
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ReadError()
    checks, jobs, busy = [], {}, busy_runs(rows)
    for row in newest(rows) if head else ():
        run, job = job_ids(host, repo, row)
        if run and row_state(row) == CANCELLED and int(run) < busy.get(row.get('workflowName'), 0):
            # the newer run can still make this job: a retry of the old run could cancel the newer one
            checks.append(Check(str(row.get('name') or ''), WAITS))
            continue
        check = Check(str(row.get('name') or row.get('context') or ''), row_state(row), job, run,
                      repo if job else '', started=str(row.get('startedAt') or ''),
                      ended=str(row.get('completedAt') or ''))
        if job and check.state in (*OPEN, CANCELLED):
            if run not in jobs:
                jobs[run] = pages(host, f'repos/{repo}/actions/runs/{run}/jobs', 'jobs')
            check = with_job(check, jobs[run], head)
        checks.append(check)
    return Read('open', merge_state(found, 'gh'), head, str(found.get('baseRefName') or ''),
                tuple(checks), str(found.get('mergeStateStatus') or '').upper(), repo,
                review_missing(found, 'gh'))


def newest(rows):
    """The rows with no cancelled check that a newer run of the same workflow replaced. A new event
    of a request can cancel the older run (`cancel-in-progress`): a retry of that run would cancel
    the newer one. An older check that failed stays."""
    last = {}
    for row in rows:
        key, run = (row.get('workflowName'), row.get('name')), run_number(row)
        last[key] = max(last.get(key, 0), run)
    return [row for row in rows if row_state(row) != CANCELLED or not run_number(row)
            or run_number(row) == last[row.get('workflowName'), row.get('name')]]


def busy_runs(rows):
    """{workflow name: the newest run that has an open check}. GitHub makes a job with `needs` only
    after the jobs before it, so such a run can still get more checks."""
    busy = {}
    for row in rows:
        if run_number(row) and row_state(row) in OPEN:
            busy[row['workflowName']] = max(busy.get(row['workflowName'], 0), run_number(row))
    return busy


def job_url(row):
    """The match of the job URL of a row, None for a check that no workflow made."""
    return JOB_URL.match(str(row.get('detailsUrl') or '')) if row.get('workflowName') else None


def run_number(row):
    """The id of the Actions run of a row, 0 for a check with no run. A newer run has a higher id."""
    found = job_url(row)
    return int(found[3]) if found else 0


def job_ids(host, repo, row):
    """(run, job) of the Actions job of a row, ('', '') for a commit status or a check of another app.
    ReadError for a job of another repository."""
    found = job_url(row)
    if not found:
        return '', ''
    if (found[1].split(':')[0].lower(), found[2].lower()) != (host.name.lower(), repo.lower()):
        raise ReadError()
    return found[3], found[4]


def row_state(row):
    """The state of one entry of statusCheckRollup, with no look at its job. A check run has a
    status and then a conclusion; a commit status has a state."""
    if not row.get('status'):
        state = str(row.get('state')).upper()
        return WAITS if state in ('PENDING', 'EXPECTED') else PASSED if state == 'SUCCESS' \
            else FAILED
    return state_of(row)


def state_of(item, runner=None):
    """The state of a check run or an Actions job. runner: a runner has the job, or None for a check
    run, which does not say it."""
    status = str(item['status']).lower()
    if status == 'completed':
        state = CONCLUSIONS.get(str(item.get('conclusion')).lower(), FAILED)
        lost = state == CANCELLED and runner is False and not item.get('steps')
        return NO_RUNNER if lost else state
    if status == 'queued' and runner is False:
        return QUEUED
    return RUNS if status == 'in_progress' or (status == 'queued' and runner) else WAITS


def with_job(check, jobs, head):
    """check with the state of its job. ReadError when the host shows no such job of the run, or a job
    of another commit or repository."""
    job = next((job for job in jobs if id_of(job.get('id')) == check.job), None)
    place = f'/repos/{check.project}/actions/runs/{check.run}'.lower()
    if not job or not job.get('status') or job.get('head_sha') != head \
            or not str(job.get('run_url')).lower().endswith(place):
        raise ReadError()
    return check._replace(state=state_of(job, runner=bool(job.get('runner_id'))),
                          attempt=int(id_of(job.get('run_attempt')) or 0),
                          started=str(job.get('started_at') or ''),
                          ended=str(job.get('completed_at') or ''))


# GitLab -------------------------------------------------------------------------------------------

def read_gitlab(host, found):
    """The Read of an open merge request, with the jobs of its newest pipeline."""
    head, target = head_of(found, 'glab'), id_of(found.get('target_project_id')
                                                 or found.get('project_id'))
    pipeline, checks = found.get('head_pipeline') or found.get('pipeline'), ()
    status = ''
    if head and pipeline:
        project = id_of(pipeline.get('project_id')) if isinstance(pipeline, dict) else ''
        if not project or project not in (target, id_of(found.get('source_project_id'))):
            raise ReadError()  # a pipeline of a fork runs in the source project
        checks = pipeline_checks(host, project, pipeline, head)
        status = str(pipeline['status']).lower()
    return Read('open', merge_state(found, 'glab'), head, str(found.get('target_branch') or ''),
                tuple(checks), status, target, review_missing(found, 'glab'))


def pipeline_checks(host, project, pipeline, head):
    """The checks of the jobs of the pipeline, and one with no job when they do not explain its
    status. ReadError for a pipeline or a job of another commit."""
    number, sha = id_of(pipeline.get('id')), str(pipeline.get('sha') or '')
    if not number or not pipeline.get('status') or not SHA_RE.fullmatch(sha):
        raise ReadError()
    if sha != head:  # a merged results pipeline tests the merge of the target branch and the head
        parents = get(host, f'projects/{project}/repository/commits/{sha}').get('parent_ids')
        if not isinstance(parents, list) or len(parents) < 2 or head not in parents:
            raise ReadError()
    checks = []
    for job in pages(host, f'projects/{project}/pipelines/{number}/jobs'):
        place = job.get('pipeline') if isinstance(job.get('pipeline'), dict) else {}
        if (id_of(place.get('id')), place.get('sha'), id_of(place.get('project_id'))) \
                != (number, sha, project) or not id_of(job.get('id')):
            raise ReadError()
        checks.append(Check(str(job.get('name') or ''), gitlab_state(job), id_of(job['id']), number,
                            project, started=str(job.get('started_at') or ''),
                            ended=str(job.get('finished_at') or ''),
                            permitted=job.get('allow_failure') is True))
    whole = whole_pipeline(str(pipeline['status']).lower(), checks)
    return checks + ([Check(PIPELINE, whole)] if whole else [])


def gitlab_state(job):
    """The state of one GitLab job."""
    status = str(job.get('status')).lower()
    if status == 'pending':
        return RUNS if job.get('runner') else QUEUED
    if status == 'manual' and job.get('allow_failure') is True:
        return SKIPPED  # an optional manual job: the pipeline ends with no wait for it
    lost = status == 'canceled' or (status == 'failed' and
                                    job.get('failure_reason') == 'stuck_or_timeout_failure')
    if lost and not job.get('started_at'):
        return NO_RUNNER
    return GITLAB_JOBS.get(status, WAITS)


def whole_pipeline(status, checks):
    """The state of a pipeline that its jobs do not explain, else None. A child pipeline is not in the
    list of the jobs, and a pipeline with an error in its file has no jobs."""
    states = [check.state for check in checks if not check.permitted]
    if status == 'success':
        return None if checks else PASSED
    if status == 'skipped':
        return None if checks and set(states) <= {SKIPPED} else SKIPPED
    if status == 'failed':
        return None if {FAILED, NO_RUNNER} & set(states) else FAILED
    if status == 'canceled':
        return None if {NO_RUNNER, CANCELLED} & {check.state for check in checks} else CANCELLED
    if any(check.state in OPEN for check in checks):
        return None
    return RUNS if status in ('running', 'canceling') else WAITS


# the rules ----------------------------------------------------------------------------------------

def rules(url, seen, folder=None):
    """The Rules for the checks of `seen` (an open Read with a head), or None for a failed read."""
    host = host_of(url, folder)
    if not host or seen.state != 'open' or not seen.head:
        return None
    try:
        return github_rules(host, seen) if host.tool == 'gh' else gitlab_rules(host, seen)
    except ReadError:
        return None


def github_rules(host, seen):
    """The Rules of a pull request, from three sources: `isRequired` of each check, the branch
    protection and the rulesets of the base branch."""
    said, apps, names = required_checks(host, seen)
    wanted, workflows, others = branch_rules(host, seen)
    wanted += [(name, None) for name in names]
    named = {name for name, _ in wanted}
    every = bool(workflows or others)  # a rule that names no check: the host does not say which
    required = tuple(every or check.name in named or said.get(check.name) is not False
                     for check in seen.checks)
    missing = [name for name, app in wanted if not is_there(name, app, seen.checks, apps)]
    missing += unmapped(host, seen, workflows)
    if not seen.checks:
        missing += others
    skip = None if seen.status in ('', 'UNKNOWN') else seen.status != 'BLOCKED'
    return Rules(required, tuple(dict.fromkeys(missing)), skip)


def is_there(name, app, checks, apps):
    """True when a check has the required name. app: the only app whose check counts, or None. The
    host does not show the app of a commit status, so the name is enough for it."""
    if all(check.name != name for check in checks):
        return False
    makers = apps.get(name) or {None}
    return app is None or None in makers or app in makers


def required_checks(host, seen):
    """({name: required}, {name: the ids of its apps}, the names of the branch protection) from
    GraphQL. A name is not required only when the host says so for each check of that name."""
    owner, _, name = seen.project.partition('/')
    said, apps, names, after = {}, {}, [], None
    for _ in range(MAX_PAGES):
        found = graph(host, owner, name, after)
        try:
            request = found['data']['repository']['pullRequest']
            commit = request['commits']['nodes'][0]['commit']
            guard = request['baseRef']['refUpdateRule']
            names = list((guard or {}).get('requiredStatusCheckContexts') or ())
            contexts = (commit['statusCheckRollup'] or {}).get('contexts') or {'nodes': []}
            nodes = contexts['nodes']
            more = (contexts.get('pageInfo') or {}).get('hasNextPage')
            after = contexts['pageInfo']['endCursor'] if more else None
            if commit['oid'] != seen.head:
                raise ReadError()  # the answer is of another commit
            for node in nodes:
                key = node.get('name') or node.get('context') or ''
                app = ((node.get('checkSuite') or {}).get('app') or {}).get('databaseId')
                said[key] = said.get(key, False) or node.get('isRequired') is not False
                apps.setdefault(key, set()).add(app)
        except (AttributeError, IndexError, KeyError, TypeError):
            raise ReadError() from None
        if not after:
            return said, apps, [str(item) for item in names]
    raise ReadError()


def graph(host, owner, name, after):
    """The answer to QUERY. `-f` sends text and `-F` sends the number as a number."""
    fields = ['-f', f'owner={owner}', '-f', f'name={name}', '-F', f'number={host.number}',
              '-f', f'query={QUERY}', *(('-f', f'after={after}') if after else ())]
    return parse(*call(host, 'graphql', *fields, method='POST'))


def branch_rules(host, seen):
    """([(required name, app id or None)], the required workflows, the types of the other rules that
    can ask for a check) from the rulesets of the base branch."""
    if not seen.base:
        raise ReadError()
    path = f"repos/{seen.project}/rules/branches/{quote(seen.base, safe='')}"
    try:
        found = pages(host, path)
    except ReadError as exc:
        if NO_RULESETS not in exc.text.lower():
            raise
        found = []  # the plan of the repository has no rulesets
    names, workflows, others = [], [], []
    for rule in found:
        kind = str(rule.get('type') or '')
        params = rule.get('parameters') if isinstance(rule.get('parameters'), dict) else {}
        if kind in NO_CHECK_RULES:
            continue
        items = params.get(kind) if kind in ('required_status_checks', 'workflows') else None
        if not isinstance(items, list) or not items \
                or not all(isinstance(item, dict) for item in items):
            others.append(kind or 'rule')
        elif kind == 'workflows':
            workflows += items
        else:
            names += [(str(item.get('context') or kind), item.get('integration_id'))
                      for item in items]
    return names, workflows, others


def unmapped(host, seen, workflows):
    """The paths of the required workflows that have no check. A run belongs to a required workflow
    when it has the same path. For a workflow of another repository, its `workflow_url` must also
    name a required workflow: a file of the same path in this repository is not that workflow."""
    if not workflows:
        return []
    runs = {id_of(run.get('id')): run for run in pages(
        host, f'repos/{seen.project}/actions/runs', 'workflow_runs', head_sha=seen.head)}
    mine = [runs[check.run] for check in seen.checks if check.run in runs]

    def fits(run, item):
        place = run.get('repository') if isinstance(run.get('repository'), dict) else {}
        return str(run.get('path')).split('@')[0] == item.get('path') and (
            '/required_workflows/' in str(run.get('workflow_url'))
            or bool(place.get('id')) and place['id'] == item.get('repository_id'))

    return [str(item.get('path') or 'workflows') for item in workflows
            if not any(fits(run, item) for run in mine)]


def gitlab_rules(host, seen):
    """The Rules of a merge request, from two flags of the target project. They are about the whole
    pipeline, so each job counts as required, but not one with `allow_failure`. A project hides
    its flags from a reader with no right: then the pipeline is required and no skip is accepted."""
    if not seen.project:
        raise ReadError()
    found = get(host, f'projects/{seen.project}')
    must = found.get('only_allow_merge_if_pipeline_succeeds')
    needed = must is not False
    # a pipeline that succeeded can hold a skipped job, such as one with `when: on_failure`
    skip = must is False or (must is True and (
        found.get('allow_merge_on_skipped_pipeline') is True or seen.status == 'success'))
    return Rules(tuple(needed and not check.permitted for check in seen.checks),
                 (PIPELINE,) if needed and not seen.checks else (), skip)


# the requests -------------------------------------------------------------------------------------

def cancel(url, check, folder=None):
    """Ask the host to stop the job of check. GitHub stops its whole run, GitLab this job only."""
    return ask(url, check, folder, 'actions/runs/{0.run}/cancel', 'jobs/{0.job}/cancel')


def retry(url, check, folder=None):
    """Ask the host to start the job of check again. GitHub takes it only after its run ended."""
    return ask(url, check, folder, 'actions/jobs/{0.job}/rerun', 'jobs/{0.job}/retry')


def ask(url, check, folder, github, gitlab):
    """Send one request for the job of check: `accepted`, `temporary` (a new try can help: no answer,
    an error of the server or a rate limit) or `refused`. github, gitlab: the end of its path."""
    host = host_of(url, folder)
    if not host or not check.job:
        return REFUSED
    base, end = ('repos', github) if host.tool == 'gh' else ('projects', gitlab)
    status, out = call(host, f'{base}/{check.project}/' + end.format(check), method='POST')
    if status == 200:
        return ACCEPTED
    busy = status in (0, 408, 425, 429) or status >= 500 or 'rate limit' in out.lower()
    return TEMPORARY if busy else REFUSED

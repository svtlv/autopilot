"""The fake `gh` and `glab` of the end-stage tests, a helper that no test file runs.

`FAKE_CHECKS` is the source of a program that logs its call and prints the answer file. An answer
that is a JSON object with a `state` and no merge state gets a clean one, as a host with no conflict
answers. `run_check` makes one check run, as `gh` prints it. `answer` makes the whole answer, with
the merge state that the host says: `clean`, `conflict` or `unknown`.

A call of `api` gets its answer from the JSON object in the file `FAKE_CI_API`: {path: answer}. The
key of a POST is `POST <path>`. The key of a later GraphQL page is `graphql after <cursor>`. A path
with no answer is an HTTP 404, and `http_error` makes each other error. The fake gives the pages of
a list. As the host does, it gives the jobs of the newest attempt only and the runs of one commit.

With no `FAKE_CI_API`, the rules come from the answer itself: the base branch has no rulesets, and
each check is required, but not a row with `isRequired` false. The optional file `FAKE_CI_REQUESTS`
holds a JSON object {URL of a request: {field: value}}: these fields replace those of the answer for
this request. So each request can have its own head (`headRefOid`) and its own checks.

`FakeHost` puts both programs on the PATH of one test. With `inside`, the calls of the driver run the
same source in the test process: a test of many answers starts no process. `recorded` reads one file of
`tests/fixtures/ci`: answers of the real hosts, cut to the fields that the driver reads.

`FakeCI` is a host with one request whose CI jobs change: it does what the driver asked for.

`flow_gh` is the `gh` of a whole flow: many requests, and a `FakeCI` for the head commit of each one,
which it keeps in a file.

`FakeRequest` is a host with one request whose draft state and text change at once.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest import mock

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'ci'

# what GitHub says in `mergeable` and `mergeStateStatus` for each merge state of `cihost.merge_state`
MERGE_FIELDS = {'clean': ('MERGEABLE', 'CLEAN'), 'conflict': ('CONFLICTING', 'DIRTY'),
                'unknown': ('UNKNOWN', 'UNKNOWN')}


# a gh or glab that logs its call and prints the answer file; `error` makes it fail
FAKE_CHECKS = '''\
import json, os, sys
from pathlib import Path
tool, args = Path(sys.argv[0]).stem, sys.argv[1:]
def view(url):
    """(text, JSON) of the answer for the request at url; None for a text that is no JSON."""
    text = Path(os.environ['FAKE_CI_ANSWER']).read_text()
    if text == 'error':
        print('HTTP 401: bad token secret-token', file=sys.stderr)
        sys.exit(1)
    try:
        found = json.loads(text)
    except ValueError:
        return text, None
    if tool == 'gh' and isinstance(found, dict) and 'state' in found:
        if 'mergeable' not in found:
            found.update(mergeable='MERGEABLE', mergeStateStatus='CLEAN')
        own = Path(os.environ.get('FAKE_CI_REQUESTS') or 'none')
        if own.is_file():
            found.update(json.loads(own.read_text(encoding='utf-8')).get(url) or {})
        text = json.dumps(found)
    return text, found
with open(os.environ['FAKE_CI_CALLS'], 'a') as f:
    f.write(json.dumps([tool] + args) + '\\n')
if args[0] == 'api':
    method, path, fields, rest = 'GET', '', {}, args[1:]
    while rest:
        word = rest.pop(0)
        if word == '-X':
            method = rest.pop(0)
        elif word in ('-f', '-F'):
            key, _, value = rest.pop(0).partition('=')
            fields[key] = value
        elif word == '--hostname':
            rest.pop(0)
        else:
            path = word
    if path == 'graphql':
        key = path + (' after ' + fields['after'] if 'after' in fields else '')
    else:
        key = path if method == 'GET' else method + ' ' + path
    if 'FAKE_CI_API' in os.environ:
        known = json.loads(Path(os.environ['FAKE_CI_API']).read_text(encoding='utf-8'))
    elif path == 'graphql':
        request = view('https://github.com/{owner}/{name}/pull/{number}'.format(**fields))[1]
        nodes = [{'name': row['name'], 'isRequired': row.get('isRequired', True)}
                 for row in request['statusCheckRollup']]
        commit = {'oid': request.get('headRefOid'),
                  'statusCheckRollup': {'contexts': {'nodes': nodes}}}
        known = {key: {'data': {'repository': {'pullRequest': {
            'baseRef': {'refUpdateRule': None}, 'commits': {'nodes': [{'commit': commit}]}}}}}}
    else:
        known = {key: []} if '/rules/branches/' in key else {}
    found = known.get(key, {'http_error': [404, 'Not Found']})
    if isinstance(found, dict) and 'http_error' in found:
        status, message = found['http_error']
        print(json.dumps({'message': message, 'status': str(status)}))
        print(f'{tool}: {message}' + (f' (HTTP {status})' if status else ''), file=sys.stderr)
        sys.exit(1)
    rows = found
    if isinstance(found, dict):
        rows = found.get('jobs', found.get('workflow_runs'))
    if isinstance(rows, list) and 'per_page' in fields:
        size, page = int(fields['per_page']), int(fields['page'])
        if 'run_attempt' in str(rows) and 'workflow_runs' not in found:
            newest = max(row['run_attempt'] for row in rows)
            rows = [row for row in rows if row['run_attempt'] == newest]
        if 'head_sha' in fields:
            rows = [row for row in rows if row['head_sha'] == fields['head_sha']]
        cut = rows[(page - 1) * size:page * size]
        if isinstance(found, dict):
            name = 'jobs' if 'jobs' in found else 'workflow_runs'
            cut = {'total_count': len(rows), name: cut}
        found = cut
    print(json.dumps(found))
    sys.exit(0)
print(view(args[2] if len(args) > 2 else '')[0])
'''


PROGRAM = compile(FAKE_CHECKS, 'fake host tool', 'exec')


def run_check(conclusion='', status='COMPLETED', name='secret-check-name', required=True):
    """A check run of statusCheckRollup, as gh prints it. required: what the fake says for it."""
    return {'__typename': 'CheckRun', 'name': name, 'status': status, 'conclusion': conclusion,
            'isRequired': required}


def answer(*rows, state='OPEN', merge='clean', head=None, **fields):
    """The JSON answer of `gh pr view`: the check runs and the merge state that the host says.
    fields: more fields of the answer, such as `mergeStateStatus`."""
    mergeable, status = MERGE_FIELDS[merge]
    found = {'state': state, 'statusCheckRollup': list(rows), 'mergeable': mergeable,
             'mergeStateStatus': status, 'baseRefName': 'master', **fields}
    if head:  # the commit that the host shows as the head of the request
        found['headRefOid'] = head
    return json.dumps(found)


def http_error(status, message='the host refused it'):
    """The answer of one `api` call that fails. status 0: no HTTP answer came."""
    return {'http_error': [status, message]}


def recorded(name):
    """(url, view, api) of one recorded file: the URL of the request, the answer to `pr view` or
    `mr view`, and the answers of the `api` calls by path."""
    found = json.loads((FIXTURES / f'{name}.json').read_text(encoding='utf-8'))
    api = dict(found['answers'])
    return found['url'], api.pop('view', None), api


class FakeHost:
    """A `gh` and a `glab` on the PATH of one test, with the answers of `serve`. inside: the
    `common.run_quiet` of the driver runs them in this process."""

    def __init__(self, case, inside=False):
        from test_autopilot import python_tool
        folder = tempfile.TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.bin, self.log, self.view, self.api = (
            root / name for name in ('bin', 'calls', 'view', 'api'))
        self.bin.mkdir()
        for tool in ('gh', 'glab'):
            python_tool(self.bin / tool, FAKE_CHECKS)
        patchers = [mock.patch.dict(os.environ, {
            'PATH': f"{self.bin}{os.pathsep}{os.environ['PATH']}", 'FAKE_CI_CALLS': str(self.log),
            'FAKE_CI_ANSWER': str(self.view), 'FAKE_CI_API': str(self.api)})]
        if inside:
            from autopilot_driver import common
            patchers.append(mock.patch.object(common, 'run_quiet', self.run_quiet))
        for patcher in patchers:
            patcher.start()
            case.addCleanup(patcher.stop)
        self.serve('error', {})

    @staticmethod
    def run_quiet(argv, timeout=15, cwd=None, env=None, stderr=True, label=None):
        """`common.run_quiet` for the two programs, with no process."""
        code, out, err = 0, io.StringIO(), io.StringIO()
        with mock.patch.object(sys, 'argv', list(argv)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                exec(PROGRAM, {'__name__': '__main__'})
            except SystemExit as exc:
                code = exc.code or 0
        keep = code != 0 if stderr == 'on-failure' else stderr
        return code, (out.getvalue() + (err.getvalue() if keep else '')).strip()

    def serve(self, view=None, api=None):
        """Set the answers from now on; None keeps the old one. view: a dict, or `error`."""
        if view is not None:
            self.view.write_text(view if isinstance(view, str) else json.dumps(view),
                                 encoding='utf-8')
        if api is not None:
            self.api.write_text(json.dumps(api), encoding='utf-8')

    def calls(self):
        """The calls since the last look."""
        lines = self.log.read_text(encoding='utf-8').splitlines() if self.log.exists() else []
        self.log.write_text('', encoding='utf-8')
        return [json.loads(line) for line in lines]


class FakeCI:
    """A request with the jobs of one CI run, on a GitHub (`gh`) or a GitLab (`glab`) that keeps its
    state. A test sets the state of a job (`put`). `settle` does what the calls since the last look
    asked for, as the host does it, and returns these requests: [(`cancel` or `retry`, job name)].

    The states: queued, waits, runs, passed, failed, skipped, lost (ended with no runner) and
    cancelled (ended while it ran). `answers`: the errors that the next requests get. A request with
    an error does nothing, but with `works` it does."""
    GITHUB = {'queued': ('queued', None, 0), 'waits': ('waiting', None, 0),
              'runs': ('in_progress', None, 7), 'passed': ('completed', 'success', 7),
              'failed': ('completed', 'failure', 7), 'skipped': ('completed', 'skipped', 0),
              'lost': ('completed', 'cancelled', 0), 'cancelled': ('completed', 'cancelled', 7)}
    GITLAB = {'queued': 'pending', 'waits': 'created', 'runs': 'running', 'passed': 'success',
              'failed': 'failed', 'skipped': 'skipped', 'lost': 'canceled', 'cancelled': 'canceled'}
    OPEN = ('queued', 'waits', 'runs')
    run = 5  # the id of its GitHub run

    def __init__(self, case, tool, sha, **jobs):
        self.host, self.github, self.sha = FakeHost(case, inside=True), tool == 'gh', sha
        self.url = 'https://github.com/o/r/pull/1' if self.github \
            else 'https://gitlab.com/o/r/-/merge_requests/1'
        self.jobs, self.attempt, self.ids, self.clock = {}, 1, 100, 0
        self.optional, self.permitted = set(), set()  # the names of these jobs
        self.refuses = False  # the host does not accept a skipped job that it requires
        self.review = False  # the request needs an approval (`serve` after a change)
        self.error, self.works = None, False
        for name, state in jobs.items():
            self.jobs[name] = {}
            self.put(name, state, new=True)

    def tick(self):
        self.clock += 1
        return f'2026-12-23T10:{self.clock // 60:02}:{self.clock % 60:02}Z'

    def put(self, name, state, new=False):
        """Set the state of a job. new: the host started it again, as a job with a new id."""
        job = self.jobs[name]
        if new:
            self.ids += 1
            job.update(id=self.ids, started=self.tick(), ended=None)
        job['state'] = state
        job['ended'] = None if state in self.OPEN else job['ended'] or self.tick()
        self.serve()

    def serve(self):
        view, api = self.github_answers() if self.github else self.gitlab_answers()
        for path in self.requests():
            api['POST ' + path] = self.error or {}
        self.host.serve(view, api)

    def requests(self):
        """{path of a request: (operation, job name)}. The cancel of a GitHub run names no job."""
        if self.github:
            return {f'repos/o/r/actions/runs/{self.run}/cancel': ('cancel', None),
                    **{f"repos/o/r/actions/jobs/{job['id']}/rerun": ('retry', name)
                       for name, job in self.jobs.items()}}
        return {f"projects/77/jobs/{job['id']}/{op}": (op, name)
                for name, job in self.jobs.items() for op in ('cancel', 'retry')}

    def github_answers(self):
        rows, jobs = [], []
        for name, job in self.jobs.items():
            status, conclusion, runner = self.GITHUB[job['state']]
            times = {'started_at': job['started'], 'completed_at': job['ended']}
            jobs.append({'id': job['id'], 'name': name, 'head_sha': self.sha, 'status': status,
                         'conclusion': conclusion, 'run_attempt': self.attempt, 'runner_id': runner,
                         'run_url': f'https://api.github.com/repos/o/r/actions/runs/{self.run}',
                         'steps': [{'name': 'x'}] if runner else [], **times})
            rows.append({'__typename': 'CheckRun', 'name': name, 'workflowName': 'Tests',
                         'status': status.upper(), 'conclusion': (conclusion or '').upper(),
                         'detailsUrl':
                         f"https://github.com/o/r/actions/runs/{self.run}/job/{job['id']}"})
        nodes = [{'name': name, 'isRequired': name not in self.optional} for name in self.jobs]
        commit = {'oid': self.sha, 'statusCheckRollup': {'contexts': {'nodes': nodes}}}
        request = {'baseRef': {'refUpdateRule': None}, 'commits': {'nodes': [{'commit': commit}]}}
        view = {'state': 'OPEN', 'url': self.url, 'headRefOid': self.sha, 'baseRefName': 'master',
                'mergeable': 'MERGEABLE', 'statusCheckRollup': rows,
                'mergeStateStatus': 'BLOCKED' if self.refuses else 'CLEAN',
                'reviewDecision': 'REVIEW_REQUIRED' if self.review else ''}
        return view, {f'repos/o/r/actions/runs/{self.run}/jobs': {'jobs': jobs},
                      'repos/o/r/rules/branches/master': [],
                      'graphql': {'data': {'repository': {'pullRequest': request}}}}

    def gitlab_answers(self):
        place, jobs = {'id': 5, 'sha': self.sha, 'project_id': 77}, []
        optional = self.permitted | self.optional  # GitLab has one mark for the two
        for name, job in self.jobs.items():
            ran = job['state'] in ('runs', 'passed', 'failed', 'cancelled')
            jobs.append({'id': job['id'], 'name': name, 'status': self.GITLAB[job['state']],
                         'runner': {'id': 7} if ran else None, 'finished_at': job['ended'],
                         'started_at': job['started'] if ran else None,
                         'allow_failure': name in optional, 'pipeline': place})
        states = [job['state'] for name, job in self.jobs.items() if name not in optional]
        status = 'running' if set(states) & set(self.OPEN) else 'failed' if 'failed' in states \
            else 'canceled' if {'lost', 'cancelled'} & set(states) \
            else 'skipped' if set(states) == {'skipped'} else 'success'
        view = {'state': 'opened', 'sha': self.sha, 'project_id': 77, 'target_project_id': 77,
                'source_project_id': 77, 'target_branch': 'master', 'has_conflicts': False,
                'detailed_merge_status': 'not_approved' if self.review else 'mergeable',
                'head_pipeline': {**place, 'status': status}}
        return view, {'projects/77/pipelines/5/jobs': jobs,
                      'projects/77': {'only_allow_merge_if_pipeline_succeeds': True,
                                      'allow_merge_on_skipped_pipeline': not self.refuses}}

    def rerun(self, name):
        """The host starts one job again. GitHub makes a new attempt and copies each other job."""
        self.attempt += 1
        for other in self.jobs if self.github else ():
            self.ids += 1
            self.jobs[other]['id'] = self.ids
        self.put(name, 'queued', new=True)

    def settle(self):
        """Do the requests since the last call. A cancel of a job that runs fails the test."""
        known, sent = self.requests(), []
        for call in self.host.calls():
            if 'POST' not in call or 'graphql' in call:
                continue
            op, name = known[call[-1]]
            sent.append((op, name))
            if self.error and not self.works:
                continue
            busy = [other for other, job in self.jobs.items() if job['state'] in self.OPEN]
            if op == 'cancel':
                for other in busy if self.github else [name]:
                    assert self.jobs[other]['state'] == 'queued', f'the cancel stopped {other}'
                    self.put(other, 'lost')
            else:
                assert not (self.github and busy), f'GitHub refuses a rerun while {busy} are open'
                self.rerun(name)
        return sent


# the CI of a whole flow ---------------------------------------------------------------------------

# between the request helpers and the calls of `test_autopilot_steps.GH`
CI_CALLS = '''\
sys.path.insert(0, {tests!r})
import autopilot_fakegh
autopilot_fakegh.answer_ci(args, prs)
'''


def flow_gh():
    """The source of the `gh` of a whole flow: the requests of `test_autopilot_steps.GH`, and the CI
    of `answer_ci`.

    FAKE_CI_SCRIPT: {part of a head branch: {job name: [states of `FakeCI`]}}. A job takes the first
    state at the first read of its commit, and the next one at each rerun; the last one stays. A head
    with no part has the job `compile`, which passes. FAKE_CI_STATE: the file of `FlowCI`.
    FAKE_REMOTE: the bare remote, for the head commit of each request."""
    from test_autopilot_steps import FAKE_PRS, GH
    calls = CI_CALLS.format(tests=str(Path(__file__).resolve().parent))
    return FAKE_PRS + calls + GH[len(FAKE_PRS):]


def answer_ci(args, prs):
    """Answer one CI call of the `gh` of a whole flow, then exit. Each other call returns, and the
    source of the requests answers it."""
    view = args[:2] == ['pr', 'view'] and 'statusCheckRollup' in args[-1]
    if not view and (args[:1] != ['api'] or 'PATCH' in args):
        return
    host = FlowCI()
    found = host.view(prs, args[2]) if view else host.api(prs, args[1:])
    host.save()
    print(json.dumps(found))
    if isinstance(found, dict) and 'http_error' in found:
        print('gh: {1} (HTTP {0})'.format(*found['http_error']), file=sys.stderr)
        sys.exit(1)
    sys.exit(0)


class CommitCI(FakeCI):
    """The CI of one commit of a whole flow: a `FakeCI` with its fields from the state file, and with
    no host process of its own."""
    KEPT = ('sha', 'url', 'run', 'attempt', 'ids', 'clock', 'jobs')

    def __init__(self, saved):  # not `FakeCI.__init__`: it makes the programs of one request
        vars(self).update(saved, github=True, optional=set(), permitted=set(), refuses=False,
                          review=False)

    @classmethod
    def new(cls, sha, url, run, script):
        ci = cls({'sha': sha, 'url': url, 'run': run, 'attempt': 1, 'ids': run * 1000, 'clock': 0,
                  'jobs': {}})
        for name, states in script.items():
            ci.jobs[name] = {'script': states, 'at': 0}
            ci.put(name, states[0], new=True)
        return ci

    def serve(self):
        pass  # `FlowCI` answers each call itself

    def again(self, name, state=None):
        """The host starts the job again. It takes `state`, or the next one of its script."""
        job = self.jobs[name]
        job['at'] = min(job['at'] + 1, len(job['script']) - 1)
        self.rerun(name)
        self.put(name, state or job['script'][job['at']])

    def cancel(self):
        """Stop the run. A cancel of a job that runs fails the test."""
        for name, job in self.jobs.items():
            if job['state'] in self.OPEN:
                assert job['state'] == 'queued', f'the cancel stopped {name}'
                self.put(name, 'lost')


class FlowCI:
    """The state file FAKE_CI_STATE of the `gh` of a whole flow: the CI of each commit, and the
    `cancel` and `rerun` requests of the driver (`sent`)."""

    def __init__(self, path=None):
        self.path = Path(path or os.environ['FAKE_CI_STATE'])
        found = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        self.commits = {sha: CommitCI(saved) for sha, saved in found.get('commits', {}).items()}
        self.sent = found.get('sent', [])
        self.heads = found.get('heads', {})  # {url: its last head}: a merged branch goes away

    def save(self):
        commits = {sha: {key: getattr(ci, key) for key in CommitCI.KEPT}
                   for sha, ci in self.commits.items()}
        made = self.path.with_name(self.path.name + '.tmp')
        made.write_text(json.dumps({'commits': commits, 'sent': self.sent, 'heads': self.heads}),
                        encoding='utf-8')
        os.replace(made, self.path)

    def commit(self, pr):
        """The CI of the head commit of the request pr now."""
        res = subprocess.run(['git', '--git-dir', os.environ['FAKE_REMOTE'], 'rev-parse', '-q',
                              '--verify', f"refs/heads/{pr['head']}"], capture_output=True, text=True)
        sha = self.heads[pr['url']] = res.stdout.strip() or self.heads[pr['url']]
        if sha not in self.commits:
            path = Path(os.environ['FAKE_CI_SCRIPT'])
            script = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
            jobs = next((jobs for part, jobs in script.items() if part in pr['head']),
                        {'compile': ['passed']})
            self.commits[sha] = CommitCI.new(sha, pr['url'], 5 + len(self.commits), jobs)
        ci = self.commits[sha]
        ci.url = pr['url']
        return ci

    def view(self, prs, url):
        [pr] = [p for p in prs if p['url'] == url]
        view = self.commit(pr).github_answers()[0]
        return {**view, 'state': pr['state'].upper(), 'baseRefName': pr['base']}

    def api(self, prs, words):
        """The answer to `gh api <words>`: the GraphQL rules, the rulesets, the jobs of a run, the
        cancel of a run and the rerun of a job."""
        [path] = [w for w in words if w == 'graphql' or w.startswith('repos/')]
        if path == 'graphql':
            number = next(w for w in words if w.startswith('number=')).partition('=')[2]
            [pr] = [p for p in prs if p['url'].endswith('/' + number)]
            return self.commit(pr).github_answers()[1]['graphql']
        if '/rules/branches/' in path:
            return []
        run = re.fullmatch(r'repos/o/r/actions/runs/(\d+)/(jobs|cancel)', path)
        if run:
            [ci] = [ci for ci in self.commits.values() if ci.run == int(run[1])]
            if run[2] == 'jobs':
                return ci.github_answers()[1][path]
            self.sent.append(['cancel', ci.sha])
            ci.cancel()
            return {}
        rerun = re.fullmatch(r'repos/o/r/actions/jobs/(\d+)/rerun', path)
        for ci in self.commits.values() if rerun else ():
            for name, job in ci.jobs.items():
                if job['id'] == int(rerun[1]):
                    if any(other['state'] in ci.OPEN for other in ci.jobs.values()):
                        return http_error(403, 'the run is not complete')  # as GitHub does
                    self.sent.append(['rerun', ci.sha])
                    ci.again(name)
                    return {}
        return http_error(404, 'Not Found')


class FakeRequest:
    """One request on a GitHub (`gh`) or a GitLab (`glab`) that keeps its draft state and its text. The
    calls of the driver run in the test process, with no program.

    `writes`: the changes that the host made, in order: `draft`, `ready` or `text`. `reads`: the count of
    its answers. `errors`: {`read`, `draft`, `ready` or `text`: the outputs of its failed calls}. A list
    gives one output to each next call, and a text goes to every call."""

    def __init__(self, case, tool, text='', draft=False, state='open'):
        FakeHost(case)  # the driver looks for the program on the PATH
        self.tool, self.text, self.draft, self.state = tool, text, draft, state
        self.url = 'https://github.com/o/r/pull/7' if tool == 'gh' \
            else 'https://gitlab.com/g/s/r/-/merge_requests/7'
        self.writes, self.errors, self.reads = [], {}, 0
        from autopilot_driver import common
        self.real = common.run_quiet
        patcher = mock.patch.object(common, 'run_quiet', self.run_quiet)
        patcher.start()
        case.addCleanup(patcher.stop)

    def run_quiet(self, argv, **kwargs):
        if argv[0] not in ('gh', 'glab'):
            return self.real(argv, **kwargs)
        assert argv[0] == self.tool, argv
        what, change = self.asked(list(argv[1:]))
        errors = self.errors.get(what)
        if errors:
            return 1, errors if isinstance(errors, str) else errors.pop(0)
        if what == 'read':
            self.reads += 1
            return 0, json.dumps(self.view())
        self.writes.append(what)
        vars(self).update(change)
        return 0, ''

    def asked(self, args):
        """(what, the new fields) of one call. A call that the real tool does not know fails the test."""
        if self.tool == 'gh':
            if args[:3] == ['pr', 'view', self.url]:
                return 'read', {}
            if args[:3] == ['pr', 'ready', self.url] and args[3:] in ([], ['--undo']):
                return ('draft', {'draft': True}) if args[3:] else ('ready', {'draft': False})
            start, field = ['api', '--hostname', 'github.com', '-X', 'PATCH', 'repos/o/r/pulls/7',
                            '-f'], 'body='
        else:
            place = ['--repo', 'https://gitlab.com/g/s/r']
            if args == ['mr', 'view', '7', *place, '--output', 'json']:
                return 'read', {}
            for flag, draft in (('--draft', True), ('--ready', False)):
                if args == ['mr', 'update', '7', flag, *place]:
                    return flag[2:], {'draft': draft}
            start, field = ['api', '--hostname', 'gitlab.com', '-X', 'PUT',
                            'projects/g%2Fs%2Fr/merge_requests/7', '-f'], 'description='
        assert args[:-1] == start and args[-1].startswith(field), args
        return 'text', {'text': args[-1][len(field):]}

    def view(self):
        if self.tool == 'gh':
            return {'url': self.url, 'state': self.state.upper(), 'baseRefName': 'master',
                    'isDraft': self.draft, 'headRefOid': 'a' * 40, 'body': self.text}
        return {'web_url': self.url, 'state': 'opened' if self.state == 'open' else self.state,
                'target_branch': 'master', 'draft': self.draft, 'sha': 'a' * 40,
                'description': self.text}

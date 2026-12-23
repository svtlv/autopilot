"""The fake `gh` and `glab` of the end-stage tests, a helper that no test file runs.

`FAKE_CHECKS` is the source of a program that logs its call and prints the answer file. An answer
that is a JSON object with a `state` and no merge state gets a clean one, as a host with no conflict
answers. `run_check` makes one check run, as `gh` prints it. `answer` makes the whole answer, with
the merge state that the host says: `clean`, `conflict` or `unknown`.

A call of `api` gets its answer from the JSON object in the file `FAKE_CI_API`: {path: answer}. The
key of a POST is `POST <path>`. The key of a later GraphQL page is `graphql after <cursor>`. A path
with no answer is an HTTP 404, and `http_error` makes each other error. The fake gives the pages of
a list. As the host does, it gives the jobs of the newest attempt only and the runs of one commit.

`FakeHost` puts both programs on the PATH of one test. With `inside`, the calls of the driver run the
same source in the test process: a test of many answers starts no process. `recorded` reads one file of
`tests/fixtures/ci`: answers of the real hosts, cut to the fields that the driver reads.
"""
import contextlib
import io
import json
import os
from pathlib import Path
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
    known = json.loads(Path(os.environ['FAKE_CI_API']).read_text(encoding='utf-8'))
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
answer = Path(os.environ['FAKE_CI_ANSWER']).read_text()
if answer == 'error':
    print('HTTP 401: bad token secret-token', file=sys.stderr)
    sys.exit(1)
try:
    found = json.loads(answer)
except ValueError:
    found = None
if tool == 'gh' and isinstance(found, dict) and 'state' in found and 'mergeable' not in found:
    found.update(mergeable='MERGEABLE', mergeStateStatus='CLEAN')
    answer = json.dumps(found)
print(answer)
'''


PROGRAM = compile(FAKE_CHECKS, 'fake host tool', 'exec')


def run_check(conclusion='', status='COMPLETED'):
    """A check run of statusCheckRollup, as gh prints it."""
    return {'__typename': 'CheckRun', 'name': 'secret-check-name', 'status': status,
            'conclusion': conclusion}


def answer(*rows, state='OPEN', merge='clean', head=None):
    """The JSON answer of `gh pr view`: the check runs and the merge state that the host says."""
    mergeable, status = MERGE_FIELDS[merge]
    found = {'state': state, 'statusCheckRollup': list(rows), 'mergeable': mergeable,
             'mergeStateStatus': status}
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

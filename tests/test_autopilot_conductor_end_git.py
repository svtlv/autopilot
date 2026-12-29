"""The scenario of Story 12 with real Git: the conductor takes an epic from its ready stories to the
epic pull request and the end of the flow, with no worker and no chat.

The driver code is real: `design start`, the story worktrees, the plan and run sessions under their
supervisors, `publish.publish_run`, `epicmerge.merge_step`, the cleanup, the decision sessions and
`steps.publish_epic`. The repository, its bare remote and the worktrees are real too. Only these
programs are fakes:

    ralphex   writes the plan of a story, and a run writes the files of FAKE_WORK and commits them
    claude    the decision model: it reads its job file, then fixes and publishes with the command
              that the job names. It merges no story
    gh        keeps the requests in a file. Its check reads the pushed commit in the bare remote:
              each Python file of src/ must compile
    ssh       serves the bare remote for `git@github.com:o/r.git` (the fixture EpicRepo), so
              `remotes.remote_host` finds GitHub with no patch

Note: a check passes after a failure only when a new commit is on the remote, so the second result
of a failed check shows a real fix and a real second publish.

The test makes the passes of the conductor (`Conductor.step`) in this process. The real conductor
process is in test_autopilot_conductor_kill, and the unit tests of the end stages are in
test_autopilot_conductor_end. No program of this computer with the name gh, glab, claude or codex is
on the PATH of these tests.

It starts real processes and makes real repositories, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import functools
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    ciwait, common, conductasks, conductci, conductend, conductor, conductrec, creation, decide,
    epicmerge, flows, flowtext, jobs, prhost, publish, questions, retry, sessions, side, steps,
    wake)
import autopilot_route  # noqa: E402
from autopilot_endtoend import EndToEnd  # noqa: E402
from test_autopilot import python_tool  # noqa: E402
from test_autopilot_design import COMPLETE  # noqa: E402
from test_autopilot_flows import DESIGN, DRIVER, git  # noqa: E402
from test_autopilot_steps import EPIC, FAKE_PRS, GH, request_tool  # noqa: E402

WAIT_S = 600  # for all passes of one test: a busy machine needs minutes for its processes
CHAIN = re.sub(r'### Story 1 .*?(?=## 5\.)', '''### Story 1 — Crawler catalog
**Depends on:** none

- **Done when:** the crawler reads its channels from the database.

### Story 2 — Digest setups
**Depends on:** 1

- **Done when:** the seeded setup holds every current source.

''', COMPLETE, flags=re.S)  # B (2) needs A (1)
PARALLEL = CHAIN.replace('**Depends on:** 1\n', '**Depends on:** none\n')
CATALOG = {'src/catalog.py': "CHANNELS = ['news']\n"}
SETUPS = {'src/setups.py': 'def setups():\n    return 1\n'}
BROKEN = {'src/setups.py': 'def setups(:\n    return 1\n'}  # the check of the fake gh fails

RUNNER = '''\
import json, os, re, subprocess, sys
from pathlib import Path
args = [a for a in sys.argv[1:] if a != '--no-color']
if args == ['--version']:
    print('ralphex v1.7.0-windows.8')
    sys.exit(0)
work = json.loads(Path(os.environ['FAKE_WORK']).read_text(encoding='utf-8'))
if args[0] == '--plan':
    sid = re.match(r'Story (\\w+) ', args[1]).group(1)
    plan = Path('docs/plans', f'20261210-story-{sid}.md')
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(f'# Plan: Story {sid}\\n\\n### Task 1: Write the code\\n\\n'
                    + ''.join(f'- [ ] write {name}\\n' for name in work[sid]))
    print(f'plan creation completed in 1s, created {plan.as_posix()}')
    sys.exit(0)
plan = Path(args[0])
sid = plan.stem.rsplit('-', 1)[1]
print('--- task iteration 1 ---', flush=True)
for name, text in work[sid].items():
    Path(name).parent.mkdir(parents=True, exist_ok=True)
    Path(name).write_text(text)
plan.write_text(plan.read_text().replace('- [ ]', '- [x]'))
subprocess.run(['git', 'add', '-A'], check=True, capture_output=True)
subprocess.run(['git', 'commit', '-qm', f'Task 1: story {sid}'], check=True, capture_output=True)
'''
MODEL = '''\
import json, os, re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('cli 0.169.0')
    sys.exit(0)
if 'auth' in sys.argv:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)


def find(pattern, text):
    return re.search(pattern, text, re.M).groups()


def git(*argv, check=True):
    subprocess.run(['git', *argv], check=check, capture_output=True)


def ap(words):
    res = subprocess.run([*driver, *words.split()], capture_output=True, text=True,
                         encoding='utf-8')
    log['commands'].append([words.split()[0], res.returncode,
                            json.loads(res.stdout.strip().splitlines()[-1])])


[path] = find('job file (.+) and do exactly', ' '.join(sys.argv))
job = Path(path).read_text(encoding='utf-8')
[event] = find('^- event: (.+)$', job)
driver = find('^- `"(.+?)" "(.+?)" flow status`$', job)
log = {'event': event, 'cwd': os.getcwd(), 'commands': []}
if event == 'ci-failed':
    for file in Path('src').glob('*.py'):
        file.write_text(file.read_text().replace('(:', '():'))
    git('commit', '-qam', 'fix: the syntax of the setups')
else:
    [branch] = find(r'^Merge (\\S+) into the story branch', job)
    git('merge', branch, check=False)
    for name in re.findall(r'^- (src/\\S+)$', job, re.M):  # keep the work of both stories
        lines = Path(name).read_text().splitlines(keepends=True)
        Path(name).write_text(''.join(
            line for line in lines if not line.startswith(('<<<<<<<', '=======', '>>>>>>>'))))
        git('add', name)
    git('commit', '-q', '--no-edit')
ap(*find(r'AP (publish \\S+ --step \\S+)\\.$', job))
with open(os.environ['FAKE_MODEL_CALLS'], 'a', encoding='utf-8') as f:
    f.write(json.dumps(log) + '\\n')
[result] = find('Write exactly one JSON object to `(.+)`:$', job)
Path(result).write_text(json.dumps({'outcome': 'fixed', 'summary': 'fixed and published'}))
'''
# the fake gh of test_autopilot_steps, and its check: `pr view URL --json state,statusCheckRollup`. The
# check is required, and the base branch has no rulesets. The file FAKE_CI_DOWN makes one view fail
CHECKED_GH = FAKE_PRS + '''
import subprocess


def check(head):
    """(commit, verdict): each Python file of src/ in the pushed commit of head must compile."""
    def git(*argv):
        return subprocess.run(['git', '--git-dir', os.environ['FAKE_REMOTE'], *argv], check=True,
                              capture_output=True, text=True, encoding='utf-8').stdout
    sha, verdict = git('rev-parse', f'refs/heads/{head}').strip(), 'SUCCESS'
    for name in git('ls-tree', '-r', '--name-only', sha, 'src/').split():
        try:
            compile(git('show', f'{sha}:{name}'), name, 'exec')
        except SyntaxError:
            verdict = 'FAILURE'
    return sha, verdict


if args[:1] == ['api'] and 'PATCH' not in args:
    if args[-1] == 'graphql' or 'graphql' in args:
        number = next(a for a in args if a.startswith('number=')).partition('=')[2]
        [pr] = [p for p in prs if p['url'].endswith(f'/{number}')]
        commit = {'oid': check(pr['head'])[0], 'statusCheckRollup': {'contexts': {
            'nodes': [{'name': 'compile', 'isRequired': True}]}}}
        print(json.dumps({'data': {'repository': {'pullRequest': {
            'baseRef': {'refUpdateRule': None}, 'commits': {'nodes': [{'commit': commit}]}}}}}))
    else:
        print('[]')
    sys.exit(0)
if args[:2] == ['pr', 'view'] and 'statusCheckRollup' in args[-1]:
    down = Path(os.environ.get('FAKE_CI_DOWN') or 'none')
    if down.exists():
        down.unlink()
        sys.exit(1)
    [pr] = [p for p in prs if p['url'] == args[2]]
    sha, verdict = check(pr['head'])
    with open(os.environ['FAKE_CI_CALLS'], 'a') as f:
        f.write(json.dumps([args[2], sha, verdict]) + '\\n')
    print(json.dumps({'state': pr['state'].upper(), 'statusCheckRollup': [
        {'name': 'compile', 'status': 'COMPLETED', 'conclusion': verdict}],
        'mergeable': 'MERGEABLE', 'mergeStateStatus': 'CLEAN', 'headRefOid': sha,
        'baseRefName': pr['base'], 'url': pr['url']}))
    sys.exit(0)
''' + GH[len(FAKE_PRS):]


class Killed(BaseException):
    """A kill of the conductor at one point (no `except Exception` catches it)."""


@functools.lru_cache(maxsize=None)
def tool_path():
    """The PATH of this computer with no request tool and no model CLI: no real one can start."""
    path = os.environ['PATH']
    for name in ('gh', 'glab', 'claude', 'codex'):
        path = autopilot_fence.path_without(name, path)
    return path


def lines(path):
    """The JSON lines that a fake program wrote."""
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] \
        if path.exists() else []


class EndGitCase(EndToEnd):
    """The repository of EndToEnd (bare remote, fake ssh), the fake programs of this file and a
    conductor object of this process."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {'PATH': tool_path()})
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()
        base = Path(self.tmp.name)
        Path(self.env['AUTOPILOT_CLI']).write_text(f'#!{sys.executable}\n' + RUNNER,
                                                   encoding='utf-8')
        python_tool(base / 'model-clis' / 'claude', MODEL)
        request_tool(base / 'bin', 'gh', CHECKED_GH)
        self.work_file, self.ci_calls = base / 'work.json', base / 'ci.jsonl'
        self.model_calls = base / 'model.jsonl'
        self.env.update(FAKE_WORK=str(self.work_file), FAKE_CI_CALLS=str(self.ci_calls),
                        FAKE_MODEL_CALLS=str(self.model_calls), FAKE_REMOTE=str(self.remote),
                        FAKE_PR_STATE=str(base / 'prs.json'), FAKE_CI_DOWN=str(base / 'down'))
        del self.env[conductend.SWITCH]  # the end stages are on
        self.procs, self.deliver = [], mock.Mock()
        real = jobs.launch_job

        def launch_job(*args, **kwargs):  # keep the handle: the supervisor is a child of the test
            job = real(*args, **kwargs)
            self.procs.append(job.proc)
            return job
        for patcher in (
                # the conductor of this process has the environment of the driver commands
                mock.patch.dict(os.environ, self.env, clear=True),
                mock.patch.object(jobs, 'launch_job', launch_job),
                mock.patch.object(ciwait, 'POLL_S', 0),       # each pass makes a lookup
                mock.patch.object(wake, 'deliver', self.deliver),
                mock.patch.object(sys, 'stdout', io.StringIO())):  # the log of the conductor
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.end_sessions)
        for name in ('gh', 'claude', 'codex'):  # a real one costs money or writes to GitHub
            self.assertTrue(Path(shutil.which(name)).is_relative_to(base), name)

    def end_sessions(self):
        """Stop what a failed test left, then wait for each supervisor: it writes into the folder
        that the test removes."""
        for sdir in (self.state / 'sessions').glob('*'):
            if (common.read_json(sdir / 'state.json', {}) or {}).get('status') \
                    not in sessions.ENDED:
                self.ap('stop', sdir.name, ok=False)
        for proc in self.procs:
            proc.wait(timeout=60)

    # the conductor ------------------------------------------------------------------------------

    def begin(self, work, epic=CHAIN):
        """The flow after a real `design start`. work: {story: {file: text}}, what the runner
        writes for each story."""
        self.work_file.write_text(json.dumps(work), encoding='utf-8')
        self.flow, _ = self.start(epic)
        self.epic = self.epic_wt(self.flow)
        conductrec.update(self.flow, pid=os.getpid(), token=common.own_token(), state='running',
                          stage='stories', step='stories')
        self.conductor = None
        self.new_conductor()

    def new_conductor(self):
        if self.conductor:
            self.conductor.leases.close()
        self.conductor = conductor.Conductor(self.flow, 'test')
        self.addCleanup(self.conductor.leases.close)

    def passes(self, test=lambda: False):
        """The passes of the conductor until test() is true (None) or the conductor ends (its
        result). A new conductor follows each kill."""
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            try:
                out = self.conductor.step()
            except Killed:
                self.new_conductor()
                continue
            if out is not None or test():
                return out
            time.sleep(0.1)
        self.fail(f'the end did not come in {WAIT_S} s: {self.record()}')

    def record(self):
        return conductrec.read(self.flow)

    def story_record(self, sid):
        return conductrec.story(self.record(), sid)

    def commit_record(self, sid):
        """The CI record of the published commit of the story."""
        return conductrec.commit(self.record(), self.step_info(sid)['published_sha'])

    def host_retries(self, count):
        """The wait ends after `count` more failed reads in a row, with no time between them."""
        real = retry.ci_limits
        patcher = mock.patch.object(
            retry, 'ci_limits', lambda flow: real(flow)._replace(retries=count, delay=0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def step_info(self, sid):
        return self.flow_json(self.flow)['steps'][sid]

    def notes(self):
        entries = common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
        return [e['text'] for e in entries if e.get('kind') == 'note']

    def decisions(self):
        """(event, story, state, outcome, starts) of each decision of the flow."""
        root = decide.decisions_dir(self.flow)
        found = [common.read_json(d / 'decision.json') for d in sorted(root.iterdir())
                 if decide.ID_RE.fullmatch(d.name)] if root.is_dir() else []
        return [(r['event'], r['story'], r['state'], r['outcome'], len(r['starts']))
                for r in found]

    # what the end stages left -------------------------------------------------------------------

    def creates(self):
        """(head, base, draft) of each `gh pr create`."""
        return [(c[c.index('--head') + 1], c[c.index('--base') + 1], '--draft' in c)
                for c in self.gh() if c[:2] == ['pr', 'create']]

    def epic_log(self, *options):
        """The subjects of the first-parent line of the integration branch, the oldest first."""
        return git(self.epic, 'log', '--first-parent', '--reverse', '--format=%s', *options,
                   EPIC).splitlines()

    def assert_story_ended(self, sid):
        """The story is merged and published, and its worktree and its branches are gone."""
        step = self.step_info(sid)
        self.assertEqual((step['state'], self.story_record(sid)['stage']), ('done', 'ended'))
        self.assertTrue(step['cleaned'], step)
        self.assertFalse(Path(step['worktree']).exists())
        self.assertIsNone(self.remote_sha(step['branch']))
        self.assertEqual(git(self.repo, 'branch', '--list', step['branch']), '')
        git(self.epic, 'merge-base', '--is-ancestor', step['published_sha'], EPIC)

    def assert_flow_done(self):
        """The flow ended: its work is on the remote, and no worker, chat or question was needed.
        `flow next` ends with `FLOW done`."""
        info = self.flow_json(self.flow)
        self.assertEqual(info['state'], flows.DONE)
        self.assertEqual(set(info['workers']), {'driver'})
        self.deliver.assert_not_called()
        self.assertEqual(self.remote_sha(EPIC), git(self.epic, 'rev-parse', EPIC))
        moved = f'docs/designs/completed/{Path(DESIGN).name}'
        self.assertEqual(info['design']['path'], moved)
        self.assertIn(moved, git(self.epic, 'ls-tree', '-r', '--name-only', EPIC).splitlines())
        res = subprocess.run([sys.executable, str(DRIVER), 'flow', 'next', '--flow', self.flow,
                              '--timeout', '5'], cwd=self.repo, env=self.env, capture_output=True,
                             text=True, encoding='utf-8', timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip().splitlines()[-1], flowtext.FLOW_DONE)


class Scenario(EndGitCase):
    """"Done when" of Story 12: from the ready stories to `FLOW done`."""

    def test_two_stories_with_a_ci_fix_reach_the_epic_pull_request(self):
        self.begin({'1': CATALOG, '2': BROKEN})
        self.passes(lambda: self.step_info('1')['state'] == 'done')
        self.assertEqual((self.step_info('2')['state'], self.decisions()), ('queued', []))
        out = self.passes()
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual(self.record()['state'], 'done')
        one, two = self.step_info('1'), self.step_info('2')
        # story 2 started from the merge of story 1
        git(self.epic, 'merge-base', '--is-ancestor', one['merged_sha'], two['forked_from'])
        # one request for each story into the integration branch, then the one of the epic
        self.assertEqual(self.creates(), [
            (one['branch'], EPIC, False), (two['branch'], EPIC, False),
            (EPIC, self.branch, False)])
        # the check of story 2 failed once, and a new commit on the remote passed it; the gate of
        # the epic read the final request too: the flow is `done` only after its checks passed
        checks = lines(self.ci_calls)
        epic_pr = self.flow_json(self.flow)['epic']['pr']
        self.assertEqual(dict((url, verdict) for url, _, verdict in checks),
                         {one['pr']: 'SUCCESS', two['pr']: 'SUCCESS', epic_pr: 'SUCCESS'})
        [broken] = {sha for _, sha, verdict in checks if verdict == 'FAILURE'}
        self.assertNotEqual(broken, two['published_sha'])
        self.assertEqual(git(self.epic, 'rev-parse', f"{two['published_sha']}^"), broken)
        self.assertEqual(self.decisions(), [('ci-failed', '2', 'settled', 'fixed', 1)])
        [call] = lines(self.model_calls)
        self.assertEqual(Path(call['cwd']).resolve(), Path(two['worktree']).resolve())
        [(command, code, published)] = call['commands']
        self.assertEqual((command, code, published['pr']['created'], published['pr']['url']),
                         ('publish', 0, False, two['pr']))
        # one merge and one table commit for each story, then the design in its completed folder
        self.assertEqual(self.epic_log('-5')[:4], [
            f"Merge story 1: Crawler catalog ({one['pr']})", 'docs(epic): story 1 done',
            f"Merge story 2: Digest setups ({two['pr']})", 'docs(epic): story 2 done'])
        self.assertEqual((self.epic / 'src/setups.py').read_text(encoding='utf-8'),
                         SETUPS['src/setups.py'])
        self.assert_story_ended('1')
        self.assert_story_ended('2')
        # the text of the epic pull request comes from the driver: the goal and the story table
        create = [c for c in self.gh() if c[:2] == ['pr', 'create']][-1]
        body = create[create.index('--body') + 1]
        self.assertIn('Every user gets their own digests.', body)
        for sid, step in (('1', one), ('2', two)):
            self.assertIn(f"| {sid} | {step['title']} | done | {step['pr']} | "
                          f"{step['merged_sha'][:12]} |", body)
        epic = self.flow_json(self.flow)['epic']
        saved = {k: v for k, v in self.record()['epic'].items() if k != 'synced'}
        self.assertEqual(saved, {'pr': epic['pr'], 'ask': None})
        self.assertEqual(flows.flow_questions(self.flow), [])
        self.assert_flow_done()

    def test_a_conflict_of_two_stories_gets_its_decision_and_merges(self):
        sources = {sid: {'src/sources.py': f"{name} = ['{name.lower()}']\n"}
                   for sid, name in (('1', 'RSS'), ('2', 'TELEGRAM'))}
        self.begin(sources, PARALLEL)
        out = self.passes()
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        # the story that merged second has the conflict: each of the two can be the second one
        [(event, sid, state, outcome, starts)] = self.decisions()
        self.assertEqual((event, state, outcome, starts),
                         ('merge-conflict', 'settled', 'fixed', 1))
        other = {'1': '2', '2': '1'}[sid]
        history = [(h['from'], h['to']) for h in self.step_info(sid)['history']]
        self.assertEqual(history[-4:], [('running', 'merging'), ('merging', 'blocked'),
                                        ('blocked', 'merging'), ('merging', 'done')])
        self.assertNotIn('blocked', [h['to'] for h in self.step_info(other)['history']])
        [call] = lines(self.model_calls)
        self.assertEqual([(command, code) for command, code, _ in call['commands']],
                         [('publish', 0)])
        # the conductor merged the resolution, and only after its checks passed on the host
        step = self.step_info(sid)
        self.assertIn([step['pr'], step['published_sha'], 'SUCCESS'], lines(self.ci_calls))
        self.assertEqual((self.commit_record(sid)['result'], self.commit_record(sid)['strict']),
                         ('passed', True))
        [rec] = [common.read_json(path) for path in
                 decide.decisions_dir(self.flow).glob('d*/decision.json')]
        self.assertNotEqual(rec['story_sha'], step['published_sha'])
        git(self.epic, 'merge-base', '--is-ancestor', rec['epic_head'], step['published_sha'])
        notes = self.notes()
        self.assertLess(notes.index(f'the merge of story {sid} stopped on a conflict'),
                        notes.index(f'story {sid} waits for the checks of its published commit'))
        self.assertEqual(notes.count(f'the conductor merged story {sid}'), 1)
        self.assertEqual([s.split(':')[0] for s in self.epic_log('-5')[:4]],
                         [f'Merge story {other}', 'docs(epic)', f'Merge story {sid}', 'docs(epic)'])
        text = (self.epic / 'src/sources.py').read_text(encoding='utf-8')
        self.assertEqual(sorted(text.splitlines()), ["RSS = ['rss']", "TELEGRAM = ['telegram']"])
        self.assertEqual((len(self.creates()), self.creates()[-1]),
                         (3, (EPIC, self.branch, False)))
        self.assert_story_ended('1')
        self.assert_story_ended('2')
        self.assertEqual(flows.flow_questions(self.flow), [])
        self.assert_flow_done()

    def test_a_request_that_the_user_merges_on_the_host_holds_no_story(self):
        self.begin({'1': CATALOG, '2': SETUPS})
        self.passes(lambda: self.story_record('1')['stage'] == 'ci')
        branch, clone = self.step_info('1')['branch'], Path(self.tmp.name) / 'user'
        git(self.tmp.name, 'clone', '-q', '-b', EPIC, str(self.remote), str(clone))
        git(clone, 'merge', '-q', '--no-ff', '-m', 'Merge pull request #11', f'origin/{branch}')
        git(clone, 'push', '-q', 'origin', EPIC)  # the host keeps the branch of the story
        requests = Path(self.env['FAKE_PR_STATE'])
        requests.write_text(requests.read_text(encoding='utf-8').replace('"open"', '"merged"'),
                            encoding='utf-8')
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual(self.commit_record('1')['result'], 'merged')
        self.assertEqual([s.split(' (')[0] for s in self.epic_log('-5')[:4]], [
            'Merge pull request #11', 'docs(epic): story 1 done',
            'Merge story 2: Digest setups', 'docs(epic): story 2 done'])
        for sid in ('1', '2'):
            self.assert_story_ended(sid)
        self.assertEqual((self.decisions(), flows.flow_questions(self.flow)), ([], []))
        self.assert_flow_done()

    def test_a_conflict_that_the_user_merges_on_the_host_holds_no_story(self):
        self.begin({sid: {'src/sources.py': f"{name} = ['{name.lower()}']\n"}
                    for sid, name in (('1', 'RSS'), ('2', 'TELEGRAM'))}, PARALLEL)

        def asked():
            return [sid for sid, story in (self.record().get('stories') or {}).items()
                    if (story.get('ask') or {}).get('why') == conductend.MERGE]
        with mock.patch.object(retry, 'story_start_limit', return_value=(0, 'default')):  # the user resolves it
            self.assertIsNone(self.passes(asked))
        [sid] = asked()
        branch, clone = self.step_info(sid)['branch'], Path(self.tmp.name) / 'user'
        git(self.tmp.name, 'clone', '-q', '-b', branch, str(self.remote), str(clone))
        git(clone, 'merge', '-q', '-X', 'ours', '-m', 'resolve the conflict', f'origin/{EPIC}')
        git(clone, 'switch', '-q', EPIC)
        git(clone, 'merge', '-q', '--no-ff', '-m', 'Merge pull request #12', branch)
        git(clone, 'push', '-q', 'origin', EPIC, branch)  # the host keeps the branch of the story
        [q] = flows.flow_questions(self.flow)
        questions.answer(q['qid'], choice=q['options'].index(conductend.TRY_AGAIN) + 1)
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual([s.split(' (')[0] for s in self.epic_log('-4')[1:3]], [
            'Merge pull request #12', f'docs(epic): story {sid} done'])
        for story in ('1', '2'):
            self.assert_story_ended(story)
        self.assertEqual(len(self.creates()), 3)  # no second request for the story
        self.assertEqual((self.decisions(), len(flows.flow_questions(self.flow))), ([], 1))
        self.assert_flow_done()

    def test_a_missing_gh_merges_nothing(self):
        self.begin({'1': CATALOG, '2': SETUPS})
        self.host_retries(1)
        # `design start` refuses a repository with no gh (`steps.publish_access`): it goes after it
        for path in (Path(self.tmp.name) / 'bin').glob('gh*'):
            path.unlink()
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        one, two = self.step_info('1'), self.step_info('2')
        self.assertEqual((one.get('pr'), one['pr_skipped']), (None, publish.NO_TOOL))
        self.assertEqual((one['state'], one['no_proof'], one['last_look']),
                         ('blocked', one['published_sha'], True))
        self.assertEqual((two['state'], two['blocked_by']), ('blocked', ['1']))
        self.assertEqual(self.remote_sha(one['branch']), one['published_sha'])  # its work is there
        self.assertNotIn('Merge story 1', ' '.join(self.epic_log()))
        self.assertEqual((lines(self.ci_calls), self.decisions(), flows.flow_questions(self.flow)),
                         ([], [], []))
        [problem] = retry.problems(self.flow).values()
        self.assertEqual((problem['what'], problem['state']),
                         (conductasks.WITH_NO_PROOF[conductasks.NO_REQUEST][0], 'open'))
        info = self.flow_json(self.flow)  # no story is merged: the flow ends with no final request
        self.assertEqual((info['state'], info['result'], info['epic'].get('pr')),
                         ('done', 'incomplete', None))
        # the manual command gives no way around the proof
        with self.assertRaisesRegex(flows.FlowError, 'no check result permits the merge'):
            epicmerge.merge_step(self.flow, '1')
        self.assertEqual(self.step_info('1')['state'], 'blocked')

    def test_the_last_look_merges_the_story_and_its_dependent_story_runs(self):
        self.begin({'1': CATALOG, '2': SETUPS})
        self.host_retries(0)
        Path(self.env['FAKE_CI_DOWN']).write_text('', encoding='utf-8')  # the first read fails
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        one, two = self.step_info('1'), self.step_info('2')
        self.assertEqual([h['to'] for h in one['history']][-3:], ['blocked', 'merging', 'done'])
        self.assertEqual([key for key in flows.NO_PROOF if key in one], [])
        self.assertEqual(self.epic_log('-5')[:4], [
            f"Merge story 1: Crawler catalog ({one['pr']})", 'docs(epic): story 1 done',
            f"Merge story 2: Digest setups ({two['pr']})", 'docs(epic): story 2 done'])
        self.assertEqual([p['state'] for p in retry.problems(self.flow).values()], ['solved'])
        for sid in ('1', '2'):
            self.assert_story_ended(sid)
        self.assertEqual((self.decisions(), flows.flow_questions(self.flow)), ([], []))
        self.assert_flow_done()


class CleanUp(EndGitCase):
    """The end of the flow removes the merged work that is still there."""

    def side_task(self):
        """A `done` side task with a worktree, whose work is in the epic branch: (folder, branch)."""
        autopilot_route.no_router(self)
        out = side.start(self.flow, 'write it', 'claude', worktree=True)
        with side.edit(self.flow) as tasks:
            tasks[out['id']]['state'] = 'done'
        return Path(out['work']['path']), out['work']['branch']

    def dirty_story(self):
        """Story 1 merges with a file in its worktree that is not committed: the path of the file."""
        self.passes(lambda: self.story_record('1')['stage'] == 'ci')
        path = Path(self.step_info('1')['worktree']) / 'notes.txt'
        path.write_text('mine\n', encoding='utf-8')
        self.passes(lambda: self.story_record('1')['stage'] == 'ended')
        self.assertTrue(path.is_file())
        return path

    def worktrees(self):
        return {Path(line.partition(' ')[2]).resolve() for line
                in git(self.repo, 'worktree', 'list', '--porcelain').splitlines()
                if line.startswith('worktree ')}

    def branches(self):
        """(the local branches, the branches of the remote)."""
        return tuple(set(git(folder, 'for-each-ref', '--format=%(refname:short)',
                             'refs/heads').split()) for folder in (self.repo, self.remote))

    def assert_complete(self):
        info, [final] = self.flow_json(self.flow), [
            row for row in json.loads(Path(self.env['FAKE_PR_STATE']).read_text(encoding='utf-8'))
            if row['head'] == EPIC]
        self.assertEqual((info['result'], final['draft'], final['state']), ('complete', False, 'open'))
        self.assert_flow_done()

    def test_a_successful_epic_leaves_only_the_request_and_its_branch_and_worktree(self):
        self.begin({'1': CATALOG, '2': SETUPS})
        folder, branch = self.side_task()
        self.dirty_story().unlink()  # the owner removes the file before the end
        self.assertIn(branch, self.branches()[0])
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual(self.worktrees(), {self.repo.resolve(), self.epic.resolve()})
        self.assertEqual(self.branches(), ({self.branch, EPIC},) * 2)
        self.assertFalse(folder.exists())
        for sid in ('1', '2'):
            self.assert_story_ended(sid)
        self.assert_complete()

    def test_a_dirty_story_worktree_stays_and_the_request_is_ready(self):
        self.begin({'1': CATALOG, '2': SETUPS})
        path = self.dirty_story()
        self.assertEqual(self.passes(), {'flow': self.flow, 'conductor': 'done'})
        one = self.step_info('1')
        self.assertEqual(path.read_text(encoding='utf-8'), 'mine\n')
        self.assertEqual(self.worktrees(), {self.repo.resolve(), self.epic.resolve(),
                                            Path(one['worktree']).resolve()})
        self.assertEqual(self.branches(), ({self.branch, EPIC, one['branch']},) * 2)
        [entry] = [e for e in creation.entries(self.flow_json(self.flow))
                   if e['branch'] == one['branch']]
        self.assertEqual(entry['cleanup']['worktree'], 'changes')
        self.assertEqual(retry.problems(self.flow), {})
        self.assert_complete()


class KilledWithRealGit(EndGitCase):
    """A kill in each end stage, at a point that no journal and no record knows yet. The next
    conductor goes on with the real state of Git and of the host."""

    def kill_after(self, target, name):
        """The first call of target.name does its whole effect, and then a kill comes."""
        real = getattr(target, name)

        def call(*args, **kwargs):
            out = real(*args, **kwargs)
            if name not in self.kills:
                self.kills.append(name)
                raise Killed(name)
            return out
        patcher = mock.patch.object(target, name, call)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_kill_in_each_end_stage_publishes_and_merges_once(self):
        self.kills = []
        for target, name in (
                (prhost, 'create_pr'),        # the request of story 1 is open
                (publish, 'publish_run'),     # the publish is complete
                (conductci, 'poll'),          # the checks have a result
                (epicmerge, 'merge_commit'),  # the merge commit is in the integration branch
                (epicmerge, 'push_branch'),   # the merge is on the remote
                (epicmerge, 'merge_step'),    # the story is done
                (prhost, 'open_pr')):         # the request of the epic is open
            self.kill_after(target, name)
        self.begin({'1': CATALOG, '2': SETUPS})
        out = self.passes()
        self.assertEqual(out, {'flow': self.flow, 'conductor': 'done'})
        self.assertEqual(self.kills, ['create_pr', 'publish_run', 'poll', 'merge_commit',
                                      'push_branch', 'merge_step', 'open_pr'])
        one, two = self.step_info('1'), self.step_info('2')
        self.assertEqual(self.creates(), [
            (one['branch'], EPIC, False), (two['branch'], EPIC, False),
            (EPIC, self.branch, False)])
        self.assertEqual(self.epic_log('-5')[:4], [
            f"Merge story 1: Crawler catalog ({one['pr']})", 'docs(epic): story 1 done',
            f"Merge story 2: Digest setups ({two['pr']})", 'docs(epic): story 2 done'])
        for sid in ('1', '2'):
            self.assert_story_ended(sid)
            done = [h for h in self.step_info(sid)['history'] if h['to'] == 'done']
            self.assertEqual(len(done), 1)
        self.assertEqual((self.decisions(), flows.flow_questions(self.flow)), ([], []))
        self.assert_flow_done()


if __name__ == '__main__':
    unittest.main()

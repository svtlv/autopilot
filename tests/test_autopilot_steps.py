"""Autopilot 2: the integration branch epic/<slug>, story worktrees, merges and the final PR."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autopilot import fake_ssh, python_tool  # noqa: E402
from test_autopilot_design import COMPLETE, OLD  # noqa: E402
from test_autopilot_flows import DESIGN, FlowRepo, git  # noqa: E402
from autopilot_driver import (  # noqa: E402
    cicommit, ciwait, common, conductasks, conductci, conductepic, conductpush, conductrec,
    decidecheck, design, designstart, epicdirty, epicmerge, flowclean, flowdone, flows, hostenv,
    journal, netwait, place, prhost, publish, publishrecord, rebuild, remotes, report, reportfacts,
    steps, termreport)
from autopilot_driver.supervisor import decision  # noqa: E402

# a complete design with two parallel stories and one that needs both
SMALL = re.sub(r'### Story 1 .*?(?=## 5\.)', '''### Story 1 — Crawler catalog
**Depends on:** none

- **Done when:** the crawler reads its channels from the database.

### Story 2 — Digest setups
**Depends on:** none

- **Done when:** the seeded setup holds every current source.

### Story 3 — CoreAI wiring
**Depends on:** 1, 2

- **Done when:** the seeded setup runs through the new path.

''', COMPLETE, flags=re.S)
# eight stories without dependencies: all may start at once
FLAT = re.sub(r'\*\*Depends on:\*\* .*', '**Depends on:** none', COMPLETE)
EPIC = 'epic/digest'
NO_CHAT = SimpleNamespace(add_chat=lambda env: None)  # a supervisor with no team chat
PLAN = '''# Plan: Crawler catalog

## Overview

Read the sources from the database.

## Implementation Steps

### Task 1: Store the sources

- [ ] add the table
- [ ] run the tests
'''
# gh: auth status, pr list and pr view (an open PR into FAKE_PR_BASE), pr create (a new URL
# each time), pr ready (also with --undo) and the api call that writes the text of a request. With
# FAKE_PR_STATE (a JSON file) the requests persist: pr create stores one, pr list and pr view read
# them, and pr ready and api change one. A request has a `state` (open, closed or merged), a
# `created` time, an `oid` (its head commit), a `body` and `fork`. With no `oid`, the head is the
# head branch on FAKE_REMOTE, as a real host shows it (`seen` keeps it for a deleted branch).
# FAKE_GH_LOOKUP_FAILS makes pr list and pr view fail. The first FAKE_PR_CREATE_ERRORS creates
# fail with the output FAKE_PR_CREATE_ERROR. FAKE_NO_DRAFTS is a host with no draft requests.
FAKE_PRS = '''\
import json, os, subprocess, sys, time
from pathlib import Path
args = sys.argv[1:]
store = os.environ.get('FAKE_PR_STATE')
prs = json.loads(Path(store).read_text()) if store and Path(store).exists() else []


def save():
    if store:
        Path(store + '.tmp').write_text(json.dumps(prs))
        os.replace(store + '.tmp', store)


def opt(name):
    return args[args.index(name) + 1] if name in args else None


def of(head, every=False):
    return [p for p in prs if p['head'] == head and (every or p['state'] == 'open')]


def number(p):
    return p['url'].rsplit('/', 1)[-1]


def head_of(p):
    remote = os.environ.get('FAKE_REMOTE')
    # a closed or merged request keeps its last head
    if p.get('oid') or not remote or p['state'] != 'open' and p.get('seen'):
        return p.get('oid') or p.get('seen')
    res = subprocess.run(['git', '--git-dir', remote, 'rev-parse', '-q', '--verify',
                          f"refs/heads/{p['head']}"], capture_output=True, text=True)
    if res.stdout.strip() and res.stdout.strip() != p.get('seen'):
        p['seen'] = res.stdout.strip()
        save()
    return p.get('seen')


def no_drafts():
    if os.environ.get('FAKE_NO_DRAFTS'):
        print('GraphQL: Draft pull requests are not supported in this repository.', file=sys.stderr)
        sys.exit(1)


def change(n, **fields):
    for p in prs:
        if number(p) == n:
            p.update(fields)
    save()
    sys.exit(0)


def created(calls, url_of, head, base, body):
    n = sum(1 for line in calls.read_text().splitlines() if '"create"' in line)
    if n <= int(os.environ.get('FAKE_PR_CREATE_ERRORS') or 0):
        print(os.environ['FAKE_PR_CREATE_ERROR'], file=sys.stderr)
        sys.exit(1)
    if os.environ.get('FAKE_GH_CREATE_FAILS'):
        print('create refused')
        sys.exit(1)
    if os.environ.get('FAKE_PR_CREATE_DELAY'):  # a slow create: it runs on after a kill
        with open(os.environ['FAKE_CHILD_LOG'], 'a') as f:
            f.write(f'{os.getpid()}\\n')
        time.sleep(float(os.environ['FAKE_PR_CREATE_DELAY']))
        while os.path.exists(os.environ.get('FAKE_PR_CREATE_GATE') or ''):  # the test ends the wait
            time.sleep(0.05)
        prs[:] = json.loads(Path(store).read_text()) if Path(store).exists() else []
    if '--draft' in args:
        no_drafts()
    while any(p['url'] == url_of(10 + n) for p in prs):  # a test can clear the call log
        n += 1
    url = url_of(10 + n)
    prs.append({'url': url, 'head': head, 'base': base, 'draft': '--draft' in args, 'body': body,
                'state': 'open', 'created': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
    head_of(prs[-1])
    save()
    print(url)
    sys.exit(0)


def lookup_fails():
    if os.environ.get('FAKE_GH_LOOKUP_FAILS'):
        print('HTTP 502: Bad Gateway', file=sys.stderr)
        sys.exit(1)
'''
GH = FAKE_PRS + '''
calls = Path(os.environ['FAKE_GH_CALLS'])
with open(calls, 'a') as f:
    f.write(json.dumps(args) + '\\n')
if args[:2] == ['auth', 'status']:
    sys.exit(1 if os.environ.get('FAKE_GH_LOGGED_OUT') else 0)
def shown(p):
    return {'url': p['url'], 'state': p['state'].upper(), 'baseRefName': p['base'],
            'isDraft': p['draft'], 'headRefOid': head_of(p), 'body': p.get('body'),
            'isCrossRepository': bool(p.get('fork')), 'createdAt': p.get('created')}


if args[:2] == ['pr', 'view'] and args[2].startswith('http'):  # the state of one request
    lookup_fails()
    changed = os.environ.get('FAKE_PR_VIEW')
    if changed == 'fail':  # this read only: the list still answers
        print('HTTP 502: Bad Gateway', file=sys.stderr)
        sys.exit(1)
    for p in prs:
        if p['url'] == args[2]:
            print(json.dumps(dict(shown(p), **json.loads(changed or '{}'))))
            sys.exit(0)
    sys.exit(1)
if args[:2] in (['pr', 'list'], ['pr', 'view']):
    lookup_fails()
    head = opt('--head') if args[1] == 'list' else args[2]
    found = [shown(p) for p in of(head, opt('--state') == 'all')]
    if os.environ.get('FAKE_PR_BASE'):
        found = [{'url': os.environ.get('FAKE_PR_URL', 'https://github.com/o/r/pull/7'),
                  'state': 'OPEN', 'baseRefName': os.environ['FAKE_PR_BASE'],
                  'isDraft': bool(os.environ.get('FAKE_PR_DRAFT')), 'isCrossRepository': False}]
    if args[1] == 'list':
        print(json.dumps(found))
        sys.exit(0)
    if found:
        print(json.dumps(found[-1]))
        sys.exit(0)
    print(f'no pull requests found for branch "{head}"', file=sys.stderr)
    sys.exit(1)
if args[:2] == ['pr', 'ready']:
    if os.environ.get('FAKE_GH_READY_FAILS'):
        print('not allowed')
        sys.exit(1)
    if '--undo' in args:
        no_drafts()
    change(args[2].rsplit('/', 1)[-1], draft='--undo' in args)
if args[0] == 'api' and opt('-X') == 'PATCH':
    [path] = [arg for arg in args if arg.startswith('repos/')]
    change(path.rsplit('/', 1)[-1], body=opt('-f').partition('=')[2])
if args[:2] == ['pr', 'create']:
    created(calls, lambda n: f'https://github.com/o/r/pull/{n}', opt('--head'), opt('--base'),
            opt('--body'))
sys.exit(2)
'''
# glab with the same request state: auth status, mr list, mr create and mr update --ready
GLAB = FAKE_PRS + '''
calls = Path(os.environ['FAKE_GLAB_CALLS'])
with open(calls, 'a') as f:
    f.write(json.dumps(args) + '\\n')
if args[:2] == ['auth', 'status']:
    sys.exit(1 if os.environ.get('FAKE_GH_LOGGED_OUT') else 0)
def shown(p):
    return {'web_url': p['url'], 'state': {'open': 'opened'}.get(p['state'], p['state']),
            'target_branch': p['base'], 'draft': p['draft'], 'sha': head_of(p),
            'created_at': p.get('created'), 'source_project_id': 2 if p.get('fork') else 1,
            'target_project_id': 1}


if args[:2] == ['mr', 'view']:
    lookup_fails()
    for p in prs:
        if number(p) == args[2]:
            print(json.dumps(shown(p)))
            sys.exit(0)
    sys.exit(1)
if args[:2] == ['mr', 'list']:
    lookup_fails()
    print(json.dumps([shown(p) for p in of(opt('--source-branch'), '--all' in args)]))
    sys.exit(0)
if args[:2] == ['mr', 'create']:
    created(calls, lambda n: f'https://gitlab.com/o/r/-/merge_requests/{n}',
            opt('--source-branch'), opt('--target-branch'), opt('--description'))
if args[:2] == ['mr', 'update'] and '--ready' in args:
    for p in prs:
        p['draft'] = p['draft'] and not p['url'].endswith('/' + args[2])
    save()
    sys.exit(0)
sys.exit(2)
'''


class Interrupted(Exception):
    """A design merge killed at one point."""


def request_tool(fakebin, name, source):
    """A fake gh or glab in fakebin; the environment that it needs beside PATH."""
    if os.name == 'nt':  # cmd.exe cuts %* at a newline of --body: run <name>.py without CMD
        (fakebin / f'{name}.py').write_text(source, encoding='utf-8')
        return {'PATHEXT': os.environ.get('PATHEXT', '') + os.pathsep + '.PY'}
    python_tool(fakebin / name, source)
    return {}


class EpicRepo(FlowRepo):
    """A committed repository with a bare remote behind a GitHub SSH URL and a fake gh."""

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        self.remote = base / 'remote.git'
        git(base, 'init', '-q', '--bare', str(self.remote))
        git(self.repo, 'remote', 'add', 'origin', str(self.remote))
        # Seed the remote locally. Let Git write setup errors directly to the test log.
        subprocess.run(['git', 'push', '-q', 'origin', self.branch], cwd=self.repo, check=True)
        git(self.repo, 'remote', 'set-url', 'origin', 'git@github.com:o/r.git')
        fakebin = base / 'bin'
        fakebin.mkdir()
        self.calls = base / 'gh.jsonl'
        extra = {'PATH': f"{fakebin}{os.pathsep}{os.environ['PATH']}",
                 'FAKE_GH_CALLS': str(self.calls), 'FAKE_REMOTE': str(self.remote),
                 **fake_ssh(fakebin, self.remote),
                 **request_tool(fakebin, 'gh', GH)}
        self.env.update(extra)
        patcher = unittest.mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.n = 0

    def start(self, text=SMALL):
        self.write(DESIGN, text)
        flow = flows.start_flow('complex', 'build the digest platform', str(self.repo))['flow']
        self.approve(flow)
        return flow, designstart.start_epic(flow, self.repo / DESIGN)

    def gh(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()] \
            if self.calls.exists() else []

    def remote_sha(self, branch):
        out = git(self.repo, 'ls-remote', str(self.remote), f'refs/heads/{branch}')
        return out.split()[0] if out else None

    def epic_wt(self, flow):
        return Path(self.flow_json(flow)['epic']['worktree'])

    def merges(self, flow):
        return git(self.epic_wt(flow), 'log', '--merges', '--format=%s', EPIC).splitlines()

    def work(self, wt, files, message='work'):
        for name, text in files.items():
            path = Path(wt) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        git(wt, 'add', '.')
        git(wt, 'commit', '-qm', message)
        return git(wt, 'rev-parse', 'HEAD')

    def session(self, flow, sid, wt, status='done'):
        """A run session of a story, as `run --step` makes it."""
        self.n += 1
        name = f'20261201-1000{self.n:02d}-run-{self.n:04x}'
        sdir = self.state / 'sessions' / name
        sdir.mkdir(parents=True)
        branch = git(wt, 'branch', '--show-current')
        (sdir / 'session.json').write_text(json.dumps({
            'kind': 'run', 'target': 'docs/plans/20261201-story.md', 'repo': str(wt),
            'argv': ['ralphex', 'docs/plans/20261201-story.md'], 'cli_args': [],
            'start_branch': branch, 'flow': flow, 'step': sid, 'design': DESIGN,
            'created': time.time() + self.n}), encoding='utf-8')
        (sdir / 'state.json').write_text(json.dumps({'status': status, 'events': []}),
                                         encoding='utf-8')
        return name

    def story(self, flow, sid, files, publish=True, status='done'):
        """Open, work, run and (by default) publish one story; its worktree and session."""
        wt = Path(steps.open_step(flow, sid)['worktree'])
        self.work(wt, files, f'story {sid}')
        name = self.session(flow, sid, wt, status)
        flows.set_step(flow, sid, 'running', session=name)
        if publish:
            self.publish(name, wt)
        return wt, name

    def publish(self, name, wt, *args, ok=True, env=None):
        return self.ap('publish', name, *args, cwd=wt, ok=ok, env=env)

    def slow_create(self, delay):
        """The environment of a fake gh whose `pr create` takes delay seconds."""
        return {'FAKE_PR_CREATE_DELAY': delay,
                'FAKE_CHILD_LOG': str(Path(self.tmp.name) / 'children.log')}

    def left_create(self, flow, branch, base, delay='3', gate=None):
        """A `pr create` that a killed command of the flow left at work: a slow fake gh that the
        journal `final-request` stores. It opens its request after delay seconds, and not while the
        file gate is there."""
        argv = ['gh', 'pr', 'create', '--base', base, '--head', branch, '--title', 't', '--body',
                'b']
        child = subprocess.Popen(**common.command_kwargs(argv), stdout=subprocess.DEVNULL,
                                 env={**os.environ, **self.slow_create(delay),
                                      'FAKE_PR_CREATE_GATE': str(gate or '')})
        reaper = threading.Thread(target=child.wait)  # a zombie would still look alive
        reaper.start()
        self.addCleanup(reaper.join)
        folder = journal.ops_dir(flow=flow)
        with journal.op_lock(folder, prhost.FINAL_KIND):
            journal.begin(folder, prhost.FINAL_KIND).watched(
                lambda: common.child_started('pr-create', child.pid))
        return child

    def final_journal(self, flow):
        return journal.ops_dir(flow=flow) / 'final-request.json'


class OldEpic(EpicRepo):
    def test_an_accepted_epic_without_the_parts_for_the_owner_still_starts(self):
        self.assertEqual(design.check_design('epic.md', OLD.encode(), full=True)['verdict'],
                         'redesign')
        flow, _ = self.start(OLD)
        self.assertEqual({s['state'] for s in flows.load_flow(flow)['steps'].values()}, {'queued'})
        self.assertTrue(self.remote_sha(EPIC))


class Slots(EpicRepo):
    def test_a_full_limit_refuses_the_worktree_and_leaves_the_story_queued(self):
        flow, _ = self.start()
        self.write('.autopilot/config', '[epic]\nmax_active_stories = 1\n')
        steps.open_step(flow, '1')
        with self.assertRaises(flows.SlotsFull):  # the conductor waits on this class only
            steps.open_step(flow, '2')
        info = flows.load_flow(flow)
        self.assertEqual(info['steps']['2']['state'], 'queued')
        self.assertFalse((journal.ops_dir(flow=flow) / 'design-worktree-2.json').exists())
        self.assertEqual(git(self.repo, 'branch', '--list', steps.step_names(info, '2')[0]), '')


class Merge(EpicRepo):

    def interrupt(self, flow, point):
        with unittest.mock.patch.object(epicmerge, point, side_effect=Interrupted):
            with self.assertRaises(Interrupted):
                epicmerge.merge_step(flow, '1')

    def test_a_later_publish_resolves_the_conflict_of_a_blocked_story(self):
        """A timer blocked story 2 (its conflict is saved): `design merge` refuses the commit that
        conflicted and takes a later one. A new conflict stays saved: no fix cycle waits for it."""
        flow, _ = self.start()
        self.story(flow, '1', {'shared.txt': 'one\n'})
        wt, name = self.story(flow, '2', {'shared.txt': 'two\n'})
        self.assertEqual(epicmerge.merge_step(flow, '1')['state'], 'done')
        out = epicmerge.merge_step(flow, '2')
        self.assertEqual((out['state'], out['conflicts']), ('blocked', ['shared.txt']))
        first = self.flow_json(flow)['steps']['2']['published_sha']
        flows.set_step(flow, '2', 'blocked', reason='the timer')
        with self.assertRaisesRegex(flows.FlowError, 'still has the commit that conflicted'):
            epicmerge.merge_step(flow, '2')
        second = self.work(wt, {'other.txt': 'other\n'})
        self.publish(name, wt)
        self.assertFalse(epicmerge.merge_step(flow, '2')['merged'])  # it conflicts again
        step = self.flow_json(flow)['steps']['2']
        self.assertNotEqual(first, second)
        self.assertEqual((step['state'], step.get('conflicts'), step['saved_conflict']), (
            'blocked', None, {'conflicts': ['shared.txt'], 'conflict_sha': second}))
        git(wt, 'merge', '-q', '-X', 'ours', '-m', 'resolve the conflict', EPIC)
        self.publish(name, wt)
        self.assertEqual(epicmerge.merge_step(flow, '2')['state'], 'done')
        step = self.flow_json(flow)['steps']['2']
        self.assertEqual([k for k in ('conflicts', 'conflict_sha', 'saved_conflict') if k in step],
                         [])
        self.assertEqual(git(self.epic_wt(flow), 'show', f'{EPIC}:shared.txt'), 'two')

    def test_a_running_story_cannot_merge_the_commit_that_conflicted(self):
        flow, _ = self.start()
        self.story(flow, '1', {'shared.txt': 'one\n'})
        self.story(flow, '2', {'shared.txt': 'two\n'})
        epicmerge.merge_step(flow, '1')
        epicmerge.merge_step(flow, '2')
        for state in ('queued', 'planning', 'running'):  # the requeue keeps the conflict
            flows.set_step(flow, '2', state)
        with self.assertRaisesRegex(flows.FlowError, 'still has the commit that conflicted'):
            epicmerge.merge_step(flow, '2')
        self.assertEqual(len(self.merges(flow)), 1)

    def pushed_elsewhere(self, branch):
        """A new commit of branch on the remote that this repository does not have."""
        sha = git(self.remote, '-c', 'user.name=other', '-c', 'user.email=other@example.com',
                  'commit-tree', f'{branch}^{{tree}}', '-p', f'refs/heads/{branch}', '-m', 'a fix')
        git(self.remote, 'update-ref', f'refs/heads/{branch}', sha)
        return sha

    def test_a_commit_after_the_publish_stops_the_merge_until_a_new_publish(self):
        flow, _ = self.start()
        wt, name = self.story(flow, '1', {'one.txt': 'one\n'})
        branch = git(wt, 'branch', '--show-current')
        sha = self.pushed_elsewhere(branch)
        with self.assertRaises(flows.FlowError) as caught:
            epicmerge.merge_step(flow, '1')
        for part in (sha[:12], str(wt), f'AP publish {name} --step 1'):
            self.assertIn(part, str(caught.exception))
        self.assertEqual(self.merges(flow), [])
        git(wt, 'pull', '-q', '--ff-only', 'origin', branch)
        self.publish(name, wt)
        self.assertEqual(epicmerge.merge_step(flow, '1')['state'], 'done')
        git(self.repo, 'merge-base', '--is-ancestor', sha, EPIC)  # raises when the epic lacks it

    def test_an_unreadable_story_branch_stops_the_merge_and_a_deleted_one_does_not(self):
        flow, _ = self.start()
        wt, _ = self.story(flow, '1', {'one.txt': 'one\n'})
        branch = git(wt, 'branch', '--show-current')
        read = epicmerge.remote_sha
        with unittest.mock.patch.object(
                epicmerge, 'remote_sha',
                lambda folder, remote, name: None if name == branch else read(folder, remote, name)):
            with self.assertRaisesRegex(flows.FlowError,
                                        f'cannot read the branch {re.escape(branch)}'):
                epicmerge.merge_step(flow, '1')
        self.assertEqual(self.merges(flow), [])
        git(self.remote, 'update-ref', '-d', f'refs/heads/{branch}')  # the host deleted it
        self.assertEqual(epicmerge.merge_step(flow, '1')['state'], 'done')

    def test_a_story_branch_that_the_epic_already_has_does_not_stop_the_merge(self):
        flow, _ = self.start()
        wt, _ = self.story(flow, '1', {'one.txt': 'one\n'})
        branch = git(wt, 'branch', '--show-current')
        git(self.remote, 'update-ref', f'refs/heads/{branch}',
            git(self.remote, 'rev-parse', f'refs/heads/{EPIC}'))
        self.assertEqual(epicmerge.merge_step(flow, '1')['state'], 'done')

    def test_a_newer_story_commit_that_cannot_be_fetched_stops_the_merge(self):
        flow, _ = self.start()
        wt, _ = self.story(flow, '1', {'one.txt': 'one\n'})
        branch = git(wt, 'branch', '--show-current')
        self.pushed_elsewhere(branch)
        with unittest.mock.patch.object(epicmerge, 'fetch_pushed', return_value=(1, 'no')), \
                self.assertRaisesRegex(flows.FlowError,
                                       f'cannot read the branch {re.escape(branch)}'):
            epicmerge.merge_step(flow, '1')
        self.assertEqual(self.merges(flow), [])

    def test_a_stopped_merge_reads_the_story_branch_until_its_merge_commit_exists(self):
        flow, _ = self.start()
        wt, _ = self.story(flow, '1', {'one.txt': 'one\n'})
        self.story(flow, '2', {'two.txt': 'two\n'})
        branch = git(wt, 'branch', '--show-current')
        self.interrupt(flow, 'merge_commit')  # a kill before the merge commit
        sha = self.pushed_elsewhere(branch)
        with self.assertRaisesRegex(flows.FlowError, sha[:12]):
            epicmerge.merge_step(flow, '1')
        [settled] = epicmerge.merge_step(flow, '2')['settled']  # nor does another merge finish it
        self.assertIn(sha[:12], settled['error'])
        git(self.remote, 'update-ref', f'refs/heads/{branch}', git(wt, 'rev-parse', 'HEAD'))
        self.interrupt(flow, 'push_branch')  # a kill after the merge commit
        self.pushed_elsewhere(branch)
        self.assertEqual(epicmerge.merge_step(flow, '1')['state'], 'done')


class FlowCleanup(EpicRepo):
    """flow cleanup of a simple flow: the run worktree goes when its pull request is merged."""

    BRANCH = 'feature/cache'

    def setUp(self):
        super().setUp()
        self.prs = Path(self.tmp.name) / 'prs.json'
        for patcher in (unittest.mock.patch.dict(os.environ, {'FAKE_PR_STATE': str(self.prs)}),
                        unittest.mock.patch.dict(self.env, {'FAKE_PR_STATE': str(self.prs)})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def ran(self):
        """A simple flow with a run worktree and its run done: (flow, worktree, run record)."""
        flow = flows.start_flow('simple', 'add the cache', str(self.repo))['flow']
        wt = Path(self.tmp.name).resolve() / 'run-wt'
        git(self.repo, 'worktree', 'add', '-q', '-b', self.BRANCH, str(wt), self.branch)
        record = {'path': str(wt), 'branch': self.BRANCH, 'base': self.branch}
        with flows.edit_flow(flow) as info:
            info['run'] = record
        self.work(wt, {'cache.txt': 'c\n'}, 'the cache')
        return flow, wt, record

    def run_session(self, flow, wt, record):
        name = self.session(flow, None, wt)
        sdir = self.state / 'sessions' / name
        meta = json.loads((sdir / 'session.json').read_text(encoding='utf-8'))
        meta.update(step=None, design=None, worktree=record, source_repo=str(self.repo))
        (sdir / 'session.json').write_text(json.dumps(meta), encoding='utf-8')
        return name

    def published(self):
        """A simple flow with a run worktree, its run done and published."""
        flow, wt, record = self.ran()
        name = self.run_session(flow, wt, record)
        url = self.publish(name, wt)['pr']['url']
        self.assertEqual(self.flow_json(flow)['publish'], {
            'pr': url, 'branch': self.BRANCH, 'base': self.branch, 'remote': 'origin',
            'session': name, 'done': True,
            'proof': {'url': url, 'base': self.branch, 'head': git(wt, 'rev-parse', 'HEAD'),
                      'stories': {}}})
        return flow, wt

    def test_the_conductor_opens_no_new_request_for_a_simple_flow_after_a_closed_one(self):
        flow, wt = self.published()
        [request] = json.loads(self.prs.read_text(encoding='utf-8'))
        self.prs.write_text(json.dumps([{**request, 'state': 'closed'}]), encoding='utf-8')
        name = self.flow_json(flow)['publish']['session']
        out, problem = conductpush.publish_story(flow, None, name, str(wt))
        self.assertEqual((problem, out['pr'], out['request_state']), (None, None, 'closed'))
        self.assertEqual(sum(1 for call in self.gh() if call[:2] == ['pr', 'create']), 1)

    def test_a_reused_ready_request_of_a_simple_flow_is_recorded_as_ready(self):
        flow, wt = self.published()
        self.publish(self.flow_json(flow)['publish']['session'], wt, '--draft')
        saved = self.flow_json(flow)['publish']
        self.assertEqual((saved['draft'], saved['ready']), (True, True))  # wanted, but not a draft
        self.assertIsNone(reportfacts.asked_draft(self.flow_json(flow)))

    def requests(self):
        return json.loads(self.prs.read_text(encoding='utf-8'))

    def set_requests(self, *requests):
        self.prs.write_text(json.dumps(list(requests)), encoding='utf-8')

    def creates(self):
        return sum(1 for call in self.gh() if call[:2] == ['pr', 'create'])

    def test_a_reused_draft_request_of_a_simple_flow_is_recorded_as_a_draft(self):
        flow, wt = self.published()
        [request] = self.requests()
        self.set_requests({**request, 'draft': True})
        self.publish(self.flow_json(flow)['publish']['session'], wt)
        self.assertTrue(self.flow_json(flow)['publish']['stayed_draft'])
        self.assertEqual(reportfacts.asked_draft(self.flow_json(flow)), reportfacts.STAYED)

    def test_a_publish_by_hand_after_a_closed_request_opens_no_new_one(self):
        flow, wt = self.published()
        name = self.flow_json(flow)['publish']['session']
        [request] = self.requests()
        self.set_requests({**request, 'state': 'closed'})
        out = self.publish(name, wt)
        self.assertEqual((out['pr'], out['request_state'], out['request_url'], self.creates()),
                         (None, 'closed', request['url'], 1))
        self.assertEqual(out['skipped'], f"no new pull request: {request['url']} of {self.BRANCH} "
                                         f'is closed: {prhost.REOPEN}')
        self.set_requests(request)  # the owner opens it again
        out = self.publish(name, wt)
        self.assertEqual((out['pr']['url'], out['skipped'], self.creates()),
                         (request['url'], None, 1))

    def test_a_run_on_another_branch_opens_no_second_final_request(self):
        flow, wt = self.published()
        [request] = self.requests()
        other = 'feature/other'
        git(wt, 'checkout', '-qb', other)
        self.work(wt, {'other.txt': 'o\n'}, 'other work')
        name = self.run_session(flow, wt, {'path': str(wt), 'branch': other, 'base': self.branch})
        out = self.publish(name, wt)
        self.assertEqual((out['pr'], out['request_url'], self.creates()),
                         (None, request['url'], 1))
        self.assertIn(f"{request['url']} of {self.BRANCH} is the final pull request",
                      out['skipped'])
        opened = 'https://github.com/o/r/pull/99'  # the owner opens it on the host
        self.set_requests(request, {**request, 'url': opened, 'head': other})
        out = self.publish(name, wt)
        self.assertEqual((out['pr']['url'], self.creates()), (opened, 1))

    def test_another_branch_finds_the_request_of_a_publish_that_a_kill_stopped(self):
        flow, wt, record = self.ran()
        name = self.run_session(flow, wt, record)
        env = {**self.env, **self.slow_create('3'), 'AUTOPILOT_CRASH_AT': 'proc.pr-create.started'}
        code, _ = self.ap('publish', name, cwd=wt, env=env, ok=False)
        self.assertEqual(code, 137)
        other = 'feature/other'
        git(wt, 'checkout', '-qb', other)
        self.work(wt, {'other.txt': 'o\n'}, 'other work')
        name = self.run_session(flow, wt, {'path': str(wt), 'branch': other, 'base': self.branch})
        git(self.repo, 'remote', 'set-url', 'origin', 'git@github.com:o/fork.git')
        before = len(self.gh())
        out = self.publish(name, wt, env={**self.env, 'AUTOPILOT_LOCK_STALE': '1'})
        [request] = self.requests()
        self.assertEqual((out['pr'], out['request_url'], self.creates()),
                         (None, request['url'], 1))
        self.assertEqual(self.flow_json(flow)['requests'][self.BRANCH]['url'], request['url'])
        [lookup] = [call for call in self.gh()[before:]  # in the repository of the create
                    if call[:2] == ['pr', 'list'] and self.BRANCH in call]
        self.assertEqual(lookup[lookup.index('--repo') + 1], 'https://github.com/o/r')

    def test_the_same_branch_is_looked_up_in_the_repository_of_the_create(self):
        flow, wt, _ = self.ran()
        publishrecord.intend_simple(flow, str(wt), 'github', self.BRANCH,
                                    'https://u:secret@github.com/o/r.git', self.branch)
        self.assertNotIn('secret', json.dumps(self.flow_json(flow)))
        url = 'https://github.com/o/r/pull/7'
        fork = 'https://github.com/o/fork.git'
        with unittest.mock.patch.object(prhost, 'find', return_value={'url': url}) as find:
            out = publishrecord.other_final_request(flow, str(wt), self.BRANCH, fork,
                                                    self.branch)
        find.assert_called_once_with(flow, str(wt), 'github', self.BRANCH,
                                     'https://github.com/o/r')
        self.assertEqual(out['request_url'], url)
        self.assertIn('set the push URL of the remote back', out['skipped'])

    def test_a_second_session_waits_for_the_create_that_a_killed_publish_left(self):
        flow, wt, record = self.ran()
        second = self.run_session(flow, wt, record)
        gate = Path(self.tmp.name) / 'create.gate'
        gate.touch()
        self.left_create(flow, self.BRANCH, self.branch, delay='1', gate=gate)
        self.addCleanup(gate.unlink, missing_ok=True)  # before the wait for the create
        with unittest.mock.patch.object(journal, 'ORPHAN_WAIT_S', 0):
            out, problem = conductpush.publish_story(flow, None, second, str(wt))
        self.assertIn('pr-create', problem)
        self.assertIn('still runs', problem)
        gate.unlink()
        out = self.publish(second, wt)  # it waits for the create and uses its request
        [request] = self.requests()
        self.assertEqual((out['pr']['url'], self.creates()), (request['url'], 1))
        self.assertFalse(self.final_journal(flow).exists())

    def test_a_merged_final_request_gives_the_step_of_the_owner(self):
        flow, wt = self.published()
        name = self.flow_json(flow)['publish']['session']
        [request] = self.requests()
        old, tip = git(self.repo, 'rev-parse', self.branch), git(wt, 'rev-parse', 'HEAD')
        step = (f'open a new request of {self.BRANCH} into {self.branch} on the host, then run '
                'the publish command again')
        for oid, base, what in (
                (old, self.branch, f'is merged without the commit {tip[:12]}'),
                (tip, 'release', f'is merged into release, not into {self.branch}')):
            with self.subTest(what=what):
                self.set_requests({**request, 'state': 'merged', 'oid': oid, 'base': base})
                out = self.publish(name, wt)
                self.assertEqual((out['pr'], out['request_step'], self.creates()), (None, step, 1))
                self.assertEqual(out['skipped'], f"no new pull request: {request['url']} of "
                                                 f'{self.BRANCH} {what}: {step}')
        opened = 'https://github.com/o/r/pull/99'  # the owner opens it on the host
        self.set_requests(*self.requests(), {**request, 'url': opened})
        out = self.publish(name, wt)
        self.assertEqual((out['pr']['url'], self.creates()), (opened, 1))
        self.assertEqual(self.flow_json(flow)['publish']['pr'], opened)

    def test_a_run_on_the_branch_of_the_flow_start_publishes_into_its_source(self):
        git(self.repo, 'branch', 'release', self.branch)
        git(self.repo, 'push', '-q', str(self.remote), 'release')
        git(self.repo, 'checkout', '-qb', self.BRANCH, 'release')
        flow = flows.start_flow('simple', 'add the cache', str(self.repo))['flow']
        self.assertEqual(self.flow_json(flow)['base_branch'], self.BRANCH)
        self.work(self.repo, {'cache.txt': 'c\n'}, 'the cache')
        name = self.session(flow, None, self.repo)
        sdir = self.state / 'sessions' / name
        meta = json.loads((sdir / 'session.json').read_text(encoding='utf-8'))
        meta.update(step=None, design=None)
        (sdir / 'session.json').write_text(json.dumps(meta), encoding='utf-8')
        out = self.publish(name, self.repo)
        self.assertEqual((out['base'], out['pr']['base'], self.requests()[0]['base']),
                         ('release', 'release', 'release'))
        info = self.flow_json(flow)
        self.assertEqual((info['publish']['proof']['base'], info['state'], 'proof_problem' in out),
                         ('release', 'done', False))

    def test_the_source_of_the_run_branch_is_a_branch_name_and_never_the_branch_itself(self):
        meta = {'repo': str(self.repo), 'start_branch': self.BRANCH}
        for source, base in ((self.BRANCH, self.branch), ('release', 'release')):
            with self.subTest(source=source):
                ref = f'refs/remotes/origin/{source}'
                git(self.repo, 'update-ref', ref, self.branch)
                git(self.repo, 'branch', '--no-track', self.BRANCH, ref)
                self.assertEqual(place.run_work(meta)[2], base)
                git(self.repo, 'branch', '-qD', self.BRANCH)

    def simple_run(self):
        """`ran` with its run session: (flow, worktree, session)."""
        flow, wt, record = self.ran()
        return flow, wt, self.run_session(flow, wt, record)

    def test_another_base_than_the_one_of_the_flow_is_refused(self):
        git(self.repo, 'branch', 'release', self.branch)
        flow, wt, name = self.simple_run()
        code, _ = self.ap('publish', name, '--base', 'release', cwd=wt, ok=False)
        self.assertNotEqual(code, 0)
        self.assertEqual((self.flow_json(flow).get('publish'), self.gh()), (None, []))

    def test_a_base_branch_that_is_gone_opens_no_final_request(self):
        flow, wt, name = self.simple_run()
        for where, base, wanted in (
                ('local', 'gone', 'gone is not a branch of this repository'),
                ('remote', self.branch, f'the base branch {self.branch} of the flow is not on')):
            with self.subTest(where=where):
                with flows.edit_flow(flow) as info:
                    info['base_branch'] = base
                if where == 'remote':
                    git(self.remote, 'update-ref', '-d', f'refs/heads/{self.branch}')
                code, out = self.ap('publish', name, cwd=wt, ok=False)
                self.assertNotEqual(code, 0)
                self.assertIn(wanted, out['error'])
                info = self.flow_json(flow)
                self.assertEqual((info.get('publish'), info.get('no_request'), info['state'],
                                  self.creates()), (None, None, 'active', 0))

    def test_a_kill_between_the_publish_and_its_proof_does_not_end_the_flow(self):
        flow, wt, name = self.simple_run()
        env = {**self.env, 'AUTOPILOT_CRASH_AT': 'publish.recorded'}
        code, _ = self.ap('publish', name, cwd=wt, env=env, ok=False)
        self.assertEqual(code, 137)
        info = self.flow_json(flow)
        self.assertEqual((info['publish']['proof'], info['state'],
                          flowdone.publish_done(info['publish'])), ({}, 'active', False))
        out = self.publish(name, wt, env={**self.env, 'AUTOPILOT_LOCK_STALE': '1'})
        info = self.flow_json(flow)
        self.assertEqual((info['publish']['proof']['url'], info['state'], self.creates()),
                         (out['pr']['url'], 'done', 1))

    def test_a_publish_with_no_proof_does_not_end_the_flow(self):
        flow, wt, name = self.simple_run()
        older = git(self.repo, 'rev-parse', self.branch)
        for view, why, temporary in (
                ('fail', prhost.LOOKUP_FAILED, True),
                (json.dumps({'headRefOid': older}), 'the older head', True),
                (json.dumps({'baseRefName': 'release'}), 'it goes into release', False),
                (json.dumps({'state': 'CLOSED'}), 'it is closed', False)):
            with self.subTest(why=why):
                out = self.publish(name, wt, env={**self.env, 'FAKE_PR_VIEW': view})
                self.assertIn(why, out['proof_problem'])
                self.assertEqual(prhost.temporary(out['proof_problem']), temporary)
                info = self.flow_json(flow)
                self.assertEqual((info['publish']['proof'], info['state'], self.creates()),
                                 ({}, 'active', 1))
        out = self.publish(name, wt)
        info = self.flow_json(flow)
        self.assertEqual((info['publish']['proof']['head'], info['state'], 'proof_problem' in out),
                         (git(wt, 'rev-parse', 'HEAD'), 'done', False))

    def test_a_publish_choice_with_no_request_records_the_branch_and_the_reason(self):
        flow, wt, name = self.simple_run()
        for mode, reason in (('off', 'keep the branch local'), ('push', 'with no pull request')):
            with self.subTest(mode=mode):
                out = self.publish(name, wt, '--mode', mode)
                info = self.flow_json(flow)
                found = info['no_request']
                self.assertEqual((found['branch'], found['mode'], out['pr'], info.get('publish'),
                                  self.creates()), (self.BRANCH, mode, None, None, 0))
                self.assertIn(reason, found['reason'])
                text = termreport.render(report.report_data(flow), info)
                self.assertIn(f'No pull request for the branch {self.BRANCH}', text)
        self.publish(name, wt)  # a request removes the reason
        info = self.flow_json(flow)
        self.assertEqual((info.get('no_request'), self.creates()), (None, 1))
        self.assertNotIn('No pull request', termreport.render(report.report_data(flow), info))

    def test_a_host_with_no_support_gives_the_step_of_the_owner(self):
        flow, wt, name = self.simple_run()
        git(self.repo, 'remote', 'set-url', 'origin', 'git@bitbucket.org:o/r.git')
        self.publish(name, wt)
        found = self.flow_json(flow)['no_request']
        self.assertIn('no pull request support', found['reason'])
        self.assertIn(f'open a pull request of {self.BRANCH} into {self.branch} on the host',
                      report.report_data(flow)['owner_actions'])

    def test_a_run_on_the_base_branch_opens_no_request(self):
        git(self.repo, 'checkout', '-qb', self.BRANCH, self.branch)
        flow = flows.start_flow('simple', 'add the cache', str(self.repo))['flow']
        self.work(self.repo, {'cache.txt': 'c\n'}, 'the cache')
        name = self.session(flow, None, self.repo)
        sdir = self.state / 'sessions' / name
        meta = json.loads((sdir / 'session.json').read_text(encoding='utf-8'))
        meta.update(step=None, design=None)
        (sdir / 'session.json').write_text(json.dumps(meta), encoding='utf-8')
        out = self.publish(name, self.repo, '--base', self.BRANCH)
        found = self.flow_json(flow)['no_request']
        self.assertEqual((found['branch'], out['pr'], self.creates()), (self.BRANCH, None, 0))
        self.assertIn(f'the run worked on {self.BRANCH} itself', found['reason'])

    def test_flow_cleanup_refuses_what_has_nothing_to_remove(self):
        flow = flows.start_flow('simple', 'add the cache', str(self.repo))['flow']
        with self.assertRaisesRegex(flows.FlowError, 'has no run worktree'):
            flowclean.clean_flow(flow)
        with flows.edit_flow(flow) as info:
            info['run'] = {'path': 'x', 'branch': self.BRANCH, 'base': self.branch}
        with self.assertRaisesRegex(flows.FlowError, 'publish the run first'):
            flowclean.clean_flow(flow)
        other = flows.start_flow('complex', 'an epic', str(self.repo))['flow']
        out = flowclean.clean_flow(other)  # an epic with no work yet: nothing goes
        self.assertEqual((out['pr'], out['state'], out['done'], out['epic'], out['stories']),
                         (None, None, True, None, []))

    def test_a_merged_request_counts_only_with_its_whole_identity(self):
        """GitLab gives other field names. Each field of the record must fit the answer."""
        url, remote = 'https://gitlab.com/o/r/-/merge_requests/11', 'https://gitlab.com/o/r.git'
        good = {'web_url': url, 'state': 'merged', 'sha': 'b2', 'target_branch': 'main',
                'source_project_id': 1, 'target_project_id': 1}
        for change, state, why in (
                ({}, 'merged', None), ({'state': 'opened'}, 'open', 'is open, not merged'),
                ({'target_branch': 'dev'}, 'merged', 'is merged into dev, not into main'),
                ({'source_project_id': 2}, 'merged', 'no request of a branch of origin'),
                ({'web_url': url.replace('/r/', '/x/')}, 'merged', 'no request of a branch of')):
            with self.subTest(change=change), unittest.mock.patch.object(
                    common, 'run_quiet', return_value=(0, json.dumps({**good, **change}))) as run:
                found, said = prhost.merged_request(self.repo, 'origin', remote,
                                                    {'url': url, 'base': 'main'})
                self.assertEqual((found['state'], found['head']), (state, 'b2'))
                self.assertIn(why, said) if why else self.assertIsNone(said)
                self.assertEqual(run.call_args_list[0][0][0], [
                    'glab', 'mr', 'view', '11', '--repo', 'https://gitlab.com/o/r', '--output',
                    'json'])
        with unittest.mock.patch.object(common, 'run_quiet', return_value=(0, json.dumps(good))):
            other = prhost.merged_request(self.repo, 'origin', 'https://gitlab.com/o/fork.git',
                                          {'url': url, 'base': 'main'})
        self.assertIn('no request of a branch of origin', other[1])
        with unittest.mock.patch.object(common, 'run_quiet', return_value=(1, '')):
            with self.assertRaises(prhost.PrLookupError):
                prhost.merged_request(self.repo, 'origin', remote, {'url': url, 'base': 'main'})


class GitLabRequests(unittest.TestCase):
    """The open request of a branch (glab also lists closed and merged ones; gh), a lookup that
    fails, a request from a fork."""

    URL = 'https://gitlab.com/o/r/-/merge_requests/12'

    REPO = ['--repo', 'https://gitlab.com/o/r']

    def glab(self, output, call):
        with unittest.mock.patch.object(common, 'run_quiet', return_value=(0, output)) as run:
            return call(), run.call_args[0][0]

    def test_a_failed_lookup_raises_and_an_empty_list_is_none(self):
        for host, code, output in (('gitlab', 1, 'HTTP 502'), ('gitlab', 0, 'not json'),
                                   ('github', 1, ''), ('github', 0, '{"url": "u"}'),
                                   ('github', None, 'timed out')):
            with self.subTest(host=host, code=code, output=output), \
                    unittest.mock.patch.object(common, 'run_quiet', return_value=(code, output)):
                with self.assertRaisesRegex(prhost.PrLookupError, 'cannot look up'):
                    prhost.open_pr_of('.', host, EPIC, 'https://gitlab.com/o/r.git')
        out, argv = self.glab('[]', lambda: prhost.open_pr_of('.', 'github', EPIC,
                                                               'https://github.com/o/r.git'))
        self.assertIsNone(out)
        self.assertEqual(argv[:6], ['gh', 'pr', 'list', '--head', EPIC, '--state'])


class HostRequests(EpicRepo):
    """The record of a request in flow.json and the request that a publish has to respect."""

    BRANCH = 'feature/cache'
    URLS = {'github': ('git@github.com:o/r.git', 'https://github.com/o/r/pull/{}'),
            'gitlab': ('https://gitlab.com/o/r.git',
                       'https://gitlab.com/o/r/-/merge_requests/{}')}

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        self.prs = base / 'prs.json'
        extra = {'FAKE_PR_STATE': str(self.prs), 'FAKE_GLAB_CALLS': str(base / 'glab.jsonl'),
                 **request_tool(base / 'bin', 'glab', GLAB)}
        self.env.update(extra)
        patcher = unittest.mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.flow = flows.start_flow('simple', 'add the cache', str(self.repo))['flow']
        self.start_time = self.flow_json(self.flow)['created']

    def request(self, n, state='open', age=-10, host='github', **more):
        """One request on the fake host; age: seconds of its start before the flow (negative:
        after it)."""
        stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.start_time - age))
        return {'url': self.URLS[host][1].format(n), 'head': self.BRANCH, 'base': self.branch,
                'draft': False, 'state': state, 'created': stamp, 'oid': f'oid{n}', **more}

    def find(self, *requests, recorded=None, host='github'):
        self.prs.write_text(json.dumps(list(requests)), encoding='utf-8')
        with flows.edit_flow(self.flow) as info:
            info.pop('requests', None)
        if recorded:
            prhost.remember(self.flow, self.BRANCH, self.branch, self.URLS[host][1].format(recorded))
        return prhost.find(self.flow, str(self.repo), host, self.BRANCH, self.URLS[host][0])

    def test_remember_keeps_the_identity_of_a_request(self):
        url = 'https://github.com/o/r/pull/12'
        prhost.remember(self.flow, self.BRANCH, 'main', url)
        prhost.remember(None, self.BRANCH, 'main', url)  # a run with no flow
        prhost.remember('flow-20261201-000000-0000', self.BRANCH, 'main', url)  # no flow.json
        self.assertEqual(self.flow_json(self.flow)['requests'], {self.BRANCH: {
            'url': url, 'number': 12, 'branch': self.BRANCH, 'base': 'main'}})

    def test_find_reads_the_recorded_request_first_and_an_open_one_wins(self):
        for host in self.URLS:
            for state in ('open', 'merged', 'closed'):
                with self.subTest(host=host, state=state):
                    found = self.find(self.request(1, state, age=3600, host=host),
                                      recorded=1, host=host)
                    self.assertEqual(found, {
                        'url': self.URLS[host][1].format(1), 'base': self.branch,
                        'draft': False, 'state': state, 'head': 'oid1'})
            with self.subTest(host=host, case='a new open request after a recorded closed one'):
                found = self.find(self.request(1, 'closed', host=host),
                                  self.request(2, host=host), recorded=1, host=host)
                self.assertEqual((found['url'], found['state']),
                                 (self.URLS[host][1].format(2), 'open'))

    def test_find_with_no_record_takes_an_open_one_else_the_newest_of_this_flow(self):
        for host in self.URLS:
            old = self.request(1, 'closed', age=3600, host=host)
            merged = self.request(2, 'merged', age=-10, host=host)
            closed = self.request(3, 'closed', age=-20, host=host)
            for name, requests, wanted in (
                    ('none', (), None),
                    ('closed before the flow', (old,), None),
                    ('the newest of the flow', (old, merged, closed), 3),
                    ('an open one first', (closed, self.request(4, age=3600, host=host)), 4),
                    ('a fork', (self.request(5, host=host, fork=True),), None)):
                with self.subTest(host=host, case=name):
                    found = self.find(*requests, host=host)
                    self.assertEqual(found and found['url'],
                                     wanted and self.URLS[host][1].format(wanted))

    def test_a_request_of_the_same_second_as_the_flow_start_is_of_this_flow(self):
        self.start_time = int(self.start_time) + 0.7  # the host gives whole seconds
        with flows.edit_flow(self.flow) as info:
            info['created'] = self.start_time
        found = self.find(self.request(1, 'closed', age=0))
        self.assertEqual(found and found['state'], 'closed')

    def test_a_failed_read_keeps_the_error_and_is_temporary(self):
        with unittest.mock.patch.dict(os.environ, {'FAKE_GH_LOOKUP_FAILS': '1'}):
            for host, recorded in (('github', None), ('github', 1), ('gitlab', None),
                                   ('gitlab', 1)):
                with self.subTest(host=host, recorded=recorded):
                    with self.assertRaises(prhost.PrLookupError) as caught:
                        self.find(recorded=recorded, host=host)
                    text = str(caught.exception)
                    self.assertTrue(text.startswith(f'{prhost.LOOKUP_FAILED}: HTTP 502'), text)
                    self.assertIn(self.BRANCH, text)
                    self.assertTrue(prhost.temporary(text))
        with unittest.mock.patch.object(common, 'run_quiet', return_value=(1, 'not logged in')):
            with self.assertRaises(prhost.PrLookupError) as caught:
                prhost.find(None, '.', 'github', self.BRANCH, None)
            self.assertTrue(prhost.temporary(str(caught.exception)))  # each failed read is

    def test_a_failed_create_keeps_the_line_with_the_server_error(self):
        error = 'pull request create failed\nHTTP 502: Bad Gateway (api)\nsee the log'
        with unittest.mock.patch.dict(os.environ, {'FAKE_PR_CREATE_ERRORS': '1',
                                                   'FAKE_PR_CREATE_ERROR': error}):
            args = (str(self.repo), 'github', self.URLS['github'][0], self.BRANCH, self.branch,
                    'title', 'body', False)
            self.assertEqual(prhost.create_pr(*args), (
                None, 'pull request not created: HTTP 502: Bad Gateway (api)'))
            pr, skipped = prhost.create_pr(*args)
            self.assertEqual((pr['created'], skipped), (True, None))


class Killed(BaseException):
    """A kill between the creation of a request and its record."""


class PublishRulesBase(EpicRepo):
    """A started epic on a fake host that keeps its requests."""

    def setUp(self):
        super().setUp()
        self.prs = Path(self.tmp.name) / 'prs.json'
        extra = {'FAKE_PR_STATE': str(self.prs)}
        self.env.update(extra)
        patcher = unittest.mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.flow, _ = self.start()

    def requests(self):
        return json.loads(self.prs.read_text(encoding='utf-8'))

    def change(self, n=0, **fields):
        """Change the request n on the fake host."""
        prs = self.requests()
        prs[n].update(fields)
        self.prs.write_text(json.dumps(prs), encoding='utf-8')

    def creates(self):
        return sum(1 for call in self.gh() if call[:2] == ['pr', 'create'])

    def recorded(self, branch):
        return (self.flow_json(self.flow).get('requests') or {}).get(branch, {}).get('url')



class PublishRules(PublishRulesBase):
    """The request rules of the conductor mode, and the manual publish that keeps its behavior."""

    def published(self):
        """One published story: (its step, its run session, the URL of its request)."""
        wt, name = self.story(self.flow, '1', {'one.txt': 'one\n'})
        step = self.flow_json(self.flow)['steps']['1']
        return step, name, step['pr']

    def conduct(self, name, step):
        out, problem = conductpush.publish_story(self.flow, '1', name, step['worktree'])
        self.assertIsNone(problem)
        return out

    def test_a_publish_records_the_readiness_of_the_pushed_commit(self):
        self.published()
        step = self.flow_json(self.flow)['steps']['1']
        tip = git(step['worktree'], 'rev-parse', 'HEAD')
        self.assertEqual(step['published_ready'], {'sha': tip, 'reasons': []})

    def test_a_publish_of_a_stopped_story_records_why_it_is_not_ready(self):
        plan = {'docs/plans/20261201-story.md': '# Story\n\n### Task 1: one\n\n- [ ] one\n'}
        wt, _ = self.story(self.flow, '1', plan, status='stopped')
        ready = self.flow_json(self.flow)['steps']['1']['published_ready']
        self.assertEqual(ready['sha'], git(wt, 'rev-parse', 'HEAD'))
        self.assertTrue([r for r in ready['reasons'] if r.startswith('1 open boxes')], ready)

    def test_each_publish_records_its_request(self):
        step, name, url = self.published()
        self.assertEqual(self.recorded(step['branch']), url)
        with flows.edit_flow(self.flow) as info:
            del info['requests']
        self.assertEqual(self.conduct(name, step)['pr']['url'], url)  # reused
        self.assertEqual((self.recorded(step['branch']), self.creates()), (url, 1))

    def test_a_closed_or_merged_request_gets_no_new_one(self):
        step, name, url = self.published()
        tip = git(step['worktree'], 'rev-parse', 'HEAD')
        older = git(self.repo, 'rev-parse', self.branch)
        epic = self.flow_json(self.flow)['epic']['branch']
        for state, oid, base, used in (('closed', tip, epic, False),
                                       ('merged', tip, epic, True),
                                       ('merged', older, epic, False),
                                       ('merged', tip, self.branch, False)):
            with self.subTest(state=state, oid=oid[:8], base=base):
                self.change(state=state, oid=oid, base=base)
                out = self.conduct(name, step)
                self.assertEqual(self.creates(), 1)
                story = self.flow_json(self.flow)['steps']['1']
                self.assertEqual(story['published_sha'], tip)
                if used:
                    self.assertEqual((out['pr']['url'], out['skipped'], story['pr']),
                                     (url, None, url))
                    self.assertNotIn('request_state', out)
                else:
                    self.assertEqual((out['pr'], out['request_state'], out['request_url']),
                                     (None, state, url))
                    self.assertIn(url, out['skipped'])
                    self.assertNotIn('pr', story)
        self.assertEqual(self.recorded(step['branch']), url)

    def test_a_new_open_request_replaces_a_recorded_closed_one(self):
        step, name, url = self.published()
        self.change(state='closed')
        other = 'https://github.com/o/r/pull/99'
        self.prs.write_text(json.dumps(self.requests() + [
            {'url': other, 'head': step['branch'], 'base': self.requests()[0]['base'],
             'draft': False, 'state': 'open'}]), encoding='utf-8')
        self.assertEqual(self.conduct(name, step)['pr']['url'], other)
        self.assertEqual((self.recorded(step['branch']), self.creates()), (other, 1))

    def test_a_manual_publish_opens_a_new_request_after_a_closed_one(self):
        step, name, url = self.published()
        self.change(state='closed')
        out = self.publish(name, step['worktree'])
        self.assertTrue(out['pr']['created'])
        self.assertNotEqual(out['pr']['url'], url)
        self.assertEqual((self.recorded(step['branch']), self.creates()), (out['pr']['url'], 2))

    def test_a_kill_between_the_creation_and_the_record_opens_one_request(self):
        wt, name = self.story(self.flow, '1', {'one.txt': 'one\n'}, publish=False)
        step = self.flow_json(self.flow)['steps']['1']
        with unittest.mock.patch.object(prhost, 'remember', side_effect=Killed):
            with self.assertRaises(Killed):
                conductpush.publish_story(self.flow, '1', name, str(wt))
        self.assertEqual((self.creates(), self.recorded(step['branch'])), (1, None))
        out = self.conduct(name, step)
        self.assertEqual((self.creates(), out['pr']['created']), (1, True))
        self.assertEqual(self.recorded(step['branch']), out['pr']['url'])

    def test_a_server_error_of_the_read_the_push_or_the_remote_read_can_end_with_time(self):
        step, name, _ = self.published()
        wt = step['worktree']

        def problem():
            out, found = conductpush.publish_story(self.flow, '1', name, wt)
            found = found or out['skipped']
            self.assertTrue(prhost.temporary(found[:300]), found)  # the conductor keeps the start
            return found

        with unittest.mock.patch.dict(os.environ, {'FAKE_GH_LOOKUP_FAILS': '1'}):
            self.assertIn(prhost.LOOKUP_FAILED, problem())
        self.work(wt, {'two.txt': 'two\n'})  # a commit to push
        hook = Path(self.remote) / 'hooks' / 'pre-receive'
        hook.write_bytes(b'#!/bin/sh\necho "Internal Server Error" >&2\nexit 1\n')
        hook.chmod(0o755)
        self.assertIn('git push failed (never forced): remote: Internal Server Error', problem())
        hook.unlink()
        error = ("fatal: unable to access 'https://host/" + 'group/' * 30 + "r.git/': The "
                 'requested URL returned error: 502')  # Git puts the status at the end
        with unittest.mock.patch.object(publish, 'remote_read', return_value=(None, error)):
            self.assertIn('returned error: 502', problem())

    def test_a_server_error_of_the_epic_push_or_of_the_base_read_can_end_with_time(self):
        self.published()

        def problem():
            with self.assertRaises(flows.FlowError) as caught:
                steps.publish_epic(self.flow, close=False)
            text = str(caught.exception)
            self.assertTrue(prhost.temporary(text[:300]), text)
            return text

        error = ("fatal: unable to access 'https://host/" + 'group/' * 30 + "r.git/': The "
                 'requested URL returned error: 503')
        with unittest.mock.patch.object(steps, 'remote_read', return_value=(None, error)):
            self.assertIn('cannot read the branches of origin', problem())
        self.work(self.epic_wt(self.flow), {'epic.txt': 'e\n'})  # a commit to push
        hook = Path(self.remote) / 'hooks' / 'pre-receive'
        hook.write_bytes(b'#!/bin/sh\necho "Internal Server Error" >&2\nexit 1\n')
        hook.chmod(0o755)
        self.assertIn('git push failed (never forced): remote: Internal Server Error', problem())

    def test_a_publish_of_a_fix_model_opens_no_new_request_and_keeps_the_closed_one(self):
        step, name, url = self.published()
        self.change(state='closed')
        marked = decision.DecisionMixin.decide_env(NO_CHAT)[hostenv.DECISION_ENV]
        out = self.publish(name, step['worktree'],
                           env={**self.env, hostenv.DECISION_ENV: marked})
        self.assertEqual((out['pr'], out['request_state'], self.creates()), (None, 'closed', 1))
        story = self.flow_json(self.flow)['steps']['1']
        self.assertEqual((story['pr'], story['published_sha']),
                         (url, git(step['worktree'], 'rev-parse', 'HEAD')))

    def test_the_check_of_a_fix_ends_at_once_when_the_request_is_merged(self):
        step, name, url = self.published()
        published, wt = step['published_sha'], step['worktree']
        fix = self.work(wt, {'fix.txt': 'f\n'}, 'a fix')
        marked = {**self.env, hostenv.DECISION_ENV: decision.DecisionMixin.decide_env(NO_CHAT)[
            hostenv.DECISION_ENV]}
        for head, request_state, check in (
                (published, 'merged', (False, 'closed')),  # the owner merged it before the fix
                (fix, None, (True, None))):                # the merged head has the fix
            with self.subTest(head=check):
                self.change(state='merged', oid=head)
                out = self.publish(name, wt, env=marked)
                self.assertEqual((out.get('request_state'), self.creates()), (request_state, 1))
                story = self.flow_json(self.flow)['steps']['1']
                self.assertEqual((story['pr'], story['published_sha']), (url, fix))
                rec = {'flow': self.flow, 'subject': {'story': '1', 'pr': url}, 'folder': wt,
                       'starts': [{'end': time.time() - 120}]}
                cicommit.reset(self.flow, '1', url, fix)
                with unittest.mock.patch.object(ciwait, 'POLL_S', 0):  # the first read is due
                    self.assertEqual(decidecheck.checks_pass(rec, {}), check)
                merges = conductci.merge_ci(self.flow, story) is not None
                self.assertEqual(merges, check[0])  # an unchecked commit is never merged

    def test_the_epic_publish_follows_the_same_rules(self):
        first = steps.publish_epic(self.flow, close=False)
        url, branch = first['pr']['url'], first['epic']
        self.assertEqual(self.recorded(branch), url)
        self.change(state='closed')
        out = steps.publish_epic(self.flow, close=False)
        self.assertEqual((out['pr'], out['request_state'], out['request_url'], self.creates()),
                         (None, 'closed', url, 1))
        info = self.flow_json(self.flow)
        info['epic'].pop('pr')  # else the conductor counts the epic as published
        self.assertEqual(conductepic.open_request(self.flow, info), conductasks.EPIC_USER)
        self.change(state='merged', oid=git(self.repo, 'rev-parse', branch))
        out = steps.publish_epic(self.flow, close=False)
        self.assertEqual((out['pr']['url'], self.creates()), (url, 1))
        self.change(state='closed')
        out = steps.publish_epic(self.flow)  # `design publish` by hand: the same rules
        self.assertEqual((out['pr'], out['request_state'], out['request_url'], out['flow_done']),
                         (None, 'closed', url, False))
        self.assertEqual(out['skipped'], f'no new pull request: {url} of {branch} is closed: '
                                         f'{prhost.REOPEN}')
        self.assertEqual((self.recorded(branch), self.creates()), (url, 1))

    def test_a_merged_epic_request_gives_the_step_of_the_owner(self):
        first = steps.publish_epic(self.flow)
        url, branch = first['pr']['url'], first['epic']
        old, tip = git(self.repo, 'rev-parse', self.branch), git(self.repo, 'rev-parse', branch)
        step = (f'open a new request of {branch} into {self.branch} on the host, then run the '
                'publish command again')
        for oid, base in ((old, self.branch), (tip, 'release')):
            with self.subTest(base=base):
                self.change(state='merged', oid=oid, base=base)
                out = steps.publish_epic(self.flow)
                self.assertEqual((out['pr'], out['request_step'], self.creates()), (None, step, 1))
                self.assertIn(f'{url} of {branch} is merged', out['skipped'])
        opened = 'https://github.com/o/r/pull/99'  # the owner opens it on the host
        self.prs.write_text(json.dumps(self.requests() + [
            {**self.requests()[0], 'url': opened, 'state': 'open', 'base': self.branch}]),
            encoding='utf-8')
        out = steps.publish_epic(self.flow)
        self.assertEqual((out['pr']['url'], self.recorded(branch), self.creates()),
                         (opened, opened, 1))

    def test_the_request_from_the_pushed_commits_opens_none_after_a_closed_one(self):
        url = steps.publish_epic(self.flow, close=False)['pr']['url']
        self.change(state='closed')
        out, problem = epicdirty.pushed_request(self.flow, flows.load_flow(self.flow))
        self.assertEqual((out['pr'], out['request_state'], out['request_url'], self.creates()),
                         (None, 'closed', url, 1))
        self.assertTrue(problem.endswith(prhost.REOPEN), problem)


class HandProof(PublishRulesBase):
    """`design publish` by hand closes the flow only with a proof of its request."""

    def setUp(self):
        super().setUp()
        self.merge = git(self.epic_wt(self.flow), 'rev-parse', 'HEAD')
        self.set_merges(self.merge, self.merge, self.merge)
        # a commit that the epic branch never gets
        self.other = git(self.repo, 'commit-tree', f'{self.branch}^{{tree}}', '-m', 'other')

    def set_merges(self, *shas):
        with flows.edit_flow(self.flow) as info:
            for sid, sha in zip(('1', '2', '3'), shas):
                info['steps'][sid].update(state='done', merged_sha=sha)

    def publish_with(self, change=None):
        """`design publish`; change(): what happens on the host before the read of the proof."""
        def point(name):
            if change and name == 'design-publish.recorded':
                change()

        with unittest.mock.patch.object(common, 'crash_point', point), \
                unittest.mock.patch.dict(os.environ):
            return steps.publish_epic(self.flow)

    def not_done(self, out, why, temporary=False):
        self.assertIn(why, out['proof_problem'])
        self.assertEqual(prhost.temporary(out['proof_problem']), temporary)
        info = self.flow_json(self.flow)
        self.assertEqual((out['flow_done'], info['epic']['proof'], info['state'], self.creates()),
                         (False, {}, 'active', 1))
        self.assertFalse(flowdone.epic_published(info))

    def test_no_proof_leaves_the_flow_open(self):
        self.not_done(self.publish_with(lambda: self.change(base='release')), 'goes into release')
        self.change(base=self.branch)
        self.not_done(self.publish_with(lambda: self.change(oid=self.other)), 'its head is')
        self.change(oid=None)
        self.not_done(self.publish_with(lambda: os.environ.update(FAKE_PR_VIEW='fail')),
                      prhost.LOOKUP_FAILED, temporary=True)
        for shas, why in (((self.merge, self.other, self.merge), 'the merge of these stories: 2'),
                          ((self.merge, self.merge, None), 'no merged commit: 3')):
            with self.subTest(why=why):
                self.set_merges(*shas)
                self.not_done(self.publish_with(), why)
        self.set_merges(self.merge, self.merge, self.merge)
        out = self.publish_with()
        info = self.flow_json(self.flow)
        self.assertEqual((out['flow_done'], info['state']), (True, 'done'))
        self.assertEqual((info['epic']['proof']['url'], info['epic']['proof']['stories']),
                         (info['epic']['pr'], dict.fromkeys(('1', '2', '3'), self.merge)))

    def test_only_a_flow_with_no_conductor_record_is_done(self):
        conductrec.update(self.flow)
        out, info = self.publish_with(), self.flow_json(self.flow)
        self.assertEqual((out['flow_done'], info['state'], info['epic']['proof']['url']),
                         (False, 'active', out['pr']['url']))
        self.assertTrue(info['reopened'])  # the watchdog keeps the conductor
        self.assertFalse(flowdone.flow_finished(info))
        conductrec.path(self.flow).unlink()  # the mirror is off here: the record is gone
        out, info = self.publish_with(), self.flow_json(self.flow)
        self.assertEqual((out['flow_done'], info['state'], info['result'], self.creates()),
                         (True, 'done', 'complete', 1))

    def test_a_flow_that_a_question_opened_after_its_end_is_done_again(self):
        # `questions.add` opens flow.json only: the conductor of the record never runs again
        conductrec.update(self.flow, state='done', step='done')
        out, info = self.publish_with(), self.flow_json(self.flow)
        self.assertEqual((out['flow_done'], info['state'], info['result']),
                         (True, 'done', 'complete'))


class FinalRequestGuard(PublishRulesBase):
    """The one guarded create of the final request: a create that a killed command left at work ends
    before the next path looks the request up."""

    def killed_publish(self):
        """`design publish` killed when its slow `pr create` started: the pid of that create."""
        env = {**self.env, **self.slow_create('3'), 'AUTOPILOT_LOCK_STALE': '1',
               'AUTOPILOT_CRASH_AT': 'proc.pr-create.started'}
        code, _ = self.ap('design', 'publish', '--flow', self.flow, env=env, ok=False)
        self.assertEqual(code, 137)
        [left] = journal.open_ops(journal.ops_dir(flow=self.flow), prhost.FINAL_KIND)
        return left['children'][0]['pid']

    def rerun(self):
        """Run `design publish` again: one request, which the flow records, and no journal."""
        out = self.ap('design', 'publish', '--flow', self.flow,
                      env={**self.env, 'AUTOPILOT_LOCK_STALE': '1'})
        [request] = self.requests()
        self.assertEqual((out['pr']['url'], self.creates()), (request['url'], 1))
        self.assertEqual(self.flow_json(self.flow)['epic']['pr'], request['url'])
        self.assertFalse(self.final_journal(self.flow).exists())

    def test_a_rerun_waits_for_the_create_that_still_runs(self):
        self.assertTrue(common.pid_alive(self.killed_publish()))
        self.rerun()

    def test_a_rerun_after_the_create_ended_uses_its_request(self):
        pid = self.killed_publish()
        end = time.monotonic() + 30
        while common.pid_alive(pid) and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(common.pid_alive(pid))
        self.rerun()

    def test_design_publish_waits_for_a_left_create(self):
        branch = self.flow_json(self.flow)['epic']['branch']
        self.left_create(self.flow, branch, self.branch)
        out = steps.publish_epic(self.flow, close=False)
        self.assertEqual((out['pr']['url'], self.creates()), (self.requests()[0]['url'], 1))

    def test_the_request_from_the_pushed_commits_waits_for_a_left_create(self):
        branch = self.flow_json(self.flow)['epic']['branch']
        self.left_create(self.flow, branch, self.branch)
        out, problem = epicdirty.pushed_request(self.flow, flows.load_flow(self.flow))
        self.assertIsNone(problem)
        self.assertEqual((out['pr']['url'], self.creates()), (self.requests()[0]['url'], 1))

    def test_a_create_that_still_runs_after_the_wait_refuses_each_path(self):
        branch = self.flow_json(self.flow)['epic']['branch']
        child = self.left_create(self.flow, branch, self.branch, delay='20')
        self.addCleanup(child.kill)
        with unittest.mock.patch.object(journal, 'ORPHAN_WAIT_S', 0):
            with self.assertRaisesRegex(flows.FlowError, 'pr-create .* still runs'):
                steps.publish_epic(self.flow, close=False)
            out, problem = epicdirty.pushed_request(self.flow, flows.load_flow(self.flow))
        self.assertEqual(out, {})
        self.assertRegex(problem, 'pr-create .* still runs')
        self.assertEqual(self.creates(), 1)  # the left one only
        self.assertTrue(self.final_journal(self.flow).exists())  # it keeps the child


class StoppedMerge(PublishRulesBase):
    """design merge of a story whose run is stopped: the readiness of the publish decides."""

    PLAN = 'docs/plans/20261201-story.md'

    def stopped(self, box='x', publish=True):
        """Story 1 with a stopped run that finished its reviews: (worktree, session)."""
        plan = f'# Story\n\n### Task 1: one\n\n- [{box}] one\n'
        wt, name = self.story(self.flow, '1', {self.PLAN: plan}, publish=False, status='stopped')
        (self.state / 'sessions' / name / 'output.log').write_text(
            'all phases completed successfully\n', encoding='utf-8')
        if publish:
            self.publish(name, wt)
        return wt, name

    def step(self):
        return self.flow_json(self.flow)['steps']['1']

    def check(self, step):
        epic = self.flow_json(self.flow)['epic']
        epicmerge.check_run(self.flow, '1', step, step['state'], epic['worktree'], epic['branch'])

    def refused(self):
        with self.assertRaises(flows.FlowError) as caught:
            epicmerge.merge_step(self.flow, '1')
        self.assertEqual(self.merges(self.flow), [])
        return str(caught.exception)

    def test_a_stopped_story_with_a_ready_request_merges(self):
        self.stopped()
        self.assertEqual(self.step()['published_ready']['reasons'], [])
        with unittest.mock.patch.object(epicmerge, 'push_branch', side_effect=Interrupted):
            with self.assertRaises(Interrupted):  # a kill: the retry runs the checks again
                epicmerge.merge_step(self.flow, '1')
        self.assertEqual(epicmerge.merge_step(self.flow, '1')['state'], 'done')
        self.assertEqual(len(self.merges(self.flow)), 1)

    def test_a_newer_stopped_run_with_no_publish_is_refused(self):
        wt, _ = self.stopped()
        self.session(self.flow, '1', wt, 'stopped')
        self.assertIn('is not from the stopped run', self.refused())

    def test_the_retry_of_a_stopped_run_checks_a_newer_run(self):
        wt, _ = self.stopped()
        with unittest.mock.patch.object(epicmerge, 'push_branch', side_effect=Interrupted):
            with self.assertRaises(Interrupted):
                epicmerge.merge_step(self.flow, '1')
        name = self.session(self.flow, '1', wt, 'stopped')
        # the epic has the commit, so a publish records nothing: the error must not ask for one
        with self.assertRaisesRegex(flows.FlowError, f'run resume {name}, wait until'):
            epicmerge.merge_step(self.flow, '1')
        self.session(self.flow, '1', wt, 'done')
        self.assertEqual(epicmerge.merge_step(self.flow, '1')['state'], 'done')
        self.assertEqual(len(self.merges(self.flow)), 1)

    def test_a_published_failed_run_is_refused(self):
        wt, name = self.story(self.flow, '1', {self.PLAN: '# Story\n'}, publish=False,
                              status='failed')
        self.publish(name, wt)
        self.assertIn('is failed, not done', self.refused())

    def test_a_stopped_story_with_a_draft_request_is_refused(self):
        _, name = self.stopped(box=' ')
        self.assertTrue(self.requests()[0]['draft'])
        error = self.refused()
        for part in ('1 open boxes', f'resume {name}', 'publish <session> --step 1',
                     f'design merge 1 --flow {self.flow}'):
            self.assertIn(part, error)

    def test_a_ready_request_of_a_host_with_no_drafts_does_not_merge_a_stopped_story(self):
        wt, name = self.stopped(publish=False)
        with unittest.mock.patch.dict(os.environ, {'FAKE_NO_DRAFTS': '1'}):
            _, problem = conductpush.publish_story(self.flow, '1', name, str(wt), at_end=True)
        self.assertIsNone(problem)
        self.assertFalse(self.requests()[0]['draft'])
        self.assertIn(publish.NOT_ENDED, self.refused())

    def test_a_record_of_an_older_version_needs_a_new_publish(self):
        wt, name = self.stopped()
        older = self.step()
        del older['published_ready']
        with self.assertRaisesRegex(flows.FlowError, f'publish {name} --step 1 again'):
            self.check(older)
        self.publish(name, wt)
        self.check(self.step())

    def test_the_readiness_of_another_commit_or_an_incomplete_one_needs_a_new_publish(self):
        _, name = self.stopped()
        step = self.step()
        sha = step['published_sha']
        for record in ({'sha': '0' * 40, 'reasons': []}, {'sha': sha},
                       {'sha': sha, 'reasons': None}, {'sha': sha, 'reasons': [None]}, 'ready'):
            step['published_ready'] = record
            with self.subTest(record=record), \
                    self.assertRaisesRegex(flows.FlowError, f'publish {name} --step 1 again'):
                self.check(step)


class SignedCommits(FlowRepo):
    """log.showSignature makes Git print lines that no reader of the driver may parse."""

    def sign(self):
        """Put a false SSH signature on HEAD (no key, no program starts); the new commit."""
        body = subprocess.run(['git', 'cat-file', 'commit', 'HEAD'], cwd=self.repo, check=True,
                              capture_output=True).stdout
        signature = (b'\ngpgsig -----BEGIN SSH SIGNATURE-----\n AAAA\n'
                     b' -----END SSH SIGNATURE-----\n\n')
        sha = subprocess.run(['git', 'hash-object', '-t', 'commit', '-w', '--stdin'],
                             cwd=self.repo, input=body.replace(b'\n\n', signature, 1), check=True,
                             capture_output=True).stdout.decode().strip()
        git(self.repo, 'update-ref', 'HEAD', sha)
        return sha

    def signed(self, message):
        git(self.repo, 'commit', '-q', '--allow-empty', '-m', message)
        return self.sign()

    def test_the_readers_find_signed_commits(self):
        base = self.branch
        git(self.repo, 'checkout', '-q', '-b', 'story')
        story = self.signed('story work')
        git(self.repo, 'checkout', '-q', '-b', 'epic/x', base)
        git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge story', 'story')
        merge = self.sign()
        table = self.signed(epicmerge.table_message('1'))
        self.write('docs/backlog/item.md', 'item\n')
        git(self.repo, 'add', 'docs/backlog/item.md')
        backlog = self.signed('docs(backlog): add one item')
        git(self.repo, 'config', 'log.showSignature', 'true')
        self.assertGreater(len(git(self.repo, 'log', '-1', '--format=%H').splitlines()), 1)

        self.assertEqual(steps.commit_on(self.repo, table, 'docs(backlog): add one item'),
                         {'commit': backlog})
        self.assertEqual(epicmerge.merge_point(self.repo, story, 'epic/x'), merge)
        self.assertEqual(epicmerge.trailer_commit(self.repo, merge, '1'), table)
        self.assertEqual(publish.backlog_commit(self.repo, 'epic/x', table),
                         {'backlog': {'files': ['docs/backlog/item.md'], 'commit': backlog,
                                      'message': 'docs(backlog): add one item'}, 'tip': backlog})
        self.assertEqual([row[0] for row in rebuild.merge_commits(self.repo, merge, 'epic/x')],
                         [merge, table, backlog])
        self.assertEqual(
            report.git_summary(self.repo, 'epic/x', base, self.repo, [])['commits'],
            git(self.repo, 'log', '--no-show-signature', '--format=%h %s',
                f'{base}..epic/x').splitlines())


class ServerErrors(unittest.TestCase):

    def test_which_errors_can_end_with_time(self):
        for text in ('HTTP 500', 'HTTP 502: Bad Gateway (https://api.github.com/graphql)',
                     'HTTP/2 503', 'GraphQL: Something went wrong while executing your query.',
                     'POST https://gitlab.com/api/v4/projects: 502 Bad Gateway',
                     '503 Service Unavailable', '504 Gateway Timeout',
                     '500 Internal Server Error',
                     "fatal: unable to access 'x': The requested URL returned error: 503"):
            with self.subTest(text=text):
                self.assertTrue(prhost.temporary(text))
        for text in ('HTTP 401: Bad credentials', 'HTTP 404', 'returned error: 403',
                     'GraphQL: A pull request already exists for o:b.', 'not logged in',
                     '! [rejected] b -> b (non-fast-forward)', 'pull/502', '', None):
            with self.subTest(text=text):
                self.assertFalse(prhost.temporary(text))

    def test_the_error_line(self):
        self.assertEqual(prhost.error_line('a\nreturned error: 502\nb\n'), 'returned error: 502')
        self.assertEqual(prhost.error_line('a\nb\n\n'), 'b')
        self.assertEqual(prhost.error_line(''), '?')
        long = f"fatal: unable to access '{'g/' * 100}': The requested URL returned error: 503"
        short = prhost.error_line(long, 160)
        self.assertTrue(len(short) <= 160 and short.startswith('fatal: unable to access'), short)
        self.assertTrue(prhost.temporary(short), short)
        said = prhost.error_line('remote: HTTP 502 https://me:pa@ss@host/r.git token=abc123', 160)
        self.assertEqual(said, 'remote: HTTP 502 https://<set>@host/r.git token=<set>')

    def test_a_draft_that_is_not_ready_keeps_the_line_with_the_server_error(self):
        with unittest.mock.patch.object(common, 'run_quiet',
                                        return_value=(1, 'HTTP 502: Bad Gateway\nsee the log')):
            why = prhost.mark_ready('.', 'github', 'https://github.com/o/r/pull/1')
        self.assertTrue(prhost.temporary(why), why)


class RewrittenRemotes(EpicRepo):

    def test_start_does_not_print_the_credentials_of_a_rewrite(self):
        git(self.repo, 'config', 'url.https://u:secret@host.example/.insteadOf', 'git@github.com:')
        with self.assertRaises(flows.FlowError) as caught:
            steps.publish_access(self.repo)
        self.assertIn('host.example', str(caught.exception))
        self.assertNotIn('secret', str(caught.exception))


class RepositoryUrls(unittest.TestCase):

    def test_the_repository_of_a_remote_url(self):
        def ssh(argv, **kwargs):
            if argv[0] == 'git':
                return 1, ''  # no core.sshCommand
            alias = argv[-1].split('@')[-1]
            host = {'work': 'github.com', 'lab': 'gitlab.com'}.get(alias, alias)
            return 0, f'user git\nhostname {host}\nport 22'

        with unittest.mock.patch.object(common, 'run_quiet', side_effect=ssh), \
                unittest.mock.patch.dict(os.environ, {'GIT_SSH_COMMAND': ''}):
            for url, repo in (
                    ('https://u@github.com/o/r.git', 'https://github.com/o/r'),
                    ('https://git.example.com:8443/g/sub/r', 'https://git.example.com:8443/g/sub/r'),
                    ('git@work:o/r.git', 'https://github.com/o/r'),
                    ('ssh://git@ssh.github.com:443/o/r.git', 'https://github.com/o/r'),
                    ('/local/github/r.git', None), ('C:/github/r.git', None),
                    ('file:///github/o/r.git', None)):
                with self.subTest(url=url):
                    self.assertEqual(remotes.repo_url(url), repo)
            self.assertEqual(remotes.remote_host('git@work:team/repo.git'), 'github')
            self.assertIsNone(remotes.remote_host('git@elsewhere:team/repo.git'))
            # the project path never selects the tool
            self.assertEqual(remotes.remote_host('git@lab:team/github-migration.git'), 'gitlab')
            self.assertIsNone(remotes.remote_host('https://example.com/github/gitlab.git'))

    def test_the_address_of_a_network_check_is_the_one_that_git_connects_to(self):
        config = 'user git\nhostname lab.corp\nport 2200'
        with unittest.mock.patch.object(common, 'run_quiet') as run, \
                unittest.mock.patch.dict(os.environ, {'GIT_SSH_COMMAND': '', 'GIT_SSH': ''}):
            for ssh, url, address in (
                    ((1, ''), 'http://u:secret@lab.corp/g/r.git', 'http://lab.corp'),
                    ((1, ''), 'https://lab.corp:8443/g/r.git', 'https://lab.corp:8443'),
                    ((1, ''), 'ssh://git@lab.corp:2222/g/r.git', 'ssh://lab.corp:2222'),
                    ((1, ''), 'git@lab.corp:g/r.git', 'ssh://lab.corp:22'),
                    ((1, ''), 'git@[2001:db8::1]:g/r.git', 'ssh://[2001:db8::1]:22'),
                    ((0, config), 'git@work:g/r.git', 'ssh://lab.corp:2200'),
                    ((0, 'hostname ssh.github.com\nport 443'), 'git@github.com:o/r.git',
                     'ssh://ssh.github.com:443'),
                    ((1, ''), '/local/r.git', None), ((1, ''), 'C:/r.git', None),
                    ((1, ''), 'file:///g/r.git', None), ((1, ''), None, None)):
                with self.subTest(url=url, ssh=ssh):
                    run.return_value = ssh
                    self.assertEqual(remotes.connect_url(url), address)
                    if address:
                        self.assertIsNotNone(netwait.address(address))

    def test_a_url_in_a_message_has_no_credentials(self):
        for url, safe in (
                ('https://oauth2:secret@host.example/o/r.git', 'https://host.example/o/r.git'),
                ('https://secret@host.example/o/r.git?token=secret', 'https://host.example/o/r.git'),
                ('hg::https://u:p@ss@host.example/r', 'hg::https://host.example/r'),
                ('git@host.example:o/r.git', 'git@host.example:o/r.git')):
            with self.subTest(url=url):
                self.assertEqual(remotes.safe_url(url), safe)
        made = prhost.open_pr('.', 'https://u:secret@host.example/o/r.git', 'b', 'main',
                              't', 'b', False)
        self.assertNotIn('secret', made['skipped'])


if __name__ == '__main__':
    unittest.main()

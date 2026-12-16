"""The repository of an autopilot test with the fake runner, a helper that no test file runs.

`EndToEnd` is the base class of the tests that run the driver with real processes: temporary Git
repositories, a bare remote, the fake runner of test_autopilot, a fake gh and fake model CLIs.
It has no test of its own.
"""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

from test_autopilot import FAKE, python_tool  # noqa: E402
from test_autopilot_flows import DRIVER, git  # noqa: E402
from test_autopilot_steps import EPIC, PLAN, EpicRepo  # noqa: E402

# the model CLIs the driver checks before a run: logged in, never the real ones
FAKE_MODEL_CLI = '''\
import json, sys
if '--version' in sys.argv:
    print('cli 0.169.0')
elif 'auth' in sys.argv:
    print(json.dumps({'loggedIn': True}))
else:
    print('No findings.')
'''
TERMINAL = ('done', 'failed', 'stopped')


class EndToEnd(EpicRepo):
    """The repository of EpicRepo (bare remote, fake gh) with the fake runner on the PATH.

    The fake runner commits its work (FAKE_MODE=commit), as the real runner does after each
    task, so publish has commits to push and design merge has a commit to merge.
    """

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        fake = base / ('fake-cli.py' if os.name == 'nt' else 'fake-cli')
        fake.write_text(f'#!{sys.executable}\n' + FAKE, encoding='utf-8')
        fake.chmod(0o755)
        clis = base / 'model-clis'
        clis.mkdir()
        for name in ('claude', 'codex'):
            python_tool(clis / name, FAKE_MODEL_CLI)
        for var in ('TMUX', 'KITTY_LISTEN_ON', 'AUTOPILOT_WATCH_GAP_S', 'FAKE_FATAL'):
            self.env.pop(var, None)
        self.env.update(
            AUTOPILOT_CLI=str(fake), AUTOPILOT_BACKOFF='0', AUTOPILOT_NO_ROUTER='1',
            AUTOPILOT_LAUNCH_METHOD='popen',  # no test calls a real launchctl
            AUTOPILOT_SLEEP_GUARD='off',  # no test holds a real power assertion
            AUTOPILOT_LIMIT_MIN='1', AUTOPILOT_CODEX_LOGIN_OK='1', AUTOPILOT_TIMEOUTS='',
            AUTOPILOT_DRIVER_DIR=str(DRIVER.parent), FAKE_COUNTER=str(base / 'counter'),
            FAKE_MODE='commit', PATH=f"{clis}{os.pathsep}{self.env['PATH']}")
        # the default branch comes from the remote, whatever init.defaultBranch says
        git(self.repo, 'remote', 'set-head', 'origin', self.branch)
        self.started = []
        self.addCleanup(self.stop_sessions)

    # the worker role

    def launch(self, *args, cwd=None, env=None):
        """Start a runner session (plan, run or resume); the test stops it at the end."""
        out = self.ap(*args, cwd=cwd, env=env)
        self.assertIn('session', out, out)
        self.started.append(out['session'])
        return out

    def stop_sessions(self):
        for sid in self.started:
            self.ap('stop', sid, ok=False)

    def until(self, sid, status, since=0, worker=None):
        """Watch a session as its worker (wait --worker) until it reaches status."""
        deadline, rep = time.time() + 60, None
        watcher = ['--worker', worker] if worker else []
        while time.time() < deadline:
            rep = self.ap('wait', sid, '--timeout', '20', '--since', str(since), *watcher)
            if rep['status'] == status:
                return rep
            if rep['status'] in TERMINAL:
                break
            since = rep['seq']
        self.fail(f'{sid} never reached {status}: {rep}')

    def ask(self, flow, worker, sid, prompt, question, recommend, decision, reason='x'):
        """A worker sends the open prompt of its session to the queue."""
        return self.ap('question', 'add', '--flow', flow, '--from', worker, '--session', sid,
                       '--prompt', str(prompt['id']), '--question', question, '--recommend',
                       str(recommend), '--reason', reason, '--decision', decision)

    def story(self, flow, sid, env=None):
        """A story worker: claim, the story worktree from the epic, its plan, then the run."""
        worker = f'story-{sid}'
        self.ap('flow', 'claim', '--flow', flow, '--worker', worker, '--stage', 'run',
                '--step', sid)
        opened = self.ap('design', 'worktree', sid, '--flow', flow, '--worker', worker)
        wt = Path(opened['worktree'])
        plan = f'docs/plans/20261201-story-{sid}.md'
        (wt / plan).parent.mkdir(parents=True, exist_ok=True)
        (wt / plan).write_text(PLAN.replace('Crawler catalog', f'Story {sid}'), encoding='utf-8')
        run = self.launch('run', '--plan', plan, '--flow', flow, '--step', sid, cwd=wt,
                          env=env)
        self.assertEqual(run['step'], sid)
        return {'worker': worker, 'wt': wt, 'run': run['session'], 'opened': opened}

    def publish_and_merge(self, flow, sid, worker, wt, run):
        """The end of a story: its published commit merged into the epic, the claim ended."""
        pub = self.ap('publish', run, '--worker', worker, cwd=wt)
        self.assertEqual((pub['base'], pub['step'], pub['pushed']), (EPIC, sid, True))
        self.assertEqual(pub['published_sha'], self.remote_sha(pub['branch']))
        merged = self.ap('design', 'merge', sid, '--flow', flow, '--worker', worker)
        self.assertEqual((merged['state'], merged['merged']), ('done', True))
        self.ap('flow', 'release', '--flow', flow, '--worker', worker)
        return pub, merged

    # the orchestrator role

    def relay(self, flow, qid, *answer, env=None):
        """flow next returns the head question; show it, then answer it as the user."""
        out = self.ap('flow', 'next', '--flow', flow, '--timeout', '10', '--json', env=env)
        q = out['question']
        self.assertEqual((q['qid'], q['head']), (qid, True), out)
        self.assertTrue(self.ap('question', 'shown', qid, env=env)['shown'])
        return q, self.ap('question', 'answer', qid, *answer, '--by', 'user', env=env)

    def stored(self, flow, qid):
        """The question file of the queue (its deadline is not in the printed view)."""
        path = self.state / 'flows' / flow / 'questions' / f"{qid.rsplit('.', 1)[1]}.json"
        return json.loads(path.read_text(encoding='utf-8'))

    def session_meta(self, sid):
        path = self.state / 'sessions' / sid / 'session.json'
        return json.loads(path.read_text(encoding='utf-8'))

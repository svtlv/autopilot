"""Autopilot 2: flow state (flow.json), worker claims, step states and the shared state root."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'cli/autopilot.py'
sys.path.insert(0, str(DRIVER.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_ready  # noqa: E402
from autopilot_driver import changes, flowdone, flows, layout, waiting  # noqa: E402
from test_autopilot_design import COMPLETE  # noqa: E402
from test_autopilot_v2 import Repo  # noqa: E402

GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
          'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
HOST_VARS = ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'ORCA_TERMINAL_HANDLE', 'TMUX_PANE',
             'WEZTERM_PANE', 'KITTY_WINDOW_ID', 'ITERM_SESSION_ID')
DESIGN = 'docs/designs/20261201-digest.md'
# the steps of COMPLETE without dependencies: eight steps that may all start at once
FLAT = re.sub(r'\*\*Depends on:\*\* .*', '**Depends on:** none', COMPLETE)


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


class FlowRepo(Repo):
    """A committed repository; the driver state lives in a temporary state folder."""

    def setUp(self):
        super().setUp()
        self.state = Path(self.env['AUTOPILOT_STATE_DIR'])
        for var in HOST_VARS:
            self.env.pop(var, None)
        self.env.update(GIT_ID)
        ready = autopilot_ready.environment(os.environ['PATH'])
        self.env.update(ready)
        patcher = unittest.mock.patch.dict(os.environ, {
            'AUTOPILOT_STATE_DIR': str(self.state), **GIT_ID, **ready,
            'AGROUTER_CONFIG_DIR': self.env['AGROUTER_CONFIG_DIR'],
            'AUTOPILOT_CONFIG': self.env['AUTOPILOT_CONFIG']})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in HOST_VARS:
            os.environ.pop(var, None)  # patch.dict puts them back after the test
        self.write('README.md', 'readme\n')
        autopilot_ready.configs(self.repo)
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'init')
        self.branch = git(self.repo, 'branch', '--show-current')

    def ap(self, *args, cwd=None, env=None, ok=True):
        """Run the driver; the last JSON line (ok) or (return code, last JSON line)."""
        res = subprocess.run([sys.executable, str(DRIVER), *args], cwd=cwd or self.repo,
                             env=env or self.env, capture_output=True, text=True,
                             encoding='utf-8', timeout=60)
        lines = res.stdout.strip().splitlines()
        out = json.loads(lines[-1]) if lines else None
        if ok:
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            return out
        return res.returncode, out

    def flow_json(self, flow):
        return json.loads((self.state / 'flows' / flow / 'flow.json').read_text(encoding='utf-8'))

    def edit_flow_json(self, flow, **changes):
        path = self.state / 'flows' / flow / 'flow.json'
        info = json.loads(path.read_text(encoding='utf-8'))
        info.update(changes)
        path.write_text(json.dumps(info), encoding='utf-8')

    def approve(self, flow, rel=DESIGN):
        """Record the epic file as approved (what a yes to the design-review question does)."""
        path = self.repo / rel
        return flows.accept_design(flow, {'path': layout.rel(self.repo, path),
                                          'blob': flows.blob_hash(path.read_bytes())}, 'user')

    def design_flow(self, text=COMPLETE, kind='complex'):
        """A flow with a design attached (what `design start` does in Task 8)."""
        path = self.write(DESIGN, text)
        flow = flows.start_flow(kind, 'build the digest platform', str(self.repo))['flow']
        flows.set_design(flow, path, str(self.repo))
        return flow

    def states(self, flow):
        return {sid: s['state'] for sid, s in self.flow_json(flow)['steps'].items()}

    def set_done(self, flow, *ids):
        """Mark steps done as `design merge` does (the command refuses done)."""
        info = self.flow_json(flow)
        for sid in ids:
            info['steps'][sid]['state'] = 'done'
        self.edit_flow_json(flow, steps=info['steps'])


class SavedConflict(FlowRepo):
    """The merge conflict of a story: active while the story has work, saved while it is stopped."""

    CONFLICT = {'conflicts': ['src/app.py'], 'conflict_sha': 'sha-1'}

    def setUp(self):
        super().setUp()
        self.flow = self.design_flow(FLAT)

    def fields(self, sid='1'):
        step = self.flow_json(self.flow)['steps'][sid]
        return {k: step[k] for k in ('conflicts', 'conflict_sha', 'saved_conflict') if k in step}

    def conflict(self):
        """Story 1 as `design merge` leaves it after a conflict."""
        flows.set_step(self.flow, '1', 'blocked', reason='merge conflict', extra=self.CONFLICT)
        self.assertEqual(self.fields(), self.CONFLICT)  # a new conflict stays active

    def test_a_stop_saves_the_conflict_and_a_requeue_makes_it_active_again(self):
        self.conflict()
        for state in ('blocked', 'failed'):
            with self.subTest(state=state):
                flows.set_step(self.flow, '1', state, reason='the timer')
                self.assertEqual(self.fields(), {'saved_conflict': self.CONFLICT})
                self.assertFalse(flowdone.conflicted(self.flow_json(self.flow)['steps']['1']))
        self.assertEqual(waiting.status(self.flow)['steps']['1']['saved_conflict'], self.CONFLICT)
        for state in ('queued', 'planning', 'running'):
            flows.set_step(self.flow, '1', state)
            self.assertEqual(self.fields(), self.CONFLICT)
            self.assertTrue(flowdone.conflicted(self.flow_json(self.flow)['steps']['1']))

    def test_a_requeue_keeps_an_active_conflict_and_a_new_one_replaces_the_saved_one(self):
        self.conflict()
        flows.set_step(self.flow, '1', 'queued')
        self.assertEqual(self.fields(), self.CONFLICT)
        flows.set_step(self.flow, '1', 'blocked', reason='the timer')
        new = {'conflicts': ['README.md'], 'conflict_sha': 'sha-2'}
        flows.set_step(self.flow, '1', 'blocked', reason='merge conflict', extra=new)
        self.assertEqual(self.fields(), new)

    def test_a_story_that_its_dependency_blocks_saves_its_conflict_too(self):
        self.conflict()
        flows.set_step(self.flow, '1', 'queued')
        info = self.flow_json(self.flow)
        info['steps']['1']['depends_on'] = ['2']  # a revised design: story 1 needs story 2 now
        self.edit_flow_json(self.flow, steps=info['steps'])
        flows.set_step(self.flow, '2', 'failed', reason='by hand')
        self.assertEqual((self.states(self.flow)['1'], self.fields()),
                         ('blocked', {'saved_conflict': self.CONFLICT}))
        flows.set_step(self.flow, '2', 'queued')
        self.assertEqual((self.states(self.flow)['1'], self.fields()), ('queued', self.CONFLICT))


class ActiveStories(FlowRepo):
    """The limit of active stories comes from the autopilot config of the flow repository."""

    def limit(self, value):
        self.write('.autopilot/config', f'[epic]\nmax_active_stories = {value}\n')

    def ready(self, flow):
        return flows.ready_steps(flows.load_flow(flow))

    def start(self, flow, *ids):
        for sid in ids:
            flows.set_step(flow, sid, 'planning')

    def test_the_default_gives_three_stories_and_refuses_a_fourth(self):
        flow = self.design_flow(FLAT)
        ready = self.ready(flow)
        self.assertEqual(len(ready), 3)
        self.start(flow, *ready)
        self.assertEqual(self.ready(flow), [])
        fourth = next(sid for sid in self.states(flow) if sid not in ready)
        with self.assertRaisesRegex(flows.SlotsFull, 'at the same time is 3'):
            self.start(flow, fourth)
        self.assertEqual(self.states(flow)[fourth], 'queued')

    def test_a_higher_value_gives_more_stories(self):
        flow = self.design_flow(FLAT)
        self.limit(5)
        ready = self.ready(flow)
        self.assertEqual(len(ready), 5)
        self.start(flow, *ready)
        self.assertEqual(list(self.states(flow).values()).count('planning'), 5)

    def test_the_value_one_gives_one_story_and_the_error_names_it(self):
        flow = self.design_flow(FLAT)
        self.limit(1)
        first, second = list(self.states(flow))[:2]
        self.assertEqual(self.ready(flow), [first])
        self.start(flow, first)
        with self.assertRaisesRegex(flows.SlotsFull, 'at the same time is 1$'):
            self.start(flow, second)

    def test_a_lower_value_during_a_flow_stops_no_active_story(self):
        flow = self.design_flow(FLAT)
        active = self.ready(flow)
        self.start(flow, *active)
        self.limit(2)
        self.assertEqual(self.ready(flow), [])
        states = self.states(flow)
        self.assertEqual([states[sid] for sid in active], ['planning'] * 3)
        flows.set_step(flow, active[0], 'running')  # an active story still moves on

    def test_a_merging_story_holds_a_slot(self):
        flow = self.design_flow(FLAT)
        self.limit(1)
        first, second = list(self.states(flow))[:2]
        steps = self.flow_json(flow)['steps']
        steps[first]['state'] = 'merging'  # only design merge sets it
        self.edit_flow_json(flow, steps=steps)
        self.assertEqual(self.ready(flow), [])
        with self.assertRaisesRegex(flows.SlotsFull, 'at the same time is 1$'):
            self.start(flow, second)


if __name__ == '__main__':
    unittest.main()

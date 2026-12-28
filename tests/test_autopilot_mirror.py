"""The state mirror in the Git folder: what it copies, how a lost state folder comes back and
how the test fence keeps it away from every other repository.

Each test makes its own temporary repository and state folder and sets the fence to the folder
that holds them. It deletes only those.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import autopilot_ready  # noqa: E402

import test_autopilot  # noqa: E402  (the fake runner; a name import would run its tests)
from test_autopilot_flows import DRIVER, FlowRepo, git  # noqa: E402
from test_autopilot_steps import EPIC, FLAT, PLAN, EpicRepo  # noqa: E402
sys.path.insert(0, str(DRIVER.parent))
import autopilot_route  # noqa: E402  (it imports the driver, so it follows the path line)
from autopilot_driver import (  # noqa: E402
    common, conductlaunch, conductrec, decidestore, flowresume, flows, guard, mirror, rebuild, side,
    steps, supervisor, watch, worktree)


def rename_folder(folder, target):
    """os.rename of a folder that a running driver reads: Windows refuses it while the driver has
    a file in it open, so try again for a short time."""
    end = time.monotonic() + 5
    while True:
        try:
            return os.rename(folder, target)
        except PermissionError:
            if os.name != 'nt' or time.monotonic() > end:
                raise
            time.sleep(0.01)


class MirrorRepo(FlowRepo):
    """FlowRepo with the mirror on: the fence is the temporary folder of the test, and the
    in-process calls work from the temporary repository."""

    def setUp(self):
        super().setUp()
        self.fence = Path(self.tmp.name).resolve()
        self.env['AUTOPILOT_MIRROR_FENCE'] = str(self.fence)
        patcher = unittest.mock.patch.dict(os.environ,
                                           {'AUTOPILOT_MIRROR_FENCE': str(self.fence)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.mirror = self.repo.resolve() / '.git' / mirror.MIRROR_DIR

    def lose_state(self):
        self.assertIn(self.fence, self.state.resolve().parents)  # the test's own folder
        shutil.rmtree(self.state)

    def new_flow(self):
        return self.ap('flow', 'start', '--task', 'build it')['flow']  # no kind: no conductor

    def new_session(self, flow, sid='20260101-000000-run-abcd'):
        sdir = self.state / 'sessions' / sid
        common.write_json(sdir / 'state.json', {'status': 'done', 'seq': 0, 'events': []})
        common.log_decision(sdir, kind='note', by='autopilot', text='before session.json')
        common.write_json(sdir / 'session.json', {'kind': 'run', 'flow': flow,
                                                  'repo': str(self.repo)})
        return sdir


class Restore(MirrorRepo):
    def recoveries(self, flow):
        return [d for d in common.read_jsonl(self.state / 'flows' / flow / 'decisions.jsonl')
                if d.get('kind') == 'recovery']

    def test_a_folder_that_goes_before_the_lock_file_is_made_comes_back(self):
        path = self.fence / 'lock' / 'questions.lock'

        def lose():  # file_lock reads its token after it made the folder
            path.parent.rmdir()
            return 'token'
        with unittest.mock.patch.object(common, 'own_token', lose), common.file_lock(path, wait=0):
            self.assertTrue(path.is_file())
        with unittest.mock.patch.object(common, 'make_dirs'), \
                self.assertRaises(FileNotFoundError):  # it cannot come back
            with common.file_lock(self.fence / 'gone' / 'x.lock', wait=0):
                pass

    def test_a_watch_lease_that_is_gone_is_written_again(self):
        path = self.fence / 'lease' / 'watcher.json'
        me = {'pid': os.getpid()}
        self.assertFalse(watch.superseded(path, me, path.with_suffix('.lock')))
        self.assertEqual(common.read_json(path), me)
        for other in (1, None):  # a newer watch, running or ended
            common.write_json(path, {'pid': other})
            self.assertTrue(watch.superseded(path, me, path.with_suffix('.lock')))


class SideRecord(MirrorRepo):
    """Story 3: `side.json` is a mirrored file; the brief and the result are not."""

    def test_the_side_record_comes_back_but_the_brief_and_the_result_do_not(self):
        autopilot_route.no_router(self)  # `side.start` routes the brief: no real agrouter
        flow = self.new_flow()
        with flows.edit_flow(flow) as info:  # a kind, so the flow takes a task
            info['kind'] = 'simple'
        out = side.start(flow, 'Read the zebra-quartz logs.\n', 'codex')
        side.result_path(flow, out['id']).write_text('walrus-lantern\n', encoding='utf-8')
        copy = self.mirror / 'flows' / flow / side.RECORD
        self.assertTrue(copy.is_file())
        self.assertEqual(common.read_json(copy)['tasks'][out['id']]['route'],
                         {'host': 'codex', 'model': None, 'effort': None, 'source': 'host-default'})
        self.assertNotIn('zebra-quartz', copy.read_text(encoding='utf-8'))
        self.assertFalse((self.mirror / 'flows' / flow / 'side').exists())
        self.lose_state()
        listed = side.list_tasks(flow)  # the lost folder comes back from the mirror
        self.assertEqual([(t['id'], t['state'], t['route']) for t in listed],
                         [(out['id'], 'running',
                           {'host': 'codex', 'model': None, 'effort': None, 'source': 'host-default'})])
        self.assertFalse(side.task_dir(flow, out['id']).joinpath('brief.md').exists())


class OwnerStopMark(MirrorRepo):
    """`owner-stop.json` is a mirrored file, so `flow resume` never starts a session that the
    owner stopped, also after a lost state folder."""

    def test_the_mark_comes_back_and_a_cancelled_one_does_not(self):
        flow = self.new_flow()
        kept = self.new_session(flow)
        cancelled = self.new_session(flow, '20260101-000001-run-dcba')
        for sdir in (kept, cancelled):
            guard.mark_owner_stop(sdir)
        guard.mark_owner_stop(cancelled, cancel=True)
        (kept / guard.OWNER_STOP_FILE).unlink()  # only this file is lost
        self.assertTrue(guard.owner_stopped(kept))
        self.lose_state()
        flows.load_flow(flow)  # the flow and its sessions come back from the mirror
        self.assertEqual((guard.owner_stopped(kept), guard.owner_stopped(cancelled)),
                         (True, False))


class DecisionRecord(MirrorRepo):
    """restore_record: one `decision.json` comes back while `flow.json` exists."""

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(common, 'LOCK_WAIT_S', 1)  # no test waits 15 minutes
        patcher.start()
        self.addCleanup(patcher.stop)
        self.flow = flows.start_flow('simple', 'build it', str(self.repo))['flow']
        self.path = decidestore.folder(self.flow, 'd1') / 'decision.json'
        self.copy = self.mirror / 'flows' / self.flow / 'decisions' / 'd1' / 'decision.json'
        self.rec = {'id': 'd1', 'flow': self.flow, 'ref': f'{self.flow}.d1',
                    'event': 'plan-prompt', 'state': 'running',
                    'subject': {'session': 's1', 'prompt': 'p1'},
                    'starts': [], 'job': str(self.path.with_name('job.md'))}
        decidestore.save(self.rec)

    def restore(self, did='d1'):
        return mirror.restore_record(self.flow, did)

    def notes(self):
        return [d['text'] for d in common.read_jsonl(common.flow_dir(self.flow) /
                                                     'decisions.jsonl') if d.get('restored')]

    def test_a_missing_and_a_damaged_record_come_back_with_one_note_each(self):
        for number, bad in enumerate((None, b'{"id": "d1", '), start=1):
            with self.subTest(bad=bad):
                self.path.unlink()
                if bad:
                    self.path.write_bytes(bad)
                self.assertTrue(self.restore())
                self.assertEqual(common.read_json(self.path), self.rec)
                self.assertEqual(self.notes(), [
                    'restored decisions/d1/decision.json from the state mirror'] * number)
        self.assertEqual(self.path.with_name('decision.json.damaged').read_bytes(), bad)
        self.assertEqual(sorted(p.name for p in self.copy.parent.iterdir()),
                         ['decision.json', 'starts.json'])  # the damaged file is no news

    def test_a_readable_record_stays_also_when_it_comes_back_before_the_locks(self):
        newer = dict(self.rec, state='settled')
        self.path.write_text(json.dumps(newer), encoding='utf-8')  # the mirror has the older one
        self.assertTrue(self.restore())
        self.assertEqual(common.read_json(self.path), newer)
        real = common.file_lock

        def lock(path, **how):  # another writer puts the record back during the wait
            if Path(path).name == 'restore.lock':
                self.path.write_text(json.dumps(newer), encoding='utf-8')
            return real(path, **how)
        self.path.unlink()
        with unittest.mock.patch.object(common, 'file_lock', lock):
            self.assertTrue(self.restore())
        self.assertEqual((common.read_json(self.path), self.notes()), (newer, []))

    def test_a_copy_that_is_no_valid_record_of_this_decision_is_not_used(self):
        self.path.unlink()
        no_job = {key: value for key, value in self.rec.items() if key != 'job'}
        for bad in (dict(self.rec, id='d2', ref=f'{self.flow}.d2'), no_job, 'torn'):
            with self.subTest(bad=bad):
                self.copy.write_text('{"id"' if bad == 'torn' else json.dumps(bad),
                                     encoding='utf-8')
                self.assertFalse(self.restore())
                self.assertFalse(self.path.exists())
        self.assertEqual(self.notes(), [])

    def test_an_unknown_decision_gets_no_folder(self):
        self.assertFalse(self.restore('d9'))
        self.assertFalse(decidestore.folder(self.flow, 'd9').exists())

    def test_a_busy_lock_is_an_error_and_not_a_missing_copy(self):
        self.path.unlink()
        with unittest.mock.patch.object(common, 'LOCK_WAIT_S', 0), \
                decidestore.record_lock(self.flow, 'd1'), self.assertRaises(common.LockTimeout):
            self.restore()
        self.assertTrue(self.restore())

    def test_a_flow_that_is_lost_too_comes_back_first_and_no_lock_waits_for_itself(self):
        self.lose_state()
        self.assertTrue(self.restore())
        self.assertTrue((common.flow_dir(self.flow) / 'flow.json').is_file())
        self.assertEqual(common.read_json(self.path), self.rec)
        # the same loss between the read and restore.lock: this restore asks for no second one
        real = mirror._put_record

        def put(*args):
            (common.flow_dir(self.flow) / 'flow.json').unlink()
            return real(*args)
        self.path.unlink()
        locked = []  # at the time of the call: after `restore_record` the lock is always gone
        with unittest.mock.patch.object(mirror, '_put_record', put), \
                unittest.mock.patch.object(mirror, 'restore', lambda *_: locked.append(
                    (self.mirror / 'restore.lock').exists())):
            self.restore()
        self.assertNotIn(True, locked)
        self.assertEqual(common.read_json(self.path), self.rec)


class LossCheck(MirrorRepo):
    """The loss check on a supervisor with no live runner: it runs on every system."""

    def supervisor(self, repo=None, flow=True):
        self.flow = self.new_flow() if flow else None
        sdir = self.new_session(self.flow)
        if repo:
            common.write_json(sdir / 'session.json', {'kind': 'run', 'flow': self.flow,
                                                      'repo': str(repo)})
        sup = supervisor.Supervisor(sdir)
        self.addCleanup(lambda: sup.log.close())
        self.addCleanup(sup.remove_runner_folder)
        sup.state['status'] = 'running'
        sup.event('started', attempt=1)
        sup.start_watch()
        return sup

    def lose_records(self, sup, mirror_too=False):
        flow_json = self.state / 'flows' / self.flow / 'flow.json'
        for path in (sup.sdir / 'session.json', flow_json):
            self.assertIn(self.fence, path.resolve().parents)  # the test's own folder
            path.unlink()
        if mirror_too:
            self.assertIn(self.fence, self.mirror.parents)
            shutil.rmtree(self.mirror)

    def recoveries(self, folder):
        return [d['text'] for d in common.read_jsonl(folder / 'decisions.jsonl')
                if d.get('kind') == 'recovery']

    def test_a_state_folder_that_cannot_be_written_stops_the_runner(self):
        sup = self.supervisor()
        self.lose_records(sup)
        with unittest.mock.patch.object(common, 'make_dirs',
                                        side_effect=PermissionError('read-only')), \
                unittest.mock.patch.object(sup, 'kill_child') as kill, \
                unittest.mock.patch.object(sys, 'stderr'):
            self.assertTrue(sup.check_loss(force=True))
        kill.assert_called_once_with()
        self.assertEqual(sup.state['status'], 'failed')
        self.assertIn('cannot be written', sup.state['last_error'])
        with unittest.mock.patch.object(sup, 'save') as save:
            sup.linger()
        save.assert_not_called()


@unittest.skipIf(os.name == 'nt', 'Windows refuses to delete a folder that a live run holds')
class LiveLoss(unittest.TestCase):
    """A real supervisor and a fake runner that waits for the test, then the folders go."""

    drive = test_autopilot.AutopilotDriver.drive

    def setUp(self):
        test_autopilot.AutopilotDriver.setUp(self)
        self.fence = Path(self.tmp.name).resolve()
        self.state = self.fence / 'state'
        self.mirror = self.repo.resolve() / '.git' / mirror.MIRROR_DIR
        self.gate = self.fence / 'gate'
        self.env.update(AUTOPILOT_MIRROR_FENCE=str(self.fence), FAKE_MODE='gated',
                        FAKE_GATE=str(self.gate), AUTOPILOT_PROGRESS_S='0.3',
                        GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com',
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')
        self.addCleanup(self.gate.touch)  # no fake runner stays behind a failed test
        (self.repo / 'p.md').write_text('# Plan\n### Task 1: one\n- [ ] a\n', encoding='utf-8')
        for args in (['add', '-A'], ['commit', '-qm', 'init']):
            subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True)

    def wait_for(self, what, check):
        end = time.time() + 40
        while time.time() < end:
            if check():
                return
            time.sleep(0.1)
        self.fail(f'timed out: {what}')

    def run_state(self, sid):
        return common.read_json(self.state / 'sessions' / sid / 'state.json', {}) or {}

    def kinds(self, sid):
        return [e['kind'] for e in self.run_state(sid).get('events', [])]

    def start(self, *args):
        flow = self.drive('flow', 'start', '--task', 'build it')['flow']
        autopilot_ready.record_kind(self.state, flow)  # no conductor: the test runs the session
        sid = self.drive('run', '--plan', 'p.md', '--flow', flow, *args)['session']
        self.wait_for('the first step', lambda: 'section' in self.kinds(sid))
        # a box that is ticked before the first look at the plan is not a task of this run
        self.wait_for('the first look at the plan', lambda: self.run_state(sid).get('tasks'))
        return flow, sid

    def delete(self, folder):
        """Move the folder away in one step, then delete it: the supervisor writes meanwhile."""
        self.assertIn(self.fence, folder.resolve().parents)  # the test's own folder
        trash = self.fence / f'trash-{folder.name}'
        rename_folder(folder, trash)
        shutil.rmtree(trash)

    def finish(self, sid):
        self.gate.touch()
        self.wait_for('the end', lambda: self.run_state(sid).get('status') in
                      ('done', 'failed', 'stopped'))
        return self.run_state(sid)

    def check_survived(self, flow, sid, source):
        sdir = self.state / 'sessions' / sid
        self.wait_for('the report', lambda: 'state-restored' in self.kinds(sid))
        state = self.finish(sid)
        self.assertEqual((state['status'], state['attempt']), ('done', 1))
        self.assertEqual(state['restarts'], [])
        self.assertEqual(list(state['task_log']), ['Task 1: one'])
        self.assertTrue(state['task_log']['Task 1: one'].get('commit'))
        [report] = [e for e in state['events'] if e['kind'] == 'state-restored']
        self.assertEqual(report['source'], source)
        self.assertEqual(common.read_json(sdir / 'session.json')['flow'], flow)
        self.assertIn('after the gate', (sdir / 'output.log').read_text(encoding='utf-8'))

    def test_a_deleted_state_root_comes_back_and_the_run_ends_done(self):
        flow, sid = self.start()
        self.delete(self.state)
        self.check_survived(flow, sid, 'mirror')
        self.assertTrue((self.state / 'flows' / flow / 'flow.json').is_file())

    def test_with_the_mirror_lost_too_the_supervisor_reports_and_goes_on(self):
        flow, sid = self.start()
        self.delete(self.mirror)
        self.delete(self.state)
        self.check_survived(flow, sid, 'memory')

    def test_a_removed_worktree_is_reported_and_not_restarted(self):
        tree = self.fence / 'run-tree'
        subprocess.run(['git', 'worktree', 'add', '-q', '-b', 'run', str(tree)], cwd=self.repo,
                       env=self.env, check=True)
        autopilot_ready.configs(tree)  # Git ignores them, as in the main checkout
        self.repo, main = tree, self.repo
        _, sid = self.start()
        self.repo = main
        self.delete(tree)
        self.wait_for('the end', lambda: self.run_state(sid).get('status') == 'failed')
        state = self.run_state(sid)
        self.assertIn('is gone', state['last_error'])
        self.assertEqual((state['attempt'], state['restarts']), (1, []))
        self.assertFalse(tree.exists())
        self.wait_for('the runner to stop', lambda: not common.pid_alive(state['child_pid']))


class Rebuild(EpicRepo):
    """flow rebuild with the state folder and the mirror lost: the mirror is off in this class,
    so the branches are all that is left."""

    TICKED = PLAN.replace('- [ ] add the table', '- [x] add the table')

    def lose_state(self):
        self.assertIn(Path(self.tmp.name).resolve(), self.state.resolve().parents)
        shutil.rmtree(self.state)

    def rebuild(self, flow, **kwargs):
        """`flow rebuild` in this process, with a fake start: no real conductor runs. The fake is
        `self.launch`."""
        with unittest.mock.patch.object(conductlaunch, 'start',
                                        return_value={'method': 'popen'}) as self.launch:
            return rebuild.rebuild_flow(flow, cwd=str(self.repo), **kwargs)

    def recoveries(self, flow):
        path = self.state / 'flows' / flow / 'decisions.jsonl'
        return [d for d in common.read_jsonl(path) if d.get('rebuilt')]

    def test_the_epic_and_the_base_must_be_clear(self):
        flow, _ = self.start()
        self.lose_state()
        git(self.repo, 'config', '--unset', worktree.owner_key(EPIC))
        with self.assertRaisesRegex(flows.FlowError, '--epic'):
            self.rebuild(flow)
        with self.assertRaisesRegex(flows.FlowError, '--base'):
            self.rebuild(flow, epic=EPIC, base=EPIC)
        git(self.repo, 'checkout', '-q', '--detach')
        with self.assertRaisesRegex(flows.FlowError, '--base'):
            self.rebuild(flow, epic=EPIC)
        self.assertIsNone(worktree.branch_owner(self.repo, EPIC))
        out = self.rebuild(flow, epic=EPIC, base=self.branch)
        self.assertEqual((out['source'], out['base']), ('branches', self.branch))
        self.assertEqual(worktree.branch_owner(self.repo, EPIC), flow)

    def states(self):
        """A lost flow with a done, a running and a planning story, and the others queued; the
        planning story has no worktree. The flow id."""
        flow, _ = self.start(FLAT)
        self.story(flow, '1', {'one.txt': 'one\n'})
        self.ap('design', 'merge', '1', '--flow', flow)
        wt = Path(steps.open_step(flow, '2')['worktree'])
        self.work(wt, {'docs/plans/20261201-two.md': self.TICKED}, 'plan two')
        plain = Path(steps.open_step(flow, '3')['worktree'])
        self.work(plain, {'docs/plans/20261201-three.md': PLAN}, 'plan three')
        git(self.repo, 'worktree', 'remove', str(plain))
        self.lose_state()
        return flow

    def check_record(self, flow):
        record = conductrec.read(flow)
        self.assertEqual((record['state'], record['stage'], record['step']),
                         ('running', 'stories', 'stories'))
        self.assertEqual({sid: (s['stage'], s['plan_file'], s['plan_session'])
                          for sid, s in record['stories'].items()},
                         {'1': ('ended', None, None),
                          '2': ('worktree', 'docs/plans/20261201-two.md', None),
                          '3': ('worktree', 'docs/plans/20261201-three.md', None)})

    def test_the_record_matches_the_stories_and_the_conductor_starts_once(self):
        flow = self.states()
        out = self.rebuild(flow)
        self.assertEqual({s: out['steps'][s] for s in '1234'},
                         {'1': 'done', '2': 'running', '3': 'planning', '4': 'queued'})
        self.check_record(flow)
        self.launch.assert_called_once_with(flow, 'flow-rebuild')
        self.assertEqual(out['conductor'], {'method': 'popen'})
        # a story with no worktree gets the path where the conductor makes it
        step = flows.require_flow(flow)['steps']['3']
        self.assertEqual(step['worktree'],
                         str(steps.step_names(flows.require_flow(flow), '3')[1]))
        self.assertFalse(Path(step['worktree']).exists())
        items = self.ap('flow', 'recover', '--flow', flow, '--json')['items']
        self.assertEqual([(i['action'], i['step'], i['command']) for i in items
                          if i['action'] != 'watch'],
                         [('continue', None, f'AP flow conduct --flow {flow}')])

    def killed(self, flow, point):
        """A real `flow rebuild` that a kill stops at point, before it can start a conductor."""
        code, _ = self.ap('flow', 'rebuild', '--flow', flow, ok=False,
                          env=dict(self.env, AUTOPILOT_CRASH_AT=point))
        self.assertEqual(code, 137)

    def test_a_kill_before_the_record_is_finished_by_the_second_call(self):
        flow = self.states()
        for point in ('rebuild.flow', 'rebuild.record'):
            with self.subTest(point=point):
                self.killed(flow, point)
                self.assertIsNotNone(flows.load_flow(flow))
                self.assertIsNone(conductrec.read(flow))
        out = self.rebuild(flow)
        self.assertEqual((out['source'], out['rebuilt']), ('state', False))
        self.check_record(flow)
        self.launch.assert_called_once_with(flow, 'flow-rebuild')

    def test_flow_resume_writes_the_record_that_the_rebuild_did_not(self):
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        self.ap('flow', 'stop', '--flow', flow)
        self.assertIsNone(conductrec.read(flow))
        flowresume.restore_record(flow)
        self.check_record(flow)

    def test_the_second_call_changes_nothing_in_a_held_flow(self):
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        for state in ('paused', 'stopped'):
            with self.subTest(state=state):
                with flows.edit_flow(flow) as info:
                    info['state'] = state
                self.assertNotIn('conductor', self.rebuild(flow))
                self.assertIsNone(conductrec.read(flow))
                self.launch.assert_not_called()

    def test_the_second_call_finishes_a_flow_of_an_older_cli(self):
        # a CLI older than 1.3.0 wrote no record, and no path for a story with no worktree
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        with flows.edit_flow(flow) as info:
            path = info['steps']['3'].pop('worktree')
        self.rebuild(flow)
        self.assertEqual(flows.require_flow(flow)['steps']['3']['worktree'], path)
        self.check_record(flow)

    def test_the_second_call_leaves_a_folder_that_another_branch_took(self):
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        taken = flows.require_flow(flow)['steps']['2']['worktree']
        git(taken, 'checkout', '-qb', 'other')
        self.rebuild(flow)
        step = flows.require_flow(flow)['steps']['2']
        self.assertNotEqual(step['worktree'], taken)
        self.assertFalse(Path(step['worktree']).exists())  # the conductor makes it

    def test_another_repository_at_a_stale_path_is_no_worktree(self):
        """Git lists a removed worktree until a prune, also when a clone took its path."""
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        taken = flows.require_flow(flow)['steps']['2']['worktree']
        branch = flows.require_flow(flow)['steps']['2']['branch']
        shutil.rmtree(taken)
        git(self.repo, 'init', '-q', taken)
        self.assertIsNone(steps.live_worktree(self.repo, branch))
        self.rebuild(flow)
        self.assertNotEqual(flows.require_flow(flow)['steps']['2']['worktree'], taken)

    def test_another_worktree_moved_to_a_stale_path_is_no_worktree(self):
        """Both moves by hand: Git still lists the branch at the path, in the same repository."""
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        step = flows.require_flow(flow)['steps']['2']
        taken = Path(step['worktree'])
        other = self.repo.parent / 'other-worktree'
        git(self.repo, 'worktree', 'add', '-q', '-b', 'other', str(other))
        taken.rename(self.repo.parent / 'moved-worktree')
        other.rename(taken)
        self.assertIsNone(steps.live_worktree(self.repo, step['branch']))

    def test_a_kill_after_the_record_leaves_the_conductor_to_the_second_call(self):
        flow = self.states()
        self.killed(flow, 'rebuild.conductor')
        self.check_record(flow)
        self.assertIn('conductor', self.rebuild(flow))
        self.launch.assert_called_once_with(flow, 'flow-rebuild')
        conductrec.update(flow, state='done')  # a record that is final starts nothing
        self.assertNotIn('conductor', self.rebuild(flow))
        self.launch.assert_not_called()
        conductrec.update(flow, state='running', pid=os.getpid(), token=common.own_token())
        self.assertNotIn('conductor', self.rebuild(flow))  # it lives
        self.launch.assert_not_called()
        conductrec.update(flow, pid=None, token=None)
        with common.file_lock(common.flow_dir(flow) / conductrec.PROCESS_LOCK):
            self.assertNotIn('conductor', self.rebuild(flow))  # it holds the process lock
        self.launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()

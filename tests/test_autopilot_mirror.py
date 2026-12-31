"""The state mirror in the Git folder: what it copies, how a lost state folder comes back and
how the test fence keeps it away from every other repository.

Each test makes its own temporary repository and state folder and sets the fence to the folder
that holds them. It deletes only those.
"""
import contextlib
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
from test_autopilot_flows import DESIGN  # noqa: E402
from test_autopilot_steps import EPIC, FLAT, PLAN, SMALL, EpicRepo  # noqa: E402
sys.path.insert(0, str(DRIVER.parent))
import autopilot_route  # noqa: E402  (it imports the driver, so it follows the path line)
from autopilot_driver import (  # noqa: E402
    busfacts, busstore, cleanup, common, conductlaunch, conductpush, conductrec, decidestore,
    epicdirty, epicmerge, epicexplain, epicsync, finalpr, flowdone, flowresume, flows, gitlock,
    guard, mirror, prhost, publish, rebuild, retry, side, steps, supervisor, takeover, watch,
    worktree)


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


class Fence(MirrorRepo):
    def test_an_empty_or_missing_fence_folder_asks_no_git(self):
        folder = self.new_session(self.new_flow())
        self.assertIsNotNone(mirror.mirror_of('sessions', folder))
        empty = self.fence / 'empty'
        empty.mkdir()
        for fence in (empty, self.fence / 'missing'):
            with self.subTest(fence.name), \
                    unittest.mock.patch.dict(os.environ, {mirror.FENCE: str(fence)}), \
                    unittest.mock.patch.dict(mirror._mirrors, clear=True), \
                    unittest.mock.patch.object(common, 'git_common_dir') as git_dir:
                self.assertIsNone(mirror.mirror_of('sessions', folder))
                git_dir.assert_not_called()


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

    def test_a_lost_log_comes_back_under_its_lock_and_over_no_new_line(self):
        folder = self.state / 'flows' / self.new_flow()
        log = folder / 'decisions.jsonl'
        common.log_decision(folder, kind='note', by='user', text='the old rule')
        log.unlink()
        # a writer that restores nothing comes first (log_decision restores): its new log holds
        # one line, the mirror holds each line
        common.append_jsonl(log, {'kind': 'note', 'by': 'user', 'text': 'the new rule'})
        locked, real = [], common.atomic_write

        def write(path, raw):
            if Path(path) == log:
                locked.append(log.with_name(log.name + '.lock').is_file())
            real(path, raw)
        with unittest.mock.patch.object(common, 'atomic_write', write):
            self.assertTrue(mirror.lost(log))
        self.assertEqual(locked, [True])  # no writer adds a line during the copy
        texts = [d.get('text') for d in common.read_jsonl(log)]
        self.assertLess(texts.index('the old rule'), texts.index('the new rule'))

    def test_a_lost_explanation_of_the_report_model_comes_back(self):
        path = self.state / 'flows' / self.new_flow() / 'explanation.md'
        common.atomic_write(path, 'the text of the model\n')
        self.assertIn(self.fence, path.resolve().parents)  # the test's own folder
        path.unlink()
        self.assertTrue(mirror.lost(path))
        self.assertEqual(path.read_text(encoding='utf-8'), 'the text of the model\n')

    def test_a_lost_copy_of_the_epic_that_the_owner_saw_comes_back(self):
        flow = self.new_flow()
        path = self.state / 'flows' / flow / epicexplain.SEEN
        common.atomic_write(path, '# The first revision\n')
        self.assertIn(self.fence, path.resolve().parents)  # the test's own folder
        path.unlink()
        self.assertEqual(epicexplain.seen_text(flow), '# The first revision\n')

    def test_the_numbered_texts_of_the_plans_and_the_drafts_are_mirrored(self):
        folder = common.flow_dir('flow-20261231-080000-abcd')
        for name, wanted in (('plan-explain-2.md', True), ('plan-round-12.md', True),
                             ('draft-explain-3.md', True), ('draft-explain-.md', False),
                             ('blocked-1.md', True), ('blocked-x.md', False),
                             ('draft-explain-3.md.lock', False)):
            with self.subTest(name):
                self.assertEqual(bool(mirror._locate(folder / name)), wanted)

    def test_a_bad_mirrored_record_stops_no_later_session(self):
        flow = self.new_flow()
        first = self.new_session(flow, '20260101-000000-run-aaaa')
        later = self.new_session(flow, '20260101-000001-run-bbbb')
        bad = mirror.mirror_of('sessions', first) / 'session.json'
        for folder in (first, later):
            self.assertIn(self.fence, folder.resolve().parents)  # the test's own folders
            shutil.rmtree(folder)
        bad.write_text('[1]', encoding='utf-8')
        mirror.sessions(flow)
        self.assertTrue((later / 'session.json').is_file())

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


class BusMarks(MirrorRepo):
    """The posted facts of a flow are in the mirror, the message bus is not."""

    def test_a_lost_state_posts_no_fact_again(self):
        flow = self.new_flow()
        with flows.edit_flow(flow) as info:
            info.update(kind='complex', steps={'1': {'state': 'running',
                                                     'worktree': str(self.fence / 'gone')}})
        conductrec.update_story(flow, '1', stage='plan')
        busfacts.sync(flow)
        self.assertEqual(len(busstore.read()[0]), 1)
        self.assertTrue((self.mirror / 'flows' / flow / 'bus.json').is_file())
        self.assertEqual({path.name for path in self.mirror.rglob('*.json*')},
                         {'flow.json', 'conductor.json', 'bus.json'})  # no file of the bus folder
        self.lose_state()
        busfacts.sync(flow)
        self.assertEqual(busstore.read()[0], [])  # the log is lost, and no old fact comes again
        conductrec.update_story(flow, '1', stage='run')
        (self.state / 'flows' / flow / 'bus.json').unlink()  # this file alone
        busfacts.sync(flow)
        self.assertEqual([fact['stage'] for fact in busstore.read()[0]], ['run'])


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


class ConductorRecord(MirrorRepo):
    """A lost `conductor.json` comes back before a publish by hand asks if the flow has one."""

    def test_a_publish_by_hand_does_not_end_a_flow_whose_record_was_lost(self):
        flow = flows.start_flow('complex', 'build it', str(self.repo))['flow']

        def close():  # the end of a publish: each story is done and the request is open
            with flows.edit_flow(flow) as info:
                info.update(epic={'pr': 'https://github.com/o/r/pull/1'}, steps={})
                return flowdone.close_epic(info), info['state']

        path = conductrec.path(flow)
        conductrec.update(flow, step='publish')
        path.unlink()  # only this file is lost
        with unittest.mock.patch.object(common, 'LOCK_WAIT_S', 1):  # a lock taken twice fails
            self.assertEqual(close(), (False, 'active'))
        self.assertEqual(conductrec.read(flow)['step'], 'publish')
        path.unlink()
        common.on_removed(path)  # no record in the mirror too
        self.assertEqual(close(), (True, 'done'))


class FlowLog(MirrorRepo):
    """A lost `decisions.jsonl` comes back before the driver reads it or appends to it."""

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(common, 'LOCK_WAIT_S', 1)  # a lock taken twice fails
        patcher.start()
        self.addCleanup(patcher.stop)
        self.flow = flows.start_flow('simple', 'build it', str(self.repo))['flow']
        self.folder = common.flow_dir(self.flow)
        self.log = self.folder / 'decisions.jsonl'

    def texts(self, folder=None):
        return [d['text'] for d in common.read_jsonl((folder or self.folder) / 'decisions.jsonl')]

    def test_an_open_problem_is_read_after_the_log_is_lost(self):
        retry.problem(self.flow, 'ci', '1', 'abc', 'checks failed')
        before = self.texts()
        self.log.unlink()
        self.assertEqual([p['state'] for p in retry.problems(self.flow).values()], [retry.OPEN])
        self.assertEqual(self.texts(),
                         before + ['restored decisions.jsonl from the state mirror'])

    def test_a_new_line_keeps_the_old_lines_of_a_lost_log(self):
        for folder in (self.folder, self.new_session(self.flow)):
            with self.subTest(folder.parent.name):
                common.log_decision(folder, kind='note', by='autopilot', text='old')
                before = self.texts(folder)
                (folder / 'decisions.jsonl').unlink()
                common.log_decision(folder, kind='note', by='autopilot', text='new')
                self.assertEqual(self.texts(folder), before + [
                    'restored decisions.jsonl from the state mirror', 'new'])

    def test_the_note_of_another_lost_file_restores_the_log_too(self):
        retry.problem(self.flow, 'ci', '1', 'abc', 'checks failed')
        before = self.texts()
        self.log.unlink()
        (self.folder / retry.TRIES_FILE).unlink()
        self.assertEqual(len(retry.problems(self.flow)), 1)
        self.assertTrue((self.folder / retry.TRIES_FILE).is_file())
        self.assertEqual(self.texts(), before + ['restored decisions.jsonl from the state mirror',
                                                 'restored retry.json from the state mirror'])

    def test_a_note_is_written_one_time_also_after_the_log_is_lost(self):
        writers = {
            'next try': lambda: retry.note_next(self.flow, 'ci', '1', 'abc', 100.0),
            'limit': lambda: retry.note_bad(self.flow, [('retries', 'config', 'no number')])}
        for name, write in writers.items():
            with self.subTest(name):
                write()
                before = self.texts()
                self.log.unlink()
                write()
                self.assertEqual(self.texts(),
                                 before + ['restored decisions.jsonl from the state mirror'])

    def test_a_log_that_does_not_come_back_is_asked_for_one_time(self):
        common.log_decision(self.folder, kind='note', by='autopilot', text='old')
        self.log.unlink()
        with unittest.mock.patch.object(mirror, '_put_back') as restore:  # it writes nothing
            common.log_decision(self.folder, kind='note', by='autopilot', text='new')
        restore.assert_called_once()
        self.assertEqual(self.texts()[-1], 'new')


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
        `self.launch`. The base: these flows have no request, so no default names it."""
        kwargs.setdefault('base', self.branch)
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
        with self.assertRaisesRegex(flows.FlowError, '--base'):  # the current branch is no default
            self.rebuild(flow, epic=EPIC, base=None)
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
        code, _ = self.ap('flow', 'rebuild', '--flow', flow, '--base', self.branch, ok=False,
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

    def test_the_second_call_starts_nothing_when_another_flow_has_the_epic(self):
        flow = self.states()
        self.killed(flow, 'rebuild.flow')
        git(self.repo, 'config', worktree.owner_key(EPIC), 'flow-20261228-100000-take')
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


NEW = 'flow-20261228-100000-take'


class Takeover(EpicRepo):
    """flow rebuild of a new flow that takes over the integration branch of an old one, on a fake
    host that keeps its requests. The mirror is off in this class."""

    TICKED = Rebuild.TICKED

    def setUp(self):
        super().setUp()
        self.prs = Path(self.tmp.name) / 'prs.json'
        extra = {'FAKE_PR_STATE': str(self.prs)}
        self.env.update(extra)
        patcher = unittest.mock.patch.dict(os.environ, extra)
        patcher.start()
        self.addCleanup(patcher.stop)
        starter = unittest.mock.patch.object(conductlaunch, 'start',  # no real conductor runs
                                             return_value={'method': 'popen'})
        self.launch = starter.start()
        self.addCleanup(starter.stop)

    def take(self, flow=NEW, **kwargs):
        return rebuild.rebuild_flow(flow, epic=kwargs.pop('epic', EPIC), cwd=str(self.repo),
                                    **kwargs)

    def stop(self, flow, state='stopped', **changes):
        with flows.edit_flow(flow) as info:
            info.update(state=state, **changes)

    def merged_story(self, flow, sid, keep=False):
        """One published and merged story; keep: a file that is not committed keeps its
        worktree."""
        wt, _ = self.story(flow, sid, {f'{sid}.txt': f'{sid}\n'})
        if keep:
            (wt / 'mine.txt').write_text('mine\n', encoding='utf-8')
        self.ap('design', 'merge', sid, '--flow', flow)
        return wt

    def requests(self):
        return json.loads(self.prs.read_text(encoding='utf-8')) if self.prs.exists() else []

    def add_request(self, n, state, base, oid, created='2026-01-01T00:00:00Z', head=EPIC):
        url = f'https://github.com/o/r/pull/{n}'
        self.prs.write_text(json.dumps(self.requests() + [
            {'url': url, 'head': head, 'base': base, 'draft': False, 'state': state, 'oid': oid,
             'created': created}]), encoding='utf-8')
        return url

    def creates(self):
        return sum(1 for call in self.gh() if call[:2] == ['pr', 'create'])

    def head(self, ref):
        return git(self.repo, 'rev-parse', ref)

    def nothing_moved(self, old):
        self.assertIsNone(flows.load_flow(NEW))
        self.assertEqual(worktree.branch_owner(self.repo, EPIC), old)
        self.assertNotIn('taken_over', self.flow_json(old))

    def refused(self, call):
        with self.assertRaisesRegex(flows.FlowError, NEW):
            call()

    def test_a_request_head_that_only_the_host_has_is_fetched_and_counts(self):
        old, _ = self.start()
        self.merged_story(old, '1')
        self.stop(old)
        other = Path(self.tmp.name) / 'other'  # the host adds a commit that no branch keeps
        git(Path(self.tmp.name), 'clone', '-q', str(self.remote), str(other))
        git(self.repo, 'push', '-q', str(self.remote), EPIC)
        git(other, 'fetch', '-q', 'origin', EPIC)
        git(other, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty',
            '-m', 'update', '--no-gpg-sign')  # on the clone's default branch
        git(other, 'checkout', '-q', '--detach', 'FETCH_HEAD')
        git(other, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty',
            '-m', 'update the branch', '--no-gpg-sign')
        git(other, 'push', '-q', 'origin', 'HEAD:refs/pull/7/head')
        url = self.add_request(7, 'CLOSED', self.branch, git(other, 'rev-parse', 'HEAD'))
        out = self.take(take_over=True)
        self.assertEqual(out['request'], url)

    def test_a_head_that_moved_before_the_fetch_writes_nothing(self):
        old, _ = self.start()
        git(self.repo, 'push', '-q', str(self.remote), EPIC, f'{self.branch}:refs/pull/7/head')
        shutil.rmtree(self.state)  # no old record: the host is the only source
        self.add_request(7, 'CLOSED', self.branch, 'a' * 40)
        with self.assertRaisesRegex(flows.FlowError, 'changed and aaaaaaaaaaaa is not here'):
            self.take(old, base=self.branch)
        self.assertIsNone(flows.load_flow(old))

    def test_a_stopped_flow_needs_the_option_and_then_changes_nothing(self):
        old, _ = self.start()
        self.merged_story(old, '1')
        wt2, name = self.story(old, '2', {'2.txt': '2\n'})
        url = self.ap('design', 'publish', '--flow', old)['pr']['url']
        branch2 = self.flow_json(old)['steps']['2']['branch']
        self.stop(old)
        with self.assertRaisesRegex(flows.FlowError, f'flow resume --flow {old}.*--take-over'):
            self.take()
        self.nothing_moved(old)

        out = self.take(take_over=True)
        self.assertEqual((out['took_over'], out['request'], out['base']), (old, url, self.branch))
        self.launch.assert_called_once_with(NEW, 'flow-rebuild')
        info = self.flow_json(NEW)
        epic = info['epic']
        self.assertEqual((epic['pr'], epic['proof'], epic['published_all']), (url, {}, False))
        self.assertEqual((info['requests'][EPIC]['source'], info['requests'][EPIC]['base']),
                         ('record', self.branch))
        self.assertEqual(self.flow_json(old)['taken_over'], NEW)
        self.assertEqual([worktree.branch_owner(self.repo, b) for b in (EPIC, branch2)],
                         [NEW, NEW])

        for argv in (('flow', 'resume', '--flow', old), ('design', 'publish', '--flow', old),
                     ('design', 'merge', '2', '--flow', old)):
            with self.subTest(argv=argv[:2]):
                code, error = self.ap(*argv, ok=False)
                self.assertNotEqual(code, 0)
                self.assertIn(NEW, error['error'])
        code, error = self.publish(name, wt2, ok=False)
        self.assertNotEqual(code, 0)
        self.assertIn(NEW, error['error'])
        self.refused(lambda: cleanup.clean_story(old, '2'))
        self.stop(old, 'active')  # the other writes of the epic refuse also a flow that is not held
        self.refused(lambda: epicsync.sync(old, flows.require_flow(old)))
        _, problem = epicdirty.pushed_request(old, flows.require_flow(old))
        self.assertIn(NEW, problem)
        self.assertIn(NEW, finalpr.write(old, url, [], False)[1])

        made = self.ap('design', 'publish', '--flow', NEW)  # the new flow uses the same request
        self.assertEqual((made['pr']['url'], self.creates()), (url, 3))  # two stories and this one

    def test_a_new_flow_merges_the_rest_and_ends_with_one_request_of_all_stories(self):
        old, _ = self.start()
        self.merged_story(old, '1')
        url = self.ap('design', 'publish', '--flow', old)['pr']['url']  # a draft: two stories wait
        self.stop(old)
        self.assertEqual(self.take(take_over=True)['request'], url)
        self.merged_story(NEW, '2')
        self.merged_story(NEW, '3')
        made = self.ap('design', 'publish', '--flow', NEW)

        # the conductor of the new flow ends it: the publish by hand does not
        self.assertEqual((made['pr']['url'], made['draft'], made['flow_done']), (url, False, False))
        [row] = [r for r in self.requests() if r['head'] == EPIC]
        self.assertEqual((row['url'], row['state'], row['draft'], row['base']),
                         (url, 'open', False, self.branch))
        self.assertEqual(sum(1 for call in self.gh() if call[:2] == ['pr', 'create']
                             and call[call.index('--head') + 1] == EPIC), 1)
        info = self.flow_json(NEW)
        proof = info['epic']['proof']
        self.assertEqual((info['state'], proof['head'], proof['stories']),
                         ('active', self.remote_sha(EPIC),
                          {sid: info['steps'][sid]['merged_sha'] for sid in ('1', '2', '3')}))
        for sha in proof['stories'].values():  # the head (the pushed branch) holds each story
            self.assertTrue(steps.is_ancestor(self.repo, sha, EPIC))

        for argv in (('flow', 'resume', '--flow', old), ('design', 'publish', '--flow', old),
                     ('design', 'merge', '2', '--flow', old)):
            with self.subTest(argv=argv[:2]):
                code, error = self.ap(*argv, ok=False)
                self.assertNotEqual(code, 0)
                self.assertIn(NEW, error['error'])

    def test_a_takeover_during_the_wait_for_git_lock_refuses_the_command(self):
        old, _ = self.start()
        wt, name = self.story(old, '1', {'1.txt': '1\n'})

        def late(module):
            real = module.git_lock

            def lock(flow, *args, **kwargs):  # the takeover comes while the command waits
                if flow == old and not flows.load_flow(NEW):
                    self.take(take_over=True)
                return real(flow, *args, **kwargs)
            return unittest.mock.patch.object(module, 'git_lock', lock)

        def publish_story():
            _, problem = conductpush.publish_story(old, '1', name, str(wt))
            raise flows.FlowError(problem)

        sids = []
        for module, call in (
                (steps, lambda: steps.publish_epic(old)),
                (epicmerge, lambda: epicmerge.merge_step(old, '1')),
                (publish, publish_story),
                (flowresume.gitlock, lambda: flowresume.resume_flow(old))):
            with self.subTest(module=module.__name__):
                self.stop(old, taken_over=None)
                worktree_owner = self.state / 'flows' / NEW
                if worktree_owner.exists():
                    shutil.rmtree(worktree_owner)
                for branch in (EPIC, self.flow_json(old)['steps']['1']['branch']):
                    git(self.repo, 'config', worktree.owner_key(branch), old)
                with late(module):
                    self.refused(call)
                sids.append(module)
        self.assertEqual(len(sids), 4)

    def test_a_takeover_from_a_paused_flow_keeps_the_states_and_the_worktrees(self):
        old, _ = self.start()
        wt1 = self.merged_story(old, '1', keep=True)
        wt2, _ = self.story(old, '2', {'docs/plans/20261228-two.md': self.TICKED}, publish=False)
        branches = [self.flow_json(old)['steps'][sid]['branch'] for sid in ('1', '2')]
        self.stop(old, 'paused')
        self.take(take_over=True)
        steps_ = self.flow_json(NEW)['steps']
        self.assertEqual([(steps_[s]['state'], steps_[s]['branch']) for s in ('1', '2')],
                         [('done', branches[0]), ('running', branches[1])])
        self.assertEqual([Path(steps_[s]['worktree']).resolve() for s in ('1', '2')],
                         [wt1.resolve(), wt2.resolve()])
        self.assertEqual([worktree.branch_owner(self.repo, b) for b in branches], [NEW, NEW])

    def test_a_done_or_working_owner_is_refused_also_with_the_option(self):
        old, _ = self.start()
        for changes, wanted in (
                (dict(state='done', result='incomplete'),
                 f'AP design step 1 --flow {old} --state queued'),
                (dict(state='done', result='complete'), 'is done: its work is complete'),
                (dict(state='pausing'), 'still pausing'),
                (dict(state='active'), 'continue that flow')):
            with self.subTest(changes=changes):
                self.stop(old, changes.pop('state'), **changes)
                with self.assertRaisesRegex(flows.FlowError, wanted) as caught:
                    self.take(take_over=True)
                if changes:  # a done flow: `flow stop` refuses it
                    self.assertNotIn('flow stop', str(caught.exception))
                self.nothing_moved(old)

    def test_the_requests_of_the_host_that_have_the_first_own_commit_count(self):
        old, _ = self.start()
        first = self.head(EPIC)
        self.merged_story(old, '1')
        shutil.rmtree(self.state)  # no old record: the host is the only source
        # another branch of the same name, earlier: its head has no commit of this epic
        self.add_request(1, 'closed', 'develop', self.head(self.branch))
        url = self.add_request(2, 'closed', self.branch, self.head(EPIC), '2026-02-01T00:00:00Z')
        self.assertFalse(steps.is_ancestor(self.repo, first, self.branch))
        out = self.take(old)
        self.assertEqual((out['request'], out['base'], out['took_over']), (url, self.branch, None))
        self.assertEqual(self.flow_json(old)['requests'][EPIC]['source'], 'host')
        blocked = self.ap('design', 'publish', '--flow', old)
        self.assertEqual((blocked['pr'], blocked['request_url'], blocked['request_state']),
                         (None, url, 'closed'))

        shutil.rmtree(self.state)
        self.prs.unlink()
        url = self.add_request(3, 'merged', self.branch, first)  # merged before the story
        self.assertEqual(self.take(old)['request'], url)
        blocked = self.ap('design', 'publish', '--flow', old)
        self.assertEqual((blocked['pr'], blocked['request_url']), (None, url))
        self.assertIn('merged without the commit', blocked['skipped'])
        self.assertEqual(self.creates(), 1)  # the story only

    def test_a_head_that_git_cannot_compare_writes_nothing(self):
        old, _ = self.start()
        head = git(self.repo, 'rev-parse', self.branch)
        shutil.rmtree(self.state)  # no old record: the host is the only source
        self.add_request(7, 'CLOSED', self.branch, head)
        with unittest.mock.patch.object(prhost, 'ancestry', return_value=None), \
                self.assertRaisesRegex(flows.FlowError, 'Git cannot compare the head'):
            self.take(old, base=self.branch)
        self.assertIsNone(flows.load_flow(old))

    def test_a_request_with_no_head_writes_nothing(self):
        old, _ = self.start()
        shutil.rmtree(self.state)  # no old record: the host is the only source
        url = 'https://github.com/o/r/pull/1'
        shown = {'url': url, 'base': self.branch, 'draft': False, 'state': 'closed', 'head': None}
        with unittest.mock.patch.object(prhost, 'listed', return_value=[(shown, 0)]), \
                self.assertRaisesRegex(flows.FlowError, f'no head commit of {url}'):
            self.take(old, base=self.branch)
        self.assertIsNone(flows.load_flow(old))

    def test_an_unreadable_host_and_two_bases_write_nothing(self):
        old, _ = self.start()
        git(self.repo, 'branch', 'develop')
        shutil.rmtree(self.state)
        self.add_request(1, 'closed', 'develop', self.head(EPIC))
        self.add_request(2, 'closed', self.branch, self.head(EPIC), '2026-02-01T00:00:00Z')
        with self.assertRaisesRegex(flows.FlowError, f'develop, {self.branch}.*--base|'
                                    f'{self.branch}, develop.*--base'):
            self.take(old)
        with unittest.mock.patch.dict(os.environ, {'FAKE_GH_LOOKUP_FAILS': '1'}), \
                self.assertRaisesRegex(flows.FlowError, 'cannot read the requests'):
            self.take(old, base=self.branch)
        url = self.add_request(3, 'open', 'develop', self.head(EPIC), '2026-03-01T00:00:00Z')
        with self.assertRaisesRegex(flows.FlowError, f'base develop of the open request {url}'):
            self.take(old, base=self.branch)
        self.assertIsNone(flows.load_flow(old))
        out = self.take(old, base='develop')
        self.assertEqual((out['base'], out['request']), ('develop', url))

    def test_a_design_on_the_base_first_gives_the_commit_of_design_start(self):
        for through_merge in (False, True):
            with self.subTest(through_merge=through_merge):
                if through_merge:
                    self.doCleanups()
                    self.setUp()
                    git(self.repo, 'checkout', '-q', '-b', 'side')
                self.write(DESIGN, SMALL)
                git(self.repo, 'add', DESIGN)
                git(self.repo, 'commit', '-qm', 'docs: the design')
                if through_merge:
                    git(self.repo, 'checkout', '-q', self.branch)
                    git(self.repo, 'merge', '-q', '--no-ff', '-m', 'merge side', 'side')
                old, _ = self.start()
                first = self.head(EPIC)
                self.merged_story(old, '1')
                self.assertEqual(rebuild.first_own_commit(self.repo, EPIC), (first, DESIGN))
                url = self.ap('design', 'publish', '--flow', old)['pr']['url']
                self.stop(old)
                out = self.take(take_over=True)
                self.assertEqual((out['request'], out['steps']['1']), (url, 'done'))

    def test_an_old_record_that_only_the_mirror_has_gives_the_base_and_the_request(self):
        fence = {'AUTOPILOT_MIRROR_FENCE': str(Path(self.tmp.name).resolve())}
        self.env.update(fence)
        with unittest.mock.patch.dict(os.environ, fence):
            old, _ = self.start()
            url = self.ap('design', 'publish', '--flow', old)['pr']['url']
            self.stop(old)
            shutil.rmtree(self.state / 'flows' / old)
            out = self.take(take_over=True)
            self.assertEqual((out['took_over'], out['request']), (old, url))
            self.assertEqual(self.flow_json(NEW)['requests'][EPIC]['source'], 'mirror')

    def test_a_held_lock_or_a_change_before_the_locks_refuses_the_takeover(self):
        old, _ = self.start()
        self.story(old, '1', {'1.txt': '1\n'})
        self.ap('design', 'publish', '--flow', old)
        self.stop(old)
        for lock in (gitlock.git_lock(old), gitlock.publish_lock(old, '1')):
            with lock, self.assertRaisesRegex(flows.FlowError, f'a command of flow {old} works now'):
                self.take(take_over=True)
            self.nothing_moved(old)
        real = rebuild.old_locks

        def new_commit():
            self.work(self.epic_wt(old), {'late.txt': 'late\n'})

        def new_record():
            with flows.edit_flow(old) as info:
                info['requests'][EPIC]['url'] = 'https://github.com/o/r/pull/99'

        for change in (new_commit, new_record):
            def locks(*args, change=change):
                change()
                return real(*args)
            with self.subTest(change=change.__name__), \
                    unittest.mock.patch.object(rebuild, 'old_locks', locks):
                with self.assertRaisesRegex(flows.FlowError, 'changed meanwhile'):
                    self.take(take_over=True)
                self.nothing_moved(old)

    def test_an_owner_mark_of_another_flow_refuses_each_write(self):
        other = 'flow-20261228-100000-else'
        old, _ = self.start()
        wt, _ = self.story(old, '1', {'1.txt': '1\n'})
        flow_json = self.state / 'flows' / old / 'flow.json'

        def written():
            return (flow_json.read_bytes(), self.head(EPIC), self.remote_sha(EPIC),
                    self.creates(), wt.is_dir())

        for branch in (EPIC, self.flow_json(old)['steps']['1']['branch']):
            git(self.repo, 'config', worktree.owner_key(branch), other)
            wanted = f'belongs to the flow {other} now'
            for argv, state in ((('design', 'publish'), 'active'),
                                (('design', 'merge', '1'), 'active'),
                                (('flow', 'resume'), 'stopped')):
                with self.subTest(branch=branch, argv=argv):
                    self.stop(old, state)
                    before = written()
                    code, error = self.ap(*argv, '--flow', old, ok=False)
                    self.assertNotEqual(code, 0)
                    self.assertIn(wanted, error['error'])
                    self.assertEqual(written(), before)
            with self.subTest(branch=branch, argv='cleanup'):
                before = written()
                with self.assertRaisesRegex(flows.FlowError, wanted):
                    cleanup.clean_story(old, '1')
                self.assertEqual(written(), before)
            git(self.repo, 'config', worktree.owner_key(branch), old)

    def test_each_other_refusal_of_a_takeover_moves_nothing(self):
        old, _ = self.start()
        self.stop(old)
        git(self.repo, 'branch', 'develop')
        for name, patched, kwargs, wanted in (
                ('base', None, {'base': 'develop'},
                 f'--base develop differs from the base {self.branch} of flow {old}'),
                ('read', ('remote_read', (None, 'boom')), {}, 'cannot read the branches of origin'),
                ('fetch', ('fetch_pushed', (1, 'boom')), {}, f'git fetch of {EPIC} failed')):
            with self.subTest(name), (unittest.mock.patch.object(
                    takeover, patched[0], return_value=patched[1]) if patched
                    else contextlib.nullcontext()):
                with self.assertRaisesRegex(flows.FlowError, wanted):
                    self.take(take_over=True, **kwargs)
                self.nothing_moved(old)
        head = git(self.repo, 'symbolic-ref', 'HEAD')
        git(self.repo, 'symbolic-ref', 'HEAD', f'refs/heads/{EPIC}')  # no file changes
        with self.assertRaisesRegex(flows.FlowError, 'is checked out in the main checkout'):
            self.take(take_over=True)
        self.nothing_moved(old)
        git(self.repo, 'symbolic-ref', 'HEAD', head)

        def kill(name):
            if name == 'rebuild.taken':
                raise KeyboardInterrupt
        with unittest.mock.patch.object(common, 'crash_point', kill), \
                self.assertRaises(KeyboardInterrupt):
            self.take(take_over=True)
        # the old record names NEW now, and the branches still have the old owner
        with self.assertRaisesRegex(flows.FlowError, f'the flow {NEW} took over flow {old}'):
            self.take('flow-20261228-100000-more', take_over=True)
        git(self.repo, 'branch', 'epic/other')
        with self.assertRaisesRegex(flows.FlowError, f'takes over the branch {EPIC}'):
            self.take(epic='epic/other')
        third = flows.start_flow('simple', 'another task', str(self.repo))['flow']
        git(self.repo, 'config', worktree.owner_key(EPIC), third)
        with self.assertRaisesRegex(flows.FlowError, f'belongs to the flow {third}'):
            self.take()
        self.assertIsNone(flows.load_flow(NEW))
        self.assertEqual(worktree.branch_owner(self.repo, EPIC), third)

    def test_a_running_create_of_the_old_flow_refuses_the_takeover(self):
        old, _ = self.start()
        self.stop(old)
        child = self.left_create(old, EPIC, self.branch)
        with self.assertRaisesRegex(flows.FlowError, 'still runs'):
            self.take(take_over=True)
        self.nothing_moved(old)
        child.wait()
        self.assertEqual(self.take(take_over=True)['took_over'], old)

    def test_a_kill_in_the_transfer_is_completed_by_the_next_call(self):
        for point in ('rebuild.taken', 'rebuild.stories', 'rebuild.epic'):
            with self.subTest(point=point):
                if point != 'rebuild.taken':
                    self.doCleanups()
                    self.setUp()
                old, _ = self.start()
                self.story(old, '1', {'1.txt': '1\n'})
                url = self.ap('design', 'publish', '--flow', old)['pr']['url']
                self.stop(old)
                argv = ('flow', 'rebuild', '--flow', NEW, '--epic', EPIC, '--take-over')
                code, _ = self.ap(*argv, ok=False, env={**self.env, 'AUTOPILOT_CRASH_AT': point})
                self.assertEqual(code, 137)
                self.assertIsNone(flows.load_flow(NEW))
                env = {**self.env, 'AUTOPILOT_LOCK_STALE': '1'}
                code, error = self.ap(  # no third flow takes the epic, also with another base
                    'flow', 'rebuild', '--flow', 'flow-20261228-100000-more', '--epic', EPIC,
                    '--base', 'develop', '--take-over', ok=False, env=env)
                self.assertNotEqual(code, 0)
                self.assertIn(f'the flow {NEW} took over flow {old}', error['error'])
                # no option and no branch name: the record of the old flow has them. In this
                # process, so that the fake start takes the conductor
                with unittest.mock.patch.dict(os.environ, {'AUTOPILOT_LOCK_STALE': '1'}):
                    out = self.take(epic=None)
                self.assertEqual((out['took_over'], out['request'], out['base']),
                                 (old, url, self.branch))
                self.assertEqual(worktree.branch_owner(self.repo, EPIC), NEW)


if __name__ == '__main__':
    unittest.main()

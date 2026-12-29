"""The look for a later merge (`cleanwatch`): the record `cleanup` of a `done` flow, its times, the pass
of the watchdog, and each way that a flow opens again.

Each test makes its own temporary folder with a real Git repository, a bare remote and a state
folder. The clean-up of a pass runs in this process, but one test starts the real child.
"""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import test_autopilot_flowclean as cases  # noqa: E402  (a module import: its tests do not run twice)
from test_autopilot_steps import EPIC  # noqa: E402
from autopilot_driver import (  # noqa: E402
    cleanwatch, common, creation, flowclean, flowcmd, flowdone, flowreopen, flows, removal, retry, side,
    watchdog, watchdogjob)

HOUR, DAY = retry.HOUR, 24 * retry.HOUR
URL = cases.URL
CHILD = cleanwatch.clean_child  # before a test replaces it


class WatchMixin:
    """The record of `self.flow` and the pass of the watchdog over it."""

    def setUp(self):
        super().setUp()
        self.children = []
        for target, name, new in ((cleanwatch, 'clean_child', self.child_here),
                                  (watchdogjob, 'session_start', mock.Mock())):
            patcher = mock.patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def child_here(self, flow):
        self.children.append(flow)
        try:
            flowclean.clean_flow(flow)
        except flows.FlowError:
            return 1
        return 0

    def record(self):
        return flows.load_flow(self.flow).get('cleanup')

    def ended(self, at, **fields):
        """The flow ended at this time."""
        with flows.edit_flow(self.flow) as info:
            info['done_at'] = at
            info['cleanup'].update(t=at, **fields)

    def look(self, after=0):
        """One pass, this many seconds after the next read: (action, work), or None."""
        t = (self.record() or {}).get('next', common.now()) + after
        found = cleanwatch.watch_pass(t).get(f'clean-up {self.flow}')
        return found and (found[0], found[2])


class Epic(WatchMixin, cases.EpicCase):
    """An epic with a merged story and an open request."""

    def finish(self, state='open'):
        self.request(state)
        with flows.edit_flow(self.flow) as info:
            info['epic']['pr'] = URL
        flowcmd.finish_flow(self.flow)

    def test_the_watchdog_finds_a_merge_with_no_chat(self):
        self.finish()
        record, info = self.record(), flows.load_flow(self.flow)
        self.assertEqual(record, {'request': URL, 'base': self.branch, 'remote': 'origin',
                                  't': info['done_at'], 'next': record['next'], 'sessions': []})
        self.assertAlmostEqual(record['next'] - record['t'], HOUR, delta=30)
        watchdogjob.session_start.assert_called_with(common.flow_dir(self.flow))
        self.merged_on_host()
        epic, key = self.epic_wt(self.flow), f'clean-up {self.flow}'
        found = watchdog.check(record['next'] - 1)[key]
        self.assertEqual((found.action, found.work, self.children), ('wait', True, []))
        self.assertTrue(watchdog.new_work(record['next'], set()))  # it holds an idle watchdog
        with mock.patch.object(cleanwatch, 'clean_child', CHILD):  # the real process
            found = watchdog.check(record['next'])[key]
        self.assertEqual(tuple(found), ('clean-up', 'a later look has nothing to remove', False))
        self.assertEqual(self.there(epic, EPIC), (False, False, False))
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], 'cleanup' in info, info['final_merge']['url']),
                         ('done', False, URL))
        self.assertFalse(cleanwatch.has_work() or watchdog.new_work(record['next'], set()))

    def test_a_merge_after_day_14_is_found_by_a_new_watchdog(self):
        self.finish()
        for days, delay in ((13, HOUR), (14, DAY), (40, DAY)):
            t = common.now()
            self.ended(t - days * DAY, next=t)
            self.assertEqual(self.look(), ('clean-up', True))
            self.assertEqual(self.record()['next'], t + delay, days)
        self.merged_on_host()
        self.assertTrue(cleanwatch.has_work())  # nothing but flow.json holds the time
        self.assertEqual((self.look(-1), self.look()), (('wait', True), ('clean-up', False)))
        self.assertEqual(self.there(self.base_dir, EPIC)[1:], (False, False))

    def test_a_child_that_fails_does_not_run_in_each_check(self):
        self.finish()
        with mock.patch.object(cleanwatch, 'clean_child', return_value=None) as child:
            t = self.record()['next']
            said = [cleanwatch.watch_pass(t + s)[f'clean-up {self.flow}'] for s in (0, 120, 240)]
        self.assertEqual(([row[0] for row in said], child.call_count),
                         (['clean-up', 'wait', 'wait'], 1))
        self.assertIn('exit code None', said[0][1])
        self.assertEqual(self.record()['next'], t + HOUR)
        with common.file_lock(common.flow_dir(self.flow) / 'flow.lock'):  # no wait in the watchdog
            self.assertEqual(self.look(), ('wait', True))
        with mock.patch.object(cleanwatch, 'take', side_effect=ValueError('bad')):
            self.assertEqual(self.look(), ('error', False))
        self.assertFalse(cleanwatch.has_work({f'clean-up {self.flow}'}))

    def test_a_requeue_between_the_merge_check_and_the_removal_wins(self):
        two, real = self.story_of('2'), flowclean.read_job
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        self.finish()
        self.merged_on_host()

        def late(*args):
            job = real(*args)
            if flows.load_flow(self.flow)['state'] == 'done':
                flowreopen.reopen(self.flow, '2')  # it read the host before the merge
            return job
        with mock.patch.object(flowclean, 'read_job', late):
            self.assertEqual(self.look(), ('clean-up', False))
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], 'cleanup' in info, 'final_merge' in info),
                         ('active', False, False))
        self.assertTrue(self.epic_wt(self.flow).is_dir() and two[0].is_dir())
        self.assertIsNone(self.look())

    def test_a_dir_use_while_the_check_waits_keeps_the_folder(self):
        self.finish()
        epic = self.epic_wt(self.flow)
        other = flows.start_flow('simple', 'other work', str(self.repo))['flow']
        with self.assertRaisesRegex(flows.FlowError, 'which its clean-up removes'):
            side.start(other, 'look', 'claude', dir_=str(epic))
        with side.edit(other) as tasks:  # a task from before the end of the flow
            tasks['s1'] = {'id': 's1', 'state': 'running', 'work': {'kind': 'dir', 'path': str(epic)}}
        self.merged_on_host()
        self.assertEqual(self.look(), ('clean-up', True))
        self.assertEqual(self.entry(self.flow, EPIC)['cleanup']['worktree'], removal.USED)
        self.assertEqual(self.there(epic, EPIC)[:2], (True, True))
        with side.edit(other) as tasks:
            tasks.clear()
        self.assertEqual(self.look(), ('clean-up', False))
        self.assertFalse(epic.is_dir())

    def test_a_closed_request_is_read_until_the_wait_is_over(self):
        self.finish('closed')
        self.assertTrue(self.record())
        self.assertEqual(self.look(), ('clean-up', True))
        self.ended(common.now() - 15 * DAY)
        self.assertEqual(self.look(), ('clean-up', False))
        flowclean.clean_flow(self.flow)
        self.assertIsNone(self.record())  # by hand too: no new wait
        self.assertTrue(self.epic_wt(self.flow).is_dir())
        self.request()  # the owner opened it again
        flowclean.clean_flow(self.flow)
        self.assertAlmostEqual(self.record()['next'], common.now() + DAY, delta=30)
        self.merged_on_host()
        self.assertTrue(flowclean.clean_flow(self.flow)['done'])
        self.assertIsNone(self.record())

    def test_each_way_that_opens_the_flow_removes_the_record_in_its_write(self):
        two, _ = self.story_of('2')
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        real, writes = common.write_json, []

        def seen(path, data, *args, **kwargs):
            if Path(path).name == 'flow.json':
                writes.append((data['state'], 'cleanup' in data))
            return real(path, data, *args, **kwargs)

        def question():
            with common.file_lock(common.flow_dir(self.flow) / 'flow.lock'):
                flowdone.reopen(self.flow)
        for name, call in (('question', question), ('new run', lambda: flowreopen.reopen(self.flow)),
                           ('requeue', lambda: flowreopen.reopen(self.flow, '2'))):
            with self.subTest(name=name):
                self.finish()
                self.assertTrue(self.record())
                del writes[:]
                with mock.patch.object(common, 'write_json', seen), \
                        mock.patch.object(flowdone, 'write_json', seen):
                    call()
                self.assertEqual(writes[-1], ('active', False))
                self.assertTrue(all(state == 'done' for state, there in writes if there))
                self.assertFalse(cleanwatch.has_work())

    def test_what_no_later_try_can_remove_does_not_hold_the_record(self):
        self.story_of('2')
        flows.set_step(self.flow, '2', 'blocked', reason='no luck')
        flowcmd.finish_flow(self.flow)  # no request: only a requeue goes on with the epic
        self.assertIsNone(self.record())
        self.assertEqual(self.kept(self.flow, EPIC), 'request')
        self.request()
        with flows.edit_flow(self.flow) as info:  # `design publish` by hand, or an older flow
            info['epic']['pr'] = URL
        flowclean.clean_flow(self.flow)
        self.assertEqual(self.record()['request'], URL)
        with flows.edit_flow(self.flow) as info:
            made, info['made'] = info['made'], []
        flowclean.clean_flow(self.flow)
        self.assertIsNone(self.record())  # nobody knows who made the epic
        with flows.edit_flow(self.flow) as info:
            info['made'] = made
        flowclean.clean_flow(self.flow)
        self.assertTrue(self.record())
        self.set(self.flow, taken_over='flow-new')
        self.assertEqual(self.look(), ('clean-up', False))
        self.assertTrue(self.epic_wt(self.flow).is_dir())


class Simple(WatchMixin, cases.CleanCase):
    def test_a_session_that_ends_later_makes_a_flow_with_no_request_due(self):
        self.flow = self.simple()
        _, folder, branch = self.side(self.flow, commit=False)
        sdir = self.state / 'sessions' / 'alone'
        common.write_json(sdir / 'session.json', {'kind': 'run', 'repo': str(folder), 'created': 1})
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': os.getpid()})
        flowclean.tidy(self.flow)  # as the conductor: before the end
        self.assertIsNone(self.record())
        flowdone.done_by_hand(self.flow)
        record = self.record()
        self.assertEqual((record['request'], record['sessions']), (None, ['alone']))
        self.assertEqual(self.look(-60), ('wait', True))
        self.assertEqual(self.look(), ('clean-up', True))  # it still works there
        self.assertEqual(self.record()['sessions'], ['alone'])
        common.write_json(sdir / 'state.json', {'status': 'done', 'pid': os.getpid()})
        with mock.patch.object(cleanwatch, 'clean_child', return_value=1) as child:
            self.assertEqual([self.look(-60), self.look(-60)], [('clean-up', True), ('wait', True)])
        self.assertEqual((child.call_count, self.record()['sessions']), (1, []))
        self.assertEqual(self.look(), ('clean-up', False))
        self.assertEqual(self.there(folder, branch), (False, False, False))
        entry = creation.find(flows.load_flow(self.flow), creation.repository(self.repo), branch)
        self.assertNotIn('sessions', entry['cleanup'])


if __name__ == '__main__':
    unittest.main()

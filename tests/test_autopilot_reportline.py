"""The line about the final report (`reportline`): `flow next` gives it one time for each end of a flow.

Each test writes the records of its flows into its own temporary state folder. Git is a fake that gives
no answer, and no test starts a process. The clock moves only when a test moves it: two ends in one test
never have the same time, also on a system with a slow clock.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import (  # noqa: E402
    common, flowcmd, flowdone, flowgroup, flowreopen, flowresume, flows, flowtext, flowwatch,
    reportline, termlease)
from test_autopilot_reportgroup import A, B, GroupCase, ago  # noqa: E402

CHAT = 'CLAUDE_CODE_SESSION_ID'


class Killed(BaseException):
    """The process was killed."""


class LineCase(GroupCase):
    """Flow A with a clock and with the chat `chat-1`."""

    def setUp(self):
        super().setUp()
        self.clock = ago(0)
        for module in (common, flowcmd, flowdone, flows, flowwatch):
            patcher = mock.patch.object(module, 'now', lambda: self.clock)
            patcher.start()
            self.addCleanup(patcher.stop)
        for patcher in (
                mock.patch.dict(os.environ, {CHAT: 'chat-1'}),
                mock.patch.object(flowwatch, 'time', types.SimpleNamespace(sleep=self.tick))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tick(self, seconds=1):
        self.clock += seconds

    def info(self, flow=A):
        return flows.load_flow(flow)

    def record(self, flow=A):
        return self.info(flow)[flowdone.LINE]

    def finish(self, flow=A):
        """The flow becomes `done`, as each end of the driver writes it."""
        self.tick()
        with flows.edit_flow(flow) as info:
            self.assertIsNone(flowdone.close(info, 'the test ends it'))

    def next(self, flow=A, timeout=0, chat=None, **kw):
        with mock.patch.dict(os.environ, {CHAT: chat} if chat else {}):
            return flowwatch.flow_next(flow, timeout, **kw)

    def line(self, option='--text', flow=A):
        return (f'REPORT: the flow ended · run AP report --flow {flow} {option} · show its text as it '
                f'is · then run AP mark-reported --flow {flow}')


class Due(unittest.TestCase):
    """The test "a line is due", from flow.json alone."""

    def test_an_end_is_due_until_its_line_is_given(self):
        done = {'state': 'done', 'done_at': 5.5}
        stopped = {'state': 'stopped', 'stop': {'stopped': 7}}

        def line(key, state):
            return {flowdone.LINE: {'key': key, 'state': state}}
        for info, key in (
                (done, 'done:5.5'),  # an end of an older version has no record
                (stopped, 'stopped:7'),
                ({'state': 'done'}, 'done:0'),
                (dict(done, **line('done:5.5', 'due')), 'done:5.5'),
                (dict(done, **line('done:5.5', 'pending')), 'done:5.5'),
                (dict(done, **line('done:5.5', 'failed')), 'done:5.5'),
                (dict(done, **line('done:5.5', 'given')), None),
                (dict(done, **line('done:4', 'given')), 'done:5.5'),  # of an earlier end
                (dict(stopped, **line('done:7', 'given')), 'stopped:7'),
                (dict(done, **{flowdone.LINE: 'damaged'}), 'done:5.5'),
                (dict(done, reported=6), None),
                ({}, None),
                *(({'state': state, 'halt': {'t': 3}}, None)
                  for state in ('active', 'pausing', 'paused', 'stopping'))):
            with self.subTest(info=info):
                self.assertEqual(reportline.due(info), key)


class Ends(LineCase):
    """The write of an end state makes the line due."""

    def test_no_write_has_an_end_state_with_no_record(self):
        written, write = [], flows.write_json

        def recorded(path, value):
            written.append((value['state'], (value.get(flowdone.LINE) or {}).get('state')))
            write(path, value)
        self.add(A, 5, state='active')
        self.add(B, 5, state='active')
        with mock.patch.object(flows, 'write_json', recorded):
            self.finish(A)
            self.assertEqual(flowcmd.stop_flow(B)['state'], 'stopped')
        self.assertEqual({pair for pair in written if pair[0] in ('done', 'stopped')},
                         {('done', 'due'), ('stopped', 'due')})
        self.assertEqual(self.record(A),
                         {'key': f'done:{self.clock}', 'state': 'due', 't': self.clock})
        self.assertEqual(self.record(B)['key'], f'stopped:{self.clock}')

    def test_a_pause_is_no_end_and_its_report_does_not_count_for_a_later_stop(self):
        self.add(A, 5, state='active')
        self.assertEqual(flowcmd.pause_flow(A)['state'], 'paused')
        self.assertNotIn(flowdone.LINE, self.info())
        self.assertIsNone(self.next()['report_line'])
        flowdone.mark_flow(A)  # a terminal watcher prints and marks the report of a paused flow
        flowcmd.stop_flow(A)
        self.assertEqual(self.next()['report_line'], self.line())

    def test_the_texts_of_the_end_ask_for_no_report(self):
        self.add(A, 5, state='active')
        for text in (flowtext.FLOW_DONE, flowdone.done_by_hand(A)['next']):
            self.assertNotIn('report', text)


class Next(LineCase):
    """`flow next` of a chat."""

    def test_a_done_flow_gives_the_line_once_also_with_a_new_chat(self):
        self.add(A, 5, state='active')
        self.finish()
        out = self.next()
        self.assertEqual(out['report_line'], self.line())
        self.assertFalse(out['heartbeat'])
        self.assertEqual(flowtext.flow_text(out).splitlines()[-2:],
                         [self.line(), flowtext.FLOW_DONE])
        self.assertEqual(self.record(), {'key': f'done:{self.clock}', 'state': 'given',
                                         'path': 'next', 't': self.clock})
        for chat in ('chat-1', 'chat-2'):
            text = flowtext.flow_text(self.next(chat=chat))
            self.assertNotIn('REPORT', text)
            self.assertEqual(text.splitlines()[-1], flowtext.FLOW_DONE)

    def test_a_stopped_flow_gives_the_line_and_ends_the_wait(self):
        self.add(A, 5, state='active')
        self.next()
        flowcmd.stop_flow(A)
        with mock.patch.object(self, 'tick', side_effect=AssertionError('it waited')):
            out = self.next(timeout=60)
        self.assertEqual(out['flow_state'], {'from': 'active', 'to': 'stopped'})
        self.assertIn(self.line(), flowtext.flow_text(out).splitlines())
        out = self.next(timeout=3)
        self.assertEqual((out['report_line'], out['heartbeat']), (None, True))

    def test_a_stopped_flow_whose_state_the_chat_knows_still_gives_the_line(self):
        self.add(A, 5, 1, 'stopped')  # a flow of an older version: no record
        common.write_json(self.folder(A) / flowwatch.CURSOR, {'chat': 'chat-1', 'state': 'stopped'})
        with mock.patch.object(self, 'tick', side_effect=AssertionError('it waited')):
            out = self.next(timeout=60)
        self.assertEqual((out['report_line'], out['heartbeat']), (self.line(), False))

    def test_a_reported_flow_gives_no_line(self):
        self.add(A, 5, state='active')
        self.finish()
        flowdone.mark_flow(A)
        self.assertIsNone(self.next()['report_line'])
        self.assertEqual(self.record()['state'], 'due')

    def test_each_new_end_gives_a_new_line(self):
        self.add(A, 5, state='active')
        self.finish()

        def question():
            with common.file_lock(self.folder(A) / 'flow.lock'):
                flowdone.reopen(A)

        def resume():
            with mock.patch.object(flowresume, 'start', return_value={'conductor': 'none'}):
                flowresume.resume_flow(A)
            self.assertEqual(self.info()['state'], 'active')
        for name, opens, ends in (
                ('a question', question, self.finish),
                ('new work', lambda: flowreopen.reopen(A), lambda: flowcmd.stop_flow(A)),
                ('a resume', resume, self.finish)):
            with self.subTest(name):
                self.assertEqual(self.next()['report_line'], self.line())
                flowdone.mark_flow(A)
                self.tick()
                opens()
                self.assertNotIn('reported', self.info())
                self.assertIsNone(self.next()['report_line'])  # it is open: the old line is over
                self.tick()
                ends()
        self.assertEqual(self.next()['report_line'], self.line())
        self.assertIsNone(self.next()['report_line'])

    def test_the_line_names_the_group_only_when_no_other_flow_runs(self):
        self.add(A, 5, state='active')
        self.add(B, 4, state='active', steps={'1': {'state': 'running'}})
        self.session(B, 4, 0, status='running', pid=os.getpid())
        self.finish(A)
        self.assertEqual(self.next(A)['report_line'], self.line('--text'))
        (self.state / 'sessions' / f's-{B}' / 'state.json').unlink()
        self.finish(B)
        self.assertEqual(self.next(B)['report_line'], self.line('--group', B))

    def test_records_that_nobody_can_read_give_the_report_of_this_flow(self):
        self.add(A, 5, state='active')
        self.finish()
        for error in (ValueError('damaged'), SystemExit(1)):
            with mock.patch.object(flowgroup, 'members', side_effect=error):
                self.assertEqual(reportline.text(A), self.line())

    def test_a_terminal_takes_no_line(self):
        self.add(A, 5, state='active')
        self.finish()
        self.assertIsNone(self.next(owner=termlease.owner_id())['report_line'])
        self.assertEqual(self.record()['state'], 'due')
        self.assertEqual(self.next()['report_line'], self.line())

    def test_the_json_has_the_line(self):
        self.add(A, 5, state='active')
        self.finish()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            flowwatch.cmd_flow_next(types.SimpleNamespace(flow=A, timeout=0, json=True))
        self.assertEqual(json.loads(out.getvalue())['report_line'], self.line())


class Once(LineCase):
    """The lock and the order of the writes."""

    def setUp(self):
        super().setUp()
        self.add(A, 5, state='active')
        self.finish()

    def during(self, action):
        """Do the action between the first look of `flow next` and its lock."""
        text = reportline.text

        def late(flow):
            action()
            return text(flow)
        return mock.patch.object(reportline, 'text', late)

    def test_the_line_that_another_path_gave_meanwhile_does_not_come_again(self):
        with self.during(lambda: reportline.give(A, flowdone.end_key(self.info()), 'wake')):
            out = self.next()
        self.assertIsNone(out['report_line'])
        self.assertEqual(flowtext.flow_text(out).splitlines()[-1], flowtext.FLOW_DONE)
        self.assertEqual(self.record()['path'], 'wake')

    def test_a_call_that_a_newer_watch_replaced_gives_no_line(self):
        newer = {'pid': 1, 'owner': 'chat-2', 'started': self.clock}
        with self.during(lambda: common.write_json(self.folder(A) / 'watcher.json', newer)):
            self.assertIsNone(self.next())
        self.assertEqual(self.record()['state'], 'due')

    def test_given_comes_after_the_print_under_the_lock_and_a_kill_loses_no_line(self):
        def killed(out):
            self.assertEqual(out['report_line'], self.line())
            self.assertTrue((self.folder(A) / 'watcher.lock').exists())
            self.assertEqual(self.record()['state'], 'due')
            raise Killed
        with self.assertRaises(Killed):
            self.next(show=killed)
        self.assertEqual(self.record()['state'], 'due')
        self.assertEqual(self.next()['report_line'], self.line())

    def test_a_flow_that_opened_again_after_the_print_keeps_its_record(self):
        key = flowdone.end_key(self.info())
        flowreopen.reopen(A)
        reportline.give(A, key, 'next')
        self.assertEqual(self.record()['state'], 'due')
        self.finish()  # a new end: the call for the old one must not take its line
        reportline.give(A, key, 'next')
        self.assertEqual(self.record()['state'], 'due')

    def test_a_busy_flow_lock_gives_the_line_again(self):
        with mock.patch.object(common, 'LOCK_WAIT_S', 0.01), \
                common.file_lock(self.folder(A) / 'flow.lock'):
            reportline.give(A, flowdone.end_key(self.info()), 'next')
        self.assertEqual(self.next()['report_line'], self.line())


if __name__ == '__main__':
    unittest.main()

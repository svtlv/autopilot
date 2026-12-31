"""The line about the final report (`reportline`): `flow next` or the wake line of the watchdog gives it,
one time for each end of a flow.

Each test writes the records of its flows into its own temporary state folder. Each program (Git, a
terminal, the notification tool) is a fake, and no test starts a process. The clock moves only when a test
moves it: two ends in one test never have the same time, also on a system with a slow clock.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import (  # noqa: E402
    common, flowcmd, flowdone, flowgroup, flowreopen, flowresume, flows, flowtext, flowwatch,
    gitlock, idlewake, reportline, termlease, wake, wakeplan, watchdog)
from test_autopilot_reportgroup import A, B, C, GroupCase, ago  # noqa: E402

CHAT = 'CLAUDE_CODE_SESSION_ID'
DAY, GAP = 24 * 3600, common.WATCH_GAP_S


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
        mark = ' --group' if option == '--group' else ''
        return (f'REPORT: the flow ended · run AP report --flow {flow} {option} · show its text as it '
                f'is · then run AP mark-reported --flow {flow}{mark}')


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

    def test_a_mark_of_work_before_the_end_holds_no_line_back(self):
        self.add(A, 5, state='active')
        flowdone.mark_flow(A)  # the chat obeyed an old line after the flow went on
        self.finish()
        self.assertEqual(self.next()['report_line'], self.line())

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

    def test_the_mark_of_a_group_ends_the_line_of_each_flow_that_it_showed(self):
        for flow, start in ((A, 5), (B, 4), (C, 3)):
            self.add(flow, start, state='active')
        self.finish(A)
        self.finish(B)
        self.add(C, 3, 2, state='paused')
        self.assertEqual(self.next(A)['report_line'], self.line('--group'))
        self.command('--flow', A, '--group')
        self.run_command('mark-reported', '--flow', A, '--group')
        self.assertIsNone(self.next(B, chat='chat-2')['report_line'])
        self.assertEqual(self.record(B)['state'], 'due')  # the mark holds it back, no line went out
        with flows.edit_flow(C) as info:
            info['state'] = 'active'
        self.finish(C)  # it ends later: the report before did not show this end
        self.assertEqual(self.next(C)['report_line'], self.line('--group', C))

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
        with self.during(lambda: reportline.settle(A, flowdone.end_key(self.info()), reportline.GIVEN, 'wake')):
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
        reportline.settle(A, key, reportline.GIVEN, 'next')
        self.assertEqual(self.record()['state'], 'due')
        self.finish()  # a new end: the call for the old one must not take its line
        reportline.settle(A, key, reportline.GIVEN, 'next')
        self.assertEqual(self.record()['state'], 'due')

    def test_a_flow_lock_that_is_free_again_gets_the_write(self):
        edit, waits = flows.edit_flow, []

        def busy_one_time(flow, wait=None):
            waits.append(wait)
            if len(waits) == 1:
                raise common.LockTimeout('locked')
            return edit(flow, wait)
        with mock.patch.object(flows, 'edit_flow', busy_one_time):
            reportline.settle(A, flowdone.end_key(self.info()), reportline.FAILED, 'wake')
        self.assertEqual(waits, [reportline.LOCK_S] * 2)
        self.assertEqual(self.record()['state'], reportline.FAILED)

    def test_a_busy_flow_lock_gives_the_line_again(self):
        with mock.patch.object(reportline, 'LOCK_S', 0.01), \
                common.file_lock(self.folder(A) / 'flow.lock'):
            reportline.settle(A, flowdone.end_key(self.info()), reportline.GIVEN, 'next')
        self.assertEqual(self.next()['report_line'], self.line())

    def test_the_line_waits_for_a_clean_up_so_it_comes_once(self):
        holds, ends = threading.Event(), threading.Event()

        def clean_up():  # the locks of a removal, during a long push
            with gitlock.git_lock(A), common.file_lock(self.folder(A) / 'flow.lock'):
                holds.set()
                ends.wait(10)

        thread = threading.Thread(target=clean_up, daemon=True)
        commands = reportline.commands

        def late(flow):  # the clean-up starts when `flow next` makes its line
            thread.start()
            self.assertTrue(holds.wait(10))
            threading.Timer(0.3, ends.set).start()
            return commands(flow)
        with mock.patch.object(reportline, 'commands', late), \
                mock.patch.object(reportline, 'LOCK_S', 0.01), \
                mock.patch.object(reportline, 'SETTLE_TRIES', 1):
            out = self.next(show=lambda out: self.assertTrue(ends.is_set()))
        thread.join(10)
        self.assertEqual(out['report_line'], self.line())
        self.assertEqual(self.record()['state'], reportline.GIVEN)
        self.assertIsNone(self.next()['report_line'])


class WakeCase(LineCase):
    """The ended flow A that no chat watches, and the pass of the watchdog. self.sent has the wake
    lines, as (flow, line, notice). self.reached: whether a line reaches somebody."""

    def setUp(self):
        super().setUp()
        self.sent, self.reached = [], True
        for patcher in (
                mock.patch.dict(os.environ, {'AUTOPILOT_WAKE': 'type'}),
                mock.patch.object(reportline, 'LOCK_S', 10),  # also on a computer with much load
                mock.patch.object(reportline, 'deliver_checked', self.deliver)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.add(A, 5, state='active')
        self.finish()

    def deliver(self, info, line, notice):
        flow = info['flow']
        self.assertEqual(self.record(flow)['state'], 'pending')  # before the line goes out
        self.assertTrue((self.folder(flow) / 'watcher.lock').exists())
        self.sent.append((flow, line, notice))
        return wake.NOTIFIED, None, self.reached

    def check(self, flow=A):
        """(action, reason, work) of the pass now, or None."""
        return reportline.watch_pass(self.clock, []).get(f'report {flow}')

    def work(self, skip=()):
        return reportline.has_work(self.clock, skip)

    def lease(self, **lease):
        common.write_json(self.folder(A) / 'watcher.json', lease)

    def edit(self, flow=A, **fields):
        with flows.edit_flow(flow) as info:
            info.update(fields)
            for name in [name for name, value in fields.items() if value is None]:
                del info[name]


class WakeLine(WakeCase):
    """When the watchdog sends the line."""

    def test_one_line_goes_out_and_the_chat_gets_no_second_one(self):
        self.assertTrue(self.work())
        self.assertEqual(self.check(), (wakeplan.SENT, 'report line: notification', False))
        self.assertEqual(self.sent, [(
            A, f'autopilot: report flow {A} (it ended and no chat watches it): run AP report --flow {A} '
               f'--text, show its text as it is, then run AP mark-reported --flow {A}',
            f'flow {A} ended. Run autopilot report --flow {A} --text, then autopilot mark-reported '
            f'--flow {A}.')])
        self.assertEqual(self.record(), {'key': f'done:{self.clock}', 'state': 'given', 'path': 'wake',
                                         't': self.clock, 'tries': 1})
        for _ in range(3):
            self.assertFalse(self.work())
            self.assertIsNone(self.check())
            self.tick(DAY)
        for chat in ('chat-1', 'chat-2'):
            out = self.next(chat=chat)
            self.assertIsNone(out['report_line'])
            self.assertEqual(flowtext.flow_text(out).splitlines()[-1], flowtext.FLOW_DONE)
        self.assertEqual(len(self.sent), 1)

    def test_a_new_chat_after_a_wake_line_reattaches_and_gets_no_second_report(self):
        self.assertEqual(self.check()[0], wakeplan.SENT)
        self.assertEqual(self.record()['state'], 'given')
        self.tick(GAP + 1)
        for _ in range(2):  # the chat asks for no report, so the flow stays with no mark
            with mock.patch.object(self, 'tick', side_effect=AssertionError('it waited')):
                out = self.next(chat='chat-2', timeout=60)
            text = flowtext.flow_text(out)
            self.assertNotIn('REPORT', text)
            self.assertEqual(text.splitlines()[-1], flowtext.FLOW_DONE)
        self.assertNotIn('reported', self.info())
        self.assertEqual((self.record()['path'], len(self.sent)), ('wake', 1))

    def test_a_line_of_flow_next_and_a_report_send_nothing(self):
        self.assertEqual(self.next()['report_line'], self.line())
        self.tick(GAP + 1)
        self.assertEqual((self.check(), self.work()), (None, False))
        self.add(B, 5, state='active')
        flowcmd.stop_flow(B)
        flowdone.mark_flow(B)
        self.assertEqual((self.check(B), self.work(), self.sent), (None, False, []))

    def test_a_watch_and_the_gap_after_it_hold_the_line(self):
        start, live = self.clock, {'pid': os.getpid(), 'started': self.clock}
        for name, lease, seconds in (
                ('a live watch', live, DAY),
                ('a terminal', dict(live, owner=termlease.owner_id()), DAY),
                ('between two watches', {'pid': None, 'ended': start}, GAP)):
            with self.subTest(name):
                self.lease(**lease)
                self.clock = start + seconds
                self.assertEqual(self.check(), (idlewake.SKIP, 'a chat watches it', True))
                self.assertTrue(self.work())  # the chat can go before it takes the line
        self.assertEqual((self.sent, self.record()['state']), ([], 'due'))
        self.lease(pid=None, ended=self.clock)
        self.tick(GAP + 1)
        self.assertEqual(self.check()[0], wakeplan.SENT)

    def test_an_end_with_no_record_gets_a_line_in_its_first_day_only(self):
        self.edit(report_line=None)  # an older version ended the flow
        self.tick(DAY + 1)
        self.assertEqual((self.check(), self.work(), self.sent), (None, False, []))
        self.assertEqual(self.next()['report_line'], self.line())  # `flow next` has no such limit
        self.add(B, 25, 23.9, 'stopped')
        self.clock = ago(0)
        self.assertEqual(self.check(B)[0], wakeplan.SENT)
        self.assertEqual([flow for flow, *_ in self.sent], [B])
        self.assertEqual(self.record(B)['state'], 'given')

    def test_a_recorded_end_gets_its_line_after_a_long_time_with_no_watchdog(self):
        self.tick(5 * DAY)
        self.assertTrue(self.work())
        self.assertEqual(self.check()[0], wakeplan.SENT)
        self.assertEqual(len(self.sent), 1)

    def test_a_paused_and_an_active_flow_get_no_line(self):
        for flow, state in ((A, 'active'), (B, 'paused')):
            self.add(flow, 5, 1, state)
        self.assertEqual((reportline.watch_pass(self.clock, []), self.work()), ({}, False))

    def test_nothing_goes_out_with_no_network_or_with_the_wake_lines_off(self):
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            self.assertEqual(self.check(), (wakeplan.WAIT, 'report line: the network is off', True))
            self.assertTrue(self.work())
        with mock.patch.dict(os.environ, {'AUTOPILOT_WAKE': 'off'}):
            self.assertEqual((self.check(), self.work()), (None, False))
        self.assertEqual((self.sent, self.record()['state']), ([], 'due'))

    def test_the_line_names_the_group(self):
        self.add(B, 4, state='active')
        self.finish(B)
        reportline.watch_pass(self.clock, [])
        self.assertEqual([flow for flow, *_ in self.sent], [A, B])
        for flow, line, notice in self.sent:
            self.assertIn(f'run AP report --flow {flow} --group, show', line)
            self.assertTrue(line.endswith(f'then run AP mark-reported --flow {flow} --group'), line)
            self.assertIn(f'Run autopilot report --flow {flow} --group, then autopilot mark-reported '
                          f'--flow {flow} --group.', notice)

    def test_a_damaged_flow_does_not_stop_the_others(self):
        self.add(B, 4, state='active')
        self.finish(B)
        self.add(A, 5, 1, 'stopped', stop='damaged')  # the pass reads this one first
        found = reportline.watch_pass(self.clock, [])
        self.assertEqual(found[f'report {A}'][::2], (wakeplan.ERROR, False))
        self.assertEqual(found[f'report {B}'][0], wakeplan.SENT)
        self.assertEqual([flow for flow, *_ in self.sent], [B])
        self.assertFalse(self.work())

    def test_the_watchdog_does_the_pass_and_stays_for_it(self):
        self.assertTrue(watchdog.new_work(self.clock, set()))
        self.assertFalse(watchdog.new_work(self.clock, {f'report {A}'}))
        self.assertEqual(watchdog.check(self.clock)[f'report {A}'].action, wakeplan.SENT)
        self.assertFalse(watchdog.new_work(self.clock, set()))
        self.assertEqual(len(self.sent), 1)


class StopAfterTask(WakeCase):
    """`flow stop --after-task` with no chat: the conductor is gone, so the pass ends the stop."""

    def stopping(self):
        with flows.edit_flow(A) as info:
            info['state'] = 'stopping'
            info['stop'] = {'after_task': True, 'by': 'user', 'reason': None, 't': self.clock}

    def status(self, argv, **kwargs):
        """The fake `flow status`: its real stop step, in this process."""
        self.statuses.append(argv[-3:])
        flowcmd.settle_stop(argv[-1])
        return 0, ''

    def passes(self, live=False):
        self.statuses = []
        sessions = [{'session': 'run-1', 'alive': True}] if live else []
        with mock.patch.object(common, 'run_quiet', self.status), \
                mock.patch.object(reportline.flows, 'flow_sessions', lambda flow: sessions):
            return reportline.pass_flow(A, [], self.clock)

    def test_the_pass_ends_the_stop_and_sends_the_line_when_the_runner_is_at_its_end(self):
        self.stopping()
        self.assertTrue(reportline.has_work(self.clock))
        self.assertEqual(self.passes(live=True)[0], wakeplan.WAIT)
        self.assertEqual((self.statuses, self.info()['state']), ([], 'stopping'))
        self.assertEqual(self.passes()[0], wakeplan.SENT)
        self.assertEqual(self.statuses, [['status', '--flow', A]])
        self.assertEqual((self.info()['state'], self.info()['report_line']['state']),
                         ('stopped', 'given'))

    def test_an_old_stop_stays_as_it_is(self):
        self.stopping()
        self.clock += DAY + 1
        self.assertFalse(reportline.has_work(self.clock))
        self.assertIsNone(self.passes())
        self.assertEqual((self.statuses, self.info()['state']), ([], 'stopping'))


class WakeFails(WakeCase):
    """A line that reached nobody, and a kill."""

    def assert_the_chat_gets_it(self):
        self.assertEqual(self.next()['report_line'], self.line())
        self.assertEqual((self.record()['state'], self.record()['path']), ('given', 'next'))
        self.tick(DAY)
        self.assertIsNone(self.check())

    def test_a_line_that_reached_nobody_goes_out_again_three_times(self):
        self.reached, start, times = False, self.clock, []
        while self.work():
            before = len(self.sent)
            found = self.check()
            if len(self.sent) > before:
                times.append(self.clock - start)
                self.assertEqual(self.record()['state'], 'failed')
            self.assertEqual(found, (
                wakeplan.WAIT, f'report line: try {len(times)} of 4 reached nobody', len(times) < 4))
            self.tick(watchdog.CHECK_S)
        self.assertEqual(times, [n * wakeplan.RESEND_S for n in range(4)])
        self.tick(DAY)
        self.assertIsNone(self.check())
        self.assert_the_chat_gets_it()

    def test_a_later_line_that_is_out_ends_the_tries(self):
        self.reached = False
        self.check()
        self.reached = True
        self.tick(wakeplan.RESEND_S)
        self.assertEqual(self.check()[0], wakeplan.SENT)
        self.assertEqual((self.record()['state'], self.record()['tries']), ('given', 2))
        self.assertFalse(self.work())

    def test_only_a_confirmed_delivery_gives_the_line(self):
        tab = {'kind': 'tmux', 'handle': '%1', 'bin': '/usr/bin/tmux'}
        tool = ['notify-send', 'a notice']
        for name, target, notice, codes, state, programs in (
                ('no notification tool', None, None, {}, 'failed', []),
                ('a failed notification', None, tool, {'notify-send': 1}, 'failed', ['notify-send']),
                ('a notification', None, tool, {'notify-send': 0}, 'given', ['notify-send']),
                ('a closed tab and no tool', tab, None, {'/usr/bin/tmux': 1}, 'failed',
                 ['/usr/bin/tmux']),
                ('a tab', tab, tool, {'/usr/bin/tmux': 0}, 'given', ['/usr/bin/tmux'])):
            with self.subTest(name):
                self.edit(report_line=None, tab=target or {})
                self.calls.clear()

                def program(argv, **_):
                    self.calls.append(argv)
                    return codes.get(argv[0], 128), ''
                with mock.patch.object(reportline, 'deliver_checked', wake.deliver_checked), \
                        mock.patch.object(wake, 'notice_argv', return_value=notice), \
                        mock.patch.object(common, 'run_quiet', program):
                    self.assertEqual(self.check()[2], state == 'failed')
                self.assertEqual(self.record()['state'], state)
                self.assertEqual([argv[0] for argv in self.calls if argv[0] != 'git'], programs)
                if state == 'failed':
                    self.assert_the_chat_gets_it()
                    self.clock = self.info()['done_at']
                    self.lease()

    def test_a_clean_up_holds_the_line_and_cannot_block_its_result(self):
        busy = (wakeplan.WAIT, 'report line: another command works on the flow', True)
        with gitlock.git_lock(A):  # the clean-up takes it before `flow.lock`
            self.assertEqual(self.check(), busy)
        self.assertEqual((self.sent, self.record()['state']), ([], 'due'))

        def deliver(info, line, notice):
            with gitlock.idle_git_lock(A) as free:
                self.assertFalse(free)  # no clean-up starts before the result is written
            return wake.NOTIFIED, None, False
        with mock.patch.object(reportline, 'deliver_checked', deliver):
            self.check()
        self.assertEqual(self.record()['state'], 'failed')
        with gitlock.idle_git_lock(A) as free:
            self.assertTrue(free)

    def test_a_kill_before_the_result_sends_no_second_line(self):
        with mock.patch.object(reportline, 'deliver_checked', side_effect=Killed), \
                self.assertRaises(Killed):
            self.check()
        self.assertEqual(self.record()['state'], 'pending')
        self.tick(wakeplan.RESEND_S * 9)
        self.assertEqual((self.check(), self.work(), self.sent), (None, False, []))
        self.assert_the_chat_gets_it()

    def test_a_new_end_after_a_kill_gets_its_line(self):
        with mock.patch.object(reportline, 'deliver_checked', side_effect=Killed), \
                self.assertRaises(Killed):
            self.check()
        flowreopen.reopen(A)
        self.assertEqual((self.check(), self.work()), (None, False))
        self.finish()
        self.assertEqual(self.check()[0], wakeplan.SENT)
        self.assertEqual(self.record()['tries'], 1)


class Together(WakeCase):
    """`flow next` and the pass of the watchdog at the same time."""

    def meanwhile(self, action):
        """Do the action between the first look of the pass and its lock. `flow next` makes its line
        with the same function: only the first call does the action."""
        commands, actions = reportline.commands, [action]

        def late(flow):
            if actions:
                actions.pop()()
            return commands(flow)
        return mock.patch.object(reportline, 'commands', late)

    def start(self, work):
        """Run work in a thread: the list that gets its result, and the thread."""
        out = []
        thread = threading.Thread(target=lambda: out.append(work()), daemon=True)
        thread.start()
        return out, thread

    def end(self, thread):
        thread.join(10)
        self.assertFalse(thread.is_alive())

    def test_the_pass_looks_again_under_the_lock(self):
        for name, action, found in (
                ('a new watch', lambda: self.lease(pid=os.getpid(), started=self.clock),
                 (idlewake.SKIP, 'a chat watches it', True)),
                ('a report', lambda: flowdone.mark_flow(A), None),
                ('new work', lambda: flowreopen.reopen(A), None)):
            with self.subTest(name), self.meanwhile(action):
                self.assertEqual(self.check(), found)
                self.assertEqual((self.sent, self.record_state()), ([], 'due'))
                self.lease()

    def record_state(self):
        return self.info()[flowdone.LINE]['state']

    def test_a_held_lock_leaves_the_line_to_the_next_pass(self):
        for lock in ('watcher.lock', 'flow.lock'):
            with self.subTest(lock), mock.patch.object(reportline, 'LOCK_S', 0.1), \
                    common.file_lock(self.folder(A) / lock):
                self.assertEqual(self.check(), (
                    wakeplan.WAIT, 'report line: another command works on the flow', True))
        self.assertEqual((self.sent, self.record()['state']), ([], 'due'))
        self.assertEqual(self.check()[0], wakeplan.SENT)

    def test_a_flow_next_that_comes_during_the_delivery_gives_no_line(self):
        waits, calls = threading.Event(), []
        lock = flowwatch.watch_lock

        def watch_lock(folder):
            waits.set()
            return lock(folder)

        def deliver(info, line, notice):
            calls.append(self.start(lambda: flowwatch.flow_next(A, 0)))
            self.assertTrue(waits.wait(10))
            return self.deliver(info, line, notice)
        with mock.patch.object(flowwatch, 'watch_lock', watch_lock), \
                mock.patch.object(reportline, 'deliver_checked', deliver):
            self.assertEqual(self.check()[0], wakeplan.SENT)
            (out, thread), = calls
            self.end(thread)
        self.assertIsNone(out[0]['report_line'])
        self.assertEqual((len(self.sent), self.record()['path']), (1, 'wake'))

    def test_a_pass_that_comes_during_the_print_waits_for_the_lock(self):
        looked, printing = threading.Event(), threading.Event()

        def show(out):
            printing.set()
            thread.join(0.5)  # a pass that takes no lock would send its line now

        def at_the_lock():
            looked.set()
            self.assertTrue(printing.wait(10))
        with self.meanwhile(at_the_lock), \
                mock.patch.object(reportline, 'watched', return_value=False):
            out, thread = self.start(self.check)
            self.assertTrue(looked.wait(10))
            self.next(show=show)
            self.end(thread)
        self.assertEqual(out, [None])
        self.assertEqual((self.sent, self.record()['path']), ([], 'next'))

    def test_a_pass_that_comes_during_the_print_sends_no_line(self):
        looked, printing = threading.Event(), threading.Event()

        def show(out):
            printing.set()  # the pass can take the lock now, and this call holds it

        def at_the_lock():
            looked.set()
            self.assertTrue(printing.wait(10))
        with self.meanwhile(at_the_lock):
            out, thread = self.start(self.check)
            self.assertTrue(looked.wait(10))
            self.assertEqual(self.next(show=show)['report_line'], self.line())
            self.end(thread)
        self.assertEqual(out, [(idlewake.SKIP, 'a chat watches it', True)])
        self.assertEqual((self.sent, self.record()['path']), ([], 'next'))

    def test_exactly_one_of_them_gives_the_line(self):
        for _ in range(12):
            self.sent.clear()
            together = threading.Barrier(2)

            def check():
                together.wait(10)
                return self.check()
            _, thread = self.start(check)
            together.wait(10)
            line = flowwatch.flow_next(A, 0)['report_line']
            self.end(thread)
            self.assertEqual(len(self.sent) + bool(line), 1)
            self.assertEqual((self.record()['state'], self.record()['path']),
                             ('given', 'next' if line else 'wake'))
            flowreopen.reopen(A)
            self.tick(GAP + 1)
            self.finish()


if __name__ == '__main__':
    unittest.main()

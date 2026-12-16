"""The watcher lease of a terminal: who holds it, how it changes hands, and what stays of the chat."""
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    chataccount, common, conductwatch, flows, flowwatch, hooks, idlewake, questions, switchreport,
    termlease, wake, wakecmd, wakeplan, watch, watchdog)
from autopilot_driver.supervisor import attention  # noqa: E402
from autopilot_driver.timing import NOT_ASKED  # noqa: E402
from test_autopilot_flowwatch import TAB, Clocked  # noqa: E402

REPLACED = 'flow {0}: a newer watch took over; nothing to report\n'


class LeaseCase(Clocked):
    """A chat (`chat-1`) and a terminal that watch one flow from this process: one pid and two
    owners. Each poll of a blocked call runs the next call of `polls`."""

    def setUp(self):
        super().setUp()
        self.polls = []
        self.me = termlease.owner_id()
        self.folder = common.flow_dir(self.flow)

    def tick(self, seconds):
        super().tick(seconds)
        if self.polls:
            self.polls.pop(0)()

    def terminal(self, timeout=0, keep=False, **kw):
        return flowwatch.flow_next(self.flow, timeout, owner=self.me, keep=keep, **kw)

    def chat(self, chat='chat-1', timeout=0):
        with mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': chat}):
            return flowwatch.flow_next(self.flow, timeout)

    def lease(self):
        return common.read_json(self.folder / 'watcher.json')

    def put_lease(self, **lease):
        common.write_json(self.folder / 'watcher.json', lease)

    def end_lease(self):
        """What `Ctrl+C` in the terminal does with the lease."""
        self.put_lease(pid=None, owner=self.me, ended=self.clock)

    def files(self, *names):
        """The bytes of these files of the flow folder (None: no file)."""
        paths = [self.folder / name for name in names]
        return [path.read_bytes() if path.exists() else None for path in paths]


class Lease(LeaseCase):
    """The helpers of termlease.py."""

    def test_the_same_lease_has_the_same_process_and_owner(self):
        me = {'pid': 7, 'owner': 'terminal:7'}
        self.assertTrue(termlease.same_lease({'pid': 7, 'owner': 'terminal:7', 'started': 1}, me))
        for other in ({'pid': 7, 'owner': 'chat-1'}, {'pid': 8, 'owner': 'terminal:7'},
                      {'pid': None, 'owner': 'terminal:7'}, {}):
            with self.subTest(other):
                self.assertFalse(termlease.same_lease(other, me))

    def test_the_holder(self):
        self.assertEqual(termlease.holder(self.flow), {'kind': None, 'owner': None, 'live': False})
        for owner, kind in ((self.me, 'terminal'), ('chat-1', 'chat'), (None, 'chat')):
            with self.subTest(owner):
                self.put_lease(pid=os.getpid(), proc=common.own_token(), owner=owner)
                self.assertEqual(termlease.holder(self.flow),
                                 {'kind': kind, 'owner': owner, 'live': True})
        self.end_lease()
        self.assertEqual(termlease.holder(self.flow),
                         {'kind': 'terminal', 'owner': self.me, 'live': False})

    def test_the_text_names_the_new_watcher_and_the_way_back(self):
        terminal, chat = {'kind': 'terminal', 'owner': 'terminal:9'}, {'kind': 'chat'}
        back = 'To take it back, run autopilot flow watch --flow f1'
        self.assertEqual(termlease.takeover_text('f1', terminal).splitlines(), [
            'flow f1: another terminal (terminal:9) watches it now. This watch ends, and the flow '
            'goes on.', back])
        self.assertEqual(termlease.takeover_text('f1', chat).splitlines(), [
            'flow f1: a chat watches it now. This watch ends, and the flow goes on.', back])


class Takeover(LeaseCase):

    def test_an_attach_takes_the_lease_from_a_live_chat_and_gets_the_question_again(self):
        qid = self.add()
        self.assertEqual(self.chat()['question']['qid'], qid)
        questions.shown(qid)
        held = []

        def attach():
            held.append(termlease.holder(self.flow))
            held.append(self.terminal())
        self.polls = [attach]
        self.assertIsNone(self.chat(timeout=60))
        self.assertEqual(held[0], {'kind': 'chat', 'owner': 'chat-1', 'live': True})
        self.assertEqual((held[1]['question']['qid'], held[1]['question']['replay']), (qid, True))
        self.assertEqual(self.lease()['owner'], self.me)
        self.assertIsNone(self.terminal(keep=True)['question'])  # a poll does not repeat it
        self.assertTrue(self.terminal()['question']['replay'])  # the same process attaches again

    def test_a_chat_with_no_id_gets_the_question_that_only_the_terminal_showed(self):
        qid = self.add()
        self.terminal()
        questions.shown(qid)
        self.assertTrue(self.chat(chat='')['question']['replay'])
        self.assertIsNone(self.chat(chat='')['question'])

    def test_a_poll_does_not_take_the_lease_back(self):
        self.terminal()
        self.assertTrue(self.terminal(keep=True)['heartbeat'])  # its own ended lease goes on
        self.chat()
        before = self.files('watcher.json', 'seen.json', 'flow.json')
        self.assertEqual(self.terminal(keep=True), flowwatch.TAKEN)
        self.put_lease(pid=os.getpid(), proc=common.own_token(), owner='chat-1')  # a live one
        live = self.files('watcher.json')
        self.assertEqual(self.terminal(keep=True), flowwatch.TAKEN)
        self.assertEqual(self.files('watcher.json', 'seen.json', 'flow.json'), live + before[1:])
        self.assertIsNotNone(self.terminal())  # an attach takes it
        self.chat(chat='')  # a host with no chat id
        before = self.files('watcher.json')
        self.assertEqual(self.terminal(keep=True), flowwatch.TAKEN)
        self.assertEqual(self.files('watcher.json'), before)

    def test_a_lease_file_that_is_lost_is_no_takeover(self):
        self.terminal()
        (self.folder / 'watcher.json').unlink()
        self.assertTrue(self.terminal(keep=True)['heartbeat'])
        self.assertEqual(self.lease()['owner'], self.me)

    def test_a_blocked_call_ends_one_turn_after_the_takeover(self):
        def blocked_chat():
            return self.chat(timeout=60)

        def blocked_terminal():
            return self.terminal(timeout=60, keep=True)

        def waits(owner):
            """The newer watch still waits, so its lease has the pid of this process too."""
            return lambda: self.put_lease(pid=os.getpid(), proc=common.own_token(), owner=owner)
        self.terminal()
        for name, call, newer, owner in (
                ('chat', blocked_terminal, self.chat, 'chat-1'),
                ('terminal', blocked_chat, self.terminal, self.me),
                ('chat that waits', blocked_terminal, waits('chat-1'), 'chat-1'),
                ('terminal that waits', blocked_chat, waits(self.me), self.me)):
            with self.subTest(name):
                self.put_lease(pid=None, owner=self.me, ended=self.clock)
                self.polls, start = [lambda: None, newer], self.clock
                self.assertIsNone(call())
                self.assertEqual(self.clock - start, 2 * flowwatch.POLL_S)
                self.assertEqual(self.lease()['owner'], owner)

    def test_a_report_of_a_replaced_call_is_not_given(self):
        check = flowwatch.FlowWatch.check
        for first, second in ((self.terminal, self.chat), (self.chat, self.terminal)):
            with self.subTest(first.__name__):
                self.add(f'Which one for {first.__name__}?')

                def replaced(watch_, replay):
                    found = check(watch_, replay)
                    with mock.patch.object(flowwatch.FlowWatch, 'check', check):
                        second()
                    self.assertFalse(flowwatch.holds_watch(self.folder, watch_.me))
                    return found
                with mock.patch.object(flowwatch.FlowWatch, 'check', replaced):
                    self.assertIsNone(first())

    def command(self, *polls, as_json=False):
        """The output of a blocked `flow next` of the chat while `polls` run."""
        self.polls, out = list(polls), io.StringIO()
        with contextlib.redirect_stdout(out):
            flowwatch.cmd_flow_next(types.SimpleNamespace(
                flow=self.flow, timeout=60, json=as_json))
        return out.getvalue()

    def test_the_text_of_a_replaced_chat_names_a_terminal_only(self):
        self.chat()
        old = REPLACED.format(self.flow)
        self.assertEqual(self.command(lambda: self.chat('chat-2')), old)
        self.assertEqual(self.command(self.terminal, as_json=True), old)
        self.assertEqual(self.command(self.terminal), old + (
            f'flow {self.flow}: a terminal ({self.me}) watches it now. Stop the watch loop here. '
            f'To take the flow back, run AP flow next --flow {self.flow}\n'))


class Stop(LeaseCase):
    """`stop` ends a call of the terminal, and the call writes nothing after it."""

    FILES = ('watcher.json', 'seen.json', 'flow.json', watch.TO_POST)

    def setUp(self):
        super().setUp()
        self.stop, self.show = threading.Event(), mock.Mock()

    def call(self, timeout=60):
        return self.terminal(timeout, keep=True, stop=self.stop, show=self.show)

    def test_a_stop_alone_ends_a_blocked_call(self):
        self.terminal()
        self.polls, start = [self.stop.set], self.clock
        self.assertIsNone(self.call())
        self.assertEqual(self.clock - start, flowwatch.POLL_S)

    def test_a_stopped_call_leaves_the_lease_and_the_news_to_the_next_watcher(self):
        sdir = self.make_session(self.flow, 's1')
        self.terminal()
        seen = []

        def stopped():
            self.stop.set()
            self.put_lease(pid=os.getpid(), owner='chat-1', started=self.clock)
            self.add()  # news that the stopped call must not report
            seen.append(self.files(*self.FILES))
        self.polls = [lambda: None, stopped]
        start = self.clock
        self.assertIsNone(self.call())
        self.assertEqual(self.clock - start, 2 * flowwatch.POLL_S)
        self.assertEqual(self.files(*self.FILES), seen[0])
        self.assertFalse((sdir / 'seen.json').exists())
        self.show.assert_not_called()

    def test_a_ready_report_is_not_shown_and_its_reminder_comes_again(self):
        qid = self.add('Accept the epic?', kind='draft', options=None, decision='design')
        self.terminal()
        questions.shown(qid)
        self.clock += 2700  # the reminder is due
        check, seen = flowwatch.FlowWatch.check, []

        def stopped(watch_, replay):
            found = check(watch_, replay)
            self.stop.set()
            seen.append((found['question']['reminder'], self.files(*self.FILES)))
            return found
        with mock.patch.object(flowwatch.FlowWatch, 'check', stopped):
            self.assertIsNone(self.call())
        self.assertEqual(seen, [(True, self.files(*self.FILES))])
        self.show.assert_not_called()
        self.assertEqual(self.lease()['owner'], self.me)
        self.assertTrue(self.terminal(keep=True)['question']['reminder'])

    def test_a_call_after_the_stop_takes_no_lease(self):
        self.stop.set()
        self.assertIsNone(self.call())
        self.assertIsNone(self.lease())


class ChatStaysInCharge(LeaseCase):
    """A terminal changes only the lease: the chat keeps the flow, its wake targets and its
    account."""

    def setUp(self):
        super().setUp()
        self.tab = mock.patch.object(flowwatch, 'own_tab', return_value=TAB)
        self.own_tab = self.tab.start()
        self.addCleanup(self.tab.stop)
        self.sent = []

        def deliver(record, text, notice):
            self.sent.append((wake.send_commands(record, text), notice))
            return wake.NOTIFIED, None
        for name, new in (('wake_mode', lambda: 'type'), ('deliver', deliver)):
            patcher = mock.patch.object(idlewake, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)

    def idle(self):
        """The lines of the watchdog in the first minutes with nobody there."""
        for _ in range(int(idlewake.IDLE_S // watchdog.CHECK_S) + 2):
            idlewake.watch_pass(self.clock, list(watchdog.load_sessions().values()))
            self.clock += watchdog.CHECK_S
        (commands, notice), = self.sent
        return commands, notice

    def test_an_attach_writes_the_lease_only(self):
        self.chat()
        before = self.files('flow.json')
        self.own_tab.return_value = dict(TAB, handle='%9')  # the tab of the terminal
        self.polls = [lambda: self.assertEqual(set(self.lease()), {
            'pid', 'proc', 'owner', 'started'})]
        with mock.patch.object(chataccount, 'record_chat') as record, \
                mock.patch.object(switchreport.LoginFile, 'changed', return_value=True):
            self.terminal(timeout=3)
            record.assert_not_called()
        self.assertEqual(self.files('flow.json'), before)
        info = flows.load_flow(self.flow)
        self.assertEqual((info['owner'], info['tab']), ('chat-1', TAB))
        self.assertEqual(chataccount.flows_of_chat('chat-1'), [self.flow])

    def test_the_idle_line_goes_to_the_chat_after_the_terminal_ends(self):
        self.chat()
        self.terminal()
        self.end_lease()
        commands, notice = self.idle()
        self.assertEqual([argv[:4] for _, argv in commands],
                         [['/usr/bin/tmux', 'send-keys', '-t', '%1']])
        self.assertIn('Open the chat that runs it.', notice)

    def test_a_flow_with_no_chat_has_nobody_to_wake(self):
        self.own_tab.return_value = None
        with mock.patch.dict(os.environ):
            del os.environ['CLAUDE_CODE_SESSION_ID']
            self.edit_flow_json(self.flow, state='stopped')
            self.flow = flows.start_flow('simple', 'a terminal task', str(self.repo))['flow']
        self.folder = common.flow_dir(self.flow)
        self.terminal()
        self.end_lease()
        commands, notice = self.idle()
        self.assertEqual(commands, [])
        self.assertIn(f'Run autopilot flow watch --flow {self.flow}.', notice)

    def terminal_flow(self):
        """A flow that only a terminal watched. Returns its flow.json."""
        self.edit_flow_json(self.flow, owner=None, tab=None, agent=None)
        self.terminal()
        self.end_lease()
        return flows.load_flow(self.flow)

    def test_each_notice_of_a_flow_with_no_chat_names_the_command_of_a_terminal(self):
        info, sdir = self.terminal_flow(), self.make_session(self.flow, 's1')
        supervisor = attention.AttentionMixin()
        supervisor.sdir, supervisor.meta = sdir, common.read_json(sdir / 'session.json')
        supervisor.state, supervisor.event = {}, lambda kind, **fields: None
        supervisor.needs_chat = lambda: 'the run failed'
        supervisor.unwatched_since = self.clock - attention.WAKE_AFTER_S
        session = types.SimpleNamespace(id='s1', dir=sdir, meta=supervisor.meta)
        for module, send in (
                (wakeplan, lambda: wakeplan.send_line(self.flow, info)),
                (conductwatch, lambda: conductwatch.give_up(self.flow, info)),
                (watchdog, lambda: watchdog.tell(session, 'it is lost', 'no progress')),
                (attention, supervisor.check_wake)):
            with self.subTest(module.__name__):
                deliver = mock.Mock(return_value=(wake.NOTIFIED, None))
                with mock.patch.object(module, 'deliver', deliver), \
                        mock.patch.object(module, 'wake_mode', lambda: 'type'), \
                        mock.patch.object(attention, 'now', lambda: self.clock):
                    send()
                (_, line, notice), = [call[0] for call in deliver.call_args_list]
                self.assertIn(f'flow next --flow {self.flow}', line)
                self.assertTrue(notice.endswith(
                    f'Run autopilot flow watch --flow {self.flow}.'), notice)
                self.assertNotIn('flow next', notice)

    def test_a_terminal_shows_a_due_wake_up_once_and_leaves_it_to_the_chat(self):
        self.chat()
        with mock.patch.object(wakeplan.watchdogjob, 'session_start'):
            wakeplan.arm(self.flow, int(self.clock) + 60, 'usage limit')
        self.clock += 120
        self.assertTrue(self.terminal()['wake_due'])
        start = self.clock
        self.assertIsNone(self.terminal(timeout=5, keep=True)['wake_due'])
        self.assertGreaterEqual(self.clock - start, 5)  # the poll waits: no busy loop
        self.assertTrue(wakeplan.sends_left(wakeplan.read(self.flow)))  # for the watchdog
        self.assertTrue(self.terminal()['wake_due'])  # a new terminal shows it again
        self.assertTrue(self.chat()['wake_due'])
        self.assertFalse(wakeplan.sends_left(wakeplan.read(self.flow)))

    def test_a_fire_in_the_shell_of_the_user_makes_it_no_wake_target(self):
        self.chat()
        self.own_tab.return_value = None
        shell = dict(TAB, handle='%9')
        with mock.patch.object(wakecmd, 'own_tab', return_value=shell), \
                mock.patch.dict(os.environ):
            del os.environ['CLAUDE_CODE_SESSION_ID']
            for owner, tab in (('chat-1', TAB), (None, None)):
                with self.subTest(owner):
                    self.edit_flow_json(self.flow, owner=owner, tab=tab)
                    self.terminal()
                    wakecmd.check_account(self.flow)
                    info = flows.load_flow(self.flow)
                    self.assertEqual((info['owner'], info['tab']), (owner, tab))
            self.chat(chat='')  # a chat of a host with no chat id stays in charge
            wakecmd.check_account(self.flow)
            self.assertEqual(flows.load_flow(self.flow)['tab'], shell)

    def test_a_later_chat_gets_the_flow_and_its_targets(self):
        self.chat()
        self.terminal()
        self.own_tab.return_value = dict(TAB, handle='%2')
        self.chat('chat-2')
        info = flows.load_flow(self.flow)
        self.assertEqual((info['owner'], info['tab']['handle']), ('chat-2', '%2'))
        self.assertEqual(self.lease()['owner'], 'chat-2')

    def stop_hook(self):
        """What the Stop hook says to `chat-1`, or None."""
        data, out = json.dumps({'session_id': 'chat-1', 'cwd': str(self.repo),
                                'last_assistant_message': 'done'}), io.StringIO()
        with mock.patch.object(sys, 'stdin', io.StringIO(data)), \
                mock.patch.object(hooks, 'time', types.SimpleNamespace(sleep=lambda s: None)), \
                contextlib.redirect_stdout(out):
            hooks.cmd_hook(types.SimpleNamespace(event='stop'))
        return json.loads(out.getvalue())['reason'] if out.getvalue() else None

    def test_the_stop_hook_asks_for_no_line_of_the_terminal(self):
        self.addCleanup(os.chdir, os.getcwd())  # a hook changes the folder
        self.chat()
        flows.claim(self.flow, 'plan-1', 'plan')  # work is left
        common.log_decision(self.folder, kind='decision', by='auto', reason=NOT_ASKED,
                            question='Run it?', answer='yes')
        self.assertEqual(len(self.terminal()['updates']), 1)
        self.put_lease(pid=os.getpid(), proc=common.own_token(), owner=self.me)
        self.assertIsNone(self.stop_hook())  # the terminal watches: the chat can end its turn
        self.end_lease()
        self.assertIn(f'flow next --flow {self.flow}', self.stop_hook())


if __name__ == '__main__':
    unittest.main()

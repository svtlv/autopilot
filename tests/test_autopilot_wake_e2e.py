"""A quiet run of many hours, end to end in this process.

A run waits HOURS for the reset of its usage limit. The chat gets only a few returns. These tests
run `flow next`, the watchdog and the wake line of the supervisor in this process, on a clock that
they move. The watch of the chat takes the wake-up, or the watchdog sends one line at the reset.

No test types into a terminal, sends a notification, calls a model or starts a user job.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

from test_autopilot_flowwatch import Clocked  # noqa: E402
from autopilot_driver import (  # noqa: E402
    account, common, flows, flowwatch, quota, wake, wakecmd, wakeplan, watchdog)
from autopilot_driver.supervisor import attention  # noqa: E402


class QuietRun(Clocked):
    """A run that waits HOURS for the reset of its usage limit. The runner retries, the watchdog
    checks and the supervisor looks for a chat to wake."""

    HOURS = 5
    CHAT_TIMEOUT_S = 6900  # the default of `flow next`
    RETRY_S = 900  # the runner tries again this often

    def setUp(self):
        super().setUp()
        self.clock = float(int(self.clock) + 1_800_000_000)  # --at takes a real time
        self.lines, self.checks, self.retries = [], 0, 0
        self.next_check = self.next_retry = self.clock
        self.reset = int(self.clock) + self.HOURS * 3600

        def deliver(record, text, notice):
            self.lines.append((self.clock, text))
            return wake.NOTIFIED, None
        for target, name, new in (
                (flowwatch, 'POLL_S', 60), (attention, 'now', lambda: self.clock),
                # the conductor runs the session: no line says that no worker watches it
                (flowwatch, 'conducted', lambda info, d: True),
                (attention, 'deliver', deliver), (attention, 'wake_mode', lambda: 'type'),
                (wakeplan, 'deliver', deliver), (wakeplan, 'wake_mode', lambda: 'type'),
                (watchdog, 'deliver', deliver),  # no notification, also after a fault
                (wakeplan.watchdogjob, 'session_start', lambda folder: None),
                (quota, 'run_call', mock.Mock(side_effect=OSError('no model in a test')))):
            patcher = mock.patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.model_call = quota.run_call
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        self.run_dir = self.limited_run()
        self.supervisor = attention.AttentionMixin()
        self.supervisor.sdir = self.run_dir
        self.supervisor.event = lambda kind, **fields: None

    def limited_run(self):
        """A run that did a task and then hit the limit; its runner waits and retries."""
        name = '20261201-100000-run-aaaa'
        events = [{'seq': 1, 'kind': 'task-done', 't': '10:00:00', 'task': 1, 'tasks': 2},
                  {'seq': 2, 'kind': 'limit', 't': '10:00:01', 'tool': 'claude',
                   'pattern': "You've hit your limit", 'wait_s': self.RETRY_S}]
        sdir = self.make_session(self.flow, name, events=events, account=account.current())
        st = common.read_json(sdir / 'state.json')
        st['limit'] = {'tool': 'claude', 'since': self.clock, 'resets_at': self.reset,
                       'handled_by': 'ralphex', 'account': account.current()}
        common.write_json(sdir / 'state.json', st)
        return sdir

    def tick(self, seconds):
        """Time passes for every process of the flow."""
        super().tick(seconds)
        if self.clock >= self.next_retry and self.clock < self.reset:
            self.next_retry = self.clock + self.RETRY_S
            st = common.read_json(self.run_dir / 'state.json')
            self.retries += 1
            self.add_events(self.run_dir, {'seq': st['seq'] + 1, 'kind': 'limit-retry',
                                           't': '10:00:02', 'wait_s': self.RETRY_S})
        if self.clock >= self.next_check:
            self.next_check = self.clock + watchdog.CHECK_S
            self.checks += 1
            watchdog.check(self.clock)
        self.supervisor.meta = common.read_json(self.run_dir / 'session.json')
        self.supervisor.state = common.read_json(self.run_dir / 'state.json')
        self.supervisor.check_wake()

    def watch_and_arm(self):
        """The first watch of the chat reports the limit; the chat records its wake time."""
        out = self.next(self.CHAT_TIMEOUT_S)
        self.assertIsNotNone(out['wake_to_arm'], out)
        wakecmd.arm(self.flow, out['wake_to_arm']['at_iso'])
        return out

    def fire(self):
        """The wake-up fires: the limit episode answers the quota probe, so nothing calls a
        model."""
        fired = wakecmd.fire(self.flow)
        self.assertEqual((fired['fired'], fired['quota']['status'], fired['quota']['source']),
                         (True, 'free', 'limit-episode'))
        self.model_call.assert_not_called()
        self.assertGreater(self.checks, 100)
        self.assertGreaterEqual(self.retries, self.HOURS * 3600 // self.RETRY_S)

    def test_a_chat_that_watches_returns_only_a_few_times(self):
        at = self.reset + wakeplan.MARGIN_S
        returns = [(self.watch_and_arm(), self.clock)]  # (report, when it came)
        while not returns[-1][0]['wake_due'] and len(returns) < 10:
            returns.append((self.next(self.CHAT_TIMEOUT_S), self.clock))
        # the limit, a timeout of the watch each CHAT_TIMEOUT_S, then the wake-up
        self.assertEqual(len(returns), 2 + self.HOURS * 3600 // self.CHAT_TIMEOUT_S, returns)
        for out, _ in returns[1:-1]:
            self.assertTrue(out['heartbeat'], out)
        self.assertTrue(at <= returns[-1][1] < at + watchdog.CHECK_S, returns[-1][1] - at)
        for out, _ in returns:  # no session counts as lost
            self.assertEqual(out['lost'], [])
        # the watch took the wake-up, so at most one line went out, and none before its time
        self.assertLessEqual(len(self.lines), 1)
        self.assertEqual([t for t, _ in self.lines if t < at], [])
        self.fire()

    def test_a_chat_that_does_not_watch_gets_one_line_at_the_reset(self):
        at = self.reset + wakeplan.MARGIN_S
        self.watch_and_arm()  # then its turn ends, and it starts no further watch
        seq = common.read_json(self.run_dir / 'state.json')['seq']
        self.add_events(self.run_dir, {'seq': seq + 1, 'kind': 'limit', 't': '10:00:03',
                                       'tool': 'claude', 'pattern': "You've hit your limit"})
        self.tick(60)
        self.assertTrue(self.supervisor.needs_chat())  # with no wake-up it would send a line
        while self.clock < at + wakeplan.RESEND_S - watchdog.CHECK_S:
            self.tick(60)
        [(sent, text)] = self.lines
        self.assertTrue(at <= sent < at + watchdog.CHECK_S, sent - at)
        self.assertIn(f'run flow wake --flow {self.flow} --fire', text)
        self.fire()


if __name__ == '__main__':
    unittest.main()

"""The scenario of Story 10: a person takes a SIMPLE flow from its task to its pull request in a
terminal, with `flow start --watch` and `flow watch`, and with no chat.

The command runs in a thread of this process (`Terminal`), with a fake keyboard and a fake screen.
The test is the person: it reads the screen and types. The conductor, the plan session, the decision
model and the run are real processes, with the fake programs of test_autopilot_simple_scenario (a
bare remote, a fake runner, a fake gh and a fake claude). This process has the environment of those
processes, so the watcher starts the real conductor itself (`AUTOPILOT_LAUNCH_METHOD=popen`).

    terminal (a thread)  ──►  queue, lease, flow.json  ◄──  conductor, sessions (processes)
      ▲        │
      └ types ─┴─ reads ── the test

Note: both sides use the state folder only. So the terminal sees a real flow, and nothing in the
conductor knows that a terminal watches it.

A chat is a real `flow next` process with a chat id. The clock of the expiry test moves in this
process only: the conductor has the real time, so only the queue check of the watcher can take the
recommended answer.

It starts real processes and makes real repositories, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import traceback
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import temp_home  # noqa: E402,F401  (no test reads the real home folder)
from autopilot_driver import (  # noqa: E402
    cli, common, conductlaunch, conductrec, flows, flowwatch, questions, simpleexplain, termlease,
    termwatch)
import test_autopilot_simple_scenario as scenario  # noqa: E402  (its tests do not run twice)
from test_autopilot_flows import DRIVER  # noqa: E402
from test_autopilot_termwatch import Keyboard, Screen  # noqa: E402

WAIT_S = scenario.WAIT_S
POLL_S = 0.1  # the queue check of the terminal in this process: the default is 1 s
CHAT = 'chat-1'
PR = 'https://github.com/o/r/pull/11'
TRIAGE, DRAFT = termwatch.TRIAGE['question'], 'Accept the plan draft?'
IMPLEMENT, STOP = simpleexplain.QUESTION, simpleexplain.STOP


class Terminal:
    """A terminal that runs one `autopilot flow` command in a thread. Its methods are the person."""

    def __init__(self, case, *words):
        self.case, self.keyboard, self.screen = case, Keyboard(), Screen()
        self.screen.tty = True
        self.watcher = self.code = None
        self.read = 0  # the person read the screen up to here
        self.thread = threading.Thread(target=self.command, args=words, daemon=True)

    def command(self, *words):
        try:
            cli.main(['flow', *words])
        except SystemExit as end:
            self.code = end.code
        except BaseException:  # the test shows it
            self.code = traceback.format_exc()

    def text(self):
        return self.screen.getvalue()

    def sees(self, text):
        """Wait until the text is on the screen, below what the person read before."""
        end = time.monotonic() + WAIT_S
        while True:
            running = self.thread.is_alive()  # before the look at the screen: its last lines count
            at = self.text().find(text, self.read)
            if at >= 0:
                self.read = at + len(text)
                return
            if not running or time.monotonic() > end:
                self.case.fail(f'{text!r} is not on the screen (exit code {self.code}):\n'
                               f'{self.text()}\n{self.case.output() if self.case.flow else ""}')
            time.sleep(0.02)

    def asks(self, question):
        """Wait until the terminal shows this question of the flow; its record."""
        self.sees(f': {question}\n')
        return self.case.asked(question)[-1]

    def chooses(self, q, option):
        """Type the number of the option that starts with this text, and see that it counts."""
        n = next(n for n, o in enumerate(q['options'], 1) if o.startswith(option))
        self.keyboard.type(str(n))
        self.sees(f"{q['qid']} is answered: {option}")

    def ended(self):
        """Wait for the end of the command; its exit code."""
        self.thread.join(WAIT_S)
        self.case.assertFalse(self.thread.is_alive(), f'the watch did not end:\n{self.text()}')
        self.case.assertFalse(self.watcher.poller.is_alive())
        return self.code

    def close(self):
        """End what a failed test left, and let the reader thread go."""
        self.keyboard.interrupt()
        self.thread.join(WAIT_S)


class TerminalFlow(scenario.ScenarioCase):
    """The flow commands of a terminal beside the real conductor of the flow."""

    def setUp(self):
        super().setUp()
        self.launches, self.polls, self.ahead, self.current = [], [], 0, None
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        launch, poll, watcher = conductlaunch.start, flowwatch.flow_next, termwatch.Watcher

        def start(flow, by):  # the real start: the cleanup of ScenarioCase needs the pid
            self.launches.append((by, flows.load_flow(flow)['stage']))
            out = launch(flow, by)
            self.flow, self.pid = flow, out['pid']
            return out

        def counted(*args, **kw):
            self.polls.append(kw.get('owner'))
            return poll(*args, **kw)

        def made(flow):
            self.flow = flow
            self.current.watcher = watcher(flow, self.current.keyboard, self.current.screen)
            return self.current.watcher
        for patcher in (
                # the environment of the processes, and nothing of this one
                mock.patch.dict(os.environ, self.env, clear=True),
                mock.patch.object(conductlaunch, 'start', start),
                mock.patch.object(flowwatch, 'flow_next', counted),
                mock.patch.object(flowwatch, 'POLL_S', POLL_S),
                mock.patch.object(termwatch, 'Watcher', made),
                mock.patch.object(questions, 'now', lambda: common.now() + self.ahead)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def terminal(self, *words):
        self.current = Terminal(self, *words)
        self.addCleanup(self.current.close)
        self.current.thread.start()
        return self.current

    def from_a_plan(self):
        """`flow start --watch --plan`: the terminal, when it shows the first question."""
        self.write(scenario.PLAN_REL, scenario.PLAN_TEXT)
        term = self.terminal('start', '--watch', '--task', scenario.TASK, '--plan',
                             scenario.PLAN_REL)
        return term, term.asks(IMPLEMENT)

    def chat(self):
        """The environment of a chat."""
        return dict(self.env, CLAUDE_CODE_SESSION_ID=CHAT)

    def chat_next(self):
        """A `flow next` of the chat that gives what is there now."""
        return self.ap('flow', 'next', '--flow', self.flow, '--timeout', '0', '--json',
                       env=self.chat())

    def answers(self, q):
        """(who, answer) of each answer line of the question in the flow log."""
        return [(e['by'], e['answer']) for e in self.log(kind='answer', qid=q['qid'])]

    def lease(self):
        return common.read_json(common.flow_dir(self.flow) / 'watcher.json')

    def stopped_by(self, q, who):
        """The flow ended through the one answer `Stop here` to q."""
        self.assertEqual(self.ended()['conductor'], 'stopped')
        self.assertEqual((self.answers(q), self.runs()), ([(who, STOP)], ([], [])))

    def test_a_task_goes_to_its_request_also_after_an_interrupt_and_a_new_watch(self):
        reply = Path(self.tmp.name) / 'reply.txt'
        os.environ['FAKE_REPLY'] = str(reply)  # the run asks for free text: it waits for the user
        first = self.terminal('start', '--watch', '--task', scenario.TASK)
        triage = first.asks(TRIAGE)
        self.assertEqual(self.launches, [])
        first.chooses(triage, 'One story')
        first.sees('The flow starts as one story.')
        draft = first.asks(DRAFT)
        # an answer that comes before the driver checked the outcome of its model is lost: see
        # docs/backlog/20261211-autopilot-answer-before-asked-check.md
        self.wait_for(lambda: self.decisions()[-1][1:3] == ('settled', 'asked'), 'the outcome')
        first.chooses(draft, 'accept')
        first.chooses(first.asks(IMPLEMENT), scenario.WORKTREE)
        first.sees('No default: no answer is taken for you.')
        [run] = [q for q in flows.flow_questions(self.flow) if q['kind'] == 'text']
        self.assertEqual(self.lease()['owner'], termlease.owner_id())

        first.keyboard.interrupt()
        self.assertEqual(first.ended(), 0)
        self.assertTrue(first.text().endswith(
            'The watch ended. The flow goes on.\n'
            f'To watch it again, run autopilot flow watch --flow {self.flow}\n'), first.text())
        self.assertEqual((self.flow_json(self.flow)['state'], self.lease()['pid']),
                         ('active', None))
        self.assertTrue(conductrec.alive(self.record()))

        second = self.terminal('watch', '--flow', self.flow)
        second.sees(f"Question {run['qid']}: ")  # again: the new screen is empty
        second.keyboard.type(scenario.REPLY)
        second.sees(f"{run['qid']} is answered: {scenario.REPLY}")
        self.assertEqual(second.ended(), 0)
        second.sees(f'# Autopilot report: {scenario.TASK}\n')
        second.sees('**Result:** done · ')
        second.sees(f'Goal: {scenario.TASK}\n')
        second.sees(f'Pull request:\nOpened pull request {PR}')
        self.assertTrue(self.flow_json(self.flow)['reported'])
        self.assertEqual(reply.read_text(encoding='utf-8'), scenario.REPLY)
        self.assertEqual(self.launches, [('flow-kind', 'plan')])
        self.assertEqual([(q['question'], q['answer']['by'])
                          for q in flows.flow_questions(self.flow)], [
            (text, 'user') for text in (TRIAGE, DRAFT, IMPLEMENT, run['question'])])
        self.assert_published('worktree')

    def test_a_plan_file_needs_no_triage_and_an_expired_question_goes_on(self):
        self.ahead = 3000  # the clock of the terminal: the question is 50 min old when it shows
        term, q = self.from_a_plan()
        self.assertEqual(self.launches, [('flow-start', 'plan')])
        self.assertIn('Kind: simple\n', term.text())
        self.assertEqual([x['question'] for x in flows.flow_questions(self.flow)], [IMPLEMENT])
        self.assertNotIn(TRIAGE, term.text())
        self.ahead += 2760  # 46 min after `question shown`: the question is still open
        term.sees(f"Reminder: question {q['qid']} still waits for you.")
        self.assertEqual(self.asked(IMPLEMENT)[0]['state'], 'open')
        term.sees(termwatch.PROMPT)
        self.ahead += 900  # 61 min
        term.sees('\r ')  # the line of the prompt is clear again
        term.sees(f'no reply in 61 min: took "{scenario.WORKTREE}')
        self.assertEqual(term.ended(), 0)
        term.sees('## 1. Decided without you\n')
        term.sees(f'{IMPLEMENT} → {scenario.WORKTREE}')
        term.sees(PR)
        self.assertEqual([who for who, _ in self.answers(q)], ['auto'])
        self.assert_published('worktree')

    def test_a_chat_takes_the_flow_over_from_the_terminal(self):
        term, q = self.from_a_plan()
        question = self.chat_next()['question']
        self.assertEqual((question['qid'], question['replay']), (q['qid'], True))
        self.assertEqual(term.ended(), 0)
        self.assertTrue(term.text().endswith(
            f'flow {self.flow}: a chat watches it now. This watch ends, and the flow goes on.\n'
            f'To take it back, run autopilot flow watch --flow {self.flow}\n'), term.text())
        polls = len(self.polls)
        term.keyboard.type('1')  # nobody reads it
        self.choose(q, STOP)  # the answer of the chat
        self.stopped_by(q, 'user')
        self.assertEqual((len(self.polls), set(self.polls)), (polls, {termlease.owner_id()}))
        self.assertEqual(self.lease()['owner'], CHAT)

    def test_a_terminal_takes_the_flow_over_from_a_live_chat(self):
        self.given()
        q = self.question()
        self.assertEqual(self.chat_next()['question']['qid'], q['qid'])
        self.ap('question', 'shown', q['qid'])
        self.wait_for(lambda: self.chat_next()['heartbeat'], 'a chat that knows all news')
        chat = subprocess.Popen(
            [sys.executable, str(DRIVER), 'flow', 'next', '--flow', self.flow, '--timeout',
             str(WAIT_S)], cwd=self.repo, env=self.chat(), stdout=subprocess.PIPE, text=True,
            encoding='utf-8')
        self.addCleanup(chat.wait)
        self.addCleanup(chat.kill)
        self.wait_for(lambda: (self.lease() or {}).get('pid') == chat.pid, 'the watch of the chat')
        term = self.terminal('watch', '--flow', self.flow)
        term.sees('A chat watched this flow. This terminal takes the watch over.')
        self.assertEqual(term.asks(IMPLEMENT)['qid'], q['qid'])
        out, _ = chat.communicate(timeout=WAIT_S)
        self.assertEqual(out.splitlines(), [
            f'flow {self.flow}: a newer watch took over; nothing to report',
            f'flow {self.flow}: a terminal ({termlease.owner_id()}) watches it now. Stop the watch '
            f'loop here. To take the flow back, run AP flow next --flow {self.flow}'])
        term.chooses(q, STOP)
        self.assertEqual(term.ended(), 1)
        term.sees('**Result:** stopped')
        self.stopped_by(q, 'user')

    @unittest.skipIf(os.name == 'nt', 'Windows has no signal for one process')
    def test_ctrl_c_ends_the_watch_process_while_its_input_is_open(self):
        self.given()
        self.question()
        # a process that starts with SIGINT ignored (a job in the background) never gets a Ctrl+C
        before = signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            watch = subprocess.Popen(
                [sys.executable, str(DRIVER), 'flow', 'watch', '--flow', self.flow], cwd=self.repo,
                env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        finally:
            signal.signal(signal.SIGINT, before)
        limit = threading.Timer(WAIT_S, watch.kill)  # a read of its output then ends
        limit.start()
        for last in (watch.stdin.close, watch.stdout.close, watch.wait, watch.kill, limit.cancel):
            self.addCleanup(last)
        seen = ''
        for line in watch.stdout:
            seen += line
            if line.endswith(f': {IMPLEMENT}\n'):
                break
        self.wait_for(lambda: self.lease()['pid'] == watch.pid, 'the next poll of the watch')
        watch.send_signal(signal.SIGINT)
        code, seen = watch.wait(WAIT_S), seen + watch.stdout.read()
        self.assertEqual(code, 0, seen)
        self.assertTrue(seen.endswith(
            'The watch ended. The flow goes on.\n'
            f'To watch it again, run autopilot flow watch --flow {self.flow}\n'), seen)
        lease = self.lease()
        self.assertEqual((lease['pid'], lease['owner']), (None, f'terminal:{watch.pid}'))
        self.assertEqual(self.flow_json(self.flow)['state'], 'active')
        self.assertTrue(conductrec.alive(self.record()))
        self.assertEqual(self.asked()[0]['state'], 'open')

    def test_a_dead_conductor_does_not_look_alive_while_its_terminal_lives(self):
        with mock.patch.object(conductlaunch, 'argv', lambda *_: [sys.executable, '-c', '']):
            pid = conductlaunch.start(
                flows.start_flow('simple', scenario.TASK, str(self.repo))['flow'], 'user')['pid']
        end = time.monotonic() + WAIT_S
        while common.pid_alive(pid):  # this process is its parent: a zombie has a pid too
            self.assertLess(time.monotonic(), end, 'the dead conductor is a zombie')
            time.sleep(0.02)


if __name__ == '__main__':
    unittest.main()

"""Story 4: the side tasks in `flow status` and `flow next`: ids and fixed text only.

Every test has its own temporary state folder and repository (`test_autopilot_side.SideCase`), no
conductor and no router. A result file gets its age through `os.utime`; no test moves a clock.
"""
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import test_autopilot_side as base  # noqa: E402  (a module import: no test runs twice)
from autopilot_driver import common, flows, flowtext, flowwatch, questions, side, waiting  # noqa: E402
from autopilot_driver.timing import NOT_ASKED  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402

BRIEF_MARK = 'ZEBRA-QUARTZ-BRIEF'
RESULT_MARK = 'WALRUS-LANTERN-RESULT'


class ViewCase(base.SideCase):
    """A flow with a stable chat that calls `flow next`."""

    def setUp(self):
        super().setUp()
        default_policy(self)
        env = mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'chat-1'})
        env.start()
        self.addCleanup(env.stop)

    def next(self, timeout=0):
        return flowwatch.flow_next(self.flow, timeout)

    def lines(self, out):
        return flowtext.flow_text(out).splitlines()

    def side_lines(self, out):
        return [line for line in self.lines(out) if line.startswith('SIDE ')]

    def run_task(self, brief=f'Find the {BRIEF_MARK} error.\n'):
        sid = self.start(brief)['id']
        return sid

    def end_task(self, sid, text=f'The {RESULT_MARK} step fails.\n'):
        self.result(sid, text)


class Status(ViewCase):
    def test_status_lists_each_task_by_id_with_route_and_state_and_no_text(self):
        first, second = self.run_task(), self.run_task()
        self.end_task(second)
        out = waiting.status_view(self.flow)
        self.assertEqual([t['id'] for t in out['side']], [first, second])
        self.assertEqual([t['state'] for t in out['side']], ['running', 'ended'])
        self.assertEqual(out['side'][0]['route']['host'], 'claude')
        self.assertNotIn(BRIEF_MARK, repr(out))
        self.assertNotIn(RESULT_MARK, repr(out))

    def test_a_flow_with_no_task_has_an_empty_list(self):
        self.assertEqual(waiting.status_view(self.flow)['side'], [])


class SeenState(ViewCase):
    def test_seen_state_sees_a_settled_result_and_writes_nothing(self):
        sid = self.run_task()
        task = side.tasks_of(self.flow)[sid]
        self.assertEqual(side.seen_state(self.flow, task), 'running')
        self.end_task(sid)
        before = self.record_text()
        self.assertEqual(side.seen_state(self.flow, task), 'ended')
        self.assertEqual(self.record_text(), before)
        self.assertEqual(self.state_of(sid), 'running')

    def test_a_file_that_changed_a_moment_ago_is_not_settled(self):
        sid = self.run_task()
        self.result(sid, age=0)
        self.assertEqual(side.seen_state(self.flow, side.tasks_of(self.flow)[sid]), 'running')


class Lines(ViewCase):
    def test_the_start_line_comes_once_with_a_report_and_ends_no_wait(self):
        sid = self.run_task()
        began = time.monotonic()
        out = self.next(timeout=0)
        self.assertEqual(out['side'], [{'id': sid, 'state': 'running'}])
        self.assertEqual(self.side_lines(out), [f'SIDE {sid} started · the watch goes on'])
        self.assertFalse(out['heartbeat'])
        self.assertLess(time.monotonic() - began, 5)
        again = self.next(timeout=0)
        self.assertEqual(again['side'], [])
        self.assertTrue(again['heartbeat'])

    def test_a_start_alone_ends_no_wait(self):
        self.run_task()
        self.next(timeout=0)  # the cursor is now at this chat
        self.run_task()
        watch = flowwatch.FlowWatch(self.flow, {'owner': 'chat-1'})
        self.assertEqual(watch.check(False), {})

    def test_the_end_line_comes_once_and_ends_the_wait_at_once(self):
        sid = self.run_task()
        self.next(timeout=0)
        self.end_task(sid)
        began = time.monotonic()
        out = self.next(timeout=60)
        self.assertLess(time.monotonic() - began, 30)
        self.assertEqual(out['side'], [{'id': sid, 'state': 'ended'}])
        self.assertEqual(self.state_of(sid), 'ended')
        ap, flow = 'AP', self.flow
        self.assertEqual(self.side_lines(out), [
            f'SIDE {sid} ended · its result waits: run {ap} side show --flow {flow} --id {sid}, '
            f'tell the user, then run {ap} side done --flow {flow} --id {sid}'])
        self.assertEqual(self.next(timeout=0)['side'], [])

    def test_a_task_that_ended_before_its_start_line_gives_the_end_line_only(self):
        sid = self.run_task()
        self.end_task(sid)
        out = self.next(timeout=60)
        self.assertEqual(out['side'], [{'id': sid, 'state': 'ended'}])

    def test_the_lines_hold_no_text_of_the_brief_or_the_result(self):
        sid = self.run_task()
        self.end_task(sid)
        out = self.next(timeout=60)
        text = flowtext.flow_text(out)
        self.assertNotIn(BRIEF_MARK, text)
        self.assertNotIn(RESULT_MARK, text)
        self.assertNotIn(RESULT_MARK, (self.folder / 'seen.json').read_text(encoding='utf-8'))

    def test_an_open_question_and_an_ended_task_are_in_one_report_question_last(self):
        sid = self.run_task()
        self.end_task(sid)
        qid = questions.add(self.flow, 'plan-1', 'Which store?', 'fewer services', 'choice',
                            options=['SQLite', 'Files'], recommend=1)['qid']
        out = self.next(timeout=60)
        self.assertEqual(out['question']['qid'], qid)
        lines = self.lines(out)
        self.assertEqual(out['side'], [{'id': sid, 'state': 'ended'}])
        self.assertTrue(any(line.startswith(f'SIDE {sid} ended') for line in lines))
        self.assertEqual(lines[-1], '----- end of text -----')
        self.assertLess(lines.index(next(x for x in lines if x.startswith('SIDE '))),
                        lines.index(next(x for x in lines if x.startswith('QUESTION '))))

    def test_a_routine_update_line_and_an_ended_task_are_in_one_report(self):
        sid = self.run_task()
        self.end_task(sid)
        common.log_decision(self.folder, by='auto', reason=NOT_ASKED, text='pick cache')
        out = self.next(timeout=60)
        self.assertEqual(len(out['updates']), 1)
        self.assertEqual(out['side'], [{'id': sid, 'state': 'ended'}])

    def test_a_new_chat_gets_the_line_of_each_running_and_ended_task_again(self):
        running, ended, closed = self.run_task(), self.run_task(), self.run_task()
        self.end_task(ended)
        self.end_task(closed)
        self.next(timeout=60)
        side.done(self.flow, closed)
        with mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'chat-2'}):
            out = flowwatch.flow_next(self.flow, 0)
        self.assertEqual(out['side'], [{'id': running, 'state': 'running'},
                                       {'id': ended, 'state': 'ended'}])

    def test_a_done_task_gives_no_line(self):
        sid = self.run_task()
        self.end_task(sid)
        side.done(self.flow, sid)
        self.assertEqual(self.next(timeout=0)['side'], [])

    def test_a_done_flow_reports_no_side_line(self):
        self.run_task()
        self.set_flow(state='done')
        out = self.next(timeout=0)
        self.assertEqual(out['state'], 'done')
        self.assertEqual(out['side'], [])
        self.assertEqual(self.side_lines(out), [])


if __name__ == '__main__':
    unittest.main()

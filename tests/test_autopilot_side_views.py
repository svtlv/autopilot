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
import test_autopilot_side_route as route_base  # noqa: E402  (a module import: the fake agrouter)
from autopilot_driver import (  # noqa: E402
    common, flows, flowtext, flowwatch, questions, recover, recovertext, report, side, waiting)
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


class Report(route_base.RouteCase):
    """The side tasks in `report_data`: fixed text only."""

    def data(self):
        return report.report_data(self.flow)

    def test_the_report_shows_the_route_in_subagents_and_the_row_in_side(self):
        sid = self.start(f'Find the {BRIEF_MARK} error.\n')['id']
        self.result(sid, f'The {RESULT_MARK} step fails.\n')
        out = self.data()
        [route] = [r for r in out['subagents'] if r['role'] == f'side-{sid}']
        self.assertEqual((route['type'], route['host'], route['source']),
                         ('side', 'claude', 'agrouter'))
        [row] = out['side']
        self.assertEqual((row['id'], row['route']['source']), (sid, 'agrouter'))
        self.assertEqual(row['work']['kind'], 'none')
        self.assertNotIn('warning', row)
        text = repr(out)
        self.assertNotIn(BRIEF_MARK, text)
        self.assertNotIn(RESULT_MARK, text)

    def test_a_task_with_a_changed_checkout_has_the_warning_line(self):
        sid = self.start()['id']
        self.result(sid)
        (self.repo / 'new.txt').write_text('a file of the subagent\n', encoding='utf-8')
        side.done(self.flow, sid)
        [row] = self.data()['side']
        self.assertTrue(row['checkout_changed'])
        self.assertEqual(row['warning'], side.CHECKOUT_WARNING)

    def test_a_flow_with_no_task_and_a_report_with_no_flow_have_no_row(self):
        self.assertEqual(self.data()['side'], [])
        self.assertEqual(report.side_rows(None), [])
        self.assertEqual(report.side_rows('flow-20260101-000000-0000'), [])

    def test_the_reason_of_a_side_route_is_fixed_also_after_a_failed_call(self):
        self.answers.append((7, f'stderr {route_base.MARKER}'))
        self.start()
        self.start()
        routes = [r for r in self.data()['subagents'] if r['type'] == 'side']
        self.assertEqual([r['reason'] for r in routes], ['host default', 'routed by agrouter'])
        self.assertNotIn(route_base.MARKER, repr(self.data()))

    def test_a_kept_worktree_and_a_dir_task_show_their_kind_and_path(self):
        free = self.tmp / 'free'
        free.mkdir()
        tree = self.start(worktree=True)
        folder = self.start(dir_=str(free))
        rows = {r['id']: r for r in self.data()['side']}
        self.assertEqual(rows[tree['id']]['work']['kind'], 'worktree')
        self.assertEqual(rows[tree['id']]['work']['path'], tree['work']['path'])
        self.assertEqual(rows[folder['id']]['work']['kind'], 'dir')
        self.assertEqual(rows[folder['id']]['work']['path'], str(free))


class Recovery(ViewCase):
    """The items of `flow recover` for side tasks: fixed text and ids, and no write."""

    def items(self):
        return recover.plan(self.flow)['items']

    def side_items(self):
        return [i for i in self.items() if i['action'] in ('side', 'blocked')]

    def age(self, sid, seconds):
        """Make the newest sign of life of a task `seconds` old: its start and its files."""
        then = time.time() - seconds
        side.update_task(self.flow, sid, started=then)
        for path in side.task_dir(self.flow, sid).iterdir():
            os.utime(path, (then, then))

    def test_an_ended_task_gives_one_side_item_with_the_show_command(self):
        sid = self.run_task()
        self.end_task(sid)
        side.refresh(self.flow)
        [item] = self.side_items()
        self.assertEqual(item['action'], 'side')
        self.assertEqual(item['command'], f'AP side show --flow {self.flow} --id {sid}')
        self.assertIn(f'AP side done --flow {self.flow} --id {sid}', item['why'])
        self.assertIn(f'side task {sid} has a result that no chat relayed', item['why'])

    def test_a_running_task_with_a_settled_result_gives_that_item_and_writes_nothing(self):
        sid = self.run_task()
        self.end_task(sid)
        before = self.record_text()
        [item] = self.side_items()
        self.assertEqual(item['action'], 'side')
        self.assertEqual(self.record_text(), before)
        self.assertEqual(self.state_of(sid), 'running')

    def test_a_running_task_past_the_limit_gives_one_blocked_item(self):
        sid = self.run_task()
        self.age(sid, side.STALE_S + 600)
        [item] = self.side_items()
        self.assertEqual((item['action'], item['command']), ('blocked', None))
        self.assertEqual(item['why'], f'side task {sid} is running with no sign of life for '
                                      f'{(side.STALE_S + 600) // 60} min')
        self.assertIn(f'AP side done --flow {self.flow} --id {sid} --result-file FILE',
                      item['user_step'])
        [item] = recovertext.repaired_plan(self.flow)['items']  # the chat asks its host: no question
        self.assertEqual((item['side'], flows.flow_questions(self.flow)), (sid, []))

    def test_a_young_running_task_gives_no_item(self):
        sid = self.run_task()
        self.age(sid, side.STALE_S - 600)
        self.assertEqual(self.side_items(), [])

    def test_a_done_a_starting_and_a_stopped_task_give_no_item(self):
        done, stopped = self.run_task(), self.run_task()
        self.end_task(done)
        side.done(self.flow, done)
        side.update_task(self.flow, stopped, state='stopped')
        self.assertEqual(self.side_items(), [])

    def test_a_stopped_flow_gives_no_item(self):
        sid = self.run_task()
        self.end_task(sid)
        self.set_flow(state='stopped')
        self.assertEqual(self.items(), [])

    def test_two_tasks_give_two_items_in_the_order_of_the_ids(self):
        first, second = self.run_task(), self.run_task()
        self.end_task(first)
        self.age(second, side.STALE_S + 600)
        found = self.side_items()
        self.assertEqual([i['action'] for i in found], ['side', 'blocked'])
        self.assertIn(first, found[0]['why'])
        self.assertIn(second, found[1]['why'])

    def test_no_item_and_no_text_of_the_plan_holds_a_brief_or_a_result(self):
        first, second = self.run_task(), self.run_task()
        self.end_task(first)
        self.age(second, side.STALE_S + 600)
        text = repr(self.items()) + recovertext.recover_text(recover.plan(self.flow))
        self.assertIn(f'side task {first} has a result', text)
        self.assertIn(f'side task {second} is running', text)
        self.assertNotIn(BRIEF_MARK, text)
        self.assertNotIn(RESULT_MARK, text)

    def test_recover_text_prints_the_side_action_with_its_run_here_line(self):
        sid = self.run_task()
        self.end_task(sid)
        text = recovertext.recover_text(recover.plan(self.flow))
        self.assertIn(f'SIDE ({recover.plan(self.flow)["stage"]}): side task {sid} has a result',
                      text)
        self.assertIn(f'run here: AP side show --flow {self.flow} --id {sid}', text)


if __name__ == '__main__':
    unittest.main()

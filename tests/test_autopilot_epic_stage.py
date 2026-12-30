"""epicstage: the news lines of the epic gate and the four places that read them (Story 14, Part B):
`flow next`, `flow status`, `flow recover` and the report of a terminal.

The gate itself (which line it writes, and when) is in `Stages` of test_autopilot_conductor_epic.
Here each line is written by hand, so each reader is tested alone. No conductor, no model and no
network start.
"""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductlaunch, conductrec, epicstage, flowcmd, flows, flowtext, flowwatch, recover,
    recovertext, termreport)
from test_autopilot_flowwatch import Clocked  # noqa: E402
from test_autopilot_recover import Recover  # noqa: E402
from test_autopilot_termwatch import EPIC, PR  # noqa: E402

FINAL, BASE, CONFLICT, CHECKS, READY, WAITING = (
    epicstage.FINAL, epicstage.BASE, epicstage.CONFLICT, epicstage.CHECKS, epicstage.READY,
    epicstage.WAITING)
REQUEST = 'https://github.com/o/r/pull/9'


def keys(flow):
    """The ids of the news lines of the flow, in order."""
    return [d['epic_stage'] for d in epicstage.entries(flow)]


class Write(Clocked):
    """`epicstage.write`: one line for each change, never a repeat."""

    def test_a_line_that_repeats_the_last_one_is_not_written_again(self):
        self.assertTrue(epicstage.write(self.flow, WAITING, 'checks run'))
        self.assertFalse(epicstage.write(self.flow, WAITING, 'a merge state that is unknown'))
        self.assertEqual(keys(self.flow), [WAITING])
        self.assertTrue(epicstage.write(self.flow, READY, f'{REQUEST}: passed'))
        self.assertTrue(epicstage.write(self.flow, WAITING, 'the base moved'))  # new news again
        self.assertEqual(keys(self.flow), [WAITING, READY, WAITING])

    def test_a_ref_makes_a_new_line_and_the_same_ref_does_not(self):
        epicstage.write(self.flow, BASE, 'epic/x: a1', ref='a1')
        self.assertFalse(epicstage.write(self.flow, BASE, 'epic/x: a1', ref='a1'))
        epicstage.write(self.flow, BASE, 'epic/x: b2', ref='b2')
        self.assertEqual([d['epic_ref'] for d in epicstage.entries(self.flow)], ['a1', 'b2'])

    def test_the_start_line_is_written_once_for_the_flow(self):
        self.assertTrue(epicstage.write(self.flow, FINAL, 'the epic branch', ever=True))
        epicstage.write(self.flow, WAITING, 'checks run')
        epicstage.write(self.flow, READY, f'{REQUEST}: passed')
        self.assertFalse(epicstage.write(self.flow, FINAL, 'the epic branch', ever=True))
        self.assertEqual(keys(self.flow), [FINAL, WAITING, READY])
        # a line with the same id and another ref is another line (only the user can act)
        self.assertTrue(epicstage.write(self.flow, FINAL, 'closed', ref=epicstage.USER))

    def test_a_line_is_a_note_with_fixed_text_the_key_and_no_other_kind_counts(self):
        epicstage.write(self.flow, READY, f'{REQUEST}: passed')
        common.log_decision(common.flow_dir(self.flow), kind='note', by='autopilot',
                            text='another note', reason='x')
        common.log_decision(common.flow_dir(self.flow), kind='answer', by='user',
                            epic_stage=READY)  # not a note: it is no news line
        [entry] = epicstage.entries(self.flow)
        self.assertEqual((entry['kind'], entry['by'], entry['text'], entry['epic_stage']),
                         ('note', 'autopilot', 'the final pull request is ready to merge', READY))
        self.assertNotIn('epic_ref', entry)

    def test_the_view_and_the_place_name_the_last_line_and_a_done_flow_has_no_place(self):
        self.assertEqual((epicstage.view(None), epicstage.place(self.flow)), (None, None))
        epicstage.write(self.flow, WAITING, f'{REQUEST}: checks-running')
        place = 'final checks of the epic: waiting for the host (https://github.com/o/r/pull/9: '
        self.assertEqual(epicstage.place(self.flow), place + 'checks-running)')
        shown = epicstage.view(epicstage.last(epicstage.entries(self.flow)))
        self.assertEqual((shown['stage'], shown['news'], shown['ready']),
                         ('final checks', 'waiting for the host', False))
        epicstage.write(self.flow, READY, 'no check')
        self.assertTrue(epicstage.view(epicstage.last(epicstage.entries(self.flow)))['ready'])
        self.assertIsNone(epicstage.place(self.flow, {'state': 'done'}))

    def test_the_last_line_is_found_in_any_list_of_log_entries(self):
        entries = [{'kind': 'note', 'text': 'x'}, {'kind': 'note', 'epic_stage': WAITING},
                   {'kind': 'note', 'epic_stage': 'unknown'}, {'kind': 'answer', 'epic_stage': READY}]
        self.assertEqual(epicstage.last(entries), entries[1])
        self.assertIsNone(epicstage.last([]) or epicstage.last(None))

    def test_a_long_reason_is_cut_and_the_line_has_one_row(self):
        entry = {'epic_stage': WAITING, 'reason': 'a\nb ' + 'x' * 500}
        text = epicstage.line(entry)
        self.assertTrue(text.startswith('◆ waiting for the host: a b x'))
        self.assertEqual('\n' in text, False)
        self.assertLessEqual(len(text), len('◆ waiting for the host: ') + epicstage.REASON_LIMIT)


class FlowNext(Clocked):
    """`flow next`: one update line for each new line, once."""

    def lines(self, out):
        return [u for u in out['updates'] if u.startswith(epicstage.MARK)]

    def test_each_line_comes_once_in_order_and_the_cursor_counts_them(self):
        epicstage.write(self.flow, FINAL, 'the epic branch epic/x and its request', ever=True)
        epicstage.write(self.flow, BASE, 'epic/x: abc123', ref='abc123')
        out = self.next()
        self.assertEqual(self.lines(out), [
            '◆ final checks: the epic branch epic/x and its request',
            '◆ base merged into the epic branch: epic/x: abc123'])
        self.assertFalse(out['heartbeat'])
        folder = common.flow_dir(self.flow)
        self.assertEqual(common.read_json(folder / 'seen.json')['epic_stages'], 2)
        self.assertEqual(self.lines(self.next()), [])  # the same lines are not news again
        epicstage.write(self.flow, READY, f'{REQUEST}: passed')
        self.assertEqual(self.lines(self.next()), [f'◆ ready to merge: {REQUEST}: passed'])

    def test_the_lines_stand_in_the_update_block_of_the_text(self):
        epicstage.write(self.flow, WAITING, f'{REQUEST}: checks-running')
        out = self.next()
        shown, check = flowtext.progress_lines(out)
        self.assertIn(f'◆ waiting for the host: {REQUEST}: checks-running', shown)
        self.assertIn(f'◆ waiting for the host: {REQUEST}: checks-running', check)
        self.assertIn('◆ waiting for the host', flowwatch.flow_text(out))

    def test_a_done_flow_still_reports_its_last_line_once(self):
        epicstage.write(self.flow, READY, f'{REQUEST}: passed')
        with flows.edit_flow(self.flow) as info:
            info['state'] = flows.DONE
        out = self.next()
        self.assertEqual(self.lines(out), [f'◆ ready to merge: {REQUEST}: passed'])
        self.assertTrue(flowwatch.flow_text(out).endswith(flowtext.FLOW_DONE))
        self.assertEqual(self.lines(self.next()), [])


class FlowStatus(Clocked):
    """`flow status` names the stage `final checks` and its reason."""

    def status(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            flowcmd.cmd_flow_status(types.SimpleNamespace(flow=self.flow))
        return json.loads(out.getvalue())

    def test_the_stage_is_null_before_the_gate_and_follows_the_last_line_after_it(self):
        self.assertIsNone(self.status()['epic_stage'])
        epicstage.write(self.flow, WAITING, f'{REQUEST}: checks-running')
        shown = self.status()['epic_stage']
        self.assertEqual((shown['stage'], shown['news'], shown['ready']),
                         ('final checks', 'waiting for the host', False))
        self.assertEqual(shown['reason'], f'{REQUEST}: checks-running')
        self.assertTrue(shown['since'])
        epicstage.write(self.flow, READY, f'{REQUEST}: passed')
        shown = self.status()['epic_stage']
        self.assertEqual((shown['news'], shown['ready']), ('ready to merge', True))


class Conducted(Recover):
    """`flow recover` names the stage and gives the same restart item."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(
            conductlaunch, 'start', side_effect=AssertionError('flow recover starts nothing'))
        self.start = patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_lost_conductor_in_the_gate_gives_the_same_item_and_names_the_stage(self):
        flow = self.epic()
        conductrec.update(flow, state='running', pid=self.dead, token='old', stage='stories')
        before = self.one(flow)
        self.assertNotIn('final checks', before['why'])  # no gate yet: the text is as before
        epicstage.write(flow, WAITING, f'{REQUEST}: checks-running')
        item = self.one(flow)
        self.check(item, action='continue', step=None, command=f'AP flow conduct --flow {flow}')
        self.assertEqual(item['command'], before['command'])
        self.assertTrue(item['why'].startswith(before['why']))
        self.assertIn('final checks of the epic: waiting for the host', item['why'])
        text = recovertext.recover_text(recover.plan(flow))
        self.assertIn('final checks of the epic: waiting for the host', text)
        self.assertIn(f'run here: AP flow conduct --flow {flow}', text)
        self.start.assert_not_called()  # no chat worker, and no start

    def test_a_live_conductor_gives_no_item_and_its_text_names_the_stage(self):
        flow = self.epic()
        conductrec.update(flow, state='running', pid=os.getpid(), token=common.own_token())
        epicstage.write(flow, FINAL, 'only the user can act', ref=epicstage.USER)
        why = self.none(flow)
        self.assertIn('its conductor runs it', why)
        self.assertIn('final checks of the epic: final checks (only the user can act)', why)

    def test_a_done_flow_has_nothing_to_recover_and_no_stage_text(self):
        flow = self.epic()
        epicstage.write(flow, READY, f'{REQUEST}: passed')
        with flows.edit_flow(flow) as info:
            info['state'] = flows.DONE
        self.assertEqual(self.none(flow), 'it is done')


class TerminalReport(unittest.TestCase):
    """The **Pull request** line of the report of a terminal."""
    maxDiff = None

    def render(self, *lines):
        data = copy.deepcopy(EPIC)
        data['decisions'] = [
            {'t': f'2026-12-01 10:0{n}', 'session': None, 'kind': 'note', 'by': 'autopilot',
             'text': epicstage.text(key), 'reason': reason, 'epic_stage': key}
            for n, (key, reason) in enumerate(lines)]
        data['pull_request'] = None  # the draft line is a test of `test_autopilot_termwatch`
        text = termreport.render(data, {'task': 'add users', 'state': 'active'})
        [line] = [x for x in text.splitlines() if x.startswith('**Pull request:** ')]
        return line[len('**Pull request:** '):]

    def test_a_ready_epic_says_so(self):
        self.assertEqual(self.render((FINAL, 'epic/users'), (READY, f'{PR}9: passed')),
                         f'{PR}9 into master · ready to merge')

    def test_an_epic_that_waits_or_needs_the_user_gives_the_reason(self):
        self.assertEqual(self.render((WAITING, f'{PR}9: checks-running')),
                         f'{PR}9 into master · not ready: waiting for the host · '
                         f'{PR}9: checks-running')
        self.assertEqual(
            self.render((FINAL, f'{PR}9: closed')),
            f'{PR}9 into master · not ready: final checks · {PR}9: closed')

    def test_the_last_line_counts_and_an_epic_with_no_line_has_the_old_text(self):
        self.assertEqual(self.render((READY, 'x'), (WAITING, 'the base moved again')),
                         f'{PR}9 into master · not ready: waiting for the host · the base moved again')
        self.assertEqual(self.render(), f'{PR}9 into master')

    def test_the_reason_is_safe_in_a_terminal(self):
        line = self.render((WAITING, 'a\x1b[31m red\x07'))[0]
        self.assertNotIn('\x1b', line)
        self.assertNotIn('\x07', line)


if __name__ == '__main__':
    unittest.main()

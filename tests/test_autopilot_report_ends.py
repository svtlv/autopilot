"""The report model at each end of a flow (`reportmodel`), with the real conductor passes in this process.

The model is the fake of `autopilot_reportmodel`: no process starts for it. The input is the real one
(`reportinput`), so each commit comes from Git.

    Epic       the epic gate, a merged final request and `Finish with no pull request`
    GivenUp    an epic step that nobody can go on with, and new work after an end
    Simple     a SIMPLE flow: a published run, a run with no commit and a failed run
    EndPass    a lost conductor: no model starts, and one that the conductor left ends

The cases are the ones of test_autopilot_conductor_epic, test_autopilot_flow_end,
test_autopilot_conductor_simple and test_autopilot_end_pass: a real Git repository, a bare remote and a
fake `gh`. So this file is in INTEGRATION of scripts/run_tests.py.
"""
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (no state mirror and no watchdog in tests)
from autopilot_driver import (  # noqa: E402
    common, conductasks, conductepic, conductgiveup, conductprompt, endpass, flowdone, flowend, flows,
    prhost, questions, reportmodel)
from autopilot_epicgit import git  # noqa: E402
from autopilot_reportmodel import ANSWER, Model  # noqa: E402
import test_autopilot_conductor_epic as epic_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor_simple as simple_tests  # noqa: E402  (no test runs twice)
import test_autopilot_end_pass as pass_tests  # noqa: E402  (no test runs twice)
import test_autopilot_flow_end as end_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_end import run_check  # noqa: E402


class Ends(Model):
    """What the passes do until the model starts, and after it."""

    def until_model(self, limit=5):
        """Passes until the model starts; the flow is open then."""
        for _ in range(limit):
            if self.launches:
                break
            self.checks_of_now()
            self.assertIsNone(self.step())
        self.assertEqual((len(self.launches), self.explanation()['state']), (1, 'running'))
        self.assertEqual(self.left(), {'input'})
        self.assert_waits()

    def checks_of_now(self):
        """The checks of the head pass."""

    def assert_waits(self):
        """The flow waits for the model, and no pass starts a second one."""
        for _ in range(2):
            self.assertIsNone(self.step())
        self.assertEqual((flows.load_flow(self.flow)['state'], len(self.launches)), ('active', 1))

    def until_done(self, limit=8):
        """Passes to the end of the flow; its result."""
        for _ in range(limit):
            self.checks_of_now()
            if self.step() is not None:
                info = flows.load_flow(self.flow)
                self.assertEqual((info['state'], info['ends']), ('done', self.explanation()['end']))
                return info['result']
        raise AssertionError('the flow does not end')

    def assert_saved(self):
        self.assertEqual((self.explanation()['state'], self.left(), self.text(), len(self.launches)),
                         ('saved', {'text'}, ANSWER + '\n', 1))


class Epic(Ends, epic_tests.ProofCase):
    """Each story is merged into the pushed epic branch."""

    def setUp(self):
        super().setUp()
        self.fake_model()

    def checks_of_now(self):
        self.head_checks(run_check('SUCCESS'))

    def test_the_model_runs_before_the_last_look_and_the_look_sees_a_later_change(self):
        self.until_model()
        rec = self.explanation()
        self.assertEqual((rec['commit'], self.notes(conductepic.READY)), (self.git.head(), []))
        self.assertIn('Story 1: ', (common.flow_dir(self.flow) / reportmodel.INPUT).read_text(
            encoding='utf-8'))
        self.git.move_base({'base.txt': 'x\n'})  # while the model writes
        self.model_ends()
        self.assertEqual(self.until_done(), flowdone.COMPLETE)
        self.assert_saved()
        self.assertEqual((self.merge_commits(), len(self.notes(conductepic.READY))), (1, 1))
        found = self.explanation()
        self.assertEqual((found['commit'], [row['sha'] for row in found['corrections']]),
                         (rec['commit'], [self.git.head()]))

    def test_the_next_pass_stops_a_lost_model_also_when_the_gate_sees_a_change(self):
        self.until_model()
        self.model_lost()
        self.git.move_base({'base.txt': 'x\n'})
        with mock.patch.object(conductepic, 'epic', return_value=None) as gate:  # it stays busy
            self.assertIsNone(self.step())
        gate.assert_called_once()
        self.assertEqual(self.stops, self.launches)
        self.assert_none('lost')
        self.assertEqual(self.until_done(), flowdone.COMPLETE)  # a failure holds no end
        self.assert_none('lost')
        self.assertEqual(len(self.launches), 1)

    def test_a_live_session_holds_the_model_and_the_end(self):
        with mock.patch.object(reportmodel, 'others', return_value=['a-run']):
            for _ in range(4):
                self.checks_of_now()
                self.assertIsNone(self.step())
            self.assertEqual((flows.load_flow(self.flow)['state'], self.launches), ('active', []))
            self.assertEqual(len(self.notes(flowend.CLOSE_WAITS)), 1)
        self.until_model()  # the session ended
        self.model_ends()
        self.assertEqual(self.until_done(), flowdone.COMPLETE)
        self.assert_saved()

    def test_a_merged_request_gets_a_model(self):
        with mock.patch.object(reportmodel, 'step', return_value=False):
            self.merge_on_host()
        self.head_checks(run_check('SUCCESS'), state='MERGED')
        self.assertIsNone(self.step())
        self.assertEqual(len(self.launches), 1)
        self.assert_waits()
        self.model_ends()
        self.is_done(self.step())
        self.assert_saved()

    def test_finish_with_no_pull_request_gets_a_model(self):
        with mock.patch.object(prhost, 'pr_tool', return_value=('github', 'log in to gh')):
            self.go(2)
            [q] = self.open_questions()
            self.answer(q, conductasks.FINISH)
            self.until_model()
            self.model_ends()
            self.assertEqual(self.until_done(), flowdone.INCOMPLETE)
        self.assert_saved()
        self.assertEqual(self.requests.creates, [])


class GivenUp(Ends, end_tests.EndCase):
    """Two stories are merged, and story 3 is blocked."""

    def setUp(self):
        super().setUp()
        self.fake_model()

    def give_up(self):
        conductgiveup.give_up(self.conductor, epic_tests.EPIC, 'the question has no answer', 'q1')

    def test_the_request_opens_before_the_model_and_the_flow_ends_after_it(self):
        self.give_up()
        with mock.patch.object(end_tests.flowend, 'last_writes',
                               side_effect=end_tests.flowend.last_writes) as writes:
            self.until_model()
            self.assertEqual((self.requests.creates, writes.call_count), ([True], 1))  # one time
            self.model_ends()
            self.assertEqual(self.until_done(), flowdone.INCOMPLETE)
        self.assert_saved()
        self.assertEqual(self.requests.creates, [True])

    def test_no_merged_story_gets_no_model(self):
        with flows.edit_flow(self.flow) as info:
            for sid in ('1', '2'):
                info['steps'][sid].update(state='failed')
        self.give_up()
        self.assertEqual(self.until_done(), flowdone.INCOMPLETE)
        self.assertEqual(self.launches, [])
        self.assert_none('no-changes')

    def test_a_stop_answer_stops_the_model_with_the_flow(self):
        qid = conductprompt.driver_question(
            self.flow, 'Stop the flow, or try again?', [end_tests.STOP_FLOW, 'Try again'], 'why',
            why='start')
        self.give_up()
        self.until_model()
        self.writes()
        questions.answer(qid, choice=1)
        self.step()
        self.assertEqual(flows.load_flow(self.flow)['state'], 'stopped')
        self.assert_none('stopped')

    def test_a_queued_story_removes_the_text_and_the_next_end_has_its_own_model(self):
        self.head_checks(run_check('SUCCESS'))
        self.until_model()
        self.model_ends()
        self.assertEqual(self.until_done(), flowdone.INCOMPLETE)
        self.assert_saved()
        self.requeue()
        self.assertEqual((self.explanation()['state'], self.left()), ('dropped', {'text'}))
        reportmodel.watch(self.flow)  # as the first pass of the conductor does
        self.assertEqual((self.explanation(), self.left()), ({}, set()))
        self.merge_story_3()
        self.launches.clear()
        self.until_model()
        self.assertEqual(self.explanation()['end'], 2)
        self.model_ends()
        self.assertEqual(self.until_done(), flowdone.COMPLETE)
        self.assert_saved()

    def checks_of_now(self):
        self.head_checks(run_check('SUCCESS'))


class Simple(Ends, simple_tests.FailedCase):
    """A flow with one run and the real publish."""

    def setUp(self):
        super().setUp()
        self.fake_model()

    def test_a_published_run_gets_a_model(self):
        self.run_session('done')
        self.until_model()
        self.assertEqual(self.explanation()['commit'], git(self.repo, 'rev-parse', self.BRANCH))
        self.assertEqual(len(self.creates()), 1)
        self.model_ends()
        self.assertEqual(self.until_done(), flowdone.COMPLETE)
        self.assert_saved()

    def test_a_publish_by_hand_while_the_model_runs_stops_it(self):
        self.run_session('done')
        self.until_model()
        self.model_lost()  # no supervisor deletes its files
        with flows.edit_flow(self.flow) as info:  # as `AP publish` of the user ends the flow
            info.update(state=flows.DONE, done_at=common.now(), ends=1)
        self.step()
        self.assert_none('stopped')
        self.assertEqual(self.stops, self.launches)

    def test_a_run_with_no_commit_gets_no_model(self):
        self.run_session('done', choice='off', commit=False)
        self.assertEqual(self.until_done(), flowdone.COMPLETE)
        self.assertEqual(self.launches, [])
        self.assert_none('no-changes')

    def test_a_failed_run_with_commits_gets_a_model(self):
        self.run_session()
        self.fails_again()
        self.until_model()
        self.assertEqual(len(self.creates()), 1)  # the draft is there while the model writes
        self.model_ends('failed', error='exit code 3')
        self.assertEqual(self.until_done(), flowdone.INCOMPLETE)
        self.assert_none('exit')


class EndPass(pass_tests.Lost, Ends, end_tests.EndCase):
    """The conductor died while its report model ran."""

    def setUp(self):
        super().setUp()
        self.fake_model()

    def left_by_the_conductor(self):
        self.assertFalse(reportmodel.step(self.flow))
        self.assertEqual(len(self.launches), 1)

    def test_the_process_of_the_end_pass_stops_the_model(self):
        self.left_by_the_conductor()
        self.model_lost()  # also with no supervisor
        self.lose()
        self.give_up()
        self.assert_over()
        self.assertEqual((self.stops[0], len(self.launches)), (self.launches[0], 1))
        self.assert_none('stopped')

    def test_the_last_end_waits_for_the_model_and_deletes_the_answer(self):
        self.left_by_the_conductor()
        self.model_ends()  # exit code 0, and nobody saved the text
        self.assertEqual(self.left(), {'answer'})
        self.lose(dies=True, conductor_retries=0)
        self.give_up()
        real = common.run_quiet

        # the model can still run, the command crashed, or it ran over its time
        for code in (endpass.MODEL_RUNS, 1, None):
            def run_quiet(argv, *args, code=code, **kwargs):
                return (code, '') if '_report_end' in argv else real(argv, *args, **kwargs)
            with self.subTest(code=code), mock.patch.object(common, 'run_quiet', run_quiet):
                self.assertEqual(self.check()[0], endpass.HELD)
        self.assertEqual(self.check()[0], endpass.ENDED)  # with the real command `_report_end`
        self.assert_over()
        self.assert_none('stopped')

    def test_an_end_pass_with_no_model_starts_none(self):
        self.lose()
        self.give_up()
        self.assert_over()
        self.assertEqual((self.launches, self.explanation()), ([], {}))


class SimpleEndPass(pass_tests.Lost, Ends, simple_tests.FailedCase):
    def test_the_end_pass_deletes_the_answer(self):
        self.fake_model()
        self.run_session('done', choice='pr')
        self.end_session('done', pid=pass_tests.GONE)
        self.assertFalse(reportmodel.step(self.flow))
        self.model_ends()
        self.lose()
        self.give_up()
        self.assert_over()
        self.assert_none('stopped')


if __name__ == '__main__':
    unittest.main()

"""epicready: is the final pull request of an epic ready to merge? (Story 14, change c4.)

The tests run a fake `gh` program on a temporary PATH (`autopilot_fakegh`) and give `read` a CI
record with the times of the case. No real host, no network, no model.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import ciwait, common, epicready  # noqa: E402
from test_autopilot import python_tool  # noqa: E402
import autopilot_fakegh as fake  # noqa: E402

URL = 'https://github.com/o/r/pull/11'
SHA, OLD = 'a' * 40, 'b' * 40
LIMITS = ciwait.Limits(9, 60, 300, 14400)  # the tenth error in a row ends the wait


class Epicready(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name) / 'bin'
        self.bin.mkdir()
        python_tool(self.bin / 'gh', fake.FAKE_CHECKS)
        self.calls, self.answer = Path(self.tmp.name) / 'calls', Path(self.tmp.name) / 'answer'
        for patcher in (
                mock.patch.dict(os.environ, {
                    'PATH': f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                    'FAKE_CI_CALLS': str(self.calls), 'FAKE_CI_ANSWER': str(self.answer)}),
                mock.patch.object(ciwait, 'POLL_S', 60),
                mock.patch.object(ciwait, 'ERROR_POLL_S', None),  # the limits count
                mock.patch.object(ciwait, 'NO_CHECKS_S', None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, age=600, polled=120, sha=SHA, **checks):
        """A CI record that started `age` seconds ago; its last lookup was `polled` ago."""
        now = common.now()
        return {'url': URL, 'sha': sha, 't': now - age,
                'checks': {'polled': now - polled, 'errors': 0, 'result': None, **checks}}

    def read(self, answer=None, record=None, sha=SHA):
        if answer is not None:
            self.answer.write_text(answer)
        return epicready.read(URL, None, sha, record or self.record(), LIMITS)

    def lookups(self):
        return len(self.calls.read_text().splitlines()) if self.calls.exists() else 0

    def test_passed_checks_with_a_clean_merge_state_are_ready(self):
        out = self.read(fake.answer(fake.run_check('SUCCESS'), head=SHA))
        self.assertEqual((out['kind'], out['why']), ('ready', 'passed'))
        self.assertEqual(out['ci']['checks']['result'], 'passed')
        self.assertEqual(self.lookups(), 1)

    def test_no_checks_with_a_clean_merge_state_are_ready(self):
        out = self.read(fake.answer(head=SHA))
        self.assertEqual((out['kind'], out['why']), ('ready', 'no-checks'))

    def test_a_merged_request_is_ready(self):
        self.assertEqual(self.read(fake.answer(state='MERGED'))['kind'], 'ready')

    def test_a_conflict_is_a_conflict_also_with_no_checks_or_running_checks(self):
        for rows in ((), (fake.run_check('', 'IN_PROGRESS'),), (fake.run_check('FAILURE'),)):
            with self.subTest(rows=len(rows)):
                out = self.read(fake.answer(*rows, merge='conflict'))
                self.assertEqual((out['kind'], out['why']), ('conflict', 'conflict'))

    def test_failed_checks_are_failed(self):
        out = self.read(fake.answer(fake.run_check('FAILURE'), fake.run_check('SUCCESS')))
        self.assertEqual((out['kind'], out['why']), ('failed', 'failed'))
        self.assertEqual((out['ci']['checks']['failed'], out['ci']['checks']['total']), (1, 2))

    def test_an_unknown_merge_state_is_a_wait_with_no_question(self):
        out = self.read(fake.answer(fake.run_check('SUCCESS'), merge='unknown'))
        self.assertEqual((out['kind'], out['why']), ('wait', 'merge-unknown'))
        # the result of the checks does not stay: the next lookup (POLL_S later) reads the state
        again = epicready.read(URL, None, SHA, out['ci'], LIMITS)
        self.assertEqual((again['kind'], self.lookups()), ('wait', 1))  # no lookup is due yet
        later = dict(out['ci'], checks=dict(out['ci']['checks'], polled=common.now() - 120))
        self.answer.write_text(fake.answer(fake.run_check('SUCCESS')))
        self.assertEqual(epicready.read(URL, None, SHA, later, LIMITS)['kind'], 'ready')

    def test_a_passed_result_that_the_host_never_pairs_with_a_merge_state_ends_at_the_user(self):
        answer = fake.answer(fake.run_check('SUCCESS'), merge='unknown')
        out = self.read(answer)
        self.assertEqual((out['kind'], out['ci']['checks']['errors']), ('wait', 1))
        # each lookup counts, though the next pass drops the result: no wait with no end
        out = self.read(answer, record=self.record(errors=LIMITS.retries - 1))
        self.assertEqual((out['kind'], out['ci']['checks']['errors']), ('wait', 9))
        out = self.read(answer, record=self.record(errors=LIMITS.retries))
        self.assertEqual((out['kind'], out['why']), ('user', 'unknown'))
        # a clean state at the end of the wait resets the count
        out = self.read(fake.answer(fake.run_check('SUCCESS')), record=self.record(errors=9))
        self.assertEqual((out['kind'], out['ci']['checks']['errors']), ('ready', 0))

    def test_a_none_while_the_merge_state_is_unknown_is_no_result(self):
        out = self.read(fake.answer(merge='unknown'))
        self.assertEqual((out['kind'], out['ci']['checks']['errors']), ('wait', 1))
        # a host that never answers ends at the user, as for a story
        last = self.record(errors=9)
        out = self.read(record=last)
        self.assertEqual((out['kind'], out['why']), ('user', 'unknown'))

    def test_a_none_that_the_host_read_in_a_conflict_never_makes_a_request_ready(self):
        stored = self.record(result='none', merge='conflict')
        self.assertEqual(epicready.read(URL, None, SHA, stored, LIMITS)['kind'], 'conflict')
        self.assertEqual(self.lookups(), 0)  # a result is final: no lookup
        # the push that repaired it starts a new record: the old `none` does not count
        old = self.record(sha=OLD, result='none', merge='conflict')
        out = epicready.read(URL, None, SHA, old, LIMITS)
        self.assertEqual((out['kind'], out['why']), ('wait', 'older-commit'))
        self.assertEqual((out['ci']['sha'], out['ci']['checks']), (SHA, None))
        self.assertEqual(self.lookups(), 0)

    def test_a_record_of_an_older_commit_or_another_request_is_a_wait(self):
        for record in (None, self.record(sha=OLD, result='passed', merge='clean'),
                       dict(self.record(result='passed', merge='clean'), url=URL + '2')):
            with self.subTest(record=bool(record)):
                out = epicready.read(URL, None, SHA, record, LIMITS)
                self.assertEqual((out['kind'], out['why']), ('wait', 'older-commit'))
                self.assertEqual((out['ci']['url'], out['ci']['sha'], out['ci']['checks']),
                                 (URL, SHA, None))
        self.assertEqual(self.lookups(), 0)

    def test_the_host_that_shows_another_head_gives_no_answer_and_no_error(self):
        out = self.read(fake.answer(fake.run_check('SUCCESS'), head=OLD))
        self.assertEqual((out['kind'], out['why']), ('wait', 'older-commit'))
        checks = out['ci']['checks']
        self.assertEqual((checks['result'], checks['errors']), (None, 0))
        self.assertEqual(self.read(fake.answer(fake.run_check('SUCCESS'), head=SHA),
                                   self.record())['kind'], 'ready')

    def test_a_lost_network_is_a_wait(self):
        self.answer.write_text('error')
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            out = epicready.read(URL, None, SHA, self.record(errors=3), LIMITS)
        self.assertEqual((out['kind'], out['why']), ('wait', 'offline'))
        self.assertEqual(out['ci']['checks']['errors'], 3)  # no error for a lost network

    def test_a_login_problem_ends_at_the_user_after_the_lookups_failed(self):
        self.answer.write_text('error')
        out = epicready.read(URL, None, SHA, self.record(errors=1), LIMITS)
        self.assertEqual((out['kind'], out['ci']['checks']['errors']), ('wait', 2))
        out = epicready.read(URL, None, SHA, self.record(errors=9), LIMITS)
        self.assertEqual((out['kind'], out['why']), ('user', 'unknown'))
        self.assertNotIn('secret-token', json.dumps(out))

    def test_a_closed_request_and_a_manual_job_are_for_the_user(self):
        out = self.read(fake.answer(state='CLOSED'))
        self.assertEqual((out['kind'], out['why']), ('user', 'closed'))
        out = epicready.read(URL, None, SHA, self.record(result='manual'), LIMITS)
        self.assertEqual((out['kind'], out['why']), ('user', 'manual'))

    def test_running_checks_are_a_wait(self):
        out = self.read(fake.answer(fake.run_check('', 'IN_PROGRESS')))
        self.assertEqual((out['kind'], out['why']), ('wait', 'checks-run'))

    def test_a_pass_makes_at_most_one_lookup_and_none_before_it_is_due(self):
        self.answer.write_text(fake.answer(fake.run_check('', 'IN_PROGRESS')))
        young = self.record(polled=10)
        self.assertEqual(epicready.read(URL, None, SHA, young, LIMITS)['kind'], 'wait')
        self.assertEqual(self.lookups(), 0)
        epicready.read(URL, None, SHA, self.record(), LIMITS)
        self.assertEqual(self.lookups(), 1)

    def test_after_an_error_the_next_lookup_waits_for_the_delay_of_the_limits(self):
        self.answer.write_text('error')
        record = self.record(errors=1, polled=120)
        epicready.read(URL, None, SHA, record, ciwait.Limits(9, 600, 300, 14400))
        self.assertEqual(self.lookups(), 0)
        epicready.read(URL, None, SHA, record, LIMITS)
        self.assertEqual(self.lookups(), 1)

    def test_a_none_in_the_first_minutes_is_no_result(self):
        out = self.read(fake.answer(head=SHA), self.record(age=100))
        self.assertEqual((out['kind'], out['why']), ('wait', 'checks-run'))

    def test_a_repository_with_no_readable_checks_is_ready_with_the_reason(self):
        empty = Path(self.tmp.name) / 'empty'
        empty.mkdir()
        with mock.patch.dict(os.environ, {'PATH': str(empty)}):
            out = epicready.read(URL, None, SHA, None, LIMITS)
        self.assertEqual((out['kind'], out['why']), ('ready', 'no-checks'))
        self.assertIn('install gh', out['detail'])
        out = epicready.read('', None, SHA, None, LIMITS)
        self.assertEqual((out['kind'], out['detail']), ('ready', 'the story has no pull request'))

    def test_the_verdict_holds_no_name_of_a_check(self):
        out = self.read(fake.answer(fake.run_check('FAILURE')))
        self.assertNotIn('secret-check-name', json.dumps(out))


if __name__ == '__main__':
    unittest.main()

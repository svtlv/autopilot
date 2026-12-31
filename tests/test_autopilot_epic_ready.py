"""epicready: is the final pull request of an epic ready to merge? (Story 14, change c4.)

The tests call `read` as the passes of the gate do, with their own clock and their own state folder.
The fake `gh` runs in this process (`autopilot_fakegh`). The checks of each head are in the CI record
of the commit, as for a story. No real host, no network, no model.
"""
import contextlib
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
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import cicommit, ciwait, common, conductci, conductrec, epicready  # noqa: E402
import autopilot_fakegh as fake  # noqa: E402

FLOW, EPIC = 'flow-epic', 'epic'
URL = 'https://github.com/o/r/pull/11'
SHA, OLD = 'a' * 40, 'b' * 40
NOW, MINUTE, HOUR = 1_000_000.0, 60, 3600
RETRIES = 3  # the fourth failed read in a row ends the wait
PASSED, FAILED = fake.run_check('SUCCESS'), fake.run_check('FAILURE')
RUNS = fake.run_check('', 'IN_PROGRESS')


class ReadyCase(unittest.TestCase):
    """The gate waits for the head SHA of the request at URL since NOW."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now, base = NOW, Path(tmp.name)
        self.calls, self.answer = base / 'calls', base / 'answer'
        for patcher in (
                mock.patch.dict(os.environ, {
                    'AUTOPILOT_STATE_DIR': str(base / 'state'), 'FAKE_CI_CALLS': str(self.calls),
                    'FAKE_CI_ANSWER': str(self.answer)}),
                mock.patch.object(common, 'now', lambda: self.now),
                mock.patch.object(common, 'run_quiet', fake.FakeHost.run_quiet),
                mock.patch.object(ciwait, 'POLL_S', MINUTE),
                mock.patch.object(ciwait, 'ERROR_POLL_S', None),  # the limits count
                mock.patch.object(ciwait, 'NO_CHECKS_S', None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        autopilot_fence.limits(self, host_retries=RETRIES, host_retry_delay='2m', ci_wait='1h')
        common.write_json(common.flow_dir(FLOW, create=True) / 'flow.json',
                          {'flow': FLOW, 'repo': tmp.name})
        self.ci = conductci.renew(FLOW, EPIC, URL, SHA, strict=True)

    def host(self, *rows, head=SHA, **fields):
        """What the host shows from now on."""
        self.answer.write_text(fake.answer(*rows, head=head, **fields))

    def read(self, after=MINUTE, sha=SHA):
        """(kind, why) of one pass of the gate `after` seconds later."""
        self.now += after
        self.out = epicready.read(FLOW, URL, None, sha, self.ci)
        self.ci = self.out['ci']
        return self.out['kind'], self.out['why']

    def entry(self, sha=SHA):
        return conductrec.commit(conductrec.read(FLOW), sha)

    def lookups(self):
        lines = self.calls.read_text().splitlines() if self.calls.exists() else []
        return sum(json.loads(line)[2] == 'view' for line in lines)


class Verdicts(ReadyCase):

    def test_a_result_that_permits_the_merge_with_a_clean_state_is_ready(self):
        for rows, after, why in (((PASSED,), MINUTE, 'passed'), ((), 5 * MINUTE, 'no-checks'),
                                 ((fake.run_check('SKIPPED'),), MINUTE, 'skipped')):
            with self.subTest(why=why):
                self.ci = conductci.new(URL, SHA)
                cicommit.reset(FLOW, EPIC, URL, SHA)
                self.host(*rows)
                self.assertEqual(self.read(after), ('ready', why))
        self.host(state='MERGED')
        cicommit.reset(FLOW, EPIC, URL, SHA)
        self.assertEqual(self.read(), ('ready', 'merged'))

    def test_no_checks_in_the_first_minutes_and_checks_that_run_are_a_wait(self):
        self.host()
        self.assertEqual(self.read(), ('wait', 'checks-run'))
        self.host(RUNS)
        self.assertEqual(self.read(10 * MINUTE), ('wait', 'checks-run'))

    def test_a_conflict_comes_before_each_result_of_the_checks(self):
        for rows in ((), (RUNS,), (FAILED,), (PASSED,)):
            with self.subTest(rows=rows):
                cicommit.reset(FLOW, EPIC, URL, SHA)
                self.host(*rows, merge='conflict')
                self.assertEqual(self.read(), ('conflict', 'conflict'))

    def test_a_conflict_that_was_read_before_the_wait_does_not_count(self):
        self.host(PASSED, merge='conflict')
        self.read()
        self.now += 1
        self.ci = conductci.new(URL, SHA)  # a fix ended the conflict and made no commit
        self.assertEqual(self.read(1), ('wait', 'checks-run'))
        self.host(PASSED)
        self.assertEqual(self.read(), ('ready', 'passed'))

    def test_failed_checks_are_failed(self):
        self.host(FAILED, PASSED)
        self.assertEqual(self.read(), ('failed', 'failed'))
        self.assertEqual((self.out['entry']['failed'], self.out['entry']['total']), (1, 2))

    def test_a_closed_request_is_for_the_user(self):
        self.host(state='CLOSED')
        self.assertEqual(self.read(), ('user', 'closed'))

    def test_a_required_check_that_never_ends_is_for_the_user_after_ci_wait(self):
        self.host(PASSED, fake.run_check('', 'QUEUED', name='mac'))
        self.assertEqual(self.read(59 * MINUTE), ('wait', 'checks-run'))
        self.assertEqual(self.read(), ('user', 'unfinished'))
        self.assertEqual([row['name'] for row in self.out['entry']['unfinished']], ['mac'])

    def test_no_text_of_the_verdict_holds_the_output_of_the_tool_or_a_check_name(self):
        for text in ('error', fake.answer(FAILED, head=SHA)):
            cicommit.reset(FLOW, EPIC, URL, SHA)
            self.answer.write_text(text)
            self.read()
            self.assertNotIn('secret', json.dumps({**self.out, 'entry': None}))
            self.assertNotIn('secret-token', json.dumps(self.out))


class MergeState(ReadyCase):
    """A result that permits the merge needs a merge state of the host."""

    def test_a_pass_with_an_unknown_state_is_read_again_after_the_delay(self):
        self.host(PASSED, merge='unknown')
        self.assertEqual(self.read(), ('wait', 'merge-unknown'))
        self.host(PASSED)
        self.assertEqual(self.read(), ('wait', 'merge-unknown'))  # `host_retry_delay` is two minutes
        self.assertEqual(self.lookups(), 1)
        self.assertEqual(self.read(), ('ready', 'passed'))
        self.assertEqual((self.entry()['errors'], self.entry()['t']), (0, NOW))

    def test_a_stored_pass_with_an_unknown_state_is_not_final(self):
        self.host(PASSED, merge='unknown')
        self.now += MINUTE
        cicommit.look(FLOW, EPIC, URL, SHA, strict=True)  # the check of a fix needs no state
        self.assertEqual(self.entry()['result'], 'passed')
        self.host(PASSED)
        self.assertEqual(self.read(), ('wait', 'merge-unknown'))
        self.assertEqual(self.read(), ('ready', 'passed'))
        self.assertEqual(self.entry()['t'], NOW)  # `ci_wait` did not start again

    def test_a_state_that_never_comes_ends_at_the_user(self):
        for rows in ((PASSED,), ()):
            with self.subTest(rows=rows):
                cicommit.reset(FLOW, EPIC, URL, SHA)
                self.host(*rows, merge='unknown')
                kinds = [self.read(5 * MINUTE) for _ in range(RETRIES + 1)]
                self.assertEqual(kinds, [('wait', 'merge-unknown')] * RETRIES
                                 + [('user', 'unknown')])


class Reads(ReadyCase):
    """When the host is read, and what a read with no answer gives."""

    def test_a_new_head_gets_a_new_record_and_an_old_result_does_not_count(self):
        self.host(PASSED)
        self.read()
        for ci in (None, self.ci, dict(self.ci, url=URL + '2', sha=OLD)):
            with self.subTest(ci=ci):
                self.ci = ci
                self.assertEqual(self.read(sha=OLD), ('wait', 'older-commit'))
                self.assertEqual((self.ci['url'], self.ci['sha']), (URL, OLD))
        self.assertEqual(self.lookups(), 1)  # the first read of a new head comes later
        self.assertIsNone(self.entry(OLD)['result'])

    def test_another_head_is_a_wait_with_no_error_and_ends_with_ci_wait(self):
        self.host(PASSED, head=OLD, merge='conflict')  # the state of another commit
        self.assertEqual(self.read(), ('wait', 'older-commit'))
        self.assertEqual(self.entry()['errors'], 0)
        self.assertEqual(self.read(HOUR), ('user', 'unknown'))
        self.assertEqual(self.entry()['cause'], 'other-head')

    def test_a_lost_network_is_a_wait_and_counts_nothing(self):
        self.answer.write_text('error')
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            for _ in range(RETRIES + 2):
                self.assertEqual(self.read(HOUR), ('wait', 'offline'))
        self.assertEqual(self.entry()['errors'], 0)

    def test_a_host_with_no_answer_or_no_tool_ends_at_the_user_and_never_in_ready(self):
        self.answer.write_text('error')
        no_tool = mock.patch.object(common, 'run_quiet', return_value=(None, 'no such file'))
        for case in (contextlib.nullcontext(), no_tool):
            with self.subTest(), case:
                cicommit.reset(FLOW, EPIC, URL, SHA)
                kinds = [self.read(2 * MINUTE) for _ in range(RETRIES + 1)]
                self.assertEqual(kinds, [('wait', 'checks-run')] * RETRIES + [('user', 'unknown')])

    def test_a_pass_makes_at_most_one_read_and_none_before_it_is_due(self):
        self.host(RUNS)
        self.read(MINUTE - 1)
        self.assertEqual(self.lookups(), 0)
        self.read(1)
        self.read(1)
        self.assertEqual(self.lookups(), 1)


class LastRead(ReadyCase):
    """One more read of a head that is `ready`, before the end of the flow."""

    def setUp(self):
        super().setUp()
        self.get_ready()

    def get_ready(self):
        cicommit.reset(FLOW, EPIC, URL, SHA)
        self.host(PASSED)
        self.assertEqual(self.read(), ('ready', 'passed'))

    def last(self):
        """(kind, why) of the last read, one second later."""
        self.now += 1
        self.out = epicready.last_read(FLOW, URL, None, SHA, self.ci)
        self.assertEqual(self.out['ci'], self.ci)
        return self.out['kind'], self.out['why']

    def test_an_answer_of_the_host_is_the_verdict(self):
        for rows, fields, verdict in (
                ((PASSED,), {}, ('ready', 'passed')),
                ((FAILED, PASSED), {}, ('failed', 'failed')),
                ((FAILED,), {'merge': 'unknown'}, ('failed', 'failed')),
                ((PASSED,), {'merge': 'conflict'}, ('conflict', 'conflict')),
                ((RUNS,), {'merge': 'conflict'}, ('conflict', 'conflict')),
                ((RUNS,), {}, ('wait', 'checks-run')),
                ((), {'state': 'CLOSED'}, ('user', 'closed')),
                ((), {'state': 'MERGED'}, ('ready', 'merged'))):
            with self.subTest(rows=rows, fields=fields):
                self.get_ready()
                before = self.lookups()
                self.host(*rows, **fields)
                self.assertEqual(self.last(), verdict)
                self.assertEqual((self.lookups() - before, self.out['entry']), (1, self.entry()))

    def silent(self):
        """Each way that the host gives no answer: (its name, what makes it so)."""
        yield 'error', lambda: self.answer.write_text('error')
        yield 'another head', lambda: self.host(PASSED, head=OLD)
        yield 'merge state', lambda: self.host(PASSED, merge='unknown')

    def test_no_answer_is_a_wait_and_the_ready_result_is_gone(self):
        for how, go_silent in self.silent():
            with self.subTest(how=how):
                self.get_ready()
                go_silent()
                self.assertEqual((self.last(), self.out['entry']), (('wait', 'no-answer'), None))
                self.assertEqual(self.read(1)[0], 'wait')  # no read is due, and no old result counts
                self.assertEqual((self.entry()['result'], self.entry()['errors']), (None, 0))
                self.host(PASSED)
                self.assertEqual((self.read(), self.last()), (('ready', 'passed'),) * 2)

    def test_a_lost_network_is_a_wait(self):
        self.answer.write_text('error')
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            self.assertEqual((self.last(), self.read(1)), (('wait', 'no-answer'), ('wait', 'offline')))
        self.assertEqual(self.entry()['lost'], self.now - 1)

    def test_a_host_that_stays_silent_ends_at_the_user_after_the_retries(self):
        for how, go_silent in self.silent():
            if how == 'another head':
                continue  # it ends with `ci_wait` (`Reads`)
            with self.subTest(how=how):
                self.get_ready()
                go_silent()
                self.last()
                kinds = [self.read(2 * MINUTE)[0] for _ in range(RETRIES + 1)]
                self.assertEqual(kinds, ['wait'] * RETRIES + ['user'])
                self.assertEqual(self.entry()['result'], 'unknown')


if __name__ == '__main__':
    unittest.main()

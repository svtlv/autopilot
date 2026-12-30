"""ciwait: the result of the recorded commit from one read of the host (`judge`, `after_read`), the
merge state of a request, and the rule for a result of a request that had a conflict or that is the
final request (change c4: a story merges only after the checks of the commit that it merges).

The tests give `judge` the checks and the rules, and read a parsed answer (`cihost.merge_state`). No
process, no host, no network.
"""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import cihost, ciwait, retry  # noqa: E402

NOW = 1_000_000.0
HOUR = 3600
LIMITS = ciwait.Limits(9, 120, 300, 4 * HOUR)
SHA, OLD = 'a' * 40, 'b' * 40


def check(name, state, **fields):
    return cihost.Check(name, state, **{'job': name, 'run': '1', **fields})


def names(rows):
    """The names of one list of an Outcome."""
    return [row['name'] for row in rows]


class JudgeCase(unittest.TestCase):

    def setUp(self):
        patcher = mock.patch.object(ciwait, 'NO_CHECKS_S', None)  # the limit counts
        patcher.start()
        self.addCleanup(patcher.stop)

    def judge(self, *checks, required=None, missing=(), skip=True, age=600, head=SHA,
              merge='clean', sha=SHA, spent=(), strict=False, with_state=False):
        """The Outcome of these checks. required: the names of the required ones (None: each)."""
        seen = cihost.Read('open', merge, head, 'master', checks)
        rules = cihost.Rules(tuple(required is None or c.name in required for c in checks),
                             tuple(missing), skip)
        return ciwait.judge(seen, rules, sha, age, LIMITS, retry.clean, spent, strict, with_state)

    def assertWaits(self, out, cause=''):
        self.assertEqual(out, ciwait.Outcome(cause=cause))  # no result, and each list is empty


class Judge(JudgeCase):
    """The result of the recorded commit from one read of the host."""

    BEFORE, AFTER = 4 * HOUR - 1, 4 * HOUR  # the end of `ci_wait`

    def test_checks_that_all_passed_permit_the_merge(self):
        out = self.judge(check('a', 'passed'), check('b', 'passed'))
        rows = tuple({'name': name, 'required': True} for name in 'ab')
        self.assertEqual(out, ciwait.Outcome('passed', passed=rows, total=2))
        self.assertIn(out.result, ciwait.MERGEABLE)

    def test_the_lists_name_the_passed_and_the_failed_checks(self):
        out = self.judge(check('a', 'passed'), check('b', 'failed'), check('c', 'skipped'),
                         check('lint', 'failed', permitted=True), required='abc')
        self.assertEqual((out.passed, out.failures),
                         (({'name': 'a', 'required': True},), ({'name': 'b', 'required': True},)))
        self.assertEqual((names(out.skipped), names(out.permitted), out.failed, out.total),
                         (['c'], ['lint'], 1, 4))

    def test_a_request_that_is_not_open_has_its_state_as_the_result(self):
        for state in ('merged', 'closed'):
            out = ciwait.judge(cihost.Read(state), None, SHA, 0, LIMITS, retry.clean)
            self.assertEqual(out, ciwait.Outcome(state))

    def test_an_open_check_keeps_the_wait_and_is_unfinished_after_it(self):
        for state in ('queued', 'waits', 'runs'):
            with self.subTest(state=state):
                checks = check('a', 'passed'), check('b', state)
                self.assertWaits(self.judge(*checks, age=self.BEFORE))
                out = self.judge(*checks, age=self.AFTER)
                self.assertEqual((out.result, out.unfinished),
                                 ('unfinished', ({'name': 'b', 'required': True},)))
                # a check that is not required keeps the wait too, but it does not hold the merge
                self.assertWaits(self.judge(*checks, required='a', age=self.BEFORE))
                out = self.judge(*checks, required='a', age=self.AFTER)
                self.assertEqual((out.result, out.unfinished),
                                 ('passed', ({'name': 'b', 'required': False},)))

    def test_a_required_name_with_no_check_counts_as_an_open_check(self):
        for checks in ((check('a', 'passed'),), ()):
            with self.subTest(checks=checks):
                self.assertWaits(self.judge(*checks, missing=['deploy'], age=self.BEFORE))
                out = self.judge(*checks, missing=['deploy'], age=self.AFTER)
                self.assertEqual((out.result, out.unfinished),
                                 ('unfinished', ({'name': 'deploy', 'required': True},)))

    def test_a_check_with_no_runner_waits_for_its_tries_and_is_then_unavailable(self):
        for state in ('queued', 'no-runner', 'cancelled'):
            with self.subTest(state=state):
                lost, good = check('mac', state), check('a', 'passed')
                self.assertWaits(self.judge(good, lost))  # it can get one more runner
                out = self.judge(good, lost, spent={lost})
                self.assertEqual((out.result, out.unavailable, out.failed),
                                 ('unavailable', ({'name': 'mac', 'required': True},), 0))
                out = self.judge(good, lost, required='a', spent={lost})
                self.assertEqual((out.result, names(out.unavailable)), ('passed', ['mac']))
                # another check can still fail, so an open one keeps the wait
                self.assertWaits(self.judge(good, lost, check('c', 'runs'), spent={lost}))

    def test_the_end_of_the_wait_ends_a_check_with_tries_left(self):
        out = self.judge(check('mac', 'no-runner'), check('linux', 'queued'), age=self.AFTER)
        self.assertEqual((out.result, names(out.unavailable), names(out.unfinished)),
                         ('unavailable', ['mac'], ['linux']))

    def test_a_failed_check_is_a_failure_also_when_it_is_not_required(self):
        for required in (None, 'a'):
            with self.subTest(required=required):
                out = self.judge(check('a', 'passed'), check('lint', 'failed'), required=required)
                self.assertEqual((out.result, out.failed, out.total), ('failed', 1, 2))

    def test_only_a_check_that_runs_holds_back_a_failure(self):
        bad = check('a', 'failed')
        for state in ('queued', 'waits', 'no-runner', 'cancelled'):
            with self.subTest(state=state):
                self.assertEqual(self.judge(bad, check('b', state)).result, 'failed')
        self.assertEqual(self.judge(bad, missing=['deploy']).result, 'failed')
        self.assertWaits(self.judge(bad, check('b', 'runs'), age=self.BEFORE))
        out = self.judge(bad, check('b', 'runs'), age=self.AFTER)
        self.assertEqual((out.result, names(out.unfinished)), ('failed', ['b']))

    def test_a_failure_that_the_project_permits_holds_no_merge(self):
        out = self.judge(check('a', 'passed'), check('lint', 'failed', permitted=True),
                         required='a')
        self.assertEqual((out.result, out.permitted, out.failed),
                         ('passed', ({'name': 'lint', 'required': False},), 0))

    def test_a_skipped_required_check_needs_the_host_to_accept_it(self):
        checks = check('a', 'passed'), check('b', 'skipped')
        row = {'name': 'b', 'required': True}
        out = self.judge(*checks, skip=True)
        self.assertEqual((out.result, out.skipped), ('passed', (row,)))
        out = self.judge(*checks, skip=False)
        self.assertEqual((out.result, out.skipped), ('skip-refused', (row,)))
        self.assertNotIn(out.result, ciwait.MERGEABLE)
        # an unknown merge state: the next read can know it, but not after the end of the wait
        self.assertWaits(self.judge(*checks, skip=None, age=self.BEFORE))
        self.assertEqual(self.judge(*checks, skip=True, age=self.BEFORE).result, 'passed')
        self.assertEqual(self.judge(*checks, skip=None, age=self.AFTER).result, 'skip-refused')

    def test_a_skipped_optional_check_needs_no_answer_of_the_host(self):
        for skip in (True, False, None):
            with self.subTest(skip=skip):
                out = self.judge(check('a', 'passed'), check('b', 'skipped'), required='a',
                                 skip=skip)
                self.assertEqual((out.result, out.skipped),
                                 ('passed', ({'name': 'b', 'required': False},)))

    def test_a_commit_with_only_skipped_checks_did_not_pass(self):
        out = self.judge(check('a', 'skipped'), check('b', 'skipped'), required='a')
        self.assertEqual((out.result, names(out.skipped)), ('skipped', ['a', 'b']))
        self.assertIn(out.result, ciwait.MERGEABLE)
        self.assertEqual(self.judge(check('a', 'skipped'), skip=False).result, 'skip-refused')

    def test_the_order_of_the_results(self):
        lost, open_, skipped = check('l', 'no-runner'), check('o', 'waits'), check('s', 'skipped')
        late = {'age': self.AFTER, 'skip': False}
        for checks, expect in (((check('f', 'failed'), lost, open_, skipped), 'failed'),
                               ((lost, open_, skipped), 'unavailable'),
                               ((open_, skipped), 'unfinished'),
                               ((skipped,), 'skip-refused')):
            with self.subTest(expect=expect):
                self.assertEqual(self.judge(*checks, **late).result, expect)

    def test_no_checks_is_a_result_only_after_its_wait_and_with_no_required_check(self):
        self.assertWaits(self.judge(age=299))
        self.assertEqual(self.judge(age=300), ciwait.Outcome('none'))
        self.assertWaits(self.judge(age=300, missing=['deploy']))

    def test_no_checks_after_a_conflict_needs_a_known_merge_state(self):
        for merge, expect in (('clean', 'none'), ('conflict', 'none'), ('unknown', None)):
            with self.subTest(merge=merge):
                self.assertEqual(self.judge(merge=merge, strict=True).result, expect)
                self.assertEqual(self.judge(merge=merge).result, 'none')
        out = self.judge(merge='unknown', strict=True, age=self.AFTER)
        self.assertEqual((out.result, out.cause), ('unknown', 'merge-unknown'))

    def test_a_caller_that_needs_the_merge_state_gets_no_result_with_an_unknown_one(self):
        for checks in ((), (check('a', 'passed'),), (check('a', 'skipped'),)):
            with self.subTest(checks=checks):
                self.assertWaits(self.judge(*checks, merge='unknown', with_state=True),
                                 'merge-unknown')
                for merge in ('clean', 'conflict'):
                    self.assertIn(self.judge(*checks, merge=merge, with_state=True).result,
                                  ciwait.MERGEABLE)
                self.assertIn(self.judge(*checks, merge='unknown').result, ciwait.MERGEABLE)
        for strict in (False, True):  # a story needs the state for no checks only
            out = self.judge(check('a', 'passed'), merge='unknown', strict=strict)
            self.assertEqual(out.result, 'passed')
        failed = self.judge(check('a', 'failed'), merge='unknown', with_state=True)
        self.assertEqual(failed.result, 'failed')  # it needs no merge state

    def test_the_checks_of_another_head_never_count(self):
        for head, sha in ((OLD, SHA), ('', SHA), ('', None), (SHA, None)):
            for state in ('passed', 'failed', 'skipped'):
                with self.subTest(head=head, sha=sha, state=state):
                    kwargs = {'head': head, 'sha': sha}
                    self.assertWaits(self.judge(check('a', state), age=self.BEFORE, **kwargs),
                                     'other-head')
                    self.assertEqual(self.judge(check('a', state), age=self.AFTER, **kwargs),
                                     ciwait.Outcome('unknown', 'other-head'))

    def test_no_list_holds_a_raw_name(self):
        out = self.judge(check('build\n--api-key sk-hidden', 'skipped'), age=self.AFTER,
                         missing=['https://me:hunter2@host/x'])
        self.assertEqual(names(out.skipped + out.unfinished),
                         ['build --api-key <set>', 'https://<set>@host/x'])


class AfterRead(JudgeCase):
    """The CI record of a commit after one read, with the count of the failed reads in a row."""

    PASSED = cihost.Read('open', 'clean', SHA, 'master', (check('a', 'passed'),))
    RULES = cihost.Rules((True,), (), True)
    LIMITS = ciwait.Limits(2, 0, 300, 4 * HOUR)

    def after(self, entry, seen, rules, now=NOW, **kwargs):
        return ciwait.after_read(entry, seen, rules, SHA, now, self.LIMITS, retry.clean, **kwargs)

    def test_a_result_goes_into_the_record_and_the_other_fields_stay(self):
        entry = {'t': NOW - 600, 'jobs': {'a': 1}, 'errors': 2}
        self.assertEqual(self.after(entry, self.PASSED, self.RULES), {
            't': NOW - 600, 'jobs': {'a': 1}, 'polled': NOW, 'errors': 0, 'merge': 'clean',
            'result': 'passed', 'cause': '', 'passed': [{'name': 'a', 'required': True}],
            'failures': [], 'skipped': [], 'unavailable': [], 'unfinished': [], 'permitted': [],
            'failed': 0, 'total': 1, 'offline': False, 'review': False})
        json.dumps(self.after(entry, self.PASSED, self.RULES))

    def test_the_approval_is_the_last_one_that_the_host_said(self):
        missing = self.PASSED._replace(review=True)
        entry = self.after({'t': NOW - 600}, missing, self.RULES)
        self.assertEqual((entry['review'], entry['result']), (True, 'passed'))  # no failure
        self.assertTrue(self.after(entry, None, None)['review'])  # a failed read says nothing
        older = self.PASSED._replace(head='older', merge='conflict')
        entry = self.after(entry, older, None)  # it says nothing of this commit
        self.assertEqual((entry['review'], entry['merge']), (True, 'unknown'))
        self.assertFalse(self.after(entry, self.PASSED, self.RULES)['review'])

    def test_failed_reads_in_a_row_end_in_unknown(self):
        for seen in (None, self.PASSED):  # no answer for the request, or none for the rules
            with self.subTest(seen=seen):
                entry, results = {'t': NOW}, []
                for _ in range(3):
                    entry = self.after(entry, seen, None)
                    results.append((entry['result'], entry['errors'], entry['cause']))
                self.assertEqual(results, [(None, 1, 'no-answer'), (None, 2, 'no-answer'),
                                           ('unknown', 3, 'no-answer')])

    def test_a_read_with_an_answer_ends_the_row(self):
        entry = self.after({'t': NOW, 'errors': 2},
                           self.PASSED._replace(checks=(check('a', 'runs'),)), self.RULES)
        self.assertEqual((entry['result'], entry['errors']), (None, 0))
        self.assertEqual(self.after(entry, None, None)['errors'], 1)

    def test_a_failed_read_after_the_wait_does_not_end_it(self):
        entry = self.after({'t': NOW - 5 * HOUR}, None, None)
        self.assertEqual((entry['result'], entry['errors']), (None, 1))

    def test_a_read_with_no_network_counts_nothing(self):
        for entry in ({'t': NOW - 5 * HOUR, 'errors': 2, 'result': None},
                      {'t': NOW, 'errors': 0, 'result': 'unfinished'}):
            with self.subTest(entry=entry):
                self.assertEqual(self.after(entry, None, None, network=False),
                                 {**entry, 'polled': NOW, 'offline': True})

    def test_a_head_that_never_comes_ends_only_with_the_wait(self):
        for head in (OLD, ''):
            with self.subTest(head=head):
                entry, seen = {'t': NOW}, self.PASSED._replace(head=head)
                for _ in range(5):  # more reads than `retries`: the host answers, so no error
                    entry = self.after(entry, seen, None)
                self.assertEqual((entry['result'], entry['errors']), (None, 0))
                entry = self.after(entry, seen, None, now=NOW + 4 * HOUR)
                self.assertEqual((entry['result'], entry['cause'], entry['total']),
                                 ('unknown', 'other-head', 0))

    def test_no_checks_with_an_unknown_merge_state_after_a_conflict_is_a_failed_read(self):
        seen = self.PASSED._replace(checks=(), merge='unknown')
        entry, rules = {'t': NOW - 600, 'strict': True}, cihost.Rules((), (), None)
        for errors, result in ((1, None), (2, None), (3, 'unknown')):
            entry = self.after(entry, seen, rules)
            self.assertEqual((entry['errors'], entry['result']), (errors, result))

    def test_a_pass_that_never_gets_its_merge_state_ends_in_unknown(self):
        seen, entry = self.PASSED._replace(merge='unknown'), {'t': NOW}
        for errors, result in ((1, None), (2, None), (3, 'unknown')):
            entry = self.after(entry, seen, self.RULES, with_state=True)
            self.assertEqual((entry['errors'], entry['result'], entry['cause']),
                             (errors, result, 'merge-unknown'))


class MergeState(unittest.TestCase):
    """What the host says of the merge of an open request."""

    def test_github_reads_mergeable_and_the_merge_state_status(self):
        for found, expect in (
                ({'mergeable': 'MERGEABLE', 'mergeStateStatus': 'CLEAN'}, 'clean'),
                ({'mergeable': 'MERGEABLE', 'mergeStateStatus': 'BLOCKED'}, 'clean'),
                ({'mergeable': 'MERGEABLE', 'mergeStateStatus': 'BEHIND'}, 'clean'),
                ({'mergeable': 'MERGEABLE'}, 'clean'),
                ({'mergeable': 'CONFLICTING', 'mergeStateStatus': 'DIRTY'}, 'conflict'),
                ({'mergeable': 'MERGEABLE', 'mergeStateStatus': 'DIRTY'}, 'conflict'),
                ({'mergeable': 'UNKNOWN', 'mergeStateStatus': 'UNKNOWN'}, 'unknown'),
                ({'mergeable': 'MERGEABLE', 'mergeStateStatus': 'UNKNOWN'}, 'unknown'),
                ({}, 'unknown')):
            with self.subTest(found=found):
                self.assertEqual(cihost.merge_state(found, 'gh'), expect)

    def test_gitlab_reads_has_conflicts_and_the_detailed_merge_status(self):
        for found, expect in (
                ({'has_conflicts': False, 'detailed_merge_status': 'mergeable'}, 'clean'),
                ({'has_conflicts': False, 'detailed_merge_status': 'ci_must_pass'}, 'clean'),
                ({'has_conflicts': False, 'merge_status': 'can_be_merged'}, 'clean'),
                ({'has_conflicts': True, 'detailed_merge_status': 'conflict'}, 'conflict'),
                ({'has_conflicts': False, 'detailed_merge_status': 'conflict'}, 'conflict'),
                ({'has_conflicts': True}, 'conflict'),
                ({'merge_status': 'cannot_be_merged'}, 'conflict'),
                ({'has_conflicts': False, 'detailed_merge_status': 'checking'}, 'unknown'),
                ({'detailed_merge_status': 'unchecked'}, 'unknown'),
                ({}, 'unknown')):
            with self.subTest(found=found):
                self.assertEqual(cihost.merge_state(found, 'glab'), expect)

    def test_the_head_of_a_request_is_a_commit_or_nothing(self):
        for found, tool, expect in (
                ({'headRefOid': SHA}, 'gh', SHA), ({'headRefOid': 'not a commit'}, 'gh', ''),
                ({}, 'gh', ''), ({'sha': SHA}, 'glab', SHA),
                ({'diff_refs': {'head_sha': SHA}}, 'glab', SHA)):
            with self.subTest(found=found):
                self.assertEqual(cihost.head_of(found, tool), expect)


class ConfiguredLimits(JudgeCase):
    """The caller gives the time between two reads, the delay after an error and the first check."""

    def setUp(self):
        super().setUp()
        for name, value in (('POLL_S', 60), ('ERROR_POLL_S', None)):
            patcher = mock.patch.object(ciwait, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_delay_applies_only_after_an_error(self):
        limits = LIMITS._replace(delay=600)
        for errors, age, due in ((0, 59, False), (0, 60, True), (1, 599, False), (1, 600, True)):
            with self.subTest(errors=errors, age=age):
                entry = {'t': 0, 'polled': NOW - age, 'errors': errors}
                self.assertIs(ciwait.poll_due(entry, NOW, limits), due)

    def test_a_new_record_waits_for_its_first_read_and_a_result_gets_none(self):
        for entry, due in (({'t': NOW - 59}, False), ({'t': NOW - 60}, True),
                           ({'t': NOW - 60, 'result': 'passed'}, False)):
            with self.subTest(entry=entry):
                self.assertIs(ciwait.poll_due(entry, NOW, LIMITS), due)

    def test_the_test_overrides_win(self):
        entry = {'t': 0, 'polled': NOW - 5, 'errors': 1}
        with mock.patch.object(ciwait, 'ERROR_POLL_S', 5):
            self.assertTrue(ciwait.poll_due(entry, NOW, LIMITS))
        self.assertIsNone(self.judge(age=0).result)
        with mock.patch.object(ciwait, 'NO_CHECKS_S', 0):
            self.assertEqual(self.judge(age=0).result, 'none')


if __name__ == '__main__':
    unittest.main()

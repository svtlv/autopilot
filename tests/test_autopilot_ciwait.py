"""ciwait: the result of the recorded commit from one read of the host (`judge`, `after_read`), the
merge state of a request, and the rule for a `none` result of a request that had a conflict
(change c4: a story merges only after the checks of the commit that it merges).

The tests give `judge` the checks and the rules, read a parsed answer (`merge_state`), run `look_up`
with a fake `gh` program on a temporary PATH, and call `advance` with its time and its record. No
real host, no network.
"""
import shutil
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
from autopilot_driver import cihost, ciwait, decidecheck, retry  # noqa: E402
from test_autopilot import python_tool  # noqa: E402
import autopilot_fakegh  # noqa: E402  (the fake gh)

URL = 'https://github.com/o/r/pull/11'
GLAB_URL = 'https://gitlab.com/o/r/-/merge_requests/11'
NOW = 1_000_000.0
RECORD = {'url': URL, 't': NOW - 600, 'checks': None}  # 600 s after its start: no_checks passed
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
              merge='clean', sha=SHA, spent=(), strict=False):
        """The Outcome of these checks. required: the names of the required ones (None: each)."""
        seen = cihost.Read('open', merge, head, 'master', checks)
        rules = cihost.Rules(tuple(required is None or c.name in required for c in checks),
                             tuple(missing), skip)
        return ciwait.judge(seen, rules, sha, age, LIMITS, retry.clean, spent, strict)

    def assertWaits(self, out, cause=''):
        self.assertEqual(out, ciwait.Outcome(cause=cause))  # no result, and each list is empty


class Judge(JudgeCase):
    """The result of the recorded commit from one read of the host."""

    BEFORE, AFTER = 4 * HOUR - 1, 4 * HOUR  # the end of `ci_wait`

    def test_checks_that_all_passed_permit_the_merge(self):
        out = self.judge(check('a', 'passed'), check('b', 'passed'))
        self.assertEqual(out, ciwait.Outcome('passed', total=2))
        self.assertIn(out.result, ciwait.MERGEABLE)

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
        self.assertEqual((out.result, out.cause), ('unknown', 'no-answer'))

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
            'result': 'passed', 'cause': '', 'skipped': [], 'unavailable': [], 'unfinished': [],
            'permitted': [], 'failed': 0, 'total': 1, 'offline': False})
        json.dumps(self.after(entry, self.PASSED, self.RULES))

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
                self.assertEqual(ciwait.merge_state(found, 'gh'), expect)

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
                self.assertEqual(ciwait.merge_state(found, 'glab'), expect)


class LookUp(unittest.TestCase):
    """`look_up` puts the merge state of an open request into the result of the same lookup."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        fakebin = Path(self.tmp.name) / 'bin'
        fakebin.mkdir()
        python_tool(fakebin / 'gh', autopilot_fakegh.FAKE_CHECKS)
        self.calls, self.answer = Path(self.tmp.name) / 'calls', Path(self.tmp.name) / 'answer'
        patcher = mock.patch.dict(os.environ, {
            'PATH': f"{fakebin}{os.pathsep}{os.environ['PATH']}",
            'FAKE_CI_CALLS': str(self.calls), 'FAKE_CI_ANSWER': str(self.answer)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_lookup_gives_the_checks_and_the_merge_state(self):
        for merge in ('clean', 'conflict', 'unknown'):
            with self.subTest(merge=merge):
                self.answer.write_text(autopilot_fakegh.answer(merge=merge))
                self.assertEqual(ciwait.look_up(URL), {'result': 'none', 'merge': merge})
        self.answer.write_text(autopilot_fakegh.answer(
            autopilot_fakegh.run_check('FAILURE'), autopilot_fakegh.run_check('SUCCESS'),
            merge='conflict'))
        self.assertEqual(ciwait.look_up(URL),
                         {'result': 'failed', 'failed': 1, 'total': 2, 'merge': 'conflict'})
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertEqual(len(calls), 4)  # one call for each lookup, none for the merge state
        self.assertEqual(calls[0][:5], ['gh', 'pr', 'view', URL, '--json'])
        self.assertEqual(set(calls[0][5].split(',')),
                         {'state', 'statusCheckRollup', 'mergeable', 'mergeStateStatus', 'headRefOid'})

    def test_the_head_commit_of_the_host_is_in_the_result_when_it_says_one(self):
        sha = 'a' * 40
        self.answer.write_text(autopilot_fakegh.answer(head=sha))
        self.assertEqual(ciwait.look_up(URL), {'result': 'none', 'merge': 'clean', 'head': sha})
        self.assertEqual(ciwait.head_of({'sha': sha}, 'glab'), sha)
        self.assertEqual(ciwait.head_of({'diff_refs': {'head_sha': sha}}, 'glab'), sha)
        self.assertEqual(ciwait.head_of({'headRefOid': 'not a commit'}, 'gh'), '')
        self.assertEqual(ciwait.head_of({}, 'gh'), '')

    def test_a_request_that_is_not_open_has_no_merge_state(self):
        for state in ('MERGED', 'CLOSED'):
            self.answer.write_text(autopilot_fakegh.answer(state=state))
            self.assertEqual(ciwait.look_up(URL), {'result': state.lower()})

    def test_an_answer_with_no_merge_state_is_unknown(self):
        self.answer.write_text(json.dumps({'state': 'OPEN', 'statusCheckRollup': []}))
        self.assertEqual(ciwait.look_up(URL)['result'], 'none')  # the fake adds a clean state
        with mock.patch.object(ciwait, 'common') as common:
            common.run_quiet.return_value = (0, json.dumps({'state': 'OPEN',
                                                            'statusCheckRollup': []}))
            self.assertEqual(ciwait.look_up(URL), {'result': 'none', 'merge': 'unknown'})


class Advance(unittest.TestCase):
    """A `none` counts as `no checks` only with a merge state that is not `unknown`, and only for
    a request that had a conflict (`strict`); every other request keeps its rule."""

    def run_advance(self, seen, strict=False, record=RECORD, now=NOW, limits=LIMITS):
        with mock.patch.object(ciwait, 'NO_CHECKS_S', None):  # the limit counts
            return ciwait.advance(record, seen, now, limits, True, strict)

    def test_a_request_with_no_conflict_keeps_its_rule(self):
        for merge in ('clean', 'conflict', 'unknown', None):
            with self.subTest(merge=merge):
                seen = {'result': 'none', **({'merge': merge} if merge else {})}
                self.assertEqual(self.run_advance(seen)['result'], 'none')

    def test_a_strict_none_with_a_clean_merge_state_is_no_checks(self):
        checks = self.run_advance({'result': 'none', 'merge': 'clean'}, strict=True)
        self.assertEqual((checks['result'], checks['errors']), ('none', 0))

    def test_a_strict_none_is_no_result_while_the_merge_state_is_unknown(self):
        for seen in ({'result': 'none', 'merge': 'unknown'}, {'result': 'none'}):
            with self.subTest(seen=seen):
                checks = self.run_advance(seen, strict=True)
                self.assertEqual((checks['result'], checks['errors']), (None, 1))
        record = dict(RECORD, checks={'errors': 9})  # the host never answers: the tenth ends it
        checks = self.run_advance({'result': 'none', 'merge': 'unknown'}, True, record)
        self.assertEqual((checks['result'], checks['errors']), ('unknown', 10))

    def test_a_strict_none_with_a_conflict_goes_on_to_the_merge_that_finds_it(self):
        checks = self.run_advance({'result': 'none', 'merge': 'conflict'}, strict=True)
        self.assertEqual((checks['result'], checks['merge']), ('none', 'conflict'))

    def test_no_checks_yet_is_no_error_in_the_first_minutes(self):
        young = dict(RECORD, t=NOW - 10)
        for merge in ('clean', 'conflict', 'unknown'):
            checks = self.run_advance({'result': 'none', 'merge': merge}, True, young)
            self.assertEqual((checks['result'], checks['errors']), (None, 0))

    def test_a_strict_request_keeps_the_other_results(self):
        for seen in ({'result': 'passed', 'merge': 'unknown'},
                     {'result': 'failed', 'failed': 1, 'total': 2, 'merge': 'conflict'},
                     {'result': 'merged'}):
            with self.subTest(seen=seen):
                self.assertEqual(self.run_advance(seen, strict=True)['result'], seen['result'])
        self.assertEqual(self.run_advance({'result': 'pending', 'merge': 'unknown'}, True),
                         {'polled': NOW, 'errors': 0, 'result': None})


class ConfiguredLimits(unittest.TestCase):
    """The caller gives the errors in a row, the delay after an error and the first check."""

    def setUp(self):
        for name, value in (('POLL_S', 60), ('ERROR_POLL_S', None), ('NO_CHECKS_S', None)):
            patcher = mock.patch.object(ciwait, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_retries_are_the_new_lookups_after_an_error(self):
        for retries in (0, 2):
            with self.subTest(retries=retries):
                record, results = dict(RECORD), []
                limits = ciwait.Limits(retries, 0, 300, 4 * HOUR)
                for _ in range(retries + 1):
                    checks = ciwait.advance(record, None, NOW, limits)
                    record, results = dict(record, checks=checks), results + [checks['result']]
                self.assertEqual(results, [None] * retries + ['unknown'])

    def test_the_delay_applies_only_after_an_error(self):
        limits = ciwait.Limits(9, 600, 300, 4 * HOUR)
        for errors, age, due in ((0, 59, False), (0, 60, True), (1, 599, False), (1, 600, True)):
            with self.subTest(errors=errors, age=age):
                record = dict(RECORD, checks={'polled': NOW - age, 'errors': errors})
                self.assertIs(ciwait.poll_due(record, NOW, limits), due)

    def test_the_first_check_waits_for_no_checks(self):
        young = dict(RECORD, t=NOW - 100)
        seen = {'result': 'none', 'merge': 'clean'}
        for wait, result in ((101, None), (100, 'none')):
            with self.subTest(wait=wait):
                checks = ciwait.advance(young, seen, NOW, ciwait.Limits(9, 0, wait, 4 * HOUR))
                self.assertEqual(checks['result'], result)

    def test_the_test_overrides_win(self):
        limits = ciwait.Limits(9, 600, 300, 4 * HOUR)
        record = dict(RECORD, checks={'polled': NOW - 5, 'errors': 1})
        with mock.patch.object(ciwait, 'ERROR_POLL_S', 5):
            self.assertTrue(ciwait.poll_due(record, NOW, limits))
        with mock.patch.object(ciwait, 'NO_CHECKS_S', 0):
            young = dict(RECORD, t=NOW)
            self.assertEqual(ciwait.advance(young, {'result': 'none'}, NOW, limits)['result'],
                             'none')


class FixCheck(unittest.TestCase):
    """The check of a `fixed` of `ci-failed` reads the host once, with the limits of the flow."""

    def test_one_lookup_with_no_answer_says_nothing_of_the_fix(self):
        state = tempfile.mkdtemp(prefix='ap-state-')
        self.addCleanup(shutil.rmtree, state, True)
        patcher = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': state})
        patcher.start()
        self.addCleanup(patcher.stop)
        autopilot_fence.limits(self, host_retries=0)
        rec = {'flow': 'flow-none', 'subject': {'story': 'epic', 'pr': URL}, 'starts': [{'end': 1}]}
        unsure = {'result': 'none', 'merge': 'unknown'}
        with mock.patch.object(decidecheck, 'published', return_value=(None, URL)), \
                mock.patch.object(ciwait, 'look_up', return_value=unsure):
            self.assertEqual(decidecheck.checks_pass(rec, {}), (False, 'pending'))


if __name__ == '__main__':
    unittest.main()

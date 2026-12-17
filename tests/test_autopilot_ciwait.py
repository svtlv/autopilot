"""ciwait: the merge state of a request and the rule for a `none` result of a request that had a
conflict (change c4: a story merges only after the checks of the commit that it merges).

The tests read a parsed answer (`merge_state`), run `look_up` with a fake `gh` program on a
temporary PATH, and call `advance` with its time and its record. No real host, no network.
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
from autopilot_driver import ciwait  # noqa: E402
from test_autopilot import python_tool  # noqa: E402
import autopilot_fakegh  # noqa: E402  (the fake gh)

URL = 'https://github.com/o/r/pull/11'
GLAB_URL = 'https://gitlab.com/o/r/-/merge_requests/11'
NOW = 1_000_000.0
RECORD = {'url': URL, 't': NOW - 600, 'checks': None}  # 600 s after its start: NO_CHECKS_S passed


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

    def run_advance(self, seen, strict=False, record=RECORD, now=NOW):
        with mock.patch.object(ciwait, 'NO_CHECKS_S', 300):
            return ciwait.advance(record, seen, now, True, strict)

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


if __name__ == '__main__':
    unittest.main()

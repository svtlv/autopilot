"""cicommit: the CI record of one commit, and the runner tries of its jobs.

Each test calls `look` as the passes of the conductor do, with its own clock and its own state folder.
`FakeCI` is the host: it keeps the state of the jobs, and it does what the driver asked for. The tests of
`Shared` run with a fake GitHub and with a fake GitLab. No real host, no process.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import cihost, cicommit, ciwait, common, conductrec, retry  # noqa: E402
from autopilot_fakegh import FakeCI, http_error  # noqa: E402

FLOW, SHA, OLD = 'flow-ci', 'a' * 40, 'b' * 40
NOW = 1_000_000.0
MINUTE, HOUR = 60, 3600
# short limits, so a test needs few passes: a try waits 5 passes, and the next one comes 2 later
LIMITS = {'runner_wait': '5m', 'runner_retry_delay': '2m', 'ci_wait': '1h'}


class Killed(BaseException):
    """The conductor was killed at a crash point."""


class CommitCase(unittest.TestCase):
    TOOL = 'gh'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = NOW
        for patcher in (
                mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(Path(tmp.name) / 'state')}),
                mock.patch.object(common, 'now', lambda: self.now),
                mock.patch.object(ciwait, 'POLL_S', MINUTE),
                mock.patch.object(ciwait, 'ERROR_POLL_S', None),
                mock.patch.object(ciwait, 'NO_CHECKS_S', None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        autopilot_fence.limits(self, **LIMITS)
        common.write_json(common.flow_dir(FLOW, create=True) / 'flow.json',
                          {'flow': FLOW, 'repo': tmp.name})

    def host(self, **jobs):
        """The request has these jobs, and the wait of its commit starts now."""
        self.ci = FakeCI(self, self.TOOL, SHA, **jobs)
        self.look(0)

    def look(self, after=MINUTE, **kwargs):
        """One pass `after` seconds later. The requests that the host got: [(operation, job)]."""
        self.now += after
        self.entry = cicommit.look(FLOW, '1', self.ci.url, SHA, **kwargs)
        return self.ci.settle()

    def passes(self, minutes):
        """The requests of the passes of the next `minutes`, one each minute, until a result."""
        sent = []
        for _ in range(minutes):
            sent += [op for op, _name in self.look()]
            if self.entry['result']:
                break
        return sent

    def kill_at(self, point, after=MINUTE):
        """One pass that ends at the crash point. The requests that the host got."""
        def crash(name):
            if name == point:
                raise Killed
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            self.look(after)
        return self.ci.settle()

    def tries(self, name='mac'):
        """The tries of the job in retry.json: [True for each one that failed]."""
        key = cicommit.key_of(cihost.Check(name, '', run='5'))
        entries = (common.read_json(common.flow_dir(FLOW) / retry.TRIES_FILE) or {})['entries']
        return [item['failed'] is not None for item in entries[f'runner|1|{SHA}:{key}']['tries']]

    def saved_job(self):
        """The one job in the saved record of the commit."""
        job, = conductrec.commit(conductrec.read(FLOW), SHA)['jobs'].values()
        return job

    def problems(self):
        return [(note['state'], note['names']) for note in retry.problems(FLOW).values()]

    def names(self, key):
        return [row['name'] for row in self.entry[key]]

    def saved(self):
        return conductrec.commit(conductrec.read(FLOW), SHA)

    def go_silent(self, how):
        """The host gives no answer for SHA from now on."""
        if how == 'another head':
            self.ci.sha = OLD
            self.ci.serve()
        else:
            self.ci.host.serve('error')
        network = 'off' if how == 'no network' else 'on'
        return mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': network})


class Shared:
    """The cases that are the same for the two hosts."""

    def test_the_record_names_each_check_and_the_history_of_a_job(self):
        self.host(linux='passed', mac='queued')
        self.assertEqual(self.passes(9), ['cancel', 'retry'])
        self.ci.put('mac', 'failed')
        self.passes(1)
        job = self.saved_job()
        self.assertEqual((job['name'], job['result'], len(job['tries']), job['earlier']),
                         ('mac', 'failed', 2, []))
        self.assertEqual((self.names('passed'), self.names('failures')), (['linux'], ['mac']))

    def test_try_again_keeps_the_name_the_result_and_the_earlier_tries(self):
        self.host(linux='passed', mac='queued')
        self.passes(30)
        old = self.saved_job()
        self.assertEqual(len(old['tries']), 3)
        job, = cicommit.reset(FLOW, '1', self.ci.url, SHA)['jobs'].values()
        self.assertEqual((job['name'], job['result'], job['tries'], job['earlier']),
                         ('mac', None, [], old['tries']))
        self.ci.put('mac', 'passed')
        self.passes(1)
        job, = cicommit.reset(FLOW, '1', self.ci.url, SHA)['jobs'].values()
        self.assertEqual((job['result'], job['earlier']), ('passed', old['tries']))

    def test_a_requeue_keeps_the_history_that_the_retry_rule_loses(self):
        self.host(linux='passed', mac='queued')
        self.passes(9)
        old = conductrec.commit(conductrec.read(FLOW), SHA)
        retry.drop_subjects(FLOW, {'1'})  # a requeue drops the tries before it renews the record
        job, = cicommit.new_record(old['url'], old)['jobs'].values()
        self.assertEqual((job['name'], job['tries'], len(job['earlier'])), ('mac', [], 2))

    def test_a_missing_approval_is_a_fact_and_no_problem(self):
        self.host(mac='passed')
        self.ci.review = True
        self.ci.serve()
        self.passes(1)
        self.assertEqual((self.entry['result'], self.entry['review'], self.problems()),
                         ('passed', True, []))

    def test_an_old_record_reads_as_empty_and_try_again_copies_its_tries(self):
        self.host(mac='lost')
        self.passes(3)
        entry = conductrec.commit(conductrec.read(FLOW), SHA)
        job, = entry['jobs'].values()
        for key in ('name', 'result', 'tries', 'earlier'):  # a driver with no history wrote it
            del job[key]
        for key in ('passed', 'failures', 'review'):
            del entry[key]
        conductrec.update_commit(FLOW, SHA, entry)
        old = conductrec.commit(conductrec.read(FLOW), SHA)
        self.assertEqual((old['passed'], old['failures'], old['review']), ([], [], False))
        job, = cicommit.reset(FLOW, '1', self.ci.url, SHA)['jobs'].values()
        self.assertEqual((job['name'], job['result'], len(job['earlier'])), (None, None, 2))

    def test_a_job_that_stays_in_the_queue_is_unavailable_after_its_tries(self):
        self.host(linux='passed', mac='queued')
        self.assertEqual(self.passes(5), [])  # `runner_wait` counts from the first read
        self.assertEqual(self.passes(1), ['cancel'])
        self.assertEqual(self.passes(2), [])  # `runner_retry_delay`, from the read of the failure
        self.assertEqual(self.passes(1), ['retry'])
        self.assertEqual(self.passes(9), ['cancel', 'retry'])
        self.assertEqual(self.passes(6), [])  # the last try stays in the queue of the host
        self.assertEqual((self.entry['result'], self.names('unavailable')), ('unavailable', ['mac']))
        self.assertEqual((self.ci.jobs['mac']['state'], self.tries()), ('queued', [True] * 3))
        self.assertEqual(self.problems(), [('open', ['mac'])])
        self.assertLess(self.now - NOW, HOUR)  # the end of the wait is not the reason

    def test_a_job_that_runs_for_a_long_time_gets_no_request(self):
        self.host(mac='runs')
        self.assertEqual(self.passes(15), [])
        self.ci.put('mac', 'passed')
        self.assertEqual((self.passes(1), self.entry['result'], self.entry['jobs']),
                         ([], 'passed', {}))

    def test_a_retry_that_gets_a_runner(self):
        self.host(linux='passed', mac='queued')
        self.assertEqual(self.passes(9), ['cancel', 'retry'])
        self.ci.put('mac', 'runs')
        self.assertEqual(self.passes(10), [])
        self.assertIsNone(self.entry['result'])
        self.ci.put('mac', 'passed')
        self.passes(1)
        self.assertEqual((self.entry['result'], self.tries(), self.problems()),
                         ('passed', [True, False], []))

    def test_a_job_that_the_host_cancels_each_time(self):
        for state in ('lost', 'cancelled'):  # with no runner, and while it ran
            with self.subTest(state=state):
                self.setUp()
                self.host(linux='passed', mac=state)
                for _ in range(2):
                    self.assertEqual(self.passes(3), ['retry'])
                    self.ci.put('mac', state)
                self.assertEqual(self.passes(1), [])
                self.assertEqual((self.entry['result'], self.tries()), ('unavailable', [True] * 3))

    def test_the_limits_of_the_config(self):
        autopilot_fence.limits(self, runner_retries=1, runner_retry_delay='0s', runner_wait='2m')
        self.host(mac='queued')
        self.assertEqual(self.passes(3), ['cancel'])
        self.assertEqual(self.passes(1), ['retry'])
        self.assertEqual((self.passes(9), self.entry['result']), ([], 'unavailable'))

    def test_the_end_of_the_wait_after_a_restart(self):
        self.host(linux='runs', mac='waits')
        self.passes(40)
        conductrec.update_story(FLOW, '1', stage='ran', ci=None)  # a new story record
        conductrec.update(FLOW, pid=None, restarts=1)
        self.assertEqual(self.passes(19), [])
        self.assertIsNone(self.entry['result'])
        self.passes(1)
        self.assertEqual((self.now - NOW, self.entry['t']), (HOUR, NOW))
        self.assertEqual((self.entry['result'], self.names('unfinished')),
                         ('unfinished', ['linux', 'mac']))

    def test_no_request_goes_out_after_the_end_of_the_wait(self):
        for state, result in (('lost', 'unavailable'), ('queued', 'unfinished')):
            with self.subTest(state=state):
                self.setUp()
                self.host(linux='passed', mac='waits')
                self.look(HOUR - 12 * MINUTE)
                self.ci.put('mac', state)
                self.look()
                self.assertEqual(self.look(11 * MINUTE), [])  # a request is due since minutes
                self.assertEqual((self.entry['result'], self.tries()),
                                 (result, [state == 'lost']))

    def test_no_request_goes_out_beside_a_failed_check(self):
        for state in ('queued', 'lost'):
            with self.subTest(state=state):
                self.setUp()
                self.host(linux='failed', win='runs', mac=state)  # the check that runs keeps the wait
                self.assertEqual((self.passes(8), self.entry['result']), ([], None))
                self.ci.put('win', 'passed')
                self.assertEqual((self.passes(1), self.entry['result']), ([], 'failed'))

    def test_a_temporary_error_sends_the_same_try_again(self):
        self.host(mac='lost')
        self.ci.error = http_error(502)
        self.ci.serve()
        self.assertEqual(self.passes(5), ['retry'] * 3)
        self.assertEqual(self.tries(), [True, False])
        self.ci.error = None
        self.ci.serve()
        self.assertEqual((self.passes(1), self.passes(4)), (['retry'], []))
        self.assertEqual(self.tries(), [True, False])

    def test_a_refusal_counts_only_when_the_next_read_shows_no_effect(self):
        for works, result in ((False, 'unavailable'), (True, None)):
            with self.subTest(works=works):
                self.setUp()
                self.host(mac='lost')
                self.ci.error, self.ci.works = http_error(403), works
                self.ci.serve()
                self.assertEqual(self.passes(3), ['retry'])
                self.assertIsNone(self.entry['result'])
                self.assertEqual((self.passes(1), self.entry['result']), ([], result))
                self.assertEqual(self.problems(), [] if works else [('open', ['mac'])])

    def test_a_refused_cancel_ends_the_tries(self):
        self.host(mac='queued')
        self.ci.error = http_error(403)
        self.ci.serve()
        self.assertEqual((self.passes(9), self.entry['result']), (['cancel'], 'unavailable'))

    def test_a_job_that_gets_its_runner_before_the_cancel_is_not_cancelled(self):
        self.host(mac='queued')
        self.passes(5)
        read = cihost.read

        def first_read(*args):
            seen = read(*args)
            self.ci.put('mac', 'runs')  # a runner takes the job after this read
            return seen
        with mock.patch.object(cihost, 'read', first_read):
            self.assertEqual(self.look(), [])
        self.assertEqual(self.passes(8), [])

    def test_a_read_before_the_cancel_with_no_proof_sends_nothing(self):
        for second in (None, cihost.Read('open', 'clean', OLD, 'master')):
            with self.subTest(second=second):
                self.setUp()
                self.host(mac='queued')
                self.passes(5)
                first = cihost.read(self.ci.url)
                with mock.patch.object(cihost, 'read', side_effect=[first, second]) as read:
                    self.assertEqual(self.look(), [])
                self.assertEqual((read.call_count, self.saved_job()['intent']), (2, None))
                self.assertEqual(self.passes(1), ['cancel'])

    def test_a_kill_at_a_request_gives_one_effect_and_one_try(self):
        for op, number, tries in (('cancel', 1, [True]), ('retry', 2, [True, False])):
            for point in ('cicommit.intent', 'cicommit.requested'):
                with self.subTest(op=op, point=point):
                    self.setUp()
                    self.host(linux='passed', mac='queued' if op == 'cancel' else 'lost')
                    self.passes(5 if op == 'cancel' else 2)
                    sent = [name for name, _job in self.kill_at(point)]
                    self.assertEqual(sent, [] if point == 'cicommit.intent' else [op])
                    job = self.saved_job()
                    self.assertEqual((job['try'], job['intent']['op'], job['intent']['try']),
                                     (number, op, number))
                    sent += [name for name, _job in self.look()]
                    self.assertEqual((sent, self.look()), ([op], []))
                    self.assertEqual((self.tries(), self.saved_job()['intent']), (tries, None))

    def test_a_final_result_stays_with_no_read(self):
        self.host(mac='passed')
        self.passes(1)
        self.ci.put('mac', 'failed')
        self.ci.host.calls()
        self.look(HOUR)
        self.assertEqual((self.entry['result'], self.ci.host.calls()), ('passed', []))

    def test_a_forced_read_replaces_the_result_and_keeps_the_start_and_the_tries(self):
        self.host(linux='passed', mac='queued')
        self.passes(30)
        self.assertEqual(self.entry['result'], 'unavailable')
        self.ci.put('mac', 'passed')
        self.assertEqual(self.look(1), [])
        self.assertEqual(self.entry['result'], 'unavailable')
        self.assertEqual(self.look(1, force=True), [])
        self.assertEqual((self.entry['result'], self.entry['t'], self.tries()),
                         ('passed', NOW, [True] * 3))
        self.assertEqual(self.problems(), [('solved', ['mac'])])
        self.assertEqual(conductrec.commit(conductrec.read(FLOW), SHA), self.entry)

    def test_a_forced_read_counts_no_try_and_sends_no_request(self):
        self.host(mac='lost')
        self.passes(2)
        self.assertEqual(self.look(10 * MINUTE, force=True), [])  # a retry is due
        self.assertEqual((self.entry['result'], self.tries()), (None, [True]))
        self.assertEqual(self.passes(1), ['retry'])

    def test_a_forced_read_makes_no_record_of_a_job_that_never_waited(self):
        self.host(mac='passed')
        self.ci.put('mac', 'lost')
        self.assertEqual(self.look(1, force=True), [])
        self.assertEqual(self.entry['jobs'], {})

    def test_a_forced_read_with_no_answer_keeps_the_result(self):
        self.host(mac='passed')
        self.passes(1)
        self.ci.host.serve('error')
        self.look(force=True)
        self.assertEqual((self.entry['result'], self.entry['errors']), ('passed', 1))
        self.assertFalse(self.entry['offline'])
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            self.look(force=True)  # an offline read counts nothing
        self.assertEqual((self.entry['result'], self.entry['errors'], self.entry['offline']),
                         ('passed', 1, True))

    def test_a_forced_read_of_another_head_keeps_a_result_that_permits_no_merge(self):
        for state, result in (('failed', 'failed'), ('passed', None)):
            with self.subTest(state=state):
                self.setUp()
                self.host(mac=state)
                self.passes(1)
                self.ci.sha = OLD  # the user pushed a commit
                self.ci.serve()
                self.look(force=True)
                self.assertEqual(self.entry['result'], result)
                self.assertLess(self.now - NOW, HOUR)

    def test_a_fresh_read_with_no_answer_drops_the_result_and_keeps_the_tries(self):
        for how, cause in (('error', 'no-answer'), ('another head', 'other-head'),
                           ('no network', '')):
            with self.subTest(how=how):
                self.setUp()
                self.host(linux='passed', mac='lost')
                self.assertEqual(self.passes(3), ['retry'])
                self.ci.put('mac', 'passed')
                self.passes(1)
                old = self.saved()
                self.assertEqual((old['result'], self.tries()), ('passed', [True, False]))
                with self.go_silent(how):
                    self.assertEqual(self.look(1, fresh=True), [])
                new, off = self.saved(), how == 'no network'
                self.assertIsNone(self.entry)
                # no read gives a merge state of this commit, also not the read of another head
                self.assertEqual((new['result'], new['passed'], new['merge']),
                                 (None, [], 'unknown'))
                self.assertEqual((new['cause'], new['offline'], new['lost']),
                                 (cause, off, self.now if off else None))
                self.assertEqual((new['errors'], new['t'], new['jobs'], self.tries()),
                                 (0, old['t'], old['jobs'], [True, False]))

    def test_only_the_normal_reads_count_the_failures_of_the_host(self):
        autopilot_fence.limits(self, **LIMITS, host_retries=1, host_retry_delay='2m')
        self.host(mac='passed')
        self.passes(1)
        self.ci.host.serve('error')
        for fresh, errors, result in ((True, 0, None), (False, 1, None), (True, 1, None),
                                      (False, 2, 'unknown')):
            self.look(2 * MINUTE, fresh=fresh)
            self.assertEqual((self.saved()['errors'], self.saved()['result']), (errors, result))
        self.look(fresh=True)  # it uses no stored result, also not `unknown`
        self.assertEqual((self.entry, self.saved()['result']), (None, None))

    def test_a_fresh_read_with_no_network_starts_the_loss_and_does_not_end_it(self):
        autopilot_fence.limits(self, **LIMITS, network_wait='3m')
        self.host(mac='passed')
        self.passes(1)
        with self.go_silent('no network'):
            start = self.now + MINUTE
            for _ in range(4):
                self.look(fresh=True)
                self.assertEqual((self.entry, self.saved()['result'], self.saved()['lost']),
                                 (None, None, start))
            self.look()
        self.assertEqual((self.entry['result'], self.entry['cause']), ('unknown', ciwait.NO_NETWORK))

    def test_a_fresh_read_with_an_answer_saves_it_and_sends_no_request(self):
        for state, result in (('passed', 'passed'), ('failed', 'failed'), ('runs', None),
                              ('lost', None)):
            with self.subTest(state=state):
                self.setUp()
                self.host(mac='passed')
                self.passes(1)
                self.ci.put('mac', state)
                self.assertEqual(self.look(10 * MINUTE, fresh=True), [])
                self.assertEqual((self.entry['result'], self.entry['t'], self.entry['jobs']),
                                 (result, NOW, {}))
                self.assertEqual(self.saved(), self.entry)

    def test_a_result_that_is_older_than_the_wait_of_the_story_is_read_again(self):
        self.host(mac='failed')
        self.passes(1)
        self.ci.put('mac', 'passed')  # a person started the job again: no new commit
        self.look(HOUR, since=NOW)
        self.assertEqual(self.entry['result'], 'failed')  # it was read after `since`
        self.look(HOUR, since=self.now)
        self.assertEqual((self.entry['result'], self.entry['t']), ('passed', NOW))
        self.ci.put('mac', 'failed')
        self.look(HOUR, since=self.now)
        self.assertEqual(self.entry['result'], 'passed')  # a result that permits the merge stays

    def test_a_story_with_no_request_ends_in_unknown_also_with_no_network(self):
        self.host(mac='passed')
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            autopilot_fence.limits(self, host_retries=1)
            for errors, result in ((0, None), (1, None), (2, 'unknown')):
                entry = cicommit.look(FLOW, '1', None, SHA)
                self.now += HOUR
                self.assertEqual((entry['result'], entry['errors'], entry['offline']),
                                 (result, errors, False))

    def test_a_lost_network_ends_after_network_wait_of_awake_time(self):
        autopilot_fence.limits(self, **LIMITS, network_wait='1h')
        self.host(mac='passed')
        self.ci.host.serve('error')
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            self.look()
            self.look(3 * HOUR)  # the machine slept: this time does not count
            for _ in range(59):
                self.look()
            self.assertEqual((self.entry['result'], self.entry['offline']), (None, True))
            self.look()
            self.assertEqual((self.entry['result'], self.entry['cause']),
                             ('unknown', ciwait.NO_NETWORK))
            self.look(since=self.now + 1)  # a new wait has its own start
            self.assertEqual((self.entry['result'], self.entry['lost']), (None, self.now))
        self.ci.serve()
        self.look()
        self.assertEqual((self.entry['result'], self.entry['lost']), ('passed', None))

    def test_a_skipped_check_permits_the_merge_when_the_host_accepts_it_or_it_is_optional(self):
        for jobs, refuses, result, skipped in (
                ({'build': 'skipped'}, False, 'skipped', [('build', True)]),
                ({'build': 'skipped'}, True, 'skip-refused', [('build', True)]),
                ({'build': 'passed', 'docs': 'skipped'}, True, 'passed', [('docs', False)])):
            with self.subTest(jobs=jobs, refuses=refuses):
                self.setUp()
                self.host(**jobs)
                self.ci.optional, self.ci.refuses = {'docs'}, refuses
                self.ci.serve()
                self.passes(1)
                self.assertEqual((self.entry['result'], [(row['name'], row['required'])
                                                         for row in self.entry['skipped']]),
                                 (result, skipped))

    def test_the_checks_of_another_head_are_no_proof(self):
        self.host(mac='passed')
        self.ci.sha = OLD
        self.ci.serve()
        self.assertEqual(self.passes(59), [])
        self.assertEqual((self.entry['result'], self.entry['cause']), (None, 'other-head'))
        self.passes(1)
        self.assertEqual((self.entry['result'], self.entry['cause']), ('unknown', 'other-head'))

    def test_a_missing_host_tool_is_no_proof(self):
        autopilot_fence.limits(self, host_retries=1)
        self.host(mac='passed')
        with mock.patch.object(common, 'run_quiet', return_value=(None, 'no such file')):
            for result in (None, 'unknown'):
                self.look(HOUR / 4)
                self.assertEqual(self.entry['result'], result)

    def test_try_again_starts_the_wait_and_the_tries_again(self):
        self.host(linux='passed', mac='queued')
        self.passes(30)
        self.ci.put('mac', 'lost')
        self.entry = cicommit.reset(FLOW, '1', self.ci.url, SHA)
        self.assertEqual((self.entry['result'], self.entry['t']), (None, self.now))
        self.assertEqual(self.passes(3), ['retry'])
        self.assertEqual(self.tries(), [True, False])
        self.ci.put('mac', 'passed')
        self.passes(1)
        self.assertEqual((self.entry['result'], self.problems()), ('passed', [('solved', ['mac'])]))

    def test_an_old_record_gives_its_start_and_not_its_result(self):
        self.ci, begun = FakeCI(self, self.TOOL, SHA, mac='failed'), NOW - HOUR / 2
        old = {'url': self.ci.url, 't': begun, 'checks': {'result': 'passed', 'errors': 9}}
        for change, start in (({'sha': SHA}, begun), ({}, begun),  # {}: a record with no sha
                              ({'sha': OLD}, None), ({'sha': SHA, 'url': 'x'}, None)):
            with self.subTest(change=change):
                conductrec.update(FLOW, commits={})
                conductrec.update_story(FLOW, '1', ci={**old, **change})
                self.look(0)
                self.assertEqual(self.entry['t'], start or self.now)
                # an old start: the read is due at once, and it gives the result of now
                self.assertEqual((self.entry['result'], self.entry['errors']),
                                 ('failed' if start else None, 0))

    def test_a_new_request_for_the_same_commit_keeps_the_start_and_the_tries(self):
        self.host(mac='lost')
        self.passes(3)
        self.ci.url = self.ci.url[:-1] + '2'
        self.look()
        self.assertEqual((self.entry['url'], self.entry['t'], self.tries()),
                         (self.ci.url, NOW, [True, False]))

    def test_the_record_keeps_that_the_request_had_a_conflict(self):
        self.host(mac='runs')
        self.look(strict=True)
        self.look()
        self.assertTrue(self.entry['strict'])


class Github(Shared, CommitCase):

    def test_a_run_is_cancelled_only_when_each_open_job_waits_for_a_runner(self):
        self.host(linux='runs', mac='queued')
        self.assertEqual(self.passes(8), [])
        self.ci.put('linux', 'passed')
        self.assertEqual(self.look(), [('cancel', None)])

    def test_a_copied_job_is_not_a_new_failure(self):
        self.host(linux='lost', mac='lost')
        self.assertEqual([self.look() for _ in range(3)][-1], [('retry', 'linux')])
        self.assertEqual(self.passes(4), [])  # one job of a run: `mac` waits for the end of the run
        self.assertEqual(self.tries('mac'), [True])
        self.ci.put('linux', 'passed')
        self.assertEqual(self.look(), [('retry', 'mac')])
        self.ci.put('mac', 'passed')
        self.passes(1)
        self.assertEqual((self.entry['result'], self.tries('mac')), ('passed', [True, False]))

    def test_a_rerun_of_another_job_does_not_end_the_tries(self):
        self.host(linux='passed', mac='lost')
        self.passes(2)
        self.assertEqual(self.kill_at('cicommit.intent'), [])
        self.ci.rerun('linux')  # by a person: `mac` is a copy in the new attempt
        self.ci.put('linux', 'passed')
        self.assertEqual(self.passes(5), [])  # the host started nothing for this try
        self.assertEqual(self.passes(4), ['retry'])
        self.assertEqual(self.tries(), [True, True, False])


class NextRead(CommitCase):

    def notes(self):
        log = common.flow_dir(FLOW) / 'decisions.jsonl'
        return [d['next_try'] for d in common.read_jsonl(log) if d.get('next_try')]

    def test_a_failed_host_read_has_one_note_with_the_time_of_the_next_one(self):
        autopilot_fence.limits(self, **LIMITS, host_retries=5, host_retry_delay='5m')
        self.host(mac='runs')
        self.ci.host.serve('error')
        self.look()
        first = self.now + 5 * MINUTE
        self.assertEqual((self.entry['result'], self.entry['errors'], self.entry['next']),
                         (None, 1, first))
        for _ in range(3):  # no read is due; each pass reads the record again, as after a restart
            self.look()
        self.assertEqual(self.notes(), [['host', '1', SHA, first]])
        self.look(2 * MINUTE)  # the next try fails too
        self.assertEqual(self.notes()[1], ['host', '1', SHA, self.now + 5 * MINUTE])
        self.ci.serve()
        self.look(5 * MINUTE)
        self.assertEqual((self.entry['errors'], self.entry['next'], len(self.notes())),
                         (0, None, 2))


    def test_an_offline_read_records_no_next_try(self):
        autopilot_fence.limits(self, **LIMITS, host_retries=5, host_retry_delay='5m')
        self.host(mac='runs')
        self.ci.host.serve('error')
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}):
            self.look()
        self.assertEqual((self.entry['offline'], self.entry['next'], self.notes()),
                         (True, None, []))


class MergedRequest(CommitCase):
    """A merged request permits the merge of a commit only with proof that its merged head contains
    the commit. The repository is real: `published` is the commit, `later` comes after it and
    `other` does not have it. `origin` holds the heads of two requests that the repository does not
    have."""

    URL = 'https://github.com/o/r/pull/7'

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, host_retries=1, host_retry_delay='1m')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.repo, origin, clone = root / 'repo', root / 'origin.git', root / 'clone'
        self.git(root, 'init', '-q', '--bare', str(origin))
        self.git(root, 'init', '-q', str(self.repo))
        base = self.commit(self.repo, 'base')
        self.published = self.commit(self.repo, 'published')
        self.later = self.commit(self.repo, 'later')
        self.git(self.repo, 'checkout', '-q', base)
        self.other = self.commit(self.repo, 'other')
        self.git(self.repo, 'remote', 'add', 'origin', str(origin))
        self.git(root, 'clone', '-q', str(self.repo), str(clone))
        self.host_only = {}
        for number, start in ((7, self.published), (8, self.other)):
            self.git(clone, 'checkout', '-q', start)
            self.host_only[number] = self.commit(clone, f'only on the host {number}')
            self.git(clone, 'push', '-q', str(origin), f'HEAD:refs/pull/{number}/head')
        common.write_json(common.flow_dir(FLOW) / 'flow.json',
                          {'flow': FLOW, 'repo': str(self.repo)})

    def git(self, folder, *argv):
        done = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.org', *argv],
                              cwd=folder, check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, folder, message):
        self.git(folder, 'commit', '-q', '--allow-empty', '-m', message)
        return self.git(folder, 'rev-parse', 'HEAD')

    def read(self, head, number=7, folder=True, again=False):
        """(result, cause, errors) after one read of a merged request that shows head. folder:
        the worktree of the story is there. again: one more read of the same record."""
        url = self.URL[:-1] + str(number)
        if not again:
            cicommit.reset(FLOW, '1', url, self.published)
        self.now += MINUTE
        with mock.patch.object(cihost, 'read', return_value=cihost.Read('merged', head=head)):
            entry = cicommit.look(FLOW, '1', url, self.published,
                                  str(self.repo) if folder else str(self.repo) + '-gone')
        return entry['result'], entry['cause'], entry['errors']

    def test_a_merged_head_that_has_the_commit_permits_the_merge(self):
        for name, head in (('the commit', self.published), ('after it', self.later),
                           ('only on the host', self.host_only[7])):
            with self.subTest(name):
                self.assertEqual(self.read(head), ('merged', '', 0))
        self.assertEqual(self.read(self.later, folder=False), ('merged', '', 0))  # the flow repo

    def test_a_merged_head_that_lacks_the_commit_reads_as_closed(self):
        self.assertEqual(self.read(self.other), ('closed', '', 0))
        self.assertEqual(self.read(self.host_only[8], number=8), ('closed', '', 0))

    def test_no_head_and_an_unreadable_head_never_permit_the_merge(self):
        for name, head in (('no head', ''), ('a head that nobody has', 'f' * 40)):
            with self.subTest(name):
                self.assertEqual(self.read(head), (None, ciwait.NO_ANSWER, 1))
                self.assertEqual(self.read(head, again=True), ('unknown', ciwait.NO_ANSWER, 2))


class Gitlab(Shared, CommitCase):
    TOOL = 'glab'

    def test_a_job_is_cancelled_alone_beside_a_job_that_runs(self):
        self.host(linux='runs', mac='queued')
        self.assertEqual(self.passes(9), ['cancel', 'retry'])
        self.assertEqual(self.ci.jobs['linux']['state'], 'runs')

    def test_a_permitted_failure_does_not_stop_a_retry(self):
        self.host(lint='failed', mac='lost')
        self.ci.permitted = {'lint'}
        self.ci.serve()
        self.assertEqual(self.passes(3), ['retry'])
        self.ci.put('mac', 'passed')
        self.passes(1)
        self.assertEqual((self.entry['result'], self.names('permitted')), ('passed', ['lint']))


if __name__ == '__main__':
    unittest.main()

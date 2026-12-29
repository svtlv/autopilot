"""The recovery of a flow, proved with five whole flows (Story 9 of the retry epic).

Each test runs the real driver from `design start` to its end: real Git and a bare remote, the plan
and run sessions under their supervisors, the publish, the CI wait, the merge and `AP report`. The
fake programs are those of `test_autopilot_conductor_end_git`, but the `gh` is
`autopilot_fakegh.flow_gh`: its CI jobs change as a script says, and it does the `cancel` and the
`rerun` of the driver.

    conflict ─────► the driver resolves it ──────────► final request, the report lists the conflict
    two retries ──► cancel, rerun, rerun ────────────► final request, the report has the three tries
    canceled run ─► the wait ends, the story blocks ─► the other story merges, draft, problems
    requeue ──────► a new conductor ─────────────────► `complete`
    stop answer ──► the flow stops ──────────────────► `stopped`, no request

Note: each test also reads the report: each problem has its tries and its action for the owner.

The conductor runs in the test process (`EndGitCase`), but the requeue starts a real one. It starts
real processes and makes real repositories, so the file is in INTEGRATION of scripts/run_tests.py.
"""
import json
import os
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402  (the state mirror and the watchdog are off in tests)
from autopilot_driver import conductasks, conductrec, flows, questions, reportfacts, retry  # noqa: E402
from autopilot_fakegh import FlowCI, flow_gh  # noqa: E402
from test_autopilot_conductor_end_git import (  # noqa: E402
    CATALOG, CHAIN, PARALLEL, SETUPS, WAIT_S, EndGitCase)
from test_autopilot_steps import EPIC, request_tool  # noqa: E402

# two stories that write the same file: the second merge has a conflict
SOURCES = {sid: {'src/sources.py': f"{name} = ['{name.lower()}']\n"}
           for sid, name in (('1', 'RSS'), ('2', 'TELEGRAM'))}


class RecoveryFlows(EndGitCase):

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        request_tool(base / 'bin', 'gh', flow_gh())  # in place of the `gh` of EndGitCase
        self.ci_script, self.ci_state = base / 'ci-script.json', base / 'ci-state.json'
        autopilot_fence.limits(self, runner_retries=2, runner_retry_delay='0s', runner_wait='1m',
                               ci_wait='15m')
        self.setenv(FAKE_CI_SCRIPT=str(self.ci_script), FAKE_CI_STATE=str(self.ci_state),
                    AUTOPILOT_CONFIG=os.environ['AUTOPILOT_CONFIG'])

    def setenv(self, **values):
        """Set variables for the conductor of this process and for each driver command."""
        self.env.update(values)
        patcher = mock.patch.dict(os.environ, values)
        patcher.start()
        self.addCleanup(patcher.stop)

    def jobs(self, **scripts):
        """The CI jobs of the requests of a story: s1={job name: [its states]} for story 1."""
        self.ci_script.write_text(json.dumps(
            {f'-{key[1:]}-': jobs for key, jobs in scripts.items()}), encoding='utf-8')

    def requests(self):
        """The requests that the host has, in the order of their creation."""
        path = Path(self.env['FAKE_PR_STATE'])
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else []

    def report(self):
        return self.ap('report', '--flow', self.flow)

    def notes_of(self, report):
        """The problem rows of the report but the ones of the clean-up, which have no tries."""
        return [row for row in report['problems'] if row['class'] != 'cleanup']

    def kept_of(self, report):
        """The subjects of the problem rows of the clean-up."""
        return sorted(row['subject'] for row in report['problems'] if row['class'] == 'cleanup')

    def problems_of(self, report):
        """[(class, story, state)] of `notes_of`. Each one has its tries and its action, and the
        action of an open one is a line of the owner."""
        for row in self.notes_of(report):
            self.assertTrue(row['tries'] and row['count'] and row['action'], row)
            if row['state'] == retry.OPEN:
                self.assertIn(row['action'], report['owner_actions'])
        return sorted((row['class'], row['subject'], row['state']) for row in self.notes_of(report))

    def assert_final_request(self, report, draft):
        """The report names the one request of the epic, with its draft state."""
        [final] = [pr for pr in self.requests() if pr['head'] == EPIC]
        self.assertEqual((report['pull_request']['url'], report['pull_request']['draft']),
                         (final['url'], draft))
        self.assertEqual(final['draft'], draft)

    def checks_of(self, report):
        return sorted((row['story'], row['name'], row['state']) for row in report['checks'])

    def done(self):
        return {'flow': self.flow, 'conductor': 'done'}

    # 1 ------------------------------------------------------------------------------------------

    def test_a_conflict_is_resolved_and_the_report_lists_it(self):
        self.begin(SOURCES, PARALLEL)
        self.assertEqual(self.passes(), self.done())
        report = self.report()
        [conflict] = report['conflicts']
        self.assertIn(conflict['story'], ('1', '2'))
        self.assertTrue(conflict['resolved'])
        self.assertEqual((report['result'], report['owner_actions']), ('complete', []))
        self.assertEqual(self.problems_of(report), [])
        self.assertEqual(self.checks_of(report), [
            (sid, 'compile', 'passed') for sid in ('1', '2', 'epic')])
        self.assert_final_request(report, draft=False)
        self.assert_flow_done()

    # 2 ------------------------------------------------------------------------------------------

    def test_two_runner_retries_reach_the_final_request(self):
        self.jobs(s1={'compile': ['queued', 'lost', 'passed']})
        real = retry.limit

        def limit(step, field, flow):  # the config takes no `runner_wait` below 1 minute
            return 0 if (step, field) == ('runner', 'wait') else real(step, field, flow)
        patcher = mock.patch.object(retry, 'limit', limit)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.begin({'1': CATALOG, '2': SETUPS})
        self.assertEqual(self.passes(), self.done())
        # the job waited in the queue (a cancel), then got no runner, then passed
        sha = self.step_info('1')['published_sha']
        self.assertEqual(FlowCI(self.ci_state).sent,
                         [['cancel', sha], ['rerun', sha], ['rerun', sha]])
        report = self.report()
        [job] = report['ci_retries']
        self.assertEqual((job['story'], job['commit'], job['name'], job['count'], job['result']),
                         ('1', sha, 'compile', 3, 'passed'))
        self.assertEqual(len([t for t in job['tries'] if t]), 3)
        self.assertEqual((report['result'], self.problems_of(report), report['owner_actions']),
                         ('complete', [], []))
        self.assert_final_request(report, draft=False)
        self.assert_flow_done()

    # 3 and 4 ------------------------------------------------------------------------------------

    def canceled_run(self):
        """A flow whose story 1 has a CI run that somebody cancels each time. It ends with the draft
        request of story 2. The report."""
        self.jobs(s1={'compile': ['cancelled']})
        self.begin({'1': CATALOG, '2': SETUPS}, PARALLEL)
        self.assertEqual(self.passes(), self.done())
        return self.report()

    def test_a_canceled_run_ends_the_wait_and_the_other_story_goes_on(self):
        report = self.canceled_run()
        one, two = self.step_info('1'), self.step_info('2')
        self.assertEqual((one['state'], one['no_proof'], two['state']),
                         ('blocked', one['published_sha'], 'done'))
        # the driver stopped the wait after its tries, long before `ci_wait`
        self.assertEqual(self.commit_record('1')['result'], 'unavailable')
        self.assertEqual(len(FlowCI(self.ci_state).sent), 2)
        self.assertEqual((report['result'], self.problems_of(report)),
                         ('incomplete', [('ci', '1', 'open'), ('runner', '1', 'open')]))
        for row in self.notes_of(report):
            self.assertIn(one['pr'], row['action'])
        self.assertEqual(self.kept_of(report), ['1'])  # story 1 waits for a requeue
        [job] = report['ci_retries']
        self.assertEqual((job['story'], job['count'], job['result']), ('1', 3, None))
        self.assertEqual(self.checks_of(report), [
            ('1', 'compile', 'unavailable'), ('2', 'compile', 'passed'),
            ('epic', 'compile', 'passed')])
        self.assertEqual(report['required_left'], [
            {'story': '1', 'pr': one['pr'], 'name': 'compile', 'state': 'unavailable'}])
        # the request of the blocked story stays open, and the final one is a draft
        self.assertEqual([pr['state'] for pr in self.requests() if pr['url'] == one['pr']], ['open'])
        self.assert_final_request(report, draft=True)
        self.assertEqual(flows.flow_questions(self.flow), [])

    def test_a_requeue_after_the_end_starts_a_conductor_and_the_flow_ends_complete(self):
        self.assertEqual(self.canceled_run()['result'], 'incomplete')
        self.assertEqual(self.record()['state'], 'done')  # no conductor runs this flow
        self.conductor.leases.close()
        sha = self.step_info('1')['published_sha']
        # the action of the problem: the owner starts the job again, and now it passes
        host = FlowCI(self.ci_state)
        host.commits[sha].again('compile', 'passed')
        host.save()
        # the real conductor of the requeue reads its times from the environment
        self.setenv(AUTOPILOT_CONDUCT_POLL_S='0.2', AUTOPILOT_CI_POLL_S='0.2')
        self.addCleanup(self.stop_flow)
        out = self.ap('design', 'step', '1', '--flow', self.flow, '--state', 'queued')
        self.assertEqual(out['conductor'], 'started')
        self.wait_until(lambda: self.flow_json(self.flow)['state'] == flows.DONE
                        and not conductrec.locked(self.flow))
        report = self.report()
        self.assertEqual((report['result'], report['owner_actions']), ('complete', []))
        self.assertEqual(self.problems_of(report),
                         [('ci', '1', 'solved'), ('runner', '1', 'solved')])
        self.assertEqual([row['solved_by'] for row in report['problems'] if not row['solved_by']], [])
        self.assertEqual(report['required_left'], [])
        self.assert_story_ended('1')
        self.assert_story_ended('2')
        self.assertEqual(len(self.requests()), 3)  # no second request for a story or the epic
        self.assert_final_request(report, draft=False)
        self.assert_flow_done()

    def creates(self):
        """The `pr create` calls of the fake host, also the refused ones."""
        lines = Path(self.env['FAKE_GH_CALLS']).read_text(encoding='utf-8').splitlines()
        return sum(json.loads(line)[:2] == ['pr', 'create'] for line in lines)

    def wait_until(self, test):
        end = time.monotonic() + WAIT_S
        while not test():
            if time.monotonic() > end:
                self.fail(f'the conductor did not end in {WAIT_S} s: {self.record()}')
            time.sleep(0.2)

    def stop_flow(self):
        """A test that failed leaves no conductor: it writes into the folder that the test removes."""
        if conductrec.locked(self.flow):
            self.ap('flow', 'stop', '--flow', self.flow, ok=False)
            self.wait_until(lambda: not conductrec.locked(self.flow))

    # 5 ------------------------------------------------------------------------------------------

    def test_a_stop_answer_of_the_owner_stops_the_flow_with_no_request(self):
        self.setenv(FAKE_PR_CREATE_ERRORS='99',  # the host refuses each new request for good
                    FAKE_PR_CREATE_ERROR='HTTP 403: Resource not accessible by integration')
        self.begin({'1': CATALOG, '2': SETUPS}, CHAIN)
        self.assertIsNone(self.passes(lambda: flows.flow_questions(self.flow)))
        [asked] = flows.flow_questions(self.flow)
        tried = self.creates()
        self.assertTrue(tried)
        questions.answer(asked['qid'],
                         choice=asked['options'].index(conductasks.STOP_FLOW) + 1)
        self.assertEqual(self.passes()['conductor'], 'stopped')
        self.assertEqual(self.creates(), tried)  # no try for a request after the answer
        self.assertEqual((self.flow_json(self.flow)['state'], self.record()['state']),
                         ('stopped', 'stopped'))
        self.assertEqual(self.requests(), [])
        report = self.report()
        self.assertEqual((report['pull_request'], self.problems_of(report)),
                         (None, [('publish', '1', 'open')]))
        [problem] = self.notes_of(report)
        self.assertIn('epic', self.kept_of(report))  # a stopped flow keeps its work
        self.assertEqual((problem['count'], report['owner_actions']), (1, [problem['action']]))
        self.assertEqual(problem['action'], reportfacts.RESUME.format(self.flow))


if __name__ == '__main__':
    unittest.main()

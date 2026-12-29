"""cihost: one interface for the checks of a request on GitHub and GitLab.

The tests run a fake `gh` and a fake `glab` on a temporary PATH. The answers come from recorded
answers of the real hosts (`tests/fixtures/ci`), or change one field of them. No real host. Most
tests run the fake in this process; `RealProcess` starts it as the driver does.
"""
import copy
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import cihost  # noqa: E402
from autopilot_fakegh import FakeHost, http_error, recorded  # noqa: E402

OWN = 'repos/svtlv/autopilot'
JOBS = f'{OWN}/actions/runs/51386773494/jobs'
RULES = f'{OWN}/rules/branches/master'
LOKI = 'repos/grafana/loki'
FORK_JOBS = 'projects/89867271/pipelines/3238630952/jobs'
TARGET = 'projects/34675721'


def states(seen):
    return {check.name: check.state for check in seen.checks}


class HostCase(unittest.TestCase):
    INSIDE = True  # the fake runs in this process

    def setUp(self):
        self.host = FakeHost(self, inside=self.INSIDE)

    def load(self, name):
        """The recorded answers, as copies that a test can change."""
        self.url, self.view, self.api = recorded(name)

    def read(self):
        self.host.serve(self.view, self.api)
        return cihost.read(self.url)

    def rules(self):
        """The Rules of the request after one read of it."""
        seen = self.read()
        self.assertIsNotNone(seen)
        return cihost.rules(self.url, seen)


class GithubRead(HostCase):

    def setUp(self):
        super().setUp()
        self.load('github-no-runner')
        self.jobs = self.api[JOBS]['jobs']
        self.mac = next(job for job in self.jobs if job['name'] == 'macos-latest')
        self.row = next(row for row in self.view['statusCheckRollup']
                        if row['name'] == 'macos-latest')

    def mac_state(self, status, conclusion=None, **job):
        """The state of the macOS check when the host shows this status for it and its job."""
        self.row.update(status=status.upper(), conclusion=(conclusion or '').upper())
        self.mac.update(status=status, conclusion=conclusion, **job)
        seen = self.read()
        return seen and states(seen)['macos-latest']

    def test_a_recorded_job_that_ended_with_no_runner(self):
        seen = self.read()
        self.assertEqual((seen.state, seen.merge, seen.base, seen.status, seen.project),
                         ('open', 'clean', 'master', 'BLOCKED', 'svtlv/autopilot'))
        self.assertEqual(seen.head, self.view['headRefOid'])
        self.assertEqual(states(seen), {'ubuntu-latest': 'passed', 'windows-latest': 'passed',
                                        'macos-latest': 'no-runner'})
        check = seen.checks[-1]
        self.assertEqual((check.job, check.run, check.project, check.attempt),
                         ('158841484622', '51386773494', 'svtlv/autopilot', 3))
        self.assertEqual((check.started, check.ended),
                         ('2026-12-23T18:29:31Z', '2026-12-23T18:44:32Z'))
        view, jobs = self.host.calls()  # one call for the request and one for the jobs of the run
        self.assertEqual(view[:5], ['gh', 'pr', 'view', self.url, '--json'])
        self.assertIn('baseRefName', view[5].split(','))
        self.assertEqual(jobs[:7], ['gh', 'api', '--hostname', 'github.com', '-X', 'GET', JOBS])

    def test_the_jobs_are_read_only_for_a_check_that_is_open_or_cancelled(self):
        self.row['conclusion'] = 'FAILURE'
        self.assertEqual(states(self.read())['macos-latest'], 'failed')
        self.assertEqual(len(self.host.calls()), 1)

    def test_a_queued_job_with_no_runner_waits_for_one(self):
        queued = recorded('github-queued')[2]['job']  # recorded while it waited: runner_id 0
        self.assertEqual((queued['status'], queued['runner_id']), ('queued', 0))
        for runner in (0, None):
            with self.subTest(runner=runner):
                self.assertEqual(self.mac_state('queued', runner_id=runner), 'queued')
        self.assertEqual(self.mac_state('queued', runner_id=77), 'runs')  # a runner took it
        del self.mac['runner_id']
        self.assertEqual(self.mac_state('queued'), 'queued')

    def test_the_other_states_of_a_job(self):
        for status, conclusion, job, expect in (
                ('in_progress', None, {'runner_id': 77}, 'runs'),
                ('waiting', None, {'runner_id': 0}, 'waits'),
                ('pending', None, {'runner_id': 0}, 'waits'),
                ('requested', None, {'runner_id': None}, 'waits'),
                ('a_new_status', None, {'runner_id': None}, 'waits'),
                ('completed', 'cancelled', {'runner_id': None}, 'no-runner'),
                ('completed', 'cancelled', {'runner_id': 77}, 'cancelled'),
                ('completed', 'cancelled', {'runner_id': 0, 'steps': [{'name': 'x'}]}, 'cancelled')):
            with self.subTest(status=status, conclusion=conclusion, job=job):
                self.assertEqual(self.mac_state(status, conclusion, **job), expect)

    def test_the_newer_state_of_the_job_counts(self):
        self.row.update(status='IN_PROGRESS', conclusion='')  # the job ended between the two calls
        self.mac.update(status='completed', conclusion='success', runner_id=77)
        self.assertEqual(states(self.read())['macos-latest'], 'passed')

    def test_a_rerun_copies_a_job_with_a_new_id_and_the_same_times(self):
        run = f'{OWN}/actions/runs/50158780765/jobs'
        every = recorded('github-rerun')[2][run]
        first, copied = (next(job for job in every['jobs'] if job['name'] == 'ubuntu-latest'
                              and job['run_attempt'] == attempt) for attempt in (1, 2))
        self.assertNotEqual(first['id'], copied['id'])
        self.view.update(headRefOid=copied['head_sha'], statusCheckRollup=[
            dict(self.row, name=job['name'], status='IN_PROGRESS',
                 detailsUrl=f"https://github.com/svtlv/autopilot/actions/runs/50158780765/job/{job['id']}")
            for job in every['jobs'] if job['run_attempt'] == 2])
        self.api = {run: every}
        seen = self.read()
        self.assertEqual(states(seen), {'macos-latest': 'passed', 'ubuntu-latest': 'passed',
                                        'windows-latest': 'passed'})
        check = next(check for check in seen.checks if check.name == 'ubuntu-latest')
        self.assertEqual((check.job, check.started, check.ended, check.attempt),
                         (str(copied['id']), first['started_at'], first['completed_at'], 2))

    def test_a_job_on_the_second_page_of_a_run(self):
        self.jobs[:0] = [dict(self.jobs[0], id=n, name=f'job {n}') for n in range(1, 101)]
        self.assertEqual(states(self.read())['macos-latest'], 'no-runner')
        self.assertEqual([call[-1] for call in self.host.calls()[1:]], ['page=1', 'page=2'])

    def test_a_job_that_does_not_agree_makes_a_failed_read(self):
        for change in ({'head_sha': 'b' * 40}, {'id': 5},
                       {'run_url': 'https://api.github.com/repos/o/r/actions/runs/51386773494'},
                       {'run_url': f'https://api.github.com/{OWN}/actions/runs/7'}):
            with self.subTest(change=change):
                old = dict(self.mac)
                self.mac.update(change)
                self.assertIsNone(self.read())
                self.mac.update(old)
        self.assertIsNotNone(self.read())
        self.row['detailsUrl'] = 'https://github.com/o/r/actions/runs/51386773494/job/158841484622'
        self.assertIsNone(self.read())  # the run is in another repository

    def test_a_check_of_another_app_and_a_commit_status_have_no_job(self):
        app = {'__typename': 'CheckRun', 'name': 'app', 'workflowName': '', 'status': 'COMPLETED',
               'conclusion': 'CANCELLED', 'detailsUrl': self.row['detailsUrl']}
        self.view['statusCheckRollup'] = [
            app, dict(app, name='busy', status='IN_PROGRESS', conclusion=''),
            dict(app, name='late', status='QUEUED', conclusion=''),
            *({'__typename': 'StatusContext', 'context': state, 'state': state}
              for state in ('SUCCESS', 'PENDING', 'EXPECTED', 'ERROR'))]
        seen = self.read()
        self.assertEqual(states(seen), {
            'app': 'cancelled', 'busy': 'runs', 'late': 'waits', 'SUCCESS': 'passed',
            'PENDING': 'waits', 'EXPECTED': 'waits', 'ERROR': 'failed'})
        self.assertEqual({check.job + check.run + check.project for check in seen.checks}, {''})
        self.assertEqual(len(self.host.calls()), 1)

    def test_a_cancelled_check_that_a_newer_run_replaced_does_not_count(self):
        newer = dict(self.row, status='COMPLETED', conclusion='SUCCESS',
                     detailsUrl='https://github.com/svtlv/autopilot/actions/runs/51386773999/job/9')
        self.view['statusCheckRollup'] = [self.row, newer]
        self.assertEqual([check.job for check in self.read().checks], ['9'])
        self.row['conclusion'] = 'FAILURE'  # a failure is work for a fix, so it stays
        self.assertEqual([check.state for check in self.read().checks], ['failed', 'passed'])

    def test_a_cancelled_check_waits_while_a_newer_run_can_still_make_it(self):
        other = dict(self.row, name='build', status='IN_PROGRESS', conclusion='',
                     detailsUrl='https://github.com/svtlv/autopilot/actions/runs/51386773999/job/9')
        self.api[f'{OWN}/actions/runs/51386773999/jobs'] = {'jobs': [
            dict(self.mac, id=9, name='build', status='in_progress', conclusion=None, runner_id=77,
                 run_url=f'https://api.github.com/{OWN}/actions/runs/51386773999')]}
        self.view['statusCheckRollup'] = [self.row, other]
        found = {check.name: (check.state, check.job) for check in self.read().checks}
        # with no job, nobody sends a retry that could cancel the newer run
        self.assertEqual(found, {'macos-latest': ('waits', ''), 'build': ('runs', '9')})
        other['workflowName'] = 'Another workflow'
        self.assertEqual(states(self.read())['macos-latest'], 'no-runner')
        other.update(workflowName=self.row['workflowName'], status='COMPLETED', conclusion='SUCCESS')
        self.assertEqual(states(self.read())['macos-latest'], 'no-runner')  # the newer run ended

    def test_a_list_with_too_many_pages_is_a_failed_read(self):
        self.jobs += [dict(self.jobs[0], id=n, name=f'job {n}') for n in range(1, 101)]
        self.assertIsNotNone(self.read())
        with mock.patch.object(cihost, 'MAX_PAGES', 1):
            self.assertIsNone(self.read())  # the first page is full, so the list is cut

    def test_a_renamed_repository_uses_its_present_name(self):
        self.url = 'https://github.com/svtlv/old-name/pull/28'  # `url` of the answer has the new one
        self.assertEqual(states(self.read())['macos-latest'], 'no-runner')

    def test_a_request_with_no_head_has_no_checks(self):
        self.view['headRefOid'] = ''
        seen = self.read()
        self.assertEqual((seen.state, seen.head, seen.checks), ('open', '', ()))
        self.assertIsNone(cihost.rules(self.url, seen))

    def test_a_missing_approval_of_a_pull_request(self):
        for value, missing in (('REVIEW_REQUIRED', True), ('CHANGES_REQUESTED', True),
                               ('APPROVED', False), ('', False), (None, False)):
            with self.subTest(value=value):
                self.view['reviewDecision'] = value
                self.assertIs(self.read().review, missing)
        self.assertIn('reviewDecision', self.host.calls()[0][-1])  # the lookup asks for it

    def test_a_request_that_is_not_open(self):
        self.view['state'] = 'MERGED'
        self.assertEqual(self.read(), cihost.Read('merged', head=self.view['headRefOid']))
        self.view['headRefOid'] = 'not a commit'  # the host shows none that can be used
        self.assertEqual(self.read(), cihost.Read('merged'))
        self.view['state'] = 'CLOSED'
        self.assertEqual(self.read(), cihost.Read('closed'))

    def test_a_failed_read(self):
        self.api[JOBS] = http_error(502)
        self.assertIsNone(self.read())
        for view in ('error', 'no JSON', '[]', {'statusCheckRollup': []},
                     dict(self.view, statusCheckRollup='x')):
            with self.subTest(view=view):
                self.host.serve(view)
                self.assertIsNone(cihost.read(self.url))
        self.host.calls()
        for url in ('', None, 'https://github.com/o/r/pulls', 'https://u:p@github.com/o/r/pull/1',
                    'https://example.org/o/r/pull/1'):
            with self.subTest(url=url):
                self.assertIsNone(cihost.read(url))
        self.assertEqual(self.host.calls(), [])


class GithubRules(HostCase):

    def setUp(self):
        super().setUp()
        self.load('github-no-runner')  # no branch protection, no ruleset, no required check
        request = self.api['graphql']['data']['repository']['pullRequest']
        self.base, self.commit = request['baseRef'], request['commits']['nodes'][0]['commit']
        self.contexts = self.commit['statusCheckRollup']['contexts']
        self.nodes = self.contexts['nodes']

    def ruleset(self, *contexts, app=None):
        return {'type': 'required_status_checks', 'parameters': {'required_status_checks': [
            {'context': name, 'integration_id': app} for name in contexts]}}

    def test_no_rule_requires_a_check(self):
        self.assertEqual(self.rules(), cihost.Rules((False, False, False), (), False))
        call = self.host.calls()[-1]
        self.assertEqual(call[:7], ['gh', 'api', '--hostname', 'github.com', '-X', 'GET', RULES])

    def test_only_is_required_says_it(self):
        self.nodes[2]['isRequired'] = True
        self.assertEqual(self.rules().required, (False, False, True))

    def test_only_the_branch_protection_says_it(self):
        self.base['refUpdateRule'] = {'requiredStatusCheckContexts': ['windows-latest', 'later']}
        found = self.rules()
        self.assertEqual((found.required, found.missing), ((False, True, False), ('later',)))
        self.base['refUpdateRule'] = None  # the branch has no protection
        self.assertEqual(self.rules().required, (False, False, False))

    def test_only_a_ruleset_says_it(self):
        self.api[RULES] = [{'type': 'deletion'}, self.ruleset('ubuntu-latest', 'later')]
        found = self.rules()
        self.assertEqual((found.required, found.missing), ((True, False, False), ('later',)))

    def test_two_checks_with_one_name_are_required_when_one_of_them_is(self):
        name = self.nodes[0]['name']
        for flags in ((True, False), (False, True)):
            with self.subTest(flags=flags):
                self.contexts['nodes'] = [dict(self.nodes[0], isRequired=flag) for flag in flags] \
                    + self.nodes[1:]
                self.assertEqual(name, 'ubuntu-latest')
                self.assertEqual(self.rules().required, (True, False, False))

    def test_a_rule_with_a_list_that_nobody_can_read_makes_each_check_required(self):
        for kind in ('required_status_checks', 'workflows'):
            for items in ([], 'x', ['x'], None):
                with self.subTest(kind=kind, items=items):
                    self.api[RULES] = [{'type': kind, 'parameters': {kind: items}}]
                    self.assertEqual(self.rules().required, (True, True, True))

    def test_the_check_of_another_app_is_not_the_required_one(self):
        self.api[RULES] = [self.ruleset('ubuntu-latest', app=15368)]
        self.assertEqual(self.rules().missing, ())
        self.api[RULES] = [self.ruleset('ubuntu-latest', app=9)]
        self.assertEqual(self.rules().missing, ('ubuntu-latest',))
        self.nodes[0]['checkSuite'] = None  # the host does not show the app
        self.assertEqual(self.rules().missing, ())

    def test_a_check_is_required_when_the_host_does_not_say_it(self):
        del self.nodes[0]['isRequired'], self.nodes[1]
        self.assertEqual(self.rules().required, (True, True, False))

    def test_the_second_page_of_the_checks(self):
        later = copy.deepcopy(self.api['graphql'])
        self.contexts.update(nodes=self.nodes[:1], pageInfo={'hasNextPage': True, 'endCursor': 'c1'})
        page = later['data']['repository']['pullRequest']['commits']['nodes'][0]['commit']
        page['statusCheckRollup']['contexts']['nodes'][2]['isRequired'] = True
        self.api['graphql after c1'] = later
        self.assertEqual(self.rules().required, (False, False, True))

    def test_a_rule_that_names_no_check_makes_each_check_required(self):
        self.api[RULES] = [{'type': 'code_scanning', 'parameters': {}}]
        self.assertEqual(self.rules()[:2], ((True, True, True), ()))
        self.view['statusCheckRollup'] = []
        self.commit['statusCheckRollup'] = None
        self.assertEqual(self.rules()[:2], ((), ('code_scanning',)))  # no proof of "no checks"
        self.api[RULES] = [{'type': 'pull_request', 'parameters': {}}]
        self.assertEqual(self.rules()[:2], ((), ()))

    def test_the_skip_needs_a_known_merge_state(self):
        for status, skip in (('CLEAN', True), ('UNSTABLE', True), ('BEHIND', True),
                             ('BLOCKED', False), ('UNKNOWN', None), ('', None), (None, None)):
            with self.subTest(status=status):
                self.view['mergeStateStatus'] = status
                self.assertIs(self.rules().skip, skip)
        del self.view['mergeStateStatus']
        self.assertIsNone(self.rules().skip)

    def test_a_private_repository_whose_plan_has_no_rulesets(self):
        self.api[RULES] = http_error(403, 'Upgrade to GitHub Pro or make this repository public '
                                          'to enable this feature.')
        self.assertEqual(self.rules(), cihost.Rules((False, False, False), (), False))

    def test_a_failed_read_of_the_rules(self):
        for path, answer in ((RULES, http_error(403, 'Resource not accessible')),
                             (RULES, http_error(500)), (RULES, {}), ('graphql', http_error(0)),
                             ('graphql', {'data': {'repository': None}})):
            with self.subTest(path=path, answer=answer):
                old, self.api[path] = self.api[path], answer
                self.assertIsNone(self.rules())
                self.api[path] = old
        self.commit['oid'] = 'b' * 40  # the answer is of another commit
        self.assertIsNone(self.rules())

    def test_a_branch_name_with_a_slash_is_one_part_of_the_path(self):
        self.view['baseRefName'] = 'epic/a b'
        self.api[f'{OWN}/rules/branches/epic%2Fa%20b'] = [self.ruleset('later')]
        self.assertEqual(self.rules().missing, ('later',))


class RequiredWorkflows(HostCase):
    """The recorded rules of a repository that must run three workflows of another repository."""

    def setUp(self):
        super().setUp()
        self.load('github-rules')
        self.runs = self.api[f'{LOKI}/actions/runs']['workflow_runs']

    def test_each_recorded_workflow_has_its_check(self):
        found = self.rules()
        self.assertEqual((set(found.required), found.missing, found.skip), ({True}, (), False))

    def test_a_workflow_with_no_check_is_missing_beside_checks_that_pass(self):
        path = '.github/workflows/org-required-trufflehog.yml'
        rows = self.view['statusCheckRollup']
        self.view['statusCheckRollup'] = [
            row for row in rows if row.get('workflowName') != 'TruffleHog Secret Scanning']
        self.assertEqual(self.rules().missing, (path,))
        self.view['statusCheckRollup'] = rows
        run = next(run for run in self.runs if run['path'] == path)
        run['workflow_url'] = f'https://api.github.com/{LOKI}/actions/workflows/7'
        self.assertEqual(self.rules().missing, (path,))  # a file of this repository, same path
        for rule in self.api[f'{LOKI}/rules/branches/main']:
            for item in (rule.get('parameters') or {}).get('workflows') or ():
                item['repository_id'] = run['repository']['id']
        self.assertEqual(self.rules().missing, ())  # the rule names this repository

    def test_a_failed_read_of_the_runs(self):
        self.api[f'{LOKI}/actions/runs'] = http_error(500)
        self.assertIsNone(self.rules())


class GitlabRead(HostCase):

    def setUp(self):
        super().setUp()
        self.load('gitlab-fork')
        self.jobs = self.api[FORK_JOBS]
        self.pipeline = self.view['head_pipeline']

    def test_the_head_of_a_merged_merge_request(self):
        self.view['state'] = 'merged'
        head = self.view['sha']
        self.assertEqual(self.read(), cihost.Read('merged', head=head))
        del self.view['sha']
        self.view['diff_refs'] = {'head_sha': head}
        self.assertEqual(self.read(), cihost.Read('merged', head=head))

    def one_job(self, pipeline='running', **job):
        """The checks when the pipeline has this status and one job with these fields."""
        self.pipeline['status'] = pipeline
        self.api[FORK_JOBS] = [dict(self.jobs[0], **{'runner': None, 'started_at': None, **job})]
        seen = self.read()
        return [(check.name, check.state) for check in seen.checks]

    def test_a_missing_approval_of_a_merge_request(self):
        for value, missing in (('not_approved', True), ('requested_changes', True),
                               ('mergeable', False), ('ci_still_running', False)):
            with self.subTest(value=value):
                self.view['detailed_merge_status'] = value
                self.assertIs(self.read().review, missing)

    def test_a_recorded_pipeline_of_a_fork(self):
        seen = self.read()
        self.assertEqual((seen.state, seen.merge, seen.base, seen.status, seen.project),
                         ('open', 'clean', 'main', 'failed', '34675721'))
        found = states(seen)
        self.assertEqual({name for name in found if found[name] != 'passed'}, {'lint', 'govulncheck'})
        self.assertEqual((found['lint'], found['govulncheck']), ('failed', 'skipped'))
        lint = next(check for check in seen.checks if check.name == 'lint')
        self.assertEqual((lint.job, lint.run, lint.project, lint.permitted),
                         ('19254495128', '3238630952', '89867271', False))  # the source project
        view, jobs = self.host.calls()
        self.assertEqual(view, ['glab', 'mr', 'view', '4834', '--repo',
                                'https://gitlab.com/gitlab-org/cli', '--output', 'json'])
        self.assertEqual(jobs[:7],
                         ['glab', 'api', '--hostname', 'gitlab.com', '-X', 'GET', FORK_JOBS])

    def test_a_recorded_merged_results_pipeline(self):
        self.load('gitlab-merged-results')
        self.assertNotEqual(self.view['head_pipeline']['sha'], self.view['sha'])
        seen = self.read()
        self.assertEqual(set(states(seen).values()), {'passed', 'skipped'})
        commit = self.api[f"{TARGET}/repository/commits/{self.view['head_pipeline']['sha']}"]
        commit['parent_ids'][1] = 'b' * 40  # the merge of an older head
        self.assertIsNone(self.read())
        commit['parent_ids'] = [self.view['sha']]  # a normal commit on top of the head
        self.assertIsNone(self.read())

    def test_the_recorded_jobs_of_a_canceled_pipeline(self):
        jobs = recorded('gitlab-canceled')[2][f'{TARGET}/pipelines/3237847288/jobs']
        place = jobs[0]['pipeline']
        self.pipeline.update(place)
        self.view['sha'] = place['sha']
        self.api = {f'{TARGET}/pipelines/3237847288/jobs': jobs}
        found = states(self.read())
        self.assertEqual((found['tests:unit'], found['tests:coverage'], found['lint']),
                         ('cancelled', 'no-runner', 'passed'))
        self.assertNotIn('pipeline', found)

    def test_the_states_of_a_job(self):
        for job, expect in (
                ({'status': 'pending'}, 'queued'),
                ({'status': 'pending', 'runner': {'id': 7}}, 'runs'),
                *(({'status': name}, 'waits') for name in (
                    'created', 'manual', 'scheduled', 'waiting_for_resource',
                    'waiting_for_callback', 'a_new_status')),
                *(({'status': name}, 'runs') for name in ('preparing', 'running', 'canceling'))):
            with self.subTest(job=job):
                self.assertEqual(self.one_job(**job), [('tests:coverage', expect)])
        for job, expect in (
                ({'status': 'canceled'}, 'no-runner'),
                ({'status': 'canceled', 'started_at': '2026-12-23T11:52:48Z'}, 'cancelled'),
                ({'status': 'failed', 'failure_reason': 'stuck_or_timeout_failure'}, 'no-runner'),
                ({'status': 'failed', 'failure_reason': 'script_failure',
                  'started_at': '2026-12-23T11:52:48Z'}, 'failed'),
                ({'status': 'success'}, 'passed'), ({'status': 'skipped'}, 'skipped'),
                ({'status': 'manual', 'allow_failure': True}, 'skipped')):
            with self.subTest(job=job):
                self.assertEqual(self.one_job('success', **job), [('tests:coverage', expect)])

    def test_a_status_that_the_jobs_do_not_explain_gives_one_more_check(self):
        good, bad = {'status': 'success'}, {'status': 'failed', 'allow_failure': True}
        for pipeline, job, expect in (
                ('failed', good, 'failed'), ('failed', bad, 'failed'), ('canceled', good, 'cancelled'),
                ('running', good, 'runs'), ('pending', good, 'waits'), ('manual', good, 'waits'),
                ('skipped', good, 'skipped'), ('success', bad, None), ('success', good, None)):
            with self.subTest(pipeline=pipeline, job=job):
                more = [('pipeline', expect)] if expect else []
                self.assertEqual(self.one_job(pipeline, **job)[1:], more)
        self.api[FORK_JOBS] = []
        self.pipeline['status'] = 'failed'  # an error in the pipeline file: it has no job
        check, = self.read().checks
        self.assertEqual((check.name, check.state, check.job), ('pipeline', 'failed', ''))
        for status, expect in (('success', 'passed'), ('skipped', 'skipped')):
            self.pipeline['status'] = status
            self.assertEqual(states(self.read()), {'pipeline': expect})

    def test_a_job_with_allow_failure_is_marked(self):
        self.one_job('success', status='failed', allow_failure=True)
        check, = self.read().checks
        self.assertEqual((check.state, check.permitted), ('failed', True))

    def test_the_second_page_of_the_jobs(self):
        lint = next(job for job in self.jobs if job['name'] == 'lint')
        self.api[FORK_JOBS] = [dict(self.jobs[0], id=n, name=f'job {n}')
                               for n in range(1, 101)] + [lint]
        self.assertEqual(states(self.read())['lint'], 'failed')

    def test_a_job_or_a_pipeline_that_does_not_agree_makes_a_failed_read(self):
        for change in ({'id': 7}, {'sha': 'b' * 40}, {'project_id': 34675721}):
            with self.subTest(change=change):
                old = self.jobs[3]['pipeline']
                self.jobs[3]['pipeline'] = {**old, **change}
                self.assertIsNone(self.read())
                self.jobs[3]['pipeline'] = old
        self.assertIsNotNone(self.read())
        self.pipeline['project_id'] = 5  # not the target project and not the source project
        self.api['projects/5/pipelines/3238630952/jobs'] = [
            dict(job, pipeline=dict(job['pipeline'], project_id=5)) for job in self.jobs]
        self.assertIsNone(self.read())

    def test_a_request_with_no_pipeline_has_no_checks(self):
        self.view['head_pipeline'] = None
        seen = self.read()
        self.assertEqual((seen.checks, seen.status), ((), ''))


class GitlabRules(HostCase):

    def setUp(self):
        super().setUp()
        self.load('gitlab-fork')
        self.jobs, self.project = self.api[FORK_JOBS], self.api[TARGET]
        self.api[FORK_JOBS] = [dict(self.jobs[0], status='skipped'),
                               dict(self.jobs[1], allow_failure=True)]

    def flags(self, must, skipped=None, status='skipped'):
        self.view['head_pipeline']['status'] = status
        self.project.update(only_allow_merge_if_pipeline_succeeds=must,
                            allow_merge_on_skipped_pipeline=skipped)
        return self.rules()

    def test_a_project_that_hides_its_flags(self):
        self.assertNotIn('only_allow_merge_if_pipeline_succeeds', self.project)  # as recorded
        found = self.rules()
        self.assertEqual((found.required[:2], found.missing, found.skip), ((True, False), (), False))

    def test_the_two_flags_of_the_project(self):
        for must, skipped, status, required, skip in (
                (True, None, 'skipped', True, False), (True, True, 'skipped', True, True),
                (True, None, 'success', True, True), (False, None, 'skipped', False, True),
                (None, True, 'success', True, False)):
            with self.subTest(must=must, skipped=skipped, status=status):
                found = self.flags(must, skipped, status)
                self.assertEqual((found.required[:2], found.skip), ((required, False), skip))

    def test_no_pipeline_is_missing_only_when_the_project_requires_one(self):
        self.view['head_pipeline'] = None
        self.assertEqual(self.rules().missing, ('pipeline',))
        self.project['only_allow_merge_if_pipeline_succeeds'] = False
        self.assertEqual(self.rules().missing, ())

    def test_a_failed_read_of_the_project(self):
        self.api[TARGET] = http_error(500)
        self.assertIsNone(self.rules())


class Requests(HostCase):
    """`cancel` and `retry` send one request, and tell a temporary error from a refusal."""
    GITHUB = ('https://github.com/o/r/pull/1', cihost.Check('mac', 'queued', '9', '5', 'o/r'))
    GITLAB = ('https://gitlab.com/o/r/-/merge_requests/1',
              cihost.Check('mac', 'queued', '9', '5', '77'))

    def test_the_request_of_each_host(self):
        for ask, (url, check), path in (
                (cihost.cancel, self.GITHUB, 'repos/o/r/actions/runs/5/cancel'),
                (cihost.retry, self.GITHUB, 'repos/o/r/actions/jobs/9/rerun'),
                (cihost.cancel, self.GITLAB, 'projects/77/jobs/9/cancel'),
                (cihost.retry, self.GITLAB, 'projects/77/jobs/9/retry')):
            with self.subTest(path=path):
                self.host.serve(api={f'POST {path}': {}})
                self.assertEqual(ask(url, check), 'accepted')
                call, = self.host.calls()
                self.assertEqual(call[-3:], ['-X', 'POST', path])

    def test_a_temporary_error_is_no_refusal(self):
        for status, message, expect in (
                (500, 'x', 'temporary'), (503, 'x', 'temporary'), (429, 'x', 'temporary'),
                (0, 'error connecting to github.com', 'temporary'),
                (403, 'API rate limit exceeded for user', 'temporary'),
                (403, 'This workflow run cannot be retried', 'refused'), (404, 'x', 'refused'),
                (409, 'Cannot cancel a workflow run that is completed.', 'refused')):
            with self.subTest(status=status, message=message):
                self.host.serve(api={'POST repos/o/r/actions/jobs/9/rerun': http_error(status, message)})
                self.assertEqual(cihost.retry(*self.GITHUB), expect)

    def test_a_check_with_no_job_gets_no_request(self):
        self.host.calls()
        for ask in (cihost.cancel, cihost.retry):
            self.assertEqual(ask(self.GITHUB[0], cihost.Check('license/cla', 'waits')), 'refused')
        self.assertEqual(self.host.calls(), [])


class RealProcess(HostCase):
    """The same calls through a real process: its arguments, its exit code and its two outputs."""
    INSIDE = False

    def test_github(self):
        self.load('github-no-runner')
        self.assertEqual(self.rules(), cihost.Rules((False, False, False), (), False))
        self.api[RULES] = http_error(403, 'Upgrade to GitHub Pro')
        self.assertEqual(self.rules(), cihost.Rules((False, False, False), (), False))
        self.host.serve(api={f'POST {OWN}/actions/jobs/9/rerun': http_error(502)})
        check = cihost.Check('mac', 'queued', '9', '5', 'svtlv/autopilot')
        self.assertEqual(cihost.retry(self.url, check), 'temporary')

    def test_gitlab(self):
        self.load('gitlab-fork')
        self.assertEqual(states(self.read())['lint'], 'failed')

    def test_a_missing_tool_is_a_failed_read(self):
        self.load('github-no-runner')
        self.host.serve(self.view, self.api)
        with mock.patch.dict(os.environ, {'PATH': ''}):
            self.assertIsNone(cihost.read(self.url))


if __name__ == '__main__':
    unittest.main()

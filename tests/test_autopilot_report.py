"""Autopilot 2: the report of a flow (decisions, design, stories, backlog, questions) and the
agrouter log lines of parallel sessions that share one log."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autopilot_flows import FlowRepo, git  # noqa: E402
from autopilot_driver import (  # noqa: E402
    account, askdeadline, chataccount, cicommit, common, conductrec, epicstory, flows, questions,
    report, reportfacts, retry, routerlog, termreport, timing)


class FlowReport(FlowRepo):
    """Report of a flow with sessions written straight into the state folder."""

    def plan_session(self, flow, name='20261201-100000-plan-0001', step=None):
        sdir = self.state / 'sessions' / name
        sdir.mkdir(parents=True)
        created = time.time() - 600
        common.write_json(sdir / 'session.json', {
            'kind': 'plan', 'target': 'add caching', 'repo': str(self.repo), 'flow': flow,
            'created': created, 'created_iso': '2026-12-01T10:00:00',
            **({'step': step} if step else {})})
        common.write_json(sdir / 'state.json', {'status': 'done', 'ended': created + 300,
                                                'attempt': 1, 'events': []})
        common.log_decision(sdir, kind='answer', by='auto', prompt='draft',
                            question='Accept the plan?', answer='accept', waited_min=15,
                            recommended=True, reason='no reply')
        return sdir

    def report(self, **args):
        """The report, made in this process."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            report.cmd_report(argparse.Namespace(**{'flow': None, 'session': None, **args}))
        return json.loads(out.getvalue())

    def observe(self, holder, *names):
        """The chat of a holder uses each of the Claude folders; the id of each switch."""
        ids = []
        for name in names:
            self.assertTrue(chataccount.observe(holder, account.current(
                {'CLAUDE_CONFIG_DIR': str(Path(self.tmp.name) / name)}), 'chat-1'))
            ids.append((chataccount.load_holder(holder).get('account_switch') or {}).get('id'))
        return ids[1:]

    def test_the_report_of_a_resumed_session_with_no_flow_has_the_switches_of_its_chain(self):
        root = self.plan_session(None)
        new = self.plan_session(None, '20261201-110000-plan-0002')
        common.write_json(new / 'session.json', dict(common.read_json(new / 'session.json'),
                                                     restore_from=root.name, owner='chat-1'))
        [switch] = self.observe(root, 'a', 'b')
        for sdir in (root, new):
            with self.subTest(sdir.name):
                out = self.report(session=sdir.name)
                self.assertEqual([x['session'] for x in out['sessions']], [sdir.name])
                self.assertEqual([x['switch'] for x in out['switches']], [switch])
                self.assertEqual([d['kind'] for d in out['without_user']], ['draft'])
                self.assertEqual((out['problems'], out['owner_actions'], out['pull_request'],
                                  out['result'], out['checks_unread']), ([], [], None, None, False))

    def refused(self, **args):
        """(exit code, the error) of the command."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            report.cmd_report(argparse.Namespace(**{'flow': None, 'session': None, **args}))
        return caught.exception.code, json.loads(out.getvalue())['error']

    def test_the_command_prints_the_report_data_of_a_flow_and_of_a_session(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        sdir = self.plan_session(flow)
        data = report.report_data(flow)
        self.assertEqual([x['session'] for x in data['sessions']], [sdir.name])
        self.assertEqual([(d['kind'], d['by'], d['chosen']) for d in data['without_user']],
                         [('draft', 'auto', 'accept')])
        self.assertEqual(self.report(flow=flow), json.loads(json.dumps(data)))
        # a session of the flow gives the report of the flow
        self.assertEqual(report.report_data(None, sdir), data)
        self.assertEqual(self.report(session=sdir.name), json.loads(json.dumps(data)))

    def test_the_report_has_each_limit_with_its_source(self):
        Path(self.env['AUTOPILOT_CONFIG']).write_text(
            '[limits]\nretries = 4\nrun_retries = 9\n', encoding='utf-8')
        own = self.repo / '.autopilot/config'
        own.parent.mkdir(exist_ok=True)
        own.write_text('[limits]\nrun_retries = 3\ndecision_wait = 90m\n', encoding='utf-8')
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        data = report.report_data(flow)
        rows = {row['key']: (row['value'], row['source']) for row in data['limits']}
        self.assertEqual(list(rows), list(retry.EFFECTIVE))
        self.assertEqual(
            {key: rows[key] for key in ('retries', 'retry_delay', 'plan_retries', 'run_retries',
                                        'decision_wait', 'conductor_retries')},
            {'retries': ('4', 'user file'), 'retry_delay': ('5m', 'default'),
             'plan_retries': ('4', 'user file'), 'run_retries': ('3', 'repository file'),
             'decision_wait': ('90m', 'repository file'), 'conductor_retries': ('5', 'shipped')})
        text = termreport.render(data, flows.load_flow(flow))
        section = text.split('. Limits\n', 1)[1].split('\n\n', 1)[0].splitlines()
        self.assertEqual([line.split(':', 1)[0] for line in section],
                         ['user file', 'default', 'shipped', 'repository file'])
        self.assertIn('run_retries 3 · ', section[3] + ' · ')

    def test_the_report_has_a_row_for_each_check_of_a_published_commit(self):
        flow = flows.start_flow('complex', 'add caching', str(self.repo))['flow']
        self.assertEqual(report.report_data(flow)['checks'], [])  # no conductor ran
        url = 'https://github.com/o/r/pull/{}'.format

        def check(name, required=False):
            return {'name': name, 'required': required}

        def saved(sha, number, result, **lists):
            conductrec.update_commit(flow, sha, {'url': url(number), 't': 1, 'result': result,
                                                 **lists})
        saved('a1', 1, 'passed', unfinished=[check('slow')], unavailable=[check('mac')],
              permitted=[check('lint')], skipped=[check('build', True), check('docs')],
              passed=[check('unit', True)])
        saved('b1', 2, None, skipped=[check('the wait goes on')])
        saved('c1', 9, 'passed', skipped=[check('of another request')])
        saved('old', 4, 'passed', skipped=[check('of an older commit')])
        saved('d1', 4, 'failed', failed=1, failures=[check('smoke', True)], skipped=[check('e2e')])
        saved('head', 7, 'skipped', skipped=[check('all', True)])
        with flows.edit_flow(flow) as info:
            info['steps'] = {
                sid: {'title': sid, 'state': 'done', 'depends_on': [], 'pr': pr,
                      'published_sha': sha}
                for sid, pr, sha in (('2', url(1), 'a1'), ('1', url(2), 'b1'), ('3', url(3), 'c1'),
                                     ('4', url(4), 'd1'), ('5', None, None))}
        conductrec.update_story(flow, epicstory.EPIC_ID, ci={'url': url(7), 't': 1, 'sha': 'head'})
        rows = report.report_data(flow)['checks']
        self.assertEqual([tuple(row.values()) for row in rows], [
            ('2', url(1), 'unit', 'passed', True),
            ('2', url(1), 'build', 'skipped', True), ('2', url(1), 'docs', 'skipped', False),
            ('2', url(1), 'lint', 'permitted', False), ('2', url(1), 'mac', 'unavailable', False),
            ('2', url(1), 'slow', 'unfinished', False), ('4', url(4), 'smoke', 'failed', True),
            ('4', url(4), 'e2e', 'skipped', False), ('epic', url(7), 'all', 'skipped', True)])
        self.assertEqual(list(rows[0]), ['story', 'pr', 'name', 'state', 'required'])

    def test_a_flow_with_no_sessions_is_a_flow_error_and_the_command_prints_it(self):
        flow = 'flow-20261201-100000-abcd'
        for name in (flow, 'no flow id', None):
            with self.subTest(name):
                text = f'no sessions for flow {name}'
                with self.assertRaises(flows.FlowError) as caught:
                    report.report_data(name)
                self.assertEqual(str(caught.exception), text)
                self.assertEqual(self.refused(flow=name), (1, text))
        self.assertEqual(self.refused(session='gone'), (1, 'unknown session: gone'))


PR = 'https://github.com/o/r/pull/{}'.format


class Facts(FlowRepo):
    """The fields of `reportfacts` in the report of a flow, from its records."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('complex', 'add caching', str(self.repo))['flow']

    def steps(self, **stories):
        with flows.edit_flow(self.flow) as info:
            info['steps'] = {key[1:]: {'title': key, 'depends_on': [], **step}
                             for key, step in stories.items()}

    def facts(self):
        data = report.report_data(self.flow)
        json.dumps(data)  # the command prints it
        return data

    def problem(self, cls, subject, cause, what, **more):
        retry.problem(self.flow, cls, subject, cause, what, **more)

    def test_each_problem_is_one_row_with_its_newest_state_and_one_action_line(self):
        again = 'AP flow requeue --flow f --step 1'
        for tries in ([1000], [1000, 2000]):  # two notes of one id
            self.problem('runner', '1', 'a1:x', 'no runner', names=['mac'], tries=tries,
                         skipped='this CI job', action=again)
        self.problem('story', '1', 'q1', 'the story is blocked', action=again)  # the same command
        self.problem('ci', '2', 'b1', 'the checks failed', action='correct the checks')
        self.problem('network', 'epic', 'publish', 'no network', action='connect the network')
        retry.solved(self.flow, 'network:epic:publish', 'the network is back')
        # a try from before the driver counted tries has no time; this problem has no action
        self.problem('ci', '3', 'c1', 'the checks failed', tries=[None])
        data = self.facts()
        self.assertEqual([(row['id'], row['state'], row['count'], row['solved_by'])
                          for row in data['problems']], [
            ('runner:1:a1:x', 'open', 2, None), ('story:1:q1', 'open', 0, None),
            ('ci:2:b1', 'open', 0, None),
            ('network:epic:publish', 'solved', 0, 'the network is back'),
            ('ci:3:c1', 'open', 1, None)])
        self.assertEqual(data['problems'][-1]['tries'], [None])
        row = data['problems'][0]
        self.assertEqual(
            (row['class'], row['subject'], row['what'], row['names'], row['skipped'], row['action']),
            ('runner', '1', 'no runner', ['mac'], 'this CI job', again))
        self.assertEqual(row['tries'], [reportfacts.clock(t) for t in (1000, 2000)])
        self.assertEqual(data['owner_actions'], [again, 'correct the checks'])

    def test_a_stopped_or_stopping_flow_asks_only_to_resume_it(self):
        self.steps(s2={'state': 'blocked', 'pr': PR(2), 'published_sha': 'b2'})
        conductrec.update_commit(self.flow, 'b2', {'url': PR(2), 't': 1, 'result': None,
                                                   'review': True})
        requeue = flows.requeue_command(self.flow, '2')
        self.problem('story', '1', 'q1', 'the story is blocked', action='answer Try again')
        self.problem('ci', '2', 'b1', 'the checks failed', action=requeue)
        self.problem('network', 'epic', 'publish', 'no network', action='connect the network')
        retry.solved(self.flow, 'network:epic:publish', 'the network is back')
        resume = f'when the flow is stopped, continue it: AP flow resume --flow {self.flow}'
        taken = 'continue the flow that took this flow over: AP flow next --flow flow-new'

        def in_state(state):
            with flows.edit_flow(self.flow) as info:
                info.update(state=state, result='incomplete')
            return self.facts()
        for state in ('stopping', 'stopped'):
            with self.subTest(state):
                data = in_state(state)
                self.assertEqual([(row['what'], row['action']) for row in data['problems']], [
                    ('the story is blocked', resume), ('the checks failed', resume),
                    ('no network', 'connect the network')])  # a solved problem keeps its text
                self.assertEqual(data['owner_actions'], [resume, reportfacts.APPROVE.format(PR(2))])
        with flows.edit_flow(self.flow) as info:  # `flow resume` refuses it after a takeover
            info['taken_over'] = 'flow-new'
        self.assertEqual(in_state('stopped')['owner_actions'],
                         [taken, reportfacts.APPROVE.format(PR(2))])
        with flows.edit_flow(self.flow) as info:
            del info['taken_over']
        # a flow that ended with a problem takes the requeue command
        self.assertEqual(in_state('done')['owner_actions'],
                         ['answer Try again', requeue, reportfacts.APPROVE.format(PR(2))])

    def test_a_choice_of_a_timer_at_the_last_deadline_is_no_problem(self):
        with unittest.mock.patch.dict(os.environ, {'AUTOPILOT_TIMEOUTS': 'recovery=never'}):
            qid = questions.add(self.flow, 'driver', 'Try the step again?', 'it can work',
                                'recovery', options=['Stop the flow', 'Try again'],
                                recommend=2)['qid']
            late = time.time() + 2 * 24 * 3600
            for module in (common, questions):
                patcher = unittest.mock.patch.object(module, 'now', lambda: late)
                patcher.start()
                self.addCleanup(patcher.stop)
            self.assertEqual(askdeadline.expire(self.flow), [qid])
        data = self.facts()
        self.assertEqual([(d['by'], d['chosen']) for d in data['without_user']],
                         [('auto', 'Try again')])
        self.assertEqual((data['problems'], data['owner_actions']), ([], []))

    def test_each_conflict_says_if_it_is_resolved(self):
        self.steps(s1={'state': 'done'}, s2={'state': 'blocked'}, s3={'state': 'done'})
        git(self.repo, 'branch', 'epic/x')
        self.write('base.txt', 'base\n')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'base')
        base = git(self.repo, 'rev-parse', 'HEAD')
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/x'}
        for sid, other in (('1', 'b'), ('2', 'b'), ('epic', base)):
            story = conductrec.story(None, sid)
            conductrec.update_story(self.flow, sid, progress=conductrec.stage_progress(
                story, conflict={'story': 'a', 'epic': other}))

        def rows():
            return [(row['story'], row['resolved']) for row in self.facts()['conflicts']]
        self.assertEqual(rows(), [('1', True), ('2', False), ('epic', False)])
        git(self.repo, 'branch', '-f', 'epic/x', base)  # the merge of the base is done
        self.assertEqual(rows(), [('1', True), ('2', False), ('epic', True)])
        gone = {'epic': {'branch': 'epic/x'}, 'repo': str(self.repo / 'gone')}
        self.assertFalse(reportfacts.epic_has(gone, base))  # no repository folder, no proof

    def test_the_ci_records_give_the_retries_and_the_required_checks_and_approvals(self):
        self.steps(s1={'state': 'done', 'pr': PR(1), 'published_sha': 'a1'},
                   s2={'state': 'blocked', 'pr': PR(2), 'published_sha': 'b2'},
                   s3={'state': 'running', 'pr': PR(3), 'published_sha': 'c3'},
                   s4={'state': 'blocked', 'pr': PR(4), 'published_sha': 'd4'})

        def check(name, required=True):
            return {'name': name, 'required': required}

        def job(**more):
            return {**cicommit.JOB, **more}

        def saved(sha, number, result, **more):
            conductrec.update_commit(self.flow, sha, {'url': PR(number), 't': 1,
                                                      'result': result, **more})
        saved('a1', 1, 'passed', passed=[check('unit')], review=True,
              jobs={'k': job(name='mac', tries=[2000, 3000], result='passed')})
        saved('old', 1, 'unavailable',  # an older commit of story 1
              jobs={'k': job(name='linux', earlier=[1000], tries=[2000]),
                    'once': job(name='once', tries=[1000])})
        saved('b2', 2, 'skip-refused', failures=[check('e2e'), check('lint', False)],
              unavailable=[check('mac')], unfinished=[check('slow')], skipped=[check('build')],
              review=True)
        saved('c3', 3, None, review=True)  # the wait goes on
        saved('d4', 4, 'merged', failures=[check('e2e')], review=True)  # a person merged it
        conductrec.update_story(self.flow, epicstory.EPIC_ID,
                                ci={'url': PR(9), 't': 1, 'sha': 'head'})
        saved('head', 9, 'passed', skipped=[check('docs')])  # the host accepts this skip
        conductrec.update_story(self.flow, '1', ci={'url': PR(8), 't': 1, 'sha': 'e5'})
        saved('e5', 8, 'passed', jobs={'k': job(name='win', tries=[1000, 2000])})  # an old request
        data = self.facts()
        [only] = [r for r in data['ci_retries'] if r['commit'] == 'e5']
        self.assertEqual(only['story'], '1')  # only the story record names this request
        data['ci_retries'].remove(only)
        self.assertEqual([(r['story'], r['name'], r['state']) for r in data['required_left']], [
            ('2', 'e2e', 'failed'), ('2', 'mac', 'unavailable'), ('2', 'slow', 'unfinished'),
            ('2', 'build', 'skipped'), ('2', None, 'approval'), ('3', None, 'approval')])
        self.assertEqual(data['owner_actions'],
                         [reportfacts.APPROVE.format(PR(n)) for n in (2, 3)])
        self.assertEqual([(r['story'], r['commit'], r['name'], r['count'], r['result'])
                          for r in data['ci_retries']],
                         [('1', 'a1', 'mac', 2, 'passed'), ('1', 'old', 'linux', 2, None)])
        self.assertEqual(data['ci_retries'][0]['tries'],
                         [reportfacts.clock(t) for t in (2000, 3000)])
        self.assertFalse(data['checks_unread'])

    def test_a_simple_flow_has_its_result_and_says_that_nobody_read_its_checks(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        with flows.edit_flow(flow) as info:
            info.update(result='incomplete', publish={'pr': PR(5), 'draft': True})
        data = report.report_data(flow)
        self.assertEqual(
            (data['result'], data['pull_request'], data['checks'], data['checks_unread']),
            ('incomplete', {'url': PR(5), 'draft': True, 'reason': reportfacts.ASKED}, [], True))


class FinalRequest(unittest.TestCase):
    """`reportfacts.pull_request`: is the final request a draft, and why."""

    def test_each_record_gives_its_draft_state_and_its_reason(self):
        url = PR(9)
        work = {'a': {'state': 'open', 'cause': 'a1'}}
        gone = {'a': {'state': 'solved', 'cause': 'a1'}}
        write = {'a': {'state': 'open', 'cause': 'final-1'}}  # a write of the draft state failed

        def epic(state=None, **more):
            return {'kind': 'complex', 'epic': {'pr': url, **more},
                    'final': {'url': url, 'state': state}}

        def simple(**more):
            return {'kind': 'simple', 'publish': {'pr': url, **more}}
        held, asked = reportfacts.PROBLEMS_OPEN, reportfacts.ASKED
        for name, info, notes, draft, reason in (
                ('ready', {'epic': {'pr': url}}, {}, False, None),
                ('open problems', epic('draft'), work, True, held),
                ('the problem is solved', epic('draft'), gone, True, reportfacts.MARKED),
                ('no drafts', epic('no-drafts'), work, False, reportfacts.NO_HOST_DRAFTS),
                ('a person', epic('ready'), work, False, reportfacts.READY_BY_PERSON),
                ('stories wait', epic(published_waiting=['2']), {}, True, reportfacts.WAITING),
                ('stayed', epic(published_all=False, published_waiting=None), {}, True,
                 reportfacts.STAYED),
                ('not written', epic(), write, None, reportfacts.NOT_WRITTEN),
                ('a draft of the user', simple(draft=True), {}, True, asked),
                ('both', simple(draft=True), work, True, f'{held}; {asked}'),
                ('a simple request', simple(), {}, False, None),
                ('a reused request stayed ready', simple(draft=True, ready=True), {}, False, None),
                ('another request', dict(epic(), final={'url': 'x', 'state': 'draft'}), {}, False,
                 None)):
            with self.subTest(name):
                self.assertEqual(reportfacts.pull_request(info, notes),
                                 {'url': url, 'draft': draft, 'reason': reason})
        for info in ({}, {'kind': 'complex', 'epic': {}}, {'kind': 'simple', 'publish': None}):
            with self.subTest(info):
                self.assertIsNone(reportfacts.pull_request(info, work))


SEL = '{"cli":"claude","model":"%s","effort":"high"}'


class SharedRouterLog(FlowRepo):
    """Two sessions in two worktrees log to one agrouter log (an absolute log_dir)."""

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        glob = base / 'agrouter-global'
        glob.mkdir()
        self.log = base / 'shared-logs' / 'agrouter.log'
        self.log.parent.mkdir()
        (glob / 'config').write_text(f'[agrouter]\nlog_dir = {self.log.parent}\n')
        patcher = unittest.mock.patch.dict(os.environ, {
            'AGROUTER_CONFIG_DIR': str(glob), 'RALPHEX_CONFIG_DIR': str(base / 'none')})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.start = time.time() - 3600

    def session(self, name, pids, offset=0, ended=None, repo=None):
        sdir = self.state / 'sessions' / name
        (sdir / 'inbox').mkdir(parents=True)
        repo = repo or Path(self.tmp.name) / f'wt-{name}'
        repo.mkdir(exist_ok=True)
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'target': 'p.md', 'repo': str(repo), 'executor': 'claude',
            'argv': ['ralphex', 'p.md'], 'cli_args': [], 'created': self.start + offset,
            'policy': timing.load_policy()})
        common.write_json(sdir / 'state.json', {'status': 'running', 'events': [],
                                                **({'ended': ended} if ended else {})})
        if pids is not None:
            common.write_json(sdir / routerlog.PIDS_FILE, {'pids': pids})
        return sdir

    def line(self, at, pid, model):
        utc = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(self.start + at))
        return f'{utc} pid={pid} agrouter: selection: {SEL % model}\n'

    def models(self, sdir):
        meta = common.read_json(sdir / 'session.json')
        out = report.router_selections(sdir, meta, common.read_json(sdir / 'state.json'))
        return [x['model'].split(' ')[0] for x in out['selections']]

    def test_each_overlapping_session_reports_only_its_own_selections(self):
        a = self.session('a', [100, 101])
        b = self.session('b', [200], offset=60)
        self.log.write_text(self.line(10, 100, 'model-a1') + self.line(70, 200, 'model-b1')
                            + self.line(80, 300, 'model-nobody') + self.line(90, 101, 'model-a2'))
        self.assertEqual(self.models(a), ['model-a1', 'model-a2'])
        self.assertEqual(self.models(b), ['model-b1'])


class ProcessTree(unittest.TestCase):

    def test_the_tree_under_a_pid_from_the_process_table(self):
        table = '  1     0\n 10     1\n 11    10\n 12    11\n 20     1\n 13    10\nbad line\n'
        with unittest.mock.patch.object(common, 'run_quiet', return_value=(0, table)):
            self.assertEqual(routerlog.process_tree(10), {10, 11, 12, 13})
        with unittest.mock.patch.object(common, 'run_quiet', return_value=(1, 'no ps')):
            self.assertEqual(routerlog.process_tree(10), set())
        self.assertEqual(routerlog.process_tree(None), set())

    @unittest.skipIf(common.WINDOWS, 'the real process table check uses ps')
    def test_a_real_child_is_in_the_tree_and_recorded(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertIn(child.pid, routerlog.process_tree(os.getpid()))
        with tempfile.TemporaryDirectory() as tmp:
            common.write_json(Path(tmp) / routerlog.PIDS_FILE, {'pids': [1]})
            pids = routerlog.record_pids(tmp, os.getpid())
            self.assertTrue({1, os.getpid(), child.pid} <= pids)
            self.assertEqual(routerlog.read_pids(tmp), pids)


if __name__ == '__main__':
    unittest.main()

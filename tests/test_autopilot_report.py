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
from test_autopilot_flows import FlowRepo  # noqa: E402
from autopilot_driver import (  # noqa: E402
    account, chataccount, common, conductrec, epicstory, flows, report, retry, routerlog, termreport,
    timing)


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

    def test_the_report_has_a_row_for_each_check_that_did_not_pass(self):
        flow = flows.start_flow('complex', 'add caching', str(self.repo))['flow']
        self.assertEqual(report.report_data(flow)['checks'], [])  # no conductor ran
        url = 'https://github.com/o/r/pull/{}'.format

        def check(name, required=False):
            return {'name': name, 'required': required}

        def saved(sha, number, result, **lists):
            conductrec.update_commit(flow, sha, {'url': url(number), 't': 1, 'result': result,
                                                 **lists})
        saved('a1', 1, 'passed', unfinished=[check('slow')], unavailable=[check('mac')],
              permitted=[check('lint')], skipped=[check('build', True), check('docs')])
        saved('b1', 2, None, skipped=[check('the wait goes on')])
        saved('c1', 9, 'passed', skipped=[check('of another request')])
        saved('old', 4, 'passed', skipped=[check('of an older commit')])
        saved('d1', 4, 'failed', failed=2, skipped=[check('e2e')])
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
            ('2', url(1), 'build', 'skipped', True), ('2', url(1), 'docs', 'skipped', False),
            ('2', url(1), 'lint', 'permitted', False), ('2', url(1), 'mac', 'unavailable', False),
            ('2', url(1), 'slow', 'unfinished', False), ('4', url(4), 'e2e', 'skipped', False),
            ('epic', url(7), 'all', 'skipped', True)])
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

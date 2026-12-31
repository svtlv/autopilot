"""Autopilot 2: the report of a flow (decisions, design, stories, backlog, questions) and the
agrouter log lines of parallel sessions that share one log."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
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
    account, askdeadline, chataccount, cicommit, cleanfacts, cli, common, conductrec, epicstage, epicstory,
    flowclean, flowlist, flows, questions, removal, report, reportfacts, retry, routerlog, sessions,
    side, termhead, termreport, timing)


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

    def test_a_bad_record_of_another_session_stops_no_report(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        sdir = self.plan_session(flow)
        for number, bad in enumerate(('null', '[]', '"text"', '[1]', '7')):
            other = self.state / 'sessions' / f'20261201-090000-run-{number:04}'
            other.mkdir()
            (other / 'session.json').write_text(bad, encoding='utf-8')
        data = report.report_data(flow)
        self.assertEqual([x['session'] for x in data['sessions']], [sdir.name])
        self.assertEqual([x['session'] for x in flows.flow_sessions(flow)], [sdir.name])
        self.assertIn(flow, flowlist.sessions_by_flow(10))
        self.assertEqual([x['session'] for x in sessions.list_sessions(str(self.repo))], [sdir.name])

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
        # the text report has no part for them
        self.assertNotIn('run_retries', termreport.render(data, flows.load_flow(flow)))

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
            info['epic'] = {'branch': 'epic/x', 'pr': url(7)}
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

    def test_it_lists_each_run_with_no_external_review(self):
        limited = 'the codex limit lasts past usage_wait'
        line = 'the runner ran with no external review'
        for name, kind, step, reason in (
                ('20261201-100000-run-0001', 'run', '1', limited),
                ('20261201-100100-run-0002', 'run', '2', None),  # it had a review
                ('20261201-100200-run-0003', 'run', None, line),
                ('20261201-100300-plan-0004', 'plan', None, line)):
            sdir = self.state / 'sessions' / name
            sdir.mkdir(parents=True)
            common.write_json(sdir / 'session.json', {
                'kind': kind, 'target': 'docs/plans/p.md', 'repo': str(self.repo),
                'flow': self.flow,
                **({'step': step} if step else {})})
            common.write_json(sdir / 'state.json', {
                'status': 'done', **({'no_review': reason} if reason else {})})
        data = self.facts()
        self.assertEqual(data['no_external_review'], [
            {'session': '20261201-100000-run-0001', 'story': '1', 'reason': limited},
            {'session': '20261201-100200-run-0003', 'story': None, 'reason': line}])
        text = termreport.render(data, flows.load_flow(self.flow))
        _, _, part = text.partition('**Runs with no external review:**\n\n')
        self.assertEqual(part.split('\n\n', 1)[0].splitlines(), [
            '| Run | Story | Reason |', '| --- | --- | --- |',
            f'| 20261201-100000-run-0001 | Story 1 | {limited} |',
            f'| 20261201-100200-run-0003 | No story | {line} |'])
        self.assertNotIn('run-0002', text)  # it had a review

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
        self.assertFalse(epicstory.epic_has(gone, base))  # no repository folder, no proof

    def test_a_removed_epic_branch_does_not_change_the_answer_of_its_conflict(self):
        git(self.repo, 'branch', 'epic/x')
        old = git(self.repo, 'rev-parse', 'HEAD')
        self.write('base.txt', 'base\n')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-qm', 'base')
        new = git(self.repo, 'rev-parse', 'HEAD')

        def conflict(sha):
            story = conductrec.story(None, 'epic')
            conductrec.update_story(self.flow, 'epic', progress=conductrec.stage_progress(
                story, conflict={'story': 'a', 'epic': sha}))
        for sha, resolved in ((old, True), (new, False)):
            with self.subTest(resolved=resolved):
                git(self.repo, 'branch', '-f', 'epic/x', old)
                conflict(sha)
                with flows.edit_flow(self.flow) as info:
                    info['epic'] = {'branch': 'epic/x'}
                    self.assertFalse(epicstory.keep_conflict(info, None))  # it had no conflict
                    self.assertTrue(epicstory.keep_conflict(info, sha))
                git(self.repo, 'branch', '-D', 'epic/x')
                with flows.edit_flow(self.flow) as info:  # the clean-up again, after a kill
                    self.assertFalse(epicstory.keep_conflict(info, sha))
                self.assertEqual(self.facts()['conflicts'], [{'story': 'epic', 'resolved': resolved}])
        conflict(old)  # the saved answer is of another conflict
        self.assertEqual(self.facts()['conflicts'], [{'story': 'epic', 'resolved': False}])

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

    def test_the_final_request_has_its_checks_read_only_with_a_result_for_its_last_commit(self):
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/x', 'pr': PR(9), 'proof': {'head': 'h1'}}
        self.assertTrue(self.facts()['final_unread'])  # a publish by hand: no CI record
        conductrec.update_story(self.flow, epicstory.EPIC_ID,
                                ci={'url': PR(9), 't': 1, 'sha': 'h1'})
        for result, unread in ((None, True), ('failed', True), ('passed', False), ('none', False)):
            with self.subTest(result=result):
                conductrec.update_commit(self.flow, 'h1', {'url': PR(9), 't': 1, 'result': result})
                self.assertEqual(self.facts()['final_unread'], unread)
        with flows.edit_flow(self.flow) as info:  # a publish with a proof read that failed
            info['epic'].update(proof={}, published_at=2)
        self.assertTrue(self.facts()['final_unread'])
        with flows.edit_flow(self.flow) as info:  # an older version saved no proof
            del info['epic']['proof']
        self.assertFalse(self.facts()['final_unread'])

    def test_the_final_request_gives_its_checks_of_the_newest_head(self):
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/x', 'pr': PR(9), 'proof': {'head': 'h1'},
                            'published_at': 1}
        conductrec.update_story(self.flow, epicstory.EPIC_ID,
                                ci={'url': PR(9), 't': 2, 'sha': 'h1'})
        conductrec.update_commit(self.flow, 'h1', {
            'url': PR(9), 't': 1, 'result': 'failed', 'failures': [{'name': 'ci', 'required': True}]})
        self.assertEqual([x['name'] for x in self.facts()['required_left']], ['ci'])
        with flows.edit_flow(self.flow) as info:  # a later publish: nobody read its checks
            info['epic'].update(proof={'head': 'h2'}, published_at=3)
        data = self.facts()
        self.assertEqual((data['checks'], data['required_left'], data['final_unread']),
                         ([], [], True))
        conductrec.update_commit(self.flow, 'h2', {'url': PR(9), 't': 3, 'result': 'passed'})
        self.assertFalse(self.facts()['final_unread'])
        with conductrec.edit(self.flow) as rec:  # the gate merged the base into the branch
            rec['epic'] = {'synced': {'head': 'h3', 't': 4}}
        self.assertTrue(self.facts()['final_unread'])

    def test_a_publish_with_no_proof_shows_no_checks_of_an_older_head(self):
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/x', 'pr': PR(9), 'proof': {}, 'published_at': 3}
        conductrec.update_story(self.flow, epicstory.EPIC_ID,
                                ci={'url': PR(9), 't': 2, 'sha': 'h1'})
        conductrec.update_commit(self.flow, 'h1', {
            'url': PR(9), 't': 2, 'result': 'failed', 'merge': 'conflict', 'review': True,
            'failures': [{'name': 'ci', 'required': True}]})
        data = self.facts()
        self.assertEqual((data['checks'], data['required_left'], data['owner_actions'],
                          data['final_unread'], data['final_hold'], data['final_merged']),
                         ([], [], [], True, None, False))
        # a merge stays: also the record of an older head says it
        conductrec.update_commit(self.flow, 'h1', {'url': PR(9), 't': 2, 'result': 'merged'})
        self.assertTrue(self.facts()['final_merged'])
        with flows.edit_flow(self.flow) as info:  # a new request of the branch
            info['epic']['pr'] = PR(10)
        self.assertFalse(self.facts()['final_merged'])

    def test_the_final_request_says_what_holds_its_merge(self):
        with flows.edit_flow(self.flow) as info:
            info['epic'] = {'branch': 'epic/x', 'pr': PR(9), 'proof': {'head': 'h1'}}
        for merge, result, hold in (
                ('clean', 'passed', None), ('conflict', 'passed', 'conflict'),
                ('conflict', None, 'conflict'), ('conflict', 'merged', None),
                ('unknown', 'passed', 'merge-unknown'), ('unknown', 'none', 'merge-unknown'),
                ('unknown', 'merged', None), ('unknown', 'failed', 'failed'),
                ('unknown', 'closed', 'closed'), ('unknown', None, None)):
            with self.subTest(merge=merge, result=result):
                conductrec.update_commit(self.flow, 'h1', {
                    'url': PR(9), 't': 1, 'result': result, 'merge': merge})
                self.assertEqual(self.facts()['final_hold'], hold)

    def test_a_simple_flow_has_its_result_and_says_that_nobody_read_its_checks(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        with flows.edit_flow(flow) as info:
            info.update(result='incomplete', publish={'pr': PR(5), 'draft': True})
        data = report.report_data(flow)
        self.assertEqual(
            (data['result'], data['pull_request'], data['checks'], data['checks_unread']),
            ('incomplete', {'url': PR(5), 'draft': True, 'reason': reportfacts.ASKED}, [], True))


AP_RE = re.compile(r'\bAP (.+?)(?=,|\.(?: |$)|:| again\b| and (?:AP|run)\b|$)')
CODES = {value for module, names in (
    (removal, 'NO_RECORD OTHER_OWNER CHECKOUT ELSEWHERE OTHER_BRANCH CHANGES INSIDE UNMERGED NO_TARGET '
              'MOVED BUSY FAILED REUSED SESSION USED UNREAD SEVERAL REPOINTED INTERRUPTED'),
    (flowclean, 'REQUEST OPEN CLOSED UNREAD NO_HOST DELIVERABLE BUSY'), (cleanfacts, 'TAKEN'))
    for value in (getattr(module, name) for name in names.split())}


class CleanUp(FlowRepo):
    """`cleanfacts`: the clean-up in the report of a flow, from its records."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('complex', 'add caching', str(self.repo))['flow']
        self.set(state='done', epic={'branch': 'epic/x', 'pr': PR(9), 'remote': 'origin'}, steps={
            sid: {'title': sid, 'state': state, 'depends_on': []}
            for sid, state in (('1', 'done'), ('2', 'blocked'))})

    def set(self, **fields):
        with flows.edit_flow(self.flow) as info:
            info.update(fields)

    def entry(self, kind, sid, branch, remote=True, **cleanup):
        """A creation record with this clean-up. A space in the folder needs quotes in a command."""
        return {'kind': kind, 'id': sid, 'repo': str(self.repo), 'git_dir': '/r/.git',
                'branch': branch, 'branch_state': 'made', 'folder': f'/work of/{sid}',
                'worktree_state': 'made', 'cleanup': cleanup,
                **({'remote': {'name': 'origin', 'state': 'made'}} if remote else {})}

    def stays(self, code, **more):
        return dict.fromkeys(removal.PARTS, code) | more

    def data(self, *entries, **fields):
        self.set(made=list(entries), **fields)
        data = report.report_data(self.flow)
        json.dumps(data)
        return data

    def merged(self):
        self.set(final_merge={'url': PR(9), 'head': 'a1', 't': 1})

    def test_the_rows_say_what_went_and_what_stays_with_the_reason(self):
        proof = {'by': 'ancestor', 'target': 'epic/x', 'commit': 'a1'}
        data = self.data(
            self.entry('epic', 'epic', 'epic/x', keep='request'),
            self.entry('story', '1', 's/1', proof=proof, worktree='removed', remote_branch='gone',
                       local_branch='removed'),
            self.entry('story', '2', 's/2', keep='open'),
            self.entry('run', 'simple', 'old', remote=False, **self.stays('unmerged')),
            self.entry('side', 's1', 'side/1', proof=proof, worktree='removed', local_branch='removed',
                       remote_branch='reused'))
        self.assertEqual(list(data['cleanup'][0]), ['subject', 'made_for', 'branch', 'worktree', 'merged',
                                                    'state', 'left', 'reason'])
        parts = list(removal.PARTS)
        self.assertEqual([tuple(row.values()) for row in data['cleanup']], [
            ('epic', 'the integration branch of the epic', 'epic/x', '/work of/epic', False, 'kept',
             parts, cleanfacts.REASONS['request']),
            ('1', 'story 1', 's/1', '/work of/1', True, 'removed', [], None),
            ('2', 'story 2', 's/2', '/work of/2', False, 'kept', parts, cleanfacts.REASONS['open']),
            ('simple', 'an older run of the flow', 'old', '/work of/simple', False, 'kept',
             ['worktree', 'local_branch'], cleanfacts.REASONS['unmerged']),
            ('side-s1', 'side task s1 (worktree)', 'side/1', '/work of/s1', True, 'kept',
             ['remote_branch'], cleanfacts.REASONS['reused'])])
        self.assertEqual([(row['id'], row['class'], row['subject'], row['state'])
                          for row in data['problems']], [
            ('cleanup:2:s/2', 'cleanup', '2', 'open'),
            ('cleanup:simple:old', 'cleanup', 'simple', 'open'),
            ('cleanup:side-s1:side/1', 'cleanup', 'side-s1', 'open')])
        self.assertEqual([row['what'] for row in data['problems']], [
            'the worktree, the remote branch and the local branch of story 2 stay: its work is not done',
            'the worktree and the local branch of an older run of the flow stay: it has commits that '
            'are not merged',
            'the remote branch of side task s1 (worktree) stays: the flow did not make it'])
        self.assertEqual([row['names'] for row in data['problems']],
                         [['s/2', '/work of/2'], ['old', '/work of/simple'], ['side/1']])
        self.assertEqual(data['owner_actions'], [row['action'] for row in data['problems']])
        self.assertEqual((data['result'], data['pull_request']['draft']), (None, False))
        text = termreport.render(data, flows.load_flow(self.flow))
        _, _, part = text.partition('**Clean-up:**\n\n')
        told = 'kept: see "Problems"'  # a row with a problem does not repeat its reason
        self.assertEqual(part.split('\n\n', 1)[0].splitlines()[2:], [
            '| Epic: epic/x | the integration branch of the epic | nothing | no | kept: the final pull '
            'request or a requeue needs it |',
            '| Story 1: s/1 | story 1 | the worktree /work of/1, the local branch | yes | removed |',
            f'| Story 2: s/2 | story 2 | nothing | no | {told} |',
            f'| Flow: old | an older run of the flow | nothing | no | {told} |',
            # the remote branch is not in `left`, but nobody says that it is removed
            '| Side task s1: side/1 | side task s1 (worktree) | the worktree /work of/s1, the local '
            f'branch | yes | {told} |'])
        self.assertIn('\n| Side task s1 | the remote branch of side task s1', text)

    def test_only_an_ended_or_stopped_flow_has_problems_and_the_expected_final_work_has_none(self):
        rows = (self.entry('epic', 'epic', 'epic/x', keep='request'),
                self.entry('story', '2', 's/2', **self.stays('unmerged')),
                self.entry('story', '1', 's/1'))  # the clean-up failed: it has no result

        def subjects():
            data = self.data(*rows)
            return [row['subject'] for row in data['problems']]
        self.assertEqual(subjects(), ['2', '1'])
        for state in ('active', 'pausing', 'paused'):
            self.set(state=state)
            self.assertEqual(subjects(), [])
        resume = f'when the flow is stopped, continue it: AP flow resume --flow {self.flow}'
        for state in ('stopping', 'stopped'):
            self.set(state=state)
            data = self.data(*rows)
            self.assertEqual([(row['subject'], row['action']) for row in data['problems']],
                             [('2', resume), ('1', resume)])
            self.assertEqual(data['owner_actions'], [resume])
        self.assertEqual([row['reason'] for row in data['cleanup']], [
            cleanfacts.REASONS['request'], cleanfacts.REASONS['unmerged'], cleanfacts.NOT_ENDED])
        self.set(state='done')
        self.merged()  # the final request needs nothing any more
        self.assertEqual(subjects(), ['epic', '2', '1'])
        self.assertEqual([row['reason'] for row in report.report_data(self.flow)['cleanup']][-1],
                         cleanfacts.NO_TRY)
        self.set(epic={'branch': 'epic/x', 'pr': PR(10)})  # the merge was of another request
        self.assertEqual(subjects(), ['2', '1'])

    def test_a_story_that_waits_is_queued_again_after_the_ones_that_it_needs(self):
        self.set(steps={'2': {'title': '2', 'state': 'blocked', 'depends_on': ['3']},
                        '3': {'title': '3', 'state': 'failed', 'depends_on': []}})
        [row] = self.data(self.entry('story', '2', 's/2', keep='open'))['problems']
        queue = [['design', 'step', sid, '--flow', self.flow, '--state', 'queued'] for sid in '32']
        self.assertEqual(self.commands(row['action']), queue)
        self.assertIn("then run git -C ", row['action'])
        self.assertIn("worktree remove '/work of/2'", row['action'])
        self.merged()  # no requeue after the merge
        [row] = self.data(self.entry('story', '2', 's/2', keep='open'))['problems']
        self.assertEqual(self.commands(row['action']), [['flow', 'cleanup', '--flow', self.flow]])

    def test_a_final_branch_with_no_request_gets_the_publish_command(self):
        entry = self.entry('epic', 'epic', 'epic/x', keep='request')
        self.set(epic={'branch': 'epic/x', 'remote': 'origin'})
        [row] = self.data(entry)['problems']
        self.assertEqual(self.commands(row['action']), [['design', 'publish', '--flow', self.flow]])
        gone = self.entry('epic', 'epic', 'epic/x', keep='request', worktree='removed')
        [row] = self.data(gone)['problems']  # the publish needs the worktree
        self.assertEqual(self.commands(row['action']), [])
        self.assertIn('branch -D epic/x', row['action'])

        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        self.run_session(flow, '20261201-100000-run-a')
        self.run_session(flow, '20261201-110000-run-b')
        self.run_session(flow, '20261201-120000-run-c', started=False)
        self.run_session('another-flow', '20261201-130000-run-d')
        with flows.edit_flow(flow) as info:
            info.update(state='done', run={'branch': 'feature/x', 'path': '/work of/simple'},
                        made=[self.entry('run', 'simple', 'feature/x', keep='request')])
        [row] = report.report_data(flow)['problems']
        self.assertEqual(self.commands(row['action']), [['publish', '20261201-110000-run-b']])
        # the newest run works on another branch: its publish opens nothing for this one
        self.run_session(flow, '20261201-140000-run-e', worktree={'branch': 'feature/y'})
        [row] = report.report_data(flow)['problems']
        self.assertEqual(self.commands(row['action']), [])
        self.assertIn('branch -D feature/x', row['action'])

    def run_session(self, flow, sid, started=True, **meta):
        folder = common.state_root() / 'sessions' / sid
        folder.mkdir(parents=True)
        common.write_json(folder / 'session.json', {'flow': flow, 'kind': 'run', **meta})
        common.write_json(folder / 'state.json', {'pid': 1} if started else {})

    def test_a_run_branch_that_the_request_does_not_cover_is_a_problem(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        with flows.edit_flow(flow) as info:
            info.update(state='done', run={'branch': 'feature/y', 'path': '/work of/y'},
                        publish={'pr': PR(5), 'branch': 'feature/x'},
                        made=[self.entry('run', 'x', 'feature/x', keep='request'),
                              self.entry('run', 'y', 'feature/y', keep='request')])
        [row] = report.report_data(flow)['problems']
        self.assertEqual(row['names'][0], 'feature/y')
        self.assertEqual(self.commands(row['action']), [])  # a new clean-up keeps it again
        self.assertIn('branch -D feature/y', row['action'])

    def test_a_story_that_did_not_end_is_queued_again(self):
        entry = self.entry('story', '2', 's/2', keep='open')
        queue = ['design', 'step', '2', '--flow', self.flow, '--state', 'queued']
        failed = [*queue[:-1], 'failed']
        for state, commands in (('queued', [queue]), ('planning', [queue]),
                                ('running', [failed, queue]), ('merging', [failed, queue])):
            with self.subTest(state=state):
                self.set(steps={'2': {'title': '2', 'state': state, 'depends_on': []}})
                [row] = self.data(entry)['problems']
                self.assertEqual(self.commands(row['action']), commands)
        # no clean-up came to its end: the story still waits
        self.set(steps={'2': {'title': '2', 'state': 'blocked', 'depends_on': []}})
        [row] = self.data(self.entry('story', '2', 's/2'))['problems']
        self.assertEqual(self.commands(row['action']), [queue])

    def test_the_queue_order_names_each_held_up_story_once(self):
        needs = {'1': ('done', []), '5': ('failed', ['1']), '3': ('blocked', ['5']),
                 '4': ('blocked', ['5']), '2': ('blocked', ['3', '4', '1'])}
        self.set(steps={sid: {'title': sid, 'state': state, 'depends_on': deps}
                        for sid, (state, deps) in needs.items()})
        [row] = self.data(self.entry('story', '2', 's/2', keep='open'))['problems']
        self.assertEqual([argv[2] for argv in self.commands(row['action'])], ['5', '3', '4', '2'])

    def commands(self, action):
        """Each command of the driver in the action: the parser of the CLI takes it."""
        found = [shlex.split(text) for text in AP_RE.findall(action)]
        for argv in found:
            cli.build_parser().parse_args(argv)
        self.assertNotIn('AP ', termreport.CHAT_COMMAND_RE.sub('autopilot ', action))
        return found

    def test_each_reason_code_has_a_text_and_a_step_with_a_command(self):
        self.assertEqual(set(cleanfacts.REASONS), CODES)
        self.assertLessEqual(set(cleanfacts.STEPS), CODES)
        self.assertEqual(tuple(cleanfacts.PARTS), removal.PARTS)
        self.merged()
        again = ['flow', 'cleanup', '--flow', self.flow]
        for code in sorted(CODES - {cleanfacts.DELIVERABLE, cleanfacts.TAKEN}):
            with self.subTest(code=code):
                data = self.data(self.entry('story', '1', 's/1', sessions=['20261201-1-run-a'],
                                            **self.stays(code)))
                [row] = data['problems']
                self.assertIn(cleanfacts.REASONS[code], row['what'])
                self.assertIn(again, self.commands(row['action']))
                self.assertNotRegex(row['action'], r'[{}]|None')
                if '/work of/1' in row['action']:
                    self.assertIn("'/work of/1'", row['action'])
        [row] = self.data(self.entry('story', '1', 's/1', **self.stays('session')))['problems']
        self.assertIn('wait until no session works in ', row['action'])
        self.assertEqual(self.commands(row['action']), [again])
        self.assertIn(['stop', '20261201-1-run-a'], self.commands(self.data(self.entry(
            'story', '1', 's/1', sessions=['20261201-1-run-a'],
            **self.stays('session')))['problems'][0]['action']))
        [row] = self.data(self.entry('story', '1', 's/1', **self.stays('no-record')),
                          taken_over='flow-new')['problems']
        self.assertEqual(self.commands(row['action']), [])  # the clean-up refuses this flow
        self.assertIn("worktree remove '/work of/1'", row['action'])
        # the new flow has the work that it took over
        self.assertEqual(self.data(self.entry('story', '1', 's/1'), moved=[
            {'folder': '/work of/1', 'branch': 's/1'}])['cleanup'], [])

    def test_the_step_of_a_side_task_closes_it_and_shows_no_brief(self):
        folder = common.flow_dir(self.flow)
        common.write_json(folder / side.RECORD, {'tasks': {}})
        done, clean = (['side', what, '--flow', self.flow, '--id', 's1'] for what in ('done', 'clean'))
        again = ['flow', 'cleanup', '--flow', self.flow]
        entry = self.entry('side', 's1', 'side/1', keep='open')
        closed = self.entry('side', 's1', 'side/1', keep='closed')
        for state, row, steps in (
                ('running', entry, [done, again]), ('stopped', entry, [done, again]),
                ('ended', closed, [done, clean]), ('done', closed, [clean]), ('starting', entry, [again])):
            with self.subTest(state=state, code=row['cleanup']['keep']):
                with side.edit(self.flow) as tasks:
                    tasks['s1'] = {'id': 's1', 'state': state, 'work': {
                        'kind': 'worktree', 'repo': str(self.repo)}, 'brief': 'SECRET BRIEF'}
                data = self.data(row)
                self.assertEqual(self.commands(data['owner_actions'][0]), steps)
                self.assertNotIn('SECRET BRIEF', repr(data))

    def test_work_with_no_creation_record_is_named(self):
        lost = {'kind': 'story', 'id': '1', 'branch': 's/1', 'folder': str(self.repo), 'code': 'no-record'}
        here = {'kind': 'run', 'id': 'simple', 'branch': 'in-place', 'folder': None, 'code': 'no-record'}
        data = self.data(unrecorded=[lost, dict(lost, id='3', branch='s/3', folder='/gone'), here],
                         base_branch='main')
        self.assertEqual([(row['subject'], row['left'], row['merged']) for row in data['cleanup']], [
            ('1', ['worktree', 'local_branch'], True), ('3', ['local_branch'], None),
            ('simple', ['local_branch'], None)])
        repo = shlex.quote(str(self.repo))  # a path of Windows needs quotes
        self.assertIn(f'git -C {repo} switch main, then git -C {repo} branch -D in-place',
                      data['problems'][-1]['action'])  # Git deletes no branch that is checked out
        [row] = self.data(unrecorded=[dict(lost, left=['remote_branch'], remote='up')])['problems']
        self.assertIn('the remote branch of story 1 stays: ', row['what'])  # the rest went by hand
        self.assertIn(f'run git -C {repo} push up --delete s/1, then AP', row['action'])
        # the local branch is gone, so the look is at the remote one
        self.assertIn(f'with git -C {repo} fetch up s/1, then git -C {repo} log --oneline -n 20 '
                      'FETCH_HEAD. When', row['action'])

    def test_the_result_of_a_push_flow_is_a_problem_with_git_commands(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        with flows.edit_flow(flow) as info:
            info.update(state='done', run={'branch': 'feature/x', 'path': '/work of/run'},
                        made=[self.entry('run', 'simple', 'feature/x', keep='deliverable')])
        data = report.report_data(flow)
        self.assertEqual([(row['made_for'], row['state'], row['reason']) for row in data['cleanup']],
                         [('the run of the flow', 'deliverable', cleanfacts.REASONS['deliverable'])])
        [row] = data['problems']
        self.assertIn(cleanfacts.REASONS['deliverable'], row['what'])
        self.assertEqual((data['owner_actions'], self.commands(row['action'])), ([row['action']], []))
        self.assertIn("worktree remove '/work of/simple'", row['action'])
        self.assertIn('branch -D feature/x', row['action'])
        self.assertIn('| Flow: feature/x | the run of the flow | nothing | not known | the result of '
                      'the flow: see "Problems" |\n', termreport.render(data, flows.load_flow(flow)))

    def test_a_row_with_only_the_remote_branch_shows_the_rest_as_removed(self):
        data = self.data(self.entry('run', 'simple', 'old', worktree='removed', local_branch='removed',
                                    remote_branch='reused'))
        [row] = data['problems']
        self.assertIn('the remote branch of an older run of the flow stays: ', row['what'])
        self.assertIn('| Flow: old | an older run of the flow | the worktree /work of/simple, the local '
                      'branch | not known | kept: see "Problems" |\n',
                      termreport.render(data, flows.load_flow(self.flow)))

    def test_a_request_that_the_clean_up_found_closed_holds_the_merge(self):
        epic = {'branch': 'epic/x', 'pr': PR(9), 'proof': {'head': 'h1'}}
        conductrec.update_commit(self.flow, 'h1', {
            'url': PR(9), 't': 1, 'result': 'passed', 'merge': 'clean'})
        data = self.data(self.entry('epic', 'epic', 'epic/x', keep='request'), epic=epic)
        self.assertIsNone(data['final_hold'])
        data = self.data(self.entry('epic', 'epic', 'epic/x', keep='closed'), epic=epic)
        self.assertEqual(data['final_hold'], 'closed')
        ready = [{'kind': 'note', 'by': 'autopilot', 'text': 'the gate', 'epic_stage': epicstage.READY}]
        self.assertNotEqual(termhead.epic_state({'decisions': ready}), '')
        self.assertEqual(termhead.epic_state({**data, 'decisions': ready}), '')

    def left_lines(self, flow, data):
        text = termreport.render(data, flows.load_flow(flow))
        return [line for line in text.splitlines() if line.startswith('**Left:** ')]

    def finished(self, *entries, **fields):
        """The lines of what is left for an epic that ended `complete`."""
        epic = self.entry('epic', 'epic', 'epic/x', keep='request')
        gone = self.entry('story', '1', 's/1', worktree='removed', local_branch='removed',
                          remote_branch='removed')
        data = self.data(*(entries or (epic, gone)), **{'result': 'complete', **fields})
        return self.left_lines(self.flow, data)

    def test_a_complete_flow_says_that_only_its_final_request_is_left(self):
        line = ('**Left:** the final pull request {} and its worktree /work of/{}. Nothing else of the '
                'flow is left.')
        self.assertEqual(self.finished(), [line.format(PR(9), 'epic')])
        data = report.report_data(self.flow)  # the CI record says `merged` before the clean-up
        self.assertEqual(self.left_lines(self.flow, {**data, 'final_merged': True}), [])

        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        with flows.edit_flow(flow) as info:
            info.update(state='done', result='complete', run={'branch': 'feature/x'},
                        publish={'pr': PR(5), 'branch': 'feature/x'},
                        made=[self.entry('run', 'simple', 'feature/x', keep='request')])
        self.assertEqual(self.left_lines(flow, report.report_data(flow)), [line.format(PR(5), 'simple')])

    def test_no_line_of_what_is_left_when_more_stays_or_a_fact_is_missing(self):
        epic = self.entry('epic', 'epic', 'epic/x', keep='request')
        self.assertEqual(self.finished(epic, self.entry('story', '2', 's/2', keep='open')), [])
        with side.edit(self.flow) as tasks:
            tasks['s1'] = {'id': 's1', 'state': 'running', 'work': {'kind': 'worktree',
                                                                  'repo': str(self.repo)}}
        self.assertEqual(self.finished(epic, self.entry('side', 's1', 'side/1', keep='open')), [])
        self.assertEqual(self.finished(result='incomplete'), [])
        self.assertEqual(self.finished(epic={'branch': 'epic/x'}), [])  # no request
        self.set(epic={'branch': 'epic/x', 'pr': PR(9), 'remote': 'origin'})
        gone = self.entry('epic', 'epic', 'epic/x', keep='request', worktree='removed')
        self.assertEqual(self.finished(gone), [])
        self.assertEqual(self.finished(self.entry('story', '1', 's/1', worktree='removed',
                                                  local_branch='removed', remote_branch='removed')),
                         [])
        data = self.data(result='complete')  # no record of the clean-up at all
        self.assertEqual((data['cleanup'], self.left_lines(self.flow, data)), ([], []))
        self.assertEqual(len(self.finished()), 1)  # the control of the next line
        self.merged()  # a retained epic worktree after the merge
        self.assertEqual(self.finished(), [])


class FinalRequest(unittest.TestCase):
    """`reportfacts.pull_request`: is the final request a draft, and why."""

    def test_the_head_says_that_the_request_is_merged_and_gives_no_draft_state(self):
        data = {'design': {'pr': PR(9), 'base': 'main'},
                'pull_request': {'url': PR(9), 'draft': True, 'reason': 'stories wait'}}
        info = {'kind': 'complex', 'epic': {'pr': PR(9)}, 'final_merge': {'url': PR(9)}}
        line = f'**Pull request:** {PR(9)} into main (merged)'
        self.assertEqual(termhead.request_line(data, info), line)
        del info['final_merge']  # only the CI record says it, before the clean-up
        self.assertEqual(termhead.request_line({**data, 'final_merged': True}, info), line)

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
                ('a reused draft', simple(stayed_draft=True), {}, True, reportfacts.STAYED),
                ('another request', dict(epic(), final={'url': 'x', 'state': 'draft'}), {}, False,
                 None)):
            with self.subTest(name):
                self.assertEqual(reportfacts.pull_request(info, notes),
                                 {'url': url, 'draft': draft, 'reason': reason})
        for info in ({}, {'kind': 'complex', 'epic': {}}, {'kind': 'simple', 'publish': None}):
            with self.subTest(info):
                self.assertIsNone(reportfacts.pull_request(info, work))


SEL = '{"cli":"claude","model":"%s","effort":"high"}'


class FullReport(FlowRepo):
    """The text of one report from the records of an epic: two waves, two runs of one story, a run with
    no external review and a decision model."""
    maxDiff = None
    DAY = 1796126400  # 2026-12-01 12:00 UTC

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('complex', 'add caching', str(self.repo))['flow']

    def run_session(self, name, story, at, state, selected=()):
        """A run that started `at` seconds after DAY. selected: (seconds, section, task, model) of each
        step, with its line in the log of agrouter."""
        sdir = self.state / 'sessions' / name
        sdir.mkdir(parents=True)
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'target': f'docs/plans/s{story}.md', 'repo': str(self.repo), 'step': story,
            'flow': self.flow, 'created': self.DAY + at, 'executor': 'claude'})
        common.write_json(sdir / 'state.json', {'ended': self.DAY + at + 900, **state})
        lines = []
        for seconds, section, task, model in selected:
            t = self.DAY + at + seconds
            clock = time.strftime('%H:%M:%S', time.localtime(t))
            phase = 'implementing tasks' if task else 'first review'
            common.append_jsonl(sdir / 'events.jsonl', {
                't': clock, 'kind': 'section', 'section': section, 'phase': phase})
            if task:
                common.append_jsonl(sdir / 'events.jsonl', {
                    't': clock, 'kind': 'task-start', 'title': task})
            choice = {'cli': 'claude', 'model': model, 'effort': 'high', 'effective': {
                field: {'value': value, 'source': 'router'}
                for field, value in (('model', model), ('effort', 'high'))}}
            utc = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t + 1))
            lines.append(f'{utc} pid=7 agrouter: selection: {json.dumps(choice)}\n')
        (sdir / routerlog.KEPT_LOG).write_text(''.join(lines), encoding='utf-8')

    def records(self):
        first = {'index': 1, 'started': 1, 'done': 2, 'minutes': 5, 'commit': 'a1b2c3d feat: the store',
                 'did': 'Add the store', 'changes': '2 files (+9 -1): a.py, b.py', 'models': ['old']}
        self.run_session('20261201-120000-run-0001', '1', 0, {
            'status': 'failed', 'last_error': 'the disk is full',
            'task_log': {'Task 1: Store': first, 'Task 2: Limit': {'about': 'Add a limit'}}},
            [(10, 'task iteration 1', 'Task 1: Store', 'opus'),
             (300, 'task iteration 2', 'Task 2: Limit', 'opus')])
        # the resumed session has a copy of the task log
        self.run_session('20261201-123000-run-0002', '1', 1800, {
            'status': 'done', 'no_review': 'the codex limit lasts past usage_wait',
            'task_log': {'Task 1: Store': first, 'Task 2: Limit': {
                'done': 3, 'minutes': 12, 'commit': 'b2c3d4e feat: a limit'}}},
            [(10, 'task iteration 1', 'Task 2: Limit', 'sonnet'),
             (600, 'claude review 0: all findings', None, 'opus')])
        self.run_session('20261201-130000-run-0003', '2', 3600, {
            'status': 'failed', 'last_error': 'the tests do not pass',
            'task_log': {'Task 1: Page': {'about': 'Add the page'}}},
            [(10, 'task iteration 1', 'Task 1: Page', 'opus')])
        common.write_json(common.flow_dir(self.flow) / 'decisions/d1/decision.json', {
            'ref': f'{self.flow}.d1', 'event': 'run-failed', 'story': '2', 'starts': [
                {'time': 5, 'session': 's-d1', 'host': 'claude', 'model': 'opus', 'effort': 'high',
                 'source': 'agrouter', 'reason': None}]})
        with flows.edit_flow(self.flow) as info:
            info.update(state='done', result='incomplete', design={
                'path': 'docs/designs/cache.md', 'title': 'Cache'}, epic={'branch': 'epic/cache'}, steps={
                '1': {'title': 'Store', 'state': 'done', 'plan': 'docs/plans/s1.md', 'pr': PR(1)},
                '2': {'title': 'Page', 'state': 'failed', 'reason': 'the run failed',
                      'plan': 'docs/plans/s2.md', 'depends_on': ['1']},
                '3': {'title': 'Docs', 'state': 'queued', 'depends_on': ['1', '2']}})

    def test_a_task_of_a_run_that_still_lives_did_not_fail(self):
        self.run_session('20261201-120000-run-0001', '1', 0, {
            'status': 'running', 'pid': os.getpid(), 'ended': None,
            'task_log': {'Task 1: Store': {'about': 'Add the store'}}})
        data = report.report_data(self.flow)
        text = termreport.render(data, flows.load_flow(self.flow))
        self.assertIn('| Task 1: Store | – |', text)
        self.assertIn('run session 20261201-120000-run-0001 is still alive', text)

    def test_the_full_report_of_an_epic(self):
        self.records()
        data = report.report_data(self.flow)
        json.dumps(data)
        text = termreport.render(data, flows.load_flow(self.flow))
        self.assertEqual([line for line in text.splitlines() if line.startswith('#')], [
            '# Autopilot report: Cache', '## 1. Decided without you', '## 2. Problems',
            '## 3. Goal and what was done', '## Decision models', '## Backlog items added',
            '## 4. Open items'])
        self.assertEqual(text[text.index('## 3. '):], f"""\
## 3. Goal and what was done
**Goal:** add caching

**What was done:** 1 of 3 stories done · 2 of 3 tasks done

| Story | State | Plan | Pull request | Depends on |
| --- | --- | --- | --- | --- |
| Story 1: Store | done | docs/plans/s1.md | {PR(1)} | — |
| Story 2: Page | failed (the run failed) | docs/plans/s2.md | — | 1 |
| Story 3: Docs | queued | — | — | 1, 2 |

**Story 1: Store**

| Task | Status | What was done | Model and effort | Chosen by | Minutes | Commit |
| --- | --- | --- | --- | --- | --- | --- |
| Task 1: Store | ✓ | Add the store · 2 files (+9 -1): a.py, b.py | opus (high) | agrouter | 5 | a1b2c3d |
| Task 2: Limit | ✓ | feat: a limit | opus (high), then sonnet (high) | agrouter | 12 | b2c3d4e |

| Step | Model and effort | Chosen by |
| --- | --- | --- |
| claude review 0: all findings | opus (high) | agrouter |

**Story 2: Page**

| Task | Status | What was done | Model and effort | Chosen by | Minutes | Commit |
| --- | --- | --- | --- | --- | --- | --- |
| Task 1: Page | ✗ | Add the page · not finished | opus (high) | agrouter | — | — |

**Runs with no external review:**

| Run | Story | Reason |
| --- | --- | --- |
| 20261201-123000-run-0002 | Story 1 | the codex limit lasts past usage_wait |

## Decision models
| Event | Story | Model | Effort | Chosen by |
| --- | --- | --- | --- | --- |
| run-failed | Story 2 | opus | high | agrouter |

## Backlog items added
None.

## 4. Open items
- Story 2 · Task 1: Page · not finished
- Story 2 · run session 20261201-130000-run-0003 failed: the tests do not pass

**Next steps:**
- Correct the cause of each story that is not done, then queue it again.
- Review the branch epic/cache.

All details: autopilot report --flow {self.flow}
""")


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

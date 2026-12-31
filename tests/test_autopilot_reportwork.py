"""Part 3 of the final report and the open items (`reportwork`), from the data of a report: no
repository and no process."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
from autopilot_driver import flows, reportwork, termreport  # noqa: E402

FLOW = 'flow-20261201-100000-abcd'
LINK = 'https://github.com/o/r/pull/9'
TASK, REVIEW = 'implementing tasks', 'first review'
OLD_ERROR = 'the tests of the store do not pass on this computer'


def choice(model, task=None, section=None, how='chosen by agrouter', **more):
    return {'model': model, 'task': task, 'section': section, 'how': how,
            'phase': TASK if task else REVIEW, **more}


def run(name='s1', story=None, status='done', tasks=None, log=None, **more):
    """A run session. log: the choices in the log of agrouter, or None with no log."""
    return {'session': name, 'kind': 'run', 'story': story, 'status': status, 'task_log': tasks or {},
            'router_log': {'found': log is not None, 'selections': log or []}, **more}


class Work(unittest.TestCase):
    maxDiff = None

    def rows(self, data, header):
        """The cells of the table that starts with `header`."""
        lines = '\n'.join(reportwork.work_lines(data, {})).partition(f'| {header} |')[2]
        return [line.strip('| ').split(' | ')
                for line in lines.split('\n\n', 1)[0].splitlines()[2:]]

    def models(self, *sessions, header='Task'):
        """{task or step: (model, chosen by)}"""
        at = 3 if header == 'Task' else 1
        return {row[0]: tuple(row[at:at + 2]) for row in self.rows({'sessions': sessions}, header)}

    def test_the_models_come_from_the_log_of_agrouter(self):
        tasks = {'Task 1': {'models': ['printed']}, 'Task 2': {'models': ['printed']}}
        lost = {'fields': ['model'], 'code': 'timeout', 'message': 'no reply in 30 s'}
        first = run('s1', tasks=tasks, log=[
            choice('opus (high)', 'Task 1'), choice('opus (high)', 'Task 1'),
            choice('sonnet (high) [router fallback]', 'Task 1', how='x', fallback=lost)])
        second = run('s2', log=[choice('haiku', 'Task 1', how='set by task_model in .ralphex/config')])
        self.assertEqual(self.models(first, second), {
            'Task 1': (r'opus (high), then sonnet (high) \[router fallback\], then haiku',
                       'agrouter, then router fallback: no reply in 30 s, then set by task_model in '
                       '.ralphex/config'),
            'Task 2': (reportwork.NO_SELECTION, '—')})
        self.assertNotIn(reportwork.NO_LOG, reportwork.work_lines({'sessions': [first, second]}, {}))

    def test_a_run_with_no_router_log_gives_the_models_of_the_runner_and_says_so_once(self):
        steps = [{'section': 'task iteration 1', 'phase': TASK, 'model': 'opus', 'how': 'claude default'},
                 {'section': 'review 1', 'phase': REVIEW, 'model': 'sonnet', 'how': 'claude default'}]
        blind = run('s1', tasks={'Task 1': {'models': ['opus', 'haiku']}}, steps=steps)
        other = run('s2', story='2', tasks={'Task 9': {}}, steps=steps)
        self.assertEqual(self.models(blind), {'Task 1': ('opus, then haiku',
                                                         'claude default, then not known')})
        self.assertEqual(self.models(blind, header='Step'), {'review 1': ('sonnet', 'claude default')})
        lines = reportwork.work_lines({'sessions': [blind, other], 'steps': [{'id': '2'}]}, {})
        self.assertEqual(lines.count(reportwork.NO_LOG), 1)
        self.assertEqual([line for line in lines if line.startswith('**') and ':**' not in line],
                         ['**Story 2**', '**No story**'])

    def test_a_review_step_has_one_row_for_all_its_runs(self):
        steps = [{'section': 'review 1', 'phase': REVIEW, 'model': 'printed', 'how': 'x'},
                 {'section': 'review 2', 'phase': REVIEW, 'model': 'printed', 'how': 'x'}]
        found = self.models(run('s1', steps=steps, log=[choice('opus', section='review 1')]),
                            run('s2', steps=steps, log=[choice('sonnet', section='review 1'),
                                                        choice('haiku', section=None)]),
                            header='Step')
        self.assertEqual(found, {'review 1': ('opus, then sonnet', 'agrouter'),
                                 'review 2': (reportwork.NO_SELECTION, '—'),
                                 'step not known': ('haiku', 'agrouter')})

    def test_the_status_of_a_task_is_the_one_of_its_newest_entry(self):
        done = {'done': 5, 'commit': 'a1 x', 'minutes': 0}
        rows = self.rows({'sessions': [
            run('s1', tasks={'Task 1': {'about': 'old'}, 'Task 2': done}, log=[]),
            run('s2', alive=True, tasks={'Task 1': done, 'Task 3': {'about': 'new'}}, log=[])]}, 'Task')
        self.assertEqual([(row[0], row[1], row[2], row[5], row[6]) for row in rows], [
            ('Task 1', '✓', 'x', '0', 'a1'), ('Task 2', '✓', 'x', '0', 'a1'),
            ('Task 3', '–', 'new · not finished', '—', '—')])

    def test_each_side_task_has_a_row_and_an_open_one_is_an_open_item(self):
        data = {'flow': FLOW, 'side': [
            {'id': 's1', 'state': 'running'}, {'id': 's2', 'state': 'ended', 'warning': 'check it'},
            {'id': 's3', 'state': 'done'}]}
        self.assertEqual(self.rows(data, 'Task | State | Warning'), [
            ['s1', 'running', '—'], ['s2', 'ended', 'check it'], ['s3', 'done', '—']])
        self.assertEqual(reportwork.open_side(data), [
            'side task s1 is still running', 'side task s2 ended, and its result is not handled'])
        self.assertIn('- side task s1 is still running', reportwork.open_lines(data, {}))

    def test_the_explanation_comes_below_what_was_done_and_says_who_wrote_it(self):
        data = {'flow': FLOW, 'conflicts': [{'story': '1', 'resolved': True}], 'explanation': None}
        text = termreport.render(data, {'task': 'x'})
        self.assertIn('**What was done:** no work is recorded\n\n**Conflicts:**', text)
        self.assertNotIn('Explanation', text)
        data['explanation'] = {'commit': 'a' * 40, 'corrections': [],
                               'text': '**Summary**\n\n```\n  a ─► b\x1b[2J\n```\n'}
        first = f"no work is recorded\n\n**Explanation:** a model wrote this text. It describes the commit {'a' * 10}."
        body = '\n\n**Summary**\n\n```\n  a ─► b [2J\n```\n\n**Conflicts:**'
        self.assertIn(first + body, termreport.render(data, {'task': 'x'}))
        data['explanation']['corrections'] = [{'sha': 'b' * 40, 'subject': 'merge | the base'},
                                              {'sha': 'c' * 40, 'subject': 'fix: a <b>'}]
        self.assertIn(f"{first}\n\nThe code changed after this commit. The text does not describe these "
                      f"later commits:\n- {'b' * 10} merge \\| the base\n- {'c' * 10} fix: a \\<b>{body}",
                      termreport.render(data, {'task': 'x'}))

    def test_the_plan_of_the_goal_is_the_one_of_the_newest_run(self):
        plan = {'kind': 'plan', 'plan_file': 'docs/plans/a.md'}
        for path, data in (('docs/plans/a.md', {'sessions': [plan]}),
                           ('c.md', {'sessions': [plan, run(target='b.md'), run(target='c.md')]}),
                           (None, {'sessions': [plan], 'steps': [{'id': '1'}]}), (None, {})):
            with self.subTest(path=path):
                self.assertEqual(reportwork.goal_line(data, {'task': 'x'}),
                                 '**Goal:** x' + (f' · Plan: {path}' if path else ''))


class DecisionsAndBacklog(unittest.TestCase):
    def test_each_start_of_a_decision_model_says_who_chose_it(self):
        def start(source, **more):
            return {'event': 'plan-review', 'story': None, 'model': 'm', 'effort': 'e', 'source': source,
                    'reason': 'a reason', **more}
        for source, more, text in (
                ('agrouter', {}, 'agrouter'),
                ('agrouter', {'reused': True}, 'agrouter, same route as the first start'),
                ('default', {}, 'host default, because agrouter failed: a reason'),
                ('rule', {}, 'rule (no router in this repository)'),
                ('config', {}, 'the `[decision]` model of the autopilot config'), (None, {}, 'not known')):
            with self.subTest(source=source, more=more):
                row = reportwork.decision_model_row(start(source, **more))
                self.assertEqual(row, ['plan-review', 'Flow', 'm', 'e', text])
        self.assertEqual(reportwork.decision_model_row(start('rule', story='epic'))[1], 'Epic')
        found = dict(start('default', reason='timeout'), event='report-explanation')
        self.assertEqual(reportwork.decision_model_row(found), [
            'report-explanation', 'Flow', 'm', 'e', 'host default, because agrouter failed: timeout'])
        self.assertEqual(reportwork.decision_model_lines({}), ['None. No decision model started.'])

    def test_a_pending_backlog_item_is_one_line_with_no_link(self):
        item = {'title': 'Slow | query', 'file': 'docs/backlog/slow.md', 'worth': 'yes',
                'priority': 'P2', 'step': '3', 'state': 'merged'}
        data = {'backlog': [item, dict(item, title='Old [x]', priority=None, step=None),
                            dict(item, title='Late', state='pending')],
                'backlog_pending': {'folder': '/s/backlog', 'items': [{'title': 'Late', 'path': '/s/l'}]}}
        self.assertEqual(reportwork.backlog_lines(data), [
            r'- [Slow \| query](docs/backlog/slow.md) (yes, P2) · Story 3',
            r'- [Old \[x\]](docs/backlog/slow.md) (yes)',
            '- Late: still pending, not in any branch', '', 'The pending items are in /s/backlog'])
        self.assertEqual(reportwork.backlog_lines({}), ['None.'])


class OpenItems(unittest.TestCase):
    """The fixed rules of part 4."""
    maxDiff = None

    def items(self, info=None, **data):
        lines = reportwork.open_lines({'flow': FLOW, **data}, info or {'state': 'done'})
        return [line[2:] for line in lines[:lines.index('')] if line != 'None.']

    def test_an_error_is_open_only_when_nobody_continued_the_session(self):
        failed = run('s1', '1', 'failed', last_error=OLD_ERROR)
        line = f'Story 1 · run session s1 failed: {OLD_ERROR}'
        plan = {'session': 's0', 'kind': 'plan', 'story': None, 'status': 'failed', 'last_error': None}
        for found, data in (
                ([line], {'sessions': [failed]}),
                ([line], {'sessions': [failed, run('s2', '2')], 'steps': [{'id': '1', 'state': 'failed'}]}),
                ([], {'sessions': [failed], 'steps': [{'id': '1', 'state': 'done'}]}),
                ([], {'sessions': [failed, run('s2', '1', 'stopped')]}),  # a later run of the story
                ([], {'sessions': [plan, run('s2')]}),  # the run is done with another plan
                (['plan session s0 failed: no error is recorded'], {'sessions': [plan]}),
                ([], {'sessions': [plan], 'result': 'complete'}),
                ([], {'sessions': [dict(failed, kind='decide')]}),
                ([], {'sessions': [dict(failed, kind='report')]}),
                (['plan session s0 failed: no error is recorded'],  # a model did not do its work
                 {'sessions': [plan, dict(plan, session='s1', kind='report', status='done')]})):
            with self.subTest(data=data):
                self.assertEqual(self.items(**data), found)

    def test_an_item_repeats_no_problem_and_no_owner_action(self):
        failed = run('s1', '1', 'failed', last_error=OLD_ERROR)
        for more in ({'problems': [{'id': 'story:1:q1', 'what': f'the story is failed: {OLD_ERROR}'}]},
                     {'problems': [{'id': 'limit:1:s1', 'what': 'no reset'}]},
                     {'owner_actions': ['run AP resume s1']}):
            with self.subTest(more=more):
                self.assertEqual(self.items(sessions=[failed], **more), [])
        other = [{'id': 'ci:2:a', 'what': 'the checks failed'}]
        self.assertEqual(len(self.items(sessions=[failed], problems=other)), 1)

    def test_a_task_that_did_not_end_is_open_until_a_later_run_is_done(self):
        cut_off = run('s1', '1', 'stopped', {'Task 1': {'done': 1}, 'Task 2': {}})
        for found, data in ((['Story 1 · Task 2 · not finished'], {'sessions': [cut_off]}),
                            ([], {'sessions': [cut_off, run('s2', '1')]}),
                            ([], {'sessions': [cut_off], 'steps': [{'id': '1', 'state': 'done'}]})):
            with self.subTest(data=data):
                self.assertEqual(self.items(**data), found)

    def test_a_live_session_is_open(self):
        self.assertEqual(self.items(sessions=[run('s1', '1', 'running', alive=True), run('s2')]),
                         ['Story 1 · run session s1 is still alive'])

    def test_a_session_that_an_account_change_left_has_its_whole_step(self):
        step = 'exact resume lost: Task 2 has no commit.\nCommit it: git -C /w commit ' + 'a.py ' * 60
        def switch(**outcomes):
            return {'sessions': [{'session': name, 'outcome': outcome, 'kind': 'run', 'step': '1',
                                  'text': f'why {name}', 'user_step': step if name == 'b' else None}
                                 for name, outcome in outcomes.items()]}
        items = self.items(
            switches=[switch(a='blocked', b='blocked', m='held'),
                      switch(b='held', c='failed', d='long-limit', e='ended', m='moved')],
            sessions=[run('c', '1', 'failed', last_error='x'), run('d', '9', 'failed', last_error='y')])
        whole = ' '.join(step.split())
        self.assertEqual(items, [
            'Story 1 · session a still runs on the old account. Do this step, then it moves: why a',
            f'Story 1 · session b is stopped. Do this step, then run autopilot resume b: {whole}',
            'Story 1 · session c did not start again on the new account. Run autopilot resume c. The '
            'reason: why c',
            'Story 9 · session d did not move to the new account: why d'])
        self.assertEqual(self.items(switches=[switch(a='held')], sessions=[run('a', '1')]), [])
        self.assertEqual(self.items(switches=[switch(a='held')], sessions=[],
                                    steps=[{'id': '1', 'state': 'done'}]), [])

    def steps(self, info, **data):
        return reportwork.next_steps({'flow': FLOW, **data}, info)

    def test_the_next_steps_follow_the_state_of_the_flow(self):
        asked = {'pull_request': {'url': LINK, 'draft': False, 'reason': None}}
        review = f'Review the pull request {LINK}, then merge it.'
        resume = f'To continue the flow, run autopilot flow resume --flow {FLOW}'
        first = 'Do the owner actions at the start of this report.'
        done = {'state': flows.DONE}
        work = {'git': {'branch': 'feature/x'}, 'sessions': [run()]}
        for found, info, data in (
                ([review], done, asked),
                (['No step is necessary.'],
                 {**done, 'kind': 'complex', 'epic': {'branch': 'e', 'pr': LINK},
                  'final_merge': {'url': LINK}}, asked),
                # the CI record says it before the clean-up saves its mark
                (['No step is necessary.'], done, {**asked, 'final_merged': True}),
                (['Review the branch feature/x.'], done, work),
                ([first, review], done, {**asked, 'owner_actions': ['approve it']}),
                ([resume, f'Review the pull request {LINK}. Do not merge it yet: the flow is paused.'],
                 {'state': 'paused'}, asked),
                ([first], {'state': 'stopped'}, {'owner_actions': [f'AP flow resume --flow {FLOW}']}),
                (['Continue the flow flow-new, which has the work now.'],
                 {'state': 'stopped', 'taken_over': 'flow-new'}, {}),
                (['Correct the cause of each story that is not done, then queue it again.'], done,
                 {'steps': [{'id': '1', 'state': 'failed'}]})):
            with self.subTest(found=found):
                self.assertEqual(self.steps(info, **data), found)

    def test_a_request_that_is_not_ready_gets_no_merge_step(self):
        ready = {'url': LINK, 'draft': False, 'reason': None}
        held = f'Review the pull request {LINK}. Do not merge it yet: '

        def check(state):
            return {'required_left': [{'story': 'epic', 'pr': LINK, 'name': 'ci', 'state': state}]}
        for why, state, data in (
                ('the flow did not end', 'active', {}),
                ('the flow is stopped', 'stopped', {}),
                ('the flow is incomplete', flows.DONE, {'result': 'incomplete'}),
                ('it is a draft', flows.DONE, {'pull_request': {**ready, 'draft': True}}),
                ('its draft state is not known', flows.DONE,
                 {'pull_request': {**ready, 'draft': None}}),
                ('a required check did not pass', flows.DONE, check('failed')),
                ('it had a conflict at the last read of the host', flows.DONE,
                 {'final_hold': 'conflict'}),
                # an optional check failed: it is in no required item, and the driver read it
                ('a check failed at the last read of the host', flows.DONE,
                 {'final_hold': 'failed', 'final_unread': True}),
                ('it was closed at the last read of the host', flows.DONE,
                 {'final_hold': 'closed', 'final_unread': True}),
                ('the host did not say at the last read that it has no conflict', flows.DONE,
                 {'final_hold': 'merge-unknown'})):
            with self.subTest(why=why):
                found = self.steps({'state': state}, **{'pull_request': ready, **data})
                self.assertEqual(found[-1], f'{held}{why}.')
        # the user gives a missing approval with the review
        self.assertEqual(self.steps({'state': flows.DONE}, pull_request=ready, result='complete',
                                    **check('approval')),
                         [f'Review the pull request {LINK}, then merge it.'])

    def test_unread_checks_give_no_plain_merge_step(self):
        data = {'pull_request': {'url': LINK, 'draft': False, 'reason': None},
                'result': 'complete', 'required_left': []}
        for unread in ('checks_unread', 'final_unread'):
            with self.subTest(unread=unread):
                self.assertEqual(self.steps({'state': flows.DONE}, **data, **{unread: True}),
                                 [f'Review the pull request {LINK}. The driver did not read its '
                                  'checks: merge it only after each required check passes.'])

    def test_a_report_with_open_items_has_at_most_three_next_steps(self):
        data = {'flow': FLOW, 'owner_actions': ['x'], 'pull_request': {'url': LINK},
                'backlog_pending': {'folder': '/s', 'items': [{'title': 'Late'}]}}
        lines = reportwork.open_lines(data, {'state': 'paused'})
        self.assertEqual(lines[:3], ['- Backlog item: Late · still pending, not in any branch', '',
                                     '**Next steps:**'])
        self.assertEqual(len(lines[3:]), 3)
        self.assertEqual(reportwork.open_lines({'flow': FLOW}, {'state': 'done'}),
                         ['None.', '', '**Next step:** No step is necessary.'])


if __name__ == '__main__':
    unittest.main()

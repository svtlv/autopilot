"""The terminal watcher of a flow (`flow watch`): the final report that it prints."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import common, flows, report, termreport  # noqa: E402
from autopilot_driver.timing import NOT_ASKED  # noqa: E402
from test_autopilot_flows import FlowRepo  # noqa: E402

FLOW = 'flow-20261201-100000-abcd'
PR = 'https://github.com/o/r/pull/'


def choice(at, by, chosen, question=None, session='s-plan', **more):
    """An entry of `without_user`, made at 2026-12-01 10:<at>."""
    return {'t': f'2026-12-01 10:{at}', 'session': session, 'kind': 'question', 'by': by,
            'question': question, 'chosen': chosen, 'reason': None, 'waited_min': None,
            'recommended': None, **more}


SIMPLE = {
    'flow': FLOW,
    'without_user': [
        choice('00:05', 'auto', 'accept', 'Accept the plan?', waited_min=15.2, recommended=True,
               reason='no reply in 15 min: took the recommended option. It fits the task.'),
        choice('20:00', 'agent', 'All findings', 'Which findings should be applied?',
               reason='each one is a real fault'),
        choice('30:00', 'auto', 'Implement docs/plans/p.md → implement in a new worktree',
               'Implement docs/plans/p.md?', session=None, reason=NOT_ASKED),
        choice('40:00', 'ralphex', 'waiting on a rate limit', reason='hit your usage limit'),
        choice('50:00', 'auto', 'yes', 'Go on?', waited_min=60, recommended=False,
               reason='took the first option')],
    'decisions': [],
    'sessions': [
        {'session': 's-plan', 'kind': 'plan', 'target': 'add caching', 'status': 'done',
         'minutes': 4.6, 'task_log': {}, 'last_error': 'an old error'},
        {'session': 's-run', 'kind': 'run', 'target': 'docs/plans/p.md', 'status': 'failed',
         'minutes': 31.0, 'last_error': 'the tests\ndo not pass',
         'task_log': {'Task 1: a': {'done': 5}, 'Task 2: b': {'done': 9}, 'Task 3: c': {}}},
        {'session': 's-d1', 'kind': 'decide', 'target': f'{FLOW}.d1', 'status': 'done',
         'minutes': 1, 'task_log': {}}],
    'git': {'branch': 'feature/caching', 'base': 'master', 'folder': '/work/caching',
            'published': f'Opened draft pull request {PR}5 (feature/caching into master) as a '
                         'draft because: the tests do not pass',
            'commits': ['a1 feat: a', 'b2 feat: b'],
            'diffstat': [' a.py | 3 +++', ' 1 file changed, 3 insertions(+)']},
    'design': None, 'steps': [], 'backlog_pending': None}

SIMPLE_TEXT = f"""\
Autopilot report: {FLOW}

1. Decided without you
- 2026-12-01 10:00 · Accept the plan? → accept · by autopilot, no reply in 15 min · took the \
recommended option. It fits the task.
- 2026-12-01 10:20 · Which findings should be applied? → All findings · by agent · each one is a \
real fault
- 2026-12-01 10:30 · Implement docs/plans/p.md? → implement in a new worktree · by autopilot, not \
asked · decide = 0
- 2026-12-01 10:40 · waiting on a rate limit · by plan runner · hit your usage limit
- ⚠ review · 2026-12-01 10:50 · Go on? → yes · by autopilot, no reply in 60 min, no \
recommendation was ready · took the first option

To change a decision, revise the plan and run it again, or revert the commit.

2. Goal and what was done
Goal: add caching to the API
Result: stopped (the user has a new idea)
Branch: feature/caching into master · 2 commits · 1 file changed, 3 insertions(+)
Folder: /work/caching

Sessions:
- plan add caching · done · 5 min
- run docs/plans/p.md · failed · 31 min · 2 tasks done · the tests do not pass
- 1 decision model session

3. Pull request
Opened draft pull request {PR}5 (feature/caching into master) as a draft because: the tests do not \
pass

All details: autopilot report --flow {FLOW}
"""

EPIC = {
    'flow': FLOW, 'without_user': [], 'decisions': [], 'sessions': [],
    'git': {'branch': 'epic/users', 'base': 'master', 'folder': '/work/users',
            'published': f'Opened pull request {PR}9', 'worktree_removed': True,
            'commits': [f'{n} c' for n in range(report.COMMITS_SHOWN)], 'diffstat': []},
    'design': {'path': 'docs/designs/users.md', 'title': 'Users', 'branch': 'epic/users',
               'worktree': '/work/users', 'base': 'master', 'pr': f'{PR}9'},
    'steps': [
        {'id': '1', 'title': 'UserService', 'state': 'done', 'pr': f'{PR}7', 'reason': 'an old one'},
        {'id': '2a', 'title': 'Cache', 'state': 'failed', 'pr': None, 'reason': 'no Redis'},
        {'id': '3', 'title': 'Pages', 'state': None, 'pr': None, 'reason': None}],
    'backlog_pending': {'folder': '/state/backlog', 'items': [
        {'finding_key': 'k', 'title': 'Slow query', 'path': '/state/backlog/slow.md'}]}}

EPIC_TEXT = f"""\
Autopilot report: {FLOW}

1. Decided without you
None. You made all decisions.

2. Goal and what was done
Goal: add users
Epic: Users (docs/designs/users.md)
Branch: epic/users into master · 60 or more commits

Story  State   Title
1      done    UserService
2a     failed  Cache (no Redis)
3      queued  Pages

Sessions:
None. No runner started.

3. Pull request
Epic: {PR}9
Story 1: {PR}7

4. Backlog items that wait
These items are in no branch:
- Slow query
Their files are in /state/backlog

All details: autopilot report --flow {FLOW}
"""


class TerminalReport(unittest.TestCase):
    """`termreport.render`: the data of the report as text, with no model."""
    maxDiff = None

    def test_the_report_of_a_simple_flow_starts_with_the_decisions_and_has_the_pull_request(self):
        info = {'task': 'add caching to the API', 'state': 'stopped',
                'stop': {'reason': 'the user has a new idea'}}
        before = copy.deepcopy(SIMPLE)
        self.assertEqual(termreport.render(SIMPLE, info), SIMPLE_TEXT)
        self.assertEqual(SIMPLE, before)

    def test_the_report_of_an_epic_has_its_stories_its_pull_requests_and_the_waiting_items(self):
        self.assertEqual(termreport.render(EPIC, {'task': 'add users', 'state': 'active'}),
                         EPIC_TEXT)

    def test_the_fixed_text_tells_no_chat_to_do_a_step(self):
        for text in (SIMPLE_TEXT, EPIC_TEXT):
            for words in ('AP ', 'chat', 'flow next', 'mark-reported', 'Skill'):
                with self.subTest(words):
                    self.assertNotIn(words, text)

    def test_an_epic_with_no_request_does_not_show_the_one_of_a_story_as_its_own(self):
        data = dict(EPIC, design=dict(EPIC['design'], pr=None),
                    git=dict(EPIC['git'], published=f'Opened pull request {PR}7 (s1 into epic)'))
        self.assertEqual(termreport.request_lines(data),
                         ['The epic has no pull request.', f'Story 1: {PR}7'])

    def test_a_flow_that_stopped_before_its_first_runner_has_a_report(self):
        text = termreport.render({'flow': FLOW})
        for line in ('None. You made all decisions.', 'Goal: no task is recorded',
                     'None. No runner started.', 'None. Nothing was published.'):
            with self.subTest(line):
                self.assertIn(f'{line}\n', text)
        self.assertNotIn('Result:', text)

    def test_an_answer_that_two_logs_hold_is_one_line(self):
        ask, text = 'Review the plan draft', 'Review the plan draft → accept'
        data = {'without_user': [
            choice('00:01', 'agent', 'accept', ask, reason='it fits'),              # the receipt
            choice('00:07', 'agent', text, reason='trivial: it fits'),              # the conductor
            choice('00:08', 'agent', 'accept', ask, session='s-2', reason='it fits'),
            choice('05:00', 'agent', 'accept', ask, reason='it fits after a change'),
            choice('09:00', 'auto', 'Use SQL', 'Which store?', session=None, waited_min=15,
                   reason='no reply in 15 min: SQL is there'),                      # the queue
            choice('09:02', 'auto', 'Use SQL', 'Which store? (1/1)', waited_min=15,
                   reason='no reply in 15 min: SQL is there'),                      # its receipt
            choice('09:02', 'autopilot', 'no', 'Go on?', reason='not now'),
            choice('12:00', 'agent', '3', 'How many?', reason='it is enough')],     # no other log
            'decisions': [
                {'t': '2026-12-01 10:09:00', 'session': None, 'kind': 'answer', 'qid': 'f.q1',
                 'answer': 'Use SQL'},
                {'t': '2026-12-01 10:09:02', 'session': 's-plan', 'kind': 'answer', 'qid': 'f.q1',
                 'answer': 'Use SQL'},
                {'t': '2026-12-01 10:12:00', 'session': 's-plan', 'kind': 'answer', 'qid': 'f.q2',
                 'answer': '3'}]}
        self.assertEqual([line[21:] for line in termreport.decision_lines(data)[:-2]], [
            f'{text} · by agent, trivial · it fits',
            f'{text} · by agent · it fits',
            f'{text} · by agent · it fits after a change',
            'Which store? → Use SQL · by autopilot, no reply in 15 min · SQL is there',
            'Go on? → no · by autopilot · not now',
            'How many? → 3 · by agent · it is enough'])

    def test_a_long_question_is_cut_and_its_answer_stays(self):
        [line, *_] = termreport.decision_lines(
            {'without_user': [choice('00:01', 'agent', 'accept', 'why ' * 100, reason='r ' * 200)]})
        self.assertIn('... → accept · by agent · r r', line)
        self.assertLess(len(line), 2 * termreport.TEXT_LIMIT + 60)

    def test_no_text_of_a_model_or_the_repository_controls_the_terminal(self):
        bad = 'x\x1b]52;c;aGk=\x07\r\x1b[2Jy‮z\x9b1m\nnew line'

        def spoil(value):
            if isinstance(value, dict):
                return {k: v if k in ('state', 'status', 'kind', 'by', 't') else spoil(v)
                        for k, v in value.items()}
            if isinstance(value, list):
                return [spoil(v) for v in value]
            return bad if isinstance(value, str) else value
        for data, text in ((SIMPLE, SIMPLE_TEXT), (EPIC, EPIC_TEXT)):
            out = termreport.render(spoil(data), {'task': bad, 'state': 'stopped',
                                                  'stop': {'reason': bad}})
            self.assertIn('aGk=', out)
            self.assertEqual([c for c in out if not c.isprintable() and c != '\n'], [])
            self.assertLessEqual(len(out.splitlines()), len(text.splitlines()) + 1)  # `Result:`


class ReportOfARealFlow(FlowRepo):
    """`render` reads the keys that `report_data` writes."""

    def test_the_decisions_the_task_the_branch_and_the_pull_request_of_a_flow(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        folder = common.flow_dir(flow)
        common.log_decision(folder, kind='answer', by='auto', prompt='draft', waited_min=15,
                            question='Accept the plan?', answer='accept', recommended=True,
                            reason='no reply')
        common.log_decision(folder, kind='decision', by='autopilot',
                            text=f'Opened pull request {PR}3 (a into b)', reason='publish mode pr')
        common.log_decision(folder, kind='note', by='autopilot', text='only a note')
        text = termreport.render(report.report_data(flow), flows.load_flow(flow))
        first, rest = text.split('2. Goal and what was done\n')
        self.assertIn(' · Accept the plan? → accept · by autopilot, no reply in 15 min · no reply\n',
                      first)
        self.assertNotIn('only a note', text)
        self.assertIn(f'Goal: add caching\nBranch: {self.branch}', rest)
        self.assertIn(f'3. Pull request\nOpened pull request {PR}3 (a into b)\n', rest)


if __name__ == '__main__':
    unittest.main()

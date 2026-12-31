"""The terminal watcher of a flow (`flow watch`): its loop, the final report that it prints, and the
commands that start it."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
import unittest
from unittest import mock

try:
    import pty
except ImportError:  # Windows
    pty = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    cli, common, conductlaunch, conductrec, flowcmd, flowgroup, flows, flowwatch, gate, questions,
    report, reportfacts, reportwork, termhead, termreport, termtext, termwatch)
from autopilot_driver.timing import NOT_ASKED  # noqa: E402
from test_autopilot_flows import FlowRepo  # noqa: E402
from test_autopilot_termlease import LeaseCase  # noqa: E402

FLOW = 'flow-20261201-100000-abcd'
PR = 'https://github.com/o/r/pull/'
JOB = 'https://github.com/o/r/actions/runs/1/job/2'
RESTART = f'make a runner available and start the job again: {JOB}'
APPROVE = reportfacts.APPROVE.format(f'{PR}9')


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
         'restarts': [{'t': '10:20:00', 'error': 'x', 'category': 'transient'}],
         'task_log': {'Task 1: a': {'done': 5}, 'Task 2: b': {'done': 9}, 'Task 3: c': {}}},
        {'session': 's-d1', 'kind': 'decide', 'target': f'{FLOW}.d1', 'status': 'done',
         'minutes': 1, 'task_log': {}}],
    'git': {'branch': 'feature/caching', 'base': 'master', 'folder': '/work/caching',
            'published': f'Opened draft pull request {PR}5 (feature/caching into master) as a '
                         'draft because: the tests do not pass',
            'commits': ['a1 feat: a', 'b2 feat: b'],
            'diffstat': [' a.py | 3 +++', ' 1 file changed, 3 insertions(+)'],
            'commit_count': 2, 'changes': '1 file changed, 3 insertions(+)'},
    'design': None, 'steps': [], 'backlog_pending': None,
    'result': None, 'owner_actions': [], 'problems': [], 'checks_unread': True,
    'pull_request': {'url': f'{PR}5', 'draft': True, 'reason': reportfacts.ASKED}}

SIMPLE_INFO = {'task': 'add caching to the API', 'state': 'stopped', 'created': 1000,
               'stop': {'reason': 'the user has a new idea', 'stopped': 1000 + 47 * 60},
               'run': {'branch': 'feature/caching', 'path': '/work/caching'}}

SIMPLE_TEXT = f"""\
# Autopilot report: add caching to the API

**Result:** stopped (the user has a new idea) · feature/caching · 2 commits · 47 min · 1 restart

**Owner actions:** None.

**Pull request:** {PR}5 into master (a draft: the run or the user asked for a draft)

**Worktree:** /work/caching (kept for review). The driver removes it after the merge.

**Decided without you:** 5 decisions. Review them below.

## 1. Decided without you
| When | Decision | Made by | Why | How to change it |
| --- | --- | --- | --- | --- |
| 2026-12-01 10:00 | Accept the plan? → accept | autopilot, no reply in 15 min | took the \
recommended option. It fits the task. | revise the plan and run it again |
| 2026-12-01 10:20 | Which findings should be applied? → All findings | agent | each one is a \
real fault | revise the plan and run it again |
| 2026-12-01 10:30 | Implement docs/plans/p.md? → implement in a new worktree | autopilot, not \
asked | decide = 0 | revise the plan and run it again |
| 2026-12-01 10:40 | waiting on a rate limit | plan runner | hit your usage limit | nothing to do |
| 2026-12-01 10:50 | ⚠ review · Go on? → yes | autopilot, no reply in 60 min, no recommendation \
was ready | took the first option | revise the plan and run it again |

## 2. Problems
None.

## 3. Goal and what was done
**Goal:** add caching to the API · Plan: docs/plans/p.md

**What was done:** 1 file changed, 3 insertions(+) · 2 of 3 tasks done

**Tasks:**

| Task | Status | What was done | Model and effort | Chosen by | Minutes | Commit |
| --- | --- | --- | --- | --- | --- | --- |
| Task 1: a | ✓ | — | model not known | — | — | — |
| Task 2: b | ✓ | — | model not known | — | — | — |
| Task 3: c | ✗ | not finished | model not known | — | — | — |

Models from the runner output: agrouter log not found.

**Final request:** a draft · the run or the user asked for a draft

**Checks:**

The driver did not read the checks.

## Decision models
None. No decision model started.

## Backlog items added
None.

## 4. Open items
- Task 3: c · not finished
- run session s-run failed: the tests do not pass

**Next steps:**
- To continue the flow, run autopilot flow resume --flow {FLOW}
- Review the pull request {PR}5. Do not merge it yet: the flow is stopped.

All details: autopilot report --flow {FLOW}
"""

EPIC = {
    'flow': FLOW, 'without_user': [], 'decisions': [], 'sessions': [],
    'git': {'branch': 'epic/users', 'base': 'master', 'folder': '/work/users',
            'published': f'Opened pull request {PR}9', 'worktree_removed': True,
            'commits': [f'{n} c' for n in range(report.COMMITS_SHOWN)], 'diffstat': [],
            'commit_count': 214, 'changes': None},
    'design': {'path': 'docs/designs/users.md', 'title': 'Users', 'branch': 'epic/users',
               'worktree': '/work/users', 'base': 'master', 'pr': f'{PR}9'},
    'steps': [
        {'id': '1', 'title': 'UserService', 'state': 'done', 'pr': f'{PR}7', 'reason': 'an old one'},
        {'id': '2a', 'title': 'Cache', 'state': 'failed', 'pr': None, 'reason': 'no Redis'},
        {'id': '3', 'title': 'Pages', 'state': None, 'pr': None, 'reason': None}],
    'checks': [
        {'story': '1', 'pr': f'{PR}7', 'name': 'unit', 'state': 'passed', 'required': True},
        {'story': '1', 'pr': f'{PR}7', 'name': 'e2e', 'state': 'failed', 'required': False},
        {'story': '1', 'pr': f'{PR}7', 'name': 'build', 'state': 'skipped', 'required': True},
        {'story': '1', 'pr': f'{PR}7', 'name': 'docs', 'state': 'skipped', 'required': False},
        {'story': '2a', 'pr': f'{PR}8', 'name': 'mac', 'state': 'unavailable', 'required': True},
        {'story': 'epic', 'pr': f'{PR}9', 'name': 'lint', 'state': 'permitted', 'required': False},
        {'story': 'epic', 'pr': f'{PR}9', 'name': '', 'state': 'unfinished', 'required': True}],
    'backlog_pending': {'folder': '/state/backlog', 'items': [
        {'finding_key': 'k', 'title': 'Slow query', 'path': '/state/backlog/slow.md'}]},
    'result': 'incomplete', 'owner_actions': [RESTART, APPROVE], 'checks_unread': False,
    'problems': [
        {'id': 'runner:2a:a1:x', 'class': 'runner', 'subject': '2a', 'state': 'open',
         'what': 'no runner took the job', 'names': ['mac'], 'count': 2,
         'tries': ['2026-12-01 10:00:00', '2026-12-01 10:30:00'], 'skipped': 'this CI job',
         'action': RESTART, 'solved_by': None},
        {'id': 'network:epic:publish', 'class': 'network', 'subject': 'epic', 'state': 'solved',
         'what': 'no network', 'names': [], 'count': 0, 'tries': [None], 'skipped': '',
         'action': 'connect the network', 'solved_by': 'the network is back'}],
    'pull_request': {'url': f'{PR}9', 'draft': True, 'reason': reportfacts.PROBLEMS_OPEN},
    'conflicts': [{'story': '1', 'resolved': True}, {'story': 'epic', 'resolved': False}],
    'ci_retries': [
        {'story': '1', 'commit': 'a1b2c3d4e5f6a7b8', 'name': 'mac', 'count': 2,
         'tries': ['2026-12-01 10:00:00', '2026-12-01 10:30:00'], 'result': 'passed'},
        {'story': None, 'commit': 'f0f0', 'name': None, 'count': 2,
         'tries': ['2026-12-01 09:00:00', '2026-12-01 09:05:00'], 'result': None}],
    'required_left': [
        {'story': '2a', 'pr': f'{PR}8', 'name': 'mac', 'state': 'unavailable'},
        {'story': 'epic', 'pr': f'{PR}9', 'name': None, 'state': 'approval'}],
    'cleanup': [
        {'subject': 'epic', 'made_for': 'the integration branch of the epic', 'branch': 'epic/users',
         'worktree': '/work/users', 'merged': False, 'state': 'kept',
         'left': ['worktree', 'remote_branch', 'local_branch'],
         'reason': 'the final pull request or a requeue needs it'},
        {'subject': '1', 'made_for': 'story 1', 'branch': 'feature/users-1', 'worktree': '/work/1',
         'merged': True, 'state': 'removed', 'left': [], 'reason': None},
        {'subject': 'side-s1', 'made_for': 'side task s1 (worktree)', 'branch': 'side/s1',
         'worktree': '/work/s1', 'merged': None, 'state': 'kept', 'left': ['local_branch'],
         'reason': 'the flow did not make it'}]}

EPIC_INFO = {'task': 'add users', 'state': 'done', 'created': 1000, 'done_at': 1000 + 125 * 60}

EPIC_TEXT = f"""\
# Autopilot report: Users

**Result:** partly done · epic/users · 214 commits · 2 h 5 min · incomplete

**Owner actions:**
- {RESTART}
- {APPROVE}

**Epic:** Users · docs/designs/users.md · epic/users

**Pull request:** {PR}9 into master (a draft: problems of the flow are open)

**Decided without you:** 0 decisions.

## 1. Decided without you
None. You made all decisions.

## 2. Problems
| Subject | What happened | Tries | Skipped work | State | Action |
| --- | --- | --- | --- | --- | --- |
| Story 2a: Cache | no runner took the job (mac) | 2: 2026-12-01 10:00, 2026-12-01 10:30 | this \
CI job | open | {RESTART} |
| Epic | no network | none | — | solved: the network is back | nothing to do |

## 3. Goal and what was done
**Goal:** add users

**What was done:** 1 of 3 stories done

| Story | State | Plan | Pull request | Depends on |
| --- | --- | --- | --- | --- |
| Story 1: UserService | done | — | {PR}7 | — |
| Story 2a: Cache | failed (no Redis) | — | — | — |
| Story 3: Pages | queued | — | — | — |

**Final request:** a draft · problems of the flow are open

**Conflicts:**

| Story | Conflict |
| --- | --- |
| Story 1 | resolved |
| Epic | not resolved |

**CI retries:**

| Story | Job | Commit | Tries | Result |
| --- | --- | --- | --- | --- |
| Story 1 | mac | a1b2c3d4e5 | 2: 2026-12-01 10:00, 2026-12-01 10:30 | passed |
| No story | no name | f0f0 | 2: 2026-12-01 09:00, 2026-12-01 09:05 | no runner took it |

**Checks:**

| Story | Check | State | Required |
| --- | --- | --- | --- |
| Story 1 | unit | passed | yes |
| Story 1 | e2e | failed | no |
| Story 1 | build | skipped | yes |
| Story 1 | docs | skipped | no |
| Story 2a | mac | did not run (no runner, or it was cancelled) | yes |
| Epic | lint | failed, and the project permits it | no |
| Epic | no name | did not end | yes |

**Required before the merge:**

| Story | Missing item | State |
| --- | --- | --- |
| Story 2a | mac | did not run (no runner, or it was cancelled) |
| Epic | approval | missing |

**Clean-up:**

| Work | Made for | Removed | Merged | State |
| --- | --- | --- | --- | --- |
| Epic: epic/users | the integration branch of the epic | nothing | no | kept: the final pull request \
or a requeue needs it |
| Story 1: feature/users-1 | story 1 | the worktree /work/1, the local branch | yes | removed |
| Side task s1: side/s1 | side task s1 (worktree) | the worktree /work/s1 | not known | kept: the \
flow did not make it |

## Decision models
None. No decision model started.

## Backlog items added
- Slow query: still pending, not in any branch

The pending items are in /state/backlog

## 4. Open items
- Backlog item: Slow query · still pending, not in any branch

**Next steps:**
- Do the owner actions at the start of this report.
- Review the pull request {PR}9. Do not merge it yet: the flow is incomplete.
- Add the pending backlog items in /state/backlog to a branch.

All details: autopilot report --flow {FLOW}
"""


class TerminalReport(unittest.TestCase):
    """`termreport.render`: the data of the report as text, with no model."""
    maxDiff = None

    def test_the_report_of_a_simple_flow_has_its_head_its_decisions_and_the_pull_request(self):
        before = copy.deepcopy((SIMPLE, SIMPLE_INFO))
        self.assertEqual(termreport.render(SIMPLE, SIMPLE_INFO), SIMPLE_TEXT)
        self.assertEqual((SIMPLE, SIMPLE_INFO), before)

    def test_the_report_of_an_epic_has_its_stories_requests_checks_and_waiting_items(self):
        before = copy.deepcopy(EPIC)
        self.assertEqual(termreport.render(EPIC, EPIC_INFO), EPIC_TEXT)
        self.assertEqual(EPIC, before)

    def head(self, data, info):
        """The lines between the title and the first part, by their name."""
        text = termreport.render({'flow': FLOW, **data}, info).split('\n## 1. ', 1)[0]
        return {name.strip('* '): line for line in text.splitlines()
                for name, _, line in [line.partition(':** ')] if line}

    def result(self, data, info):
        return self.head(data, info)['Result']

    def test_the_result_has_one_word_for_each_end_of_a_flow(self):
        def story(state):
            return {'steps': [{'id': '1', 'state': 'failed'}, {'id': '2', 'state': state}]}

        def run(status, kind='run'):
            return {'sessions': [{'kind': kind, 'status': status}], 'git': {'branch': 'feature/x'}}
        done, cut_off = {'state': 'done'}, {'result': 'incomplete'}
        for word, data, info in (
                ('done', {'result': 'complete'}, done),
                ('done', {}, done),  # an older flow has no `result`
                ('partly done', {**cut_off, **story('done')}, done),
                ('partly done', {**cut_off, **run('done')}, done),
                ('failed', {**cut_off, **story('blocked')}, done),
                ('failed', {**cut_off, **run('failed')}, done),
                ('failed', {**cut_off, **run('done', 'plan')}, done),  # a plan is no work
                ('stopped', {}, {'state': 'stopped'}),
                ('stopped (a new idea)', {}, {'state': 'stopped', 'stop': {'reason': 'a new idea'}}),
                ('paused (lunch)', {}, {'state': 'paused', 'halt': {'reason': 'lunch'}}),
                ('stopping', {}, {'state': 'stopping'}),
                (termhead.NO_END, {}, {'state': 'active'}),
                (termhead.NO_END, {}, {})):
            with self.subTest(word=word, data=data):
                found = self.result(data, info).split(' · ')
                self.assertEqual(found[0], word)
                self.assertEqual(found[-1] == 'incomplete', 'result' in data and data != {
                    'result': 'complete'})

    def test_the_duration_goes_from_the_first_start_to_the_recorded_end(self):
        for text, info in (
                ('0 min', {'state': 'done', 'created': 1000, 'done_at': 1010}),
                ('59 min', {'state': 'done', 'created': 1000, 'done_at': 1000 + 59 * 60}),
                ('2 h', {'state': 'stopped', 'created': 1000, 'done_at': 5,
                         'stop': {'t': 9, 'stopped': 1000 + 7200}}),
                ('26 h 1 min', {'state': 'paused', 'created': 1000,
                                'halt': {'t': 1000 + 26 * 3600 + 60}}),
                ('duration not known', {'state': 'done', 'created': 1000}),
                ('duration not known', {'state': 'done', 'done_at': 1000}),
                ('duration not known', {'state': 'done', 'created': 1000, 'done_at': 'x'}),
                ('duration not known', {'state': 'done', 'created': 1000, 'done_at': 900}),
                ('duration not known', {'state': 'active', 'created': 1000, 'done_at': 5000})):
            with self.subTest(text=text, info=info):
                self.assertEqual(self.result({}, info).split(' · ')[2], text)

    def test_the_head_has_a_line_for_each_account_change_and_each_limit_wait(self):
        data = {'switches': [
            {'t': '2026-12-01 10:15:20', 'old': 'a@x (~/.claude)', 'new': None, 'stage': 'run',
             'story': '1, 2', 'sessions': [
                 {'session': 's1', 'outcome': 'moved'}, {'session': 's2', 'outcome': 'blocked'}]},
            {'t': '2026-12-01 11:15:20', 'old': 'b', 'new': 'c', 'stage': None, 'story': None,
             'sessions': []}],
            'waits': [
                {'armed': '2026-12-01 10:00:09', 'fired': '2026-12-01 12:30:09', 'waited_min': 150,
                 'reason': 'the usage limit resets at 12:30'},
                {'armed': '2026-12-01 13:00:00', 'fired': None, 'waited_min': None,
                 'reason': None}]}
        text = termreport.render({'flow': FLOW, **data}, {})
        self.assertEqual([line for line in text.splitlines() if line.startswith(
            ('**Account', '**Limit'))], [
            '**Account change:** 2026-12-01 10:15 · a@x (~/.claude) → unknown · run, Story 1, 2 · '
            '1 session moved',
            '**Account change:** 2026-12-01 11:15 · b → c · 0 sessions moved',
            '**Limit wait:** 150 min · 2026-12-01 10:00 → 2026-12-01 12:30 · the usage limit resets '
            'at 12:30',
            '**Limit wait:** did not fire · 2026-12-01 13:00'])
        self.assertNotIn('**Account', SIMPLE_TEXT)
        self.assertNotIn('**Limit', SIMPLE_TEXT)

    def test_a_flow_with_no_request_says_if_its_branch_is_pushed_and_why(self):
        def none(mode, reason):
            return {'no_request': {'branch': 'b', 'mode': mode, 'reason': reason, 'step': None}}
        pushed = {'git': {'published': 'Pushed b to origin'}}
        for line, data in (
                ('pushed only: no pull request', none('push', 'no pull request')),
                ('pushed only: the host has no support',
                 {**none('pr', 'the host has no support'), **pushed}),
                ('not published: the user keeps it', none('off', 'the user keeps it')),
                ('not published: no reason is recorded', none('off', None)),
                ('Pushed b to origin', pushed),  # an older record
                ('not published', {}),
                ('not published', {**pushed, 'steps': [{'id': '1'}]})):  # the line of a story
            with self.subTest(line=line):
                self.assertEqual(self.head(data, {})['Pull request'], line)

    def test_the_worktree_line_names_what_removes_it(self):
        path = '/work of/x'
        info = {'state': 'done', 'run': {'branch': 'b', 'path': path}}
        row = {'subject': 'simple', 'branch': 'b', 'worktree': path, 'left': ['worktree'],
               'state': 'kept', 'merged': False, 'made_for': 'the run', 'reason': 'r'}
        problem = {'id': 'cleanup:simple:b', 'class': 'cleanup', 'subject': 'simple',
                   'state': 'open', 'what': 'it stays', 'action': 'remove it'}
        asked = {'pull_request': {'url': f'{PR}5', 'draft': False, 'reason': None}}
        for line, data, more in (
                (f'{path} (kept for review). The driver removes it after the merge.',
                 {**asked, 'cleanup': [row]}, {}),
                (f"{path} (kept for review). To remove it, run git worktree remove '{path}'", {}, {}),
                (f'{path} (kept: see "Problems")', {'cleanup': [row], 'problems': [problem]}, {}),
                (f'{path} (in use: the flow did not end)', asked, {'state': 'paused'}),
                (None, {**asked, 'cleanup': [dict(row, left=['local_branch'])]}, {}),
                (None, {'git': {'worktree_removed': True}}, {}),
                (None, asked, {'run': {'path': path, 'worktree_removed': True}}),
                (None, asked, {'run': None})):  # the run worked in the checkout
            with self.subTest(line=line, data=data):
                self.assertEqual(self.head(data, {**info, **more}).get('Worktree'), line)

    def test_a_title_cannot_change_the_layout(self):
        bad = 'one | two\x1b[2J\n\n## 9. Fake <b>`x`\\'
        text = termreport.render({'flow': FLOW}, {'task': bad})
        self.assertEqual(text.splitlines()[0],
                         r'# Autopilot report: one \| two \[2J ## 9. Fake \<b>\`x\`\\')
        data = {'design': {'title': bad, 'branch': 'epic/x'}, 'steps': [
            {'id': '1', 'title': bad, 'state': 'failed'}],
            'problems': [{'subject': '1', 'state': 'open', 'what': bad, 'names': [bad]}]}
        lines = termreport.render({'flow': FLOW, **data}, {'task': 'x'}).splitlines()
        self.assertEqual([line for line in lines if line.startswith('#')], [
            lines[0], '## 1. Decided without you', '## 2. Problems', '## 3. Goal and what was done',
            '## Decision models', '## Backlog items added', '## 4. Open items'])
        problem, story = [line for line in lines if line.startswith('| Story 1')]
        for row, cells in ((problem, 6), (story, 5)):
            self.assertEqual(len(re.findall(r'(?<!\\)\|', row)), cells + 1)

    def test_a_command_a_link_and_a_path_stay_whole(self):
        link = f'https://git.example.com/{"group/" * 60}app/-/merge_requests/9'
        path = '/work/' + 'deep/' * 80 + 'tree'
        action = f'free the disk and run git -C {path} status, then AP flow resume --flow {FLOW}'
        data = {**EPIC, 'owner_actions': [action, 'a\nsecond\tline'],
                'design': dict(EPIC['design'], pr=link, worktree=path, path=f'docs{path}.md'),
                'git': dict(EPIC['git'], worktree_removed=False), 'cleanup': [],
                'pull_request': {'url': link, 'draft': False, 'reason': None},
                'problems': [dict(EPIC['problems'][0], action=action, names=[path])],
                'without_user': [choice('00:01', 'autopilot', f'Opened pull request {link} (a into b)',
                                        reason=f'{"word " * 28}{path} and more ' + 'word ' * 40)]}
        text = termreport.render(data, EPIC_INFO)
        self.assertIn(f'**Owner actions:**\n- {action}\n- a second line\n', text)
        self.assertIn(f'**Pull request:** {link} into master (not a draft)\n', text)
        self.assertIn(f'**Epic:** Users · docs{path}.md · epic/users\n', text)
        self.assertIn(f'**Worktree:** {path} (kept for review)', text)
        [_, _, row] = termreport.problem_lines(data)
        self.assertTrue(row.endswith(f'| {action} |'), row)
        self.assertIn(f'no runner took the job ({path})', row)
        [_, _, row] = termreport.decision_lines(data)
        self.assertIn(f'| Opened pull request {link}... |', row)
        self.assertIn(f'word {path}... | close the pull request |', row)

    def test_a_problem_of_the_design_shows_a_part_of_a_long_list_of_names(self):
        row = {'subject': conductrec.DESIGN, 'state': 'open', 'what': 'no review',
               'names': list('abcdefg'), 'count': 1, 'tries': [None], 'skipped': '',
               'action': None, 'solved_by': None}  # a try from before the count has no time
        self.assertEqual(termreport.problem_lines({'problems': [row]})[2:], [
            '| Design | no review (a, b, c, d, e and 2 more) | 1 | — | open | — |'])

    def test_an_old_record_gives_a_short_text_and_no_error(self):
        data = {'problems': [{'subject': 'flow', 'state': 'open'}], 'without_user': [{}],
                'switches': [{}], 'waits': [{}], 'steps': [{}], 'sessions': [{'kind': 'run'}],
                'design': {}, 'owner_actions': None}
        head = self.head(data, {'state': 'done'})
        self.assertEqual(head['Result'], 'done · no branch · duration not known')
        self.assertEqual(self.result(dict(data, git={'branch': 'b'}), {}),
                         f'{termhead.NO_END} · b · commits not known · duration not known')

    def test_each_kind_of_decision_says_how_to_change_it(self):
        for by, kind, chosen, question, action in (
                ('agent', 'answer', 'accept', 'Accept the plan?', termreport.PLAN_AGAIN),
                ('agent', 'decision', 'Review the draft → accept', None, termreport.PLAN_AGAIN),
                ('agent', 'fix', 'corrected the test', None, termreport.REVERT),
                ('agent', 'decision', 'skipped the review', None, termreport.RUN_AGAIN),
                ('agrouter', 'recovery', 'not routed', None, termreport.RUN_AGAIN),
                ('ralphex', 'recovery', 'waiting', None, termreport.NOTHING),
                ('autopilot', 'recovery', 'carried the session files to b', None,
                 termreport.NOTHING),
                ('autopilot', 'decision', f'Updated pull request {PR}5', None, termreport.CLOSE),
                ('autopilot', 'decision', 'Pushed b to origin', None, termreport.NOTHING)):
            with self.subTest(chosen=chosen):
                self.assertEqual(termreport.change(
                    {'by': by, 'kind': kind, 'chosen': chosen, 'question': question}), action)

    def test_each_command_of_an_action_is_one_of_the_terminal(self):
        for command in ('flow requeue', 'design publish', 'resume', 'publish', 'run', 'side done'):
            with self.subTest(command):
                self.assertEqual(termreport.CHAT_COMMAND_RE.sub('autopilot ', f'AP {command} x'),
                                 f'autopilot {command} x')

    def test_the_final_request_says_why_it_is_a_draft_or_not(self):
        for draft, reason, line in (
                (True, reportfacts.PROBLEMS_OPEN, f'a draft · {reportfacts.PROBLEMS_OPEN}'),
                (False, reportfacts.READY_BY_PERSON,
                 f'not a draft · {reportfacts.READY_BY_PERSON}'),
                (False, None, 'not a draft'),
                (None, reportfacts.NOT_WRITTEN,
                 f'draft state not known · {reportfacts.NOT_WRITTEN}')):
            with self.subTest(line):
                data = {'pull_request': {'url': f'{PR}9', 'draft': draft, 'reason': reason}}
                self.assertEqual(reportwork.draft_lines(data), [f'**Final request:** {line}'])
        self.assertEqual(reportwork.draft_lines({'pull_request': None}), [])

    def test_each_state_of_a_check_has_a_text_and_only_the_state_passed_says_passed(self):
        self.assertEqual(tuple(reportwork.CHECKS), reportfacts.CHECK_STATES)
        for state in reportfacts.CHECK_STATES:
            row = reportwork.check_row({'story': '1', 'name': 'a', 'state': state, 'required': True})
            with self.subTest(row=row):
                self.assertEqual('pass' in ' '.join(row), state == 'passed')

    def test_the_fixed_text_tells_no_chat_to_do_a_step(self):
        for text in (SIMPLE_TEXT, EPIC_TEXT):
            for words in ('AP ', 'chat', 'flow next', 'mark-reported', 'Skill'):
                with self.subTest(words):
                    self.assertNotIn(words, text)

    def test_an_epic_with_no_request_does_not_show_the_one_of_a_story_as_its_own(self):
        data = dict(EPIC, design=dict(EPIC['design'], pr=None),
                    git=dict(EPIC['git'], published=f'Opened pull request {PR}7 (s1 into epic)'))
        text = termreport.render(dict(data, pull_request=None), EPIC_INFO)
        self.assertIn('**Pull request:** not published\n', text)
        self.assertEqual([line for line in text.splitlines() if f'{PR}7' in line],
                         [f'| Story 1: UserService | done | — | {PR}7 | — |'])

    def test_a_flow_that_stopped_before_its_first_runner_has_a_report(self):
        git = {'branch': 'feature/mine', 'base': 'master', 'folder': '/repo', 'commits': ['a1 x']}
        text = termreport.render({'flow': FLOW, 'git': git}, {'task': 'add caching'})
        self.assertNotIn('feature/mine', text)  # the branch of the user, not of the flow
        self.assertIn(f'**Result:** {termhead.NO_END} · no branch · duration not known\n', text)
        for line in ('None. You made all decisions.', '**Goal:** add caching',
                     '**What was done:** no work is recorded', '**Pull request:** not published',
                     'None. No decision model started.', 'None.\n\n**Next step:** The flow did not '
                     f'end. To watch it, run autopilot flow watch --flow {FLOW}'):
            with self.subTest(line):
                self.assertIn(f'{line}\n', text)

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
        self.assertEqual([line[21:].rsplit(' | ', 1)[0]
                          for line in termreport.decision_lines(data)[2:]], [
            f'{text} | agent, trivial | it fits',
            f'{text} | agent | it fits',
            f'{text} | agent | it fits after a change',
            'Which store? → Use SQL | autopilot, no reply in 15 min | SQL is there',
            'Go on? → no | autopilot | not now',
            'How many? → 3 | agent | it is enough'])
        self.assertEqual(self.head(data, {})['Decided without you'],
                         '6 decisions. Review them below.')  # the number of the rows

    def test_a_long_question_is_cut_and_its_answer_stays(self):
        [_, _, line] = termreport.decision_lines(
            {'without_user': [choice('00:01', 'agent', 'accept', 'why ' * 100, reason='r ' * 200)]})
        self.assertIn('... → accept | agent | r r', line)
        self.assertLess(len(line), 2 * termtext.TEXT_LIMIT + 100)

    def test_no_text_of_a_model_or_the_repository_controls_the_terminal(self):
        bad = 'x\x1b]52;c;aGk=\x07\r\x1b[2Jy‮z\x9b1m\nnew line'

        def spoil(value):
            if isinstance(value, dict):
                return {k: v if k in ('state', 'status', 'kind', 'by', 't') else spoil(v)
                        for k, v in value.items()}
            if isinstance(value, list):
                return [spoil(v) for v in value]
            return bad if isinstance(value, str) else value
        for data, info, text in ((SIMPLE, SIMPLE_INFO, SIMPLE_TEXT), (EPIC, EPIC_INFO, EPIC_TEXT)):
            out = termreport.render(spoil(data), dict(spoil(info), stop={'reason': bad}))
            self.assertIn('aGk=', out)
            self.assertEqual([c for c in out if not c.isprintable() and c != '\n'], [])
            self.assertLessEqual(len(out.splitlines()), len(text.splitlines()))


class ReportOfARealFlow(FlowRepo):
    """`render` reads the keys that `report_data` writes."""

    def test_the_decisions_the_task_the_branch_and_the_pull_request_of_a_flow(self):
        flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        folder, run = common.flow_dir(flow), self.state / 'sessions' / 's-run'
        common.write_json(run / 'session.json', {
            'kind': 'run', 'flow': flow, 'repo': str(self.repo), 'target': 'p.md', 'worktree': {
                'branch': self.branch, 'path': str(self.repo), 'base': self.branch}})
        common.write_json(run / 'state.json', {'status': 'done'})
        common.log_decision(folder, kind='answer', by='auto', prompt='draft', waited_min=15,
                            question='Accept the plan?', answer='accept', recommended=True,
                            reason='no reply')
        common.log_decision(folder, kind='decision', by='autopilot',
                            text=f'Opened pull request {PR}3 (a into b)', reason='publish mode pr')
        common.log_decision(folder, kind='note', by='autopilot', text='only a note')
        text = termreport.render(report.report_data(flow), flows.load_flow(flow))
        first, rest = text.split('## 3. Goal and what was done\n')
        self.assertIn(' | Accept the plan? → accept | autopilot, no reply in 15 min | no reply | ', first)
        self.assertIn(f'# Autopilot report: add caching\n\n**Result:** {termhead.NO_END} · '
                      f'{self.branch} · commits not known · duration not known\n', first)
        self.assertIn(f'**Pull request:** Opened pull request {PR}3 (a into b)\n', first)
        self.assertNotIn('only a note', text)
        self.assertIn('**Goal:** add caching · Plan: p.md\n', rest)
        self.assertIn('## 4. Open items\nNone.\n\n**Next step:** The flow did not end.', rest)


WAIT_S = 20  # the longest real wait of a step for the other thread


class Keyboard:
    """A fake input: `readline` blocks until the test types a line or ends the input."""

    def __init__(self):
        self.lines = queue.Queue()

    def readline(self):
        line = self.lines.get()
        if isinstance(line, BaseException):
            raise line
        return line

    def type(self, text):
        self.lines.put(text + '\n')

    def interrupt(self):
        self.lines.put(KeyboardInterrupt())

    def end(self):
        self.lines.put('')


class Screen(io.StringIO):
    """A fake output. tty: it is a terminal, so it gets the prompt."""
    tty = False

    def isatty(self):
        return self.tty


class WatcherCase(LeaseCase):
    """One watcher in this process. Its poll thread runs the next of `polls` at each poll and moves
    the clock by one second. With no poll left it waits for the end of the watch, so the clock
    stands still and no test depends on the speed of the machine."""

    def setUp(self):
        super().setUp()
        self.keyboard, self.screen, self.watcher = Keyboard(), Screen(), None
        self.launch = self.patched(mock.patch.object(
            conductlaunch, 'start', side_effect=lambda flow, by: {'flow': flow, 'method': 'fake'}))

    def patched(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def tick(self, seconds):
        super().tick(seconds)
        if not self.polls and self.watcher and threading.current_thread() is self.watcher.poller:
            self.assertTrue(self.watcher.stop.wait(WAIT_S), 'the watch did not end')

    def until(self, text):
        """A step that waits until the screen has the text."""
        def wait():
            end = time.monotonic() + WAIT_S
            while text not in self.screen.getvalue():
                self.assertLess(time.monotonic(), end, f'{text!r} is not in:\n{self.text()}')
                time.sleep(0.002)
        return wait

    def types(self, line):
        return lambda: self.keyboard.type(line)

    def later(self, seconds):
        def move():
            self.clock += seconds
        return move

    def watch(self, *polls, poll_s=60):
        """The exit code of a watcher while its poll thread does these steps. blocked: the watch
        ended while its reader thread still waited for a line."""
        self.polls = list(polls)
        self.watcher = termwatch.Watcher(self.flow, self.keyboard, self.screen, poll_s)
        with self.ended():
            return self.watcher.run()

    @contextlib.contextmanager
    def ended(self):
        """Check and clean the threads of the watch that ends in this block."""
        try:
            yield
        finally:
            if self.watcher:  # None: the command made no watcher
                self.assertFalse(self.watcher.poller.is_alive())
                self.blocked = self.watcher.reader.is_alive()
                if self.blocked:  # one process has one watcher: the next one gets the next lines
                    self.keyboard.end()
                    self.watcher.reader.join(WAIT_S)

    def text(self):
        return self.screen.getvalue()

    def count(self, text):
        return self.text().count(text)

    def question(self, qid=None):
        """The record of a question (default: the last one)."""
        found = flows.flow_questions(self.flow)
        return next(q for q in found if q['qid'] == qid) if qid else found[-1]

    def answers(self, qid):
        """The answer lines of a question in the decision log of the flow."""
        return [d['answer'] for d in common.read_jsonl(self.folder / 'decisions.jsonl')
                if d.get('qid') == qid and d['kind'] == 'answer']


class Triage(WatcherCase):
    """A flow with no kind: the question, its answer and the kind."""
    ASK = 'One story or an epic?'

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow(None, 'add caching', str(self.repo))['flow']
        self.folder = common.flow_dir(self.flow)

    def kind(self):
        info = flows.load_flow(self.flow)
        return info['kind'], (info.get('triage') or {}).get('reason')

    def check_kind(self, kind, number):
        """The flow has the kind of option `number`, recorded once, from the only question."""
        self.assertEqual(self.kind(), (kind, termwatch.TRIAGE['options'][number - 1]))
        self.assertEqual(len(flows.flow_questions(self.flow)), 1)
        self.launch.assert_called_once_with(self.flow, 'flow-kind')
        self.assertEqual(conductrec.read(self.flow)['state'], 'running')

    def answered(self, choice, by='user'):
        """The triage question is asked and answered, and nothing recorded the kind yet."""
        self.assertIsNone(termwatch.triage_step(self.flow))
        questions.answer(self.question()['qid'], choice=choice, by=by)

    def test_the_question_is_asked_and_the_answer_records_the_kind(self):
        for line, kind, number in (('1', 'simple', 1), ('2', 'complex', 2)):
            with self.subTest(kind):
                self.flow = flows.start_flow(None, 'add caching', str(self.repo))['flow']
                self.folder, self.screen = common.flow_dir(self.flow), Screen()
                self.launch.reset_mock()
                self.assertEqual(self.watch(
                    self.until(self.ASK), self.types(line), self.until('The flow starts as'),
                    self.keyboard.interrupt), 0)
                self.assertIn(f'flow {self.flow} · pending · stage triage\n', self.text())
                self.assertIn('Recommended: One story: one plan, one run, one pull request',
                              self.text())
                self.check_kind(kind, number)
                self.assertEqual(self.question()['answer']['by'], 'user')

    def test_a_question_with_no_reply_gives_one_story(self):
        self.assertEqual(self.watch(
            self.until(self.ASK), self.later(901), lambda: None,
            self.until('The flow starts as one story.'), self.keyboard.interrupt), 0)
        self.check_kind('simple', 1)
        self.assertEqual(self.question()['answer']['by'], 'auto')
        self.assertIn('no reply in 15 min: took "One story', self.text())

    def test_an_answer_of_another_place_records_the_kind(self):
        self.assertEqual(self.watch(
            self.until(self.ASK), lambda: questions.answer(self.question()['qid'], choice=2),
            *[lambda: None] * 6, self.until('The flow starts as an epic.'),
            self.keyboard.interrupt, poll_s=3), 0)
        self.check_kind('complex', 2)

    def test_the_next_watch_goes_on_after_a_stop_behind_the_answer(self):
        self.answered(1)
        self.assertEqual(self.kind(), ('pending', None))
        self.assertEqual(self.watch(self.keyboard.interrupt), 0)
        self.check_kind('simple', 1)
        self.assertNotIn(self.ASK, self.text())
        self.launch.reset_mock()
        self.assertIsNone(termwatch.triage_step(self.flow))  # nothing is left to do
        self.launch.assert_not_called()

    def test_a_flow_that_stops_or_ended_gets_no_triage_question(self):
        for state in flows.QUIET_STATES:
            with self.subTest(state):
                self.edit_flow_json(self.flow, state=state)
                self.assertIsNone(termwatch.triage_step(self.flow))
                self.assertEqual(flows.flow_questions(self.flow), [])
                self.assertEqual(flows.load_flow(self.flow)['state'], state)

    def test_a_stop_between_the_kind_and_the_conductor_is_repaired(self):
        self.answered(2)
        with mock.patch.object(flowcmd, 'start_conductor', side_effect=KeyboardInterrupt):
            self.assertEqual(self.watch(), 0)
        self.assertIsNone(conductrec.read(self.flow))
        self.launch.assert_not_called()
        self.assertEqual(self.watch(self.keyboard.interrupt), 0)
        self.check_kind('complex', 2)

    def test_a_refused_epic_leaves_the_flow_pending_and_asks_nothing_new(self):
        with mock.patch.object(gate, 'epic_refusal', return_value='- upgrade the runner'):
            self.assertEqual(self.watch(self.until(self.ASK), self.types('2')), 1)
            first, self.screen = self.text(), Screen()
            self.assertEqual(self.watch(), 1)  # the next watch
        for text in (first, self.text()):
            self.assertIn('- upgrade the runner\n', text)
            self.assertIn(f'autopilot flow kind --flow {self.flow} --kind simple', text)
        self.assertNotIn(self.ASK, self.text())
        self.assertEqual((self.kind(), self.question()['state']), (('pending', None), 'answered'))
        self.launch.assert_not_called()
        self.assertEqual(self.watch(self.keyboard.interrupt), 0)  # after the repair
        self.check_kind('complex', 2)

    def test_the_kind_that_the_chat_records_in_this_moment_is_no_refusal(self):
        self.answered(2)

        def late():
            self.edit_flow_json(self.flow, kind='simple')
            return None
        with mock.patch.object(gate, 'epic_refusal', late):
            self.assertIsNone(termwatch.triage_step(self.flow))

    def test_an_interrupt_in_the_triage_says_that_the_flow_waits(self):
        self.assertEqual(self.watch(self.until(self.ASK), self.keyboard.interrupt), 0)
        self.assertIn('The flow waits for its kind', self.text())
        self.assertNotIn('The flow goes on', self.text())


class Asking(WatcherCase):
    """The questions of a flow, the typed replies and the deadline."""
    TIMEOUT = 600  # of the policy key `choice`

    def test_a_question_is_printed_and_its_timer_starts_then(self):
        qid = self.add()
        self.clock += 500
        seen = []
        self.assertEqual(self.watch(
            self.until(f'Question {qid}: Which store?'),
            lambda: seen.append((self.question(qid), self.clock)), self.keyboard.interrupt), 0)
        [(q, t)] = seen
        self.assertGreaterEqual(q['shown'], 1_000_500)
        self.assertEqual(q['deadline'], q['shown'] + self.TIMEOUT)
        self.assertLessEqual(q['shown'], t)
        for line in ('  1. SQLite\n', 'Recommended: SQLite (fewer services)\n',
                     'Default: the recommended answer is taken at '):
            self.assertIn(line, self.text())
        self.assertEqual(self.count(f'Question {qid}'), 1)

    def test_the_next_poll_starts_after_the_question_is_marked_as_shown(self):
        qid, calls = self.add(), []
        next_, shown = flowwatch.flow_next, questions.shown

        def slow(asked):
            before = len(calls)
            time.sleep(0.05)  # a poll that does not wait starts here, and reports the head again
            self.assertEqual(len(calls), before)
            return shown(asked)
        with mock.patch.object(flowwatch, 'flow_next', lambda *args, **kw: (
                calls.append(1), next_(*args, **kw))[1]), \
                mock.patch.object(questions, 'shown', slow):
            self.assertEqual(self.watch(
                self.until(f'Question {qid}'), self.keyboard.interrupt), 0)
        self.assertEqual(self.count(f'Question {qid}'), 1)

    def test_a_question_with_no_reply_clears_the_prompt_and_shows_the_answer(self):
        for tty in (True, False):
            with self.subTest(tty=tty):
                qid, self.screen = self.add(f'Which store (tty {tty})?'), Screen()
                self.screen.tty = tty
                took = f'⏱ {qid} no reply in 10 min: took "SQLite"\n'
                self.assertEqual(self.watch(
                    self.until(f'Question {qid}'), self.later(self.TIMEOUT), lambda: None,
                    self.until(took), self.types('2'), self.until('No question is open'),
                    self.keyboard.interrupt), 0)
                self.assertEqual(self.answers(qid), ['SQLite'])
                before = self.text().split(took)[0]
                if tty:
                    self.assertRegex(before, r'\n> \r +\r$')
                else:
                    self.assertNotIn('\r', self.text())
                    self.assertNotIn('> ', self.text())

    def test_the_replies(self):
        qid = self.add()
        self.assertEqual(self.watch(
            self.until(f'Question {qid}'),
            self.types('7'), self.until('The reply is not clear: there is no option 7'),
            self.types('wait'), self.until('You have more time. Default: the recommended'),
            lambda: self.assertEqual(self.question(qid)['extended_s'], 1800),
            self.types('files'), self.until(f'{qid} is answered: Files\n'),
            self.types('1'), self.until('No question is open: the line was not used.\n'),
            self.keyboard.interrupt), 0)
        self.assertEqual(self.count(f'Question {qid}'), 2)  # again after the unclear reply
        self.assertEqual(self.answers(qid), ['Files'])
        self.assertEqual(self.question(qid)['answer']['by'], 'user')

    def test_a_late_reply_never_goes_to_the_next_question(self):
        first, second = self.add(), self.add('Which cache?')

        def answered_elsewhere():
            questions.answer(first, choice=2)
            self.keyboard.type('1')
            self.until(f'question {first} is answered (by user: Files)\n')()
            self.assertEqual(self.question(second)['state'], 'open')
        self.assertEqual(self.watch(
            self.until(f'Question {first}'), answered_elsewhere, lambda: None,
            self.until(f'Question {second}'), self.types('1'),
            self.until(f'{second} is answered: SQLite'), self.keyboard.interrupt), 0)
        self.assertEqual((self.answers(first), self.answers(second)), (['Files'], ['SQLite']))

    def test_a_reply_behind_the_deadline_prints_the_end_of_the_question_once(self):
        qid = self.add()

        def late():
            self.clock += self.TIMEOUT
            self.keyboard.type('2')
            self.until(f'question {qid} is answered (by auto: SQLite)\n')()
        self.assertEqual(self.watch(
            self.until(f'Question {qid}'), late, *[lambda: None] * 4, self.keyboard.interrupt,
            poll_s=2), 0)
        self.assertEqual(self.answers(qid), ['SQLite'])
        self.assertNotIn('no reply in', self.text())

    def test_a_reply_that_cannot_go_out_yet_keeps_the_question(self):
        qid = self.add()
        with mock.patch.object(questions, 'settle', side_effect=flows.FlowError('edit it first')):
            self.assertEqual(self.watch(
                self.until(f'Question {qid}'), self.types('1'), self.until('edit it first\n'),
                self.types('1'), self.until('edit it first\nedit it first\n'),
                self.keyboard.interrupt), 0)

    def test_a_reminder_is_one_line_and_a_replay_starts_no_new_timer(self):
        qid = self.add('Accept the epic?', kind='draft', options=None, decision='design')
        self.assertEqual(self.watch(
            self.until(f'Question {qid}'), self.later(2700), lambda: None,
            self.until(f'Reminder: question {qid} still waits for you. Default: the'),
            self.keyboard.interrupt), 0)
        self.assertEqual(self.count(f'Question {qid}'), 1)
        before = self.question(qid)
        self.clock += 60
        self.assertEqual(self.watch(
            self.until(f'Question {qid}'), self.keyboard.interrupt), 0)
        self.assertEqual(self.question(qid)['deadline'], before['deadline'])

    def test_a_reminder_of_a_changed_question_shows_the_whole_question(self):
        qid = self.add()
        watcher = termwatch.Watcher(self.flow, None, self.screen)
        for changed, times in ((False, 1), (False, 1), (True, 2)):
            watcher.ask({'qid': qid, 'reminder': True, 'changed': changed, 'default_in_s': 60})
            self.assertEqual(self.count(f'Question {qid}: '), times)

    def test_a_new_watch_shows_the_whole_question_when_its_reminder_is_due(self):
        qid = self.add('Accept the epic?', kind='draft', options=None, decision='design')
        questions.shown(qid)
        self.clock += 2700
        self.assertEqual(self.watch(
            self.until(f'Question {qid}: Accept the epic?'), self.types('reject'),
            self.until(f'{qid} is answered'), self.keyboard.interrupt), 0)

    def test_a_line_for_a_question_that_another_one_replaced_is_not_used(self):
        """The line waits behind the report that closes its question and brings the next one."""
        first = self.add()

        def replaced():
            self.clock += self.TIMEOUT
            self.add('Which cache?')
            self.keyboard.type('2')
        real = termwatch.Watcher.next_event

        def behind(watcher):
            while True:
                event, value = real(watcher)
                if event != termwatch.LINE or watcher.asked != first:
                    return event, value
                watcher.events.put((event, value))  # the report comes first
                time.sleep(0.002)
        with mock.patch.object(termwatch.Watcher, 'next_event', behind):
            self.assertEqual(self.watch(
                self.until(f'Question {first}'), replaced, lambda: None,
                self.until('The line was typed before question'), self.keyboard.interrupt), 0)
        second = self.question()
        self.assertEqual((second['question'], second['state']), ('Which cache?', 'open'))
        self.assertEqual(self.answers(first), ['SQLite'])

    @unittest.skipUnless(pty, 'no pseudo terminal on Windows')
    def test_a_half_typed_reply_goes_away_before_another_question(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        qid = self.add()

        def types(text):
            os.write(master, text)
            time.sleep(0.05)
        with open(slave, encoding='utf-8') as source:
            watcher = termwatch.Watcher(self.flow, source, self.screen)
            types(b'2')  # for an older question, with no Enter
            watcher.ask({'qid': qid, 'reminder': False})
            types(b'\n')
            self.assertEqual(source.readline(), '\n')
            types(b'1')
            watcher.ask({'qid': qid, 'reminder': False})  # the same question again
            types(b'\n')
            self.assertEqual(source.readline(), '1\n')

    def test_a_question_that_closes_before_it_is_shown_gets_no_reply(self):
        qid, shown = self.add(), questions.shown

        def late(asked):
            questions.answer(asked, choice=2)
            return shown(asked)
        with mock.patch.object(questions, 'shown', late):
            self.assertEqual(self.watch(
                self.until(f'question {qid} is answered'), self.types('1'),
                self.until('No question is open'), self.keyboard.interrupt), 0)
        self.assertEqual(self.answers(qid), ['Files'])

    def test_a_question_of_the_driver_names_the_command_of_a_terminal(self):
        self.add('Resume it with AP resume s1, or stop the flow?')
        self.assertEqual(self.watch(
            self.until('Resume it with autopilot resume s1'), self.types('7'),
            self.until('The reply is not clear'), self.keyboard.interrupt), 0)
        self.assertNotIn('AP ', self.text())

    def test_the_watch_goes_on_after_the_end_of_the_input(self):
        qid = self.add()
        self.screen.tty = True

        def stop():  # no input is left to raise the interrupt
            self.watcher.events.put((termwatch.INTERRUPT, None))
        self.assertEqual(self.watch(
            self.until(f'Question {qid}'), self.keyboard.end, self.until('The input ended'),
            self.later(self.TIMEOUT), lambda: None, self.until('took "SQLite"'), stop), 0)
        self.assertNotIn('> ', self.text().split('The input ended')[1])

    def test_an_input_that_cannot_be_read_ends_the_input_only(self):
        for error in (OSError('closed'), UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'bad')):
            with self.subTest(type(error).__name__):
                self.screen = Screen()

                def stop():
                    self.watcher.events.put((termwatch.INTERRUPT, None))
                self.assertEqual(self.watch(lambda: self.keyboard.lines.put(error),
                                            self.until('The input ended'), stop), 0)

    def test_the_answer_lines(self):
        base = {'qid': 'f.q1', 'state': 'answered', 'answer': {'summary': 'yes'}}
        for more, lines in (
                ({}, ['f.q1 is answered: yes']),
                ({'accept_error': 'the file changed'}, [
                    'f.q1 is answered: yes', '! f.q1: the epic was not accepted: the file changed']),
                ({'state': 'stale', 'stale_reason': 'the session ended'},
                 ['f.q1 is stale, nothing sent: the session ended']),
                ({'state': 'open', 'kept_answer': {'summary': 'no'}}, [
                    'The answer of f.q1 is kept: no. Its session is lost, and it gets the answer '
                    'when it runs again.'])):
            with self.subTest(lines[-1]):
                self.assertEqual(termwatch.answer_lines({**base, **more}), lines)


class News(WatcherCase):
    """What happens in the flow, as lines."""

    def test_the_updates_and_the_problems_name_their_command(self):
        sdir = self.make_session(self.flow, 's1', events=[
            {'seq': 1, 't': '10:00:00', 'kind': 'failed', 'error': 'bad \x1b[2J text'}])
        flows.claim(self.flow, conductrec.LABEL, 'run')
        self.clock += common.WATCH_GAP_S + 60  # its lease runs out

        def lost():
            common.write_json(sdir / 'state.json', dict(
                common.read_json(sdir / 'state.json'), pid=-1, pid_token='gone'))
        recover = f'run autopilot flow recover --flow {self.flow}\n'
        with mock.patch.object(common, 'owner_gone', lambda pid, token=None: pid == -1):
            self.assertEqual(self.watch(
                self.until('QUIET WORKER driver (run): no lease for 4 min'), lost, lambda: None,
                self.until('LOST session s1 (run): running but its supervisor exited'),
                self.keyboard.interrupt), 0)
        self.assertEqual(self.count(recover), 2)
        self.assertIn(f'flow {self.flow} · simple · stage run\n', self.text())
        self.assertNotIn('\x1b', self.text())
        self.assertNotIn('AP ', self.text())

    def report(self, **more):
        return {'flow': self.flow, 'kind': 'complex', 'stage': 'steps', 'state': 'active',
                'closed': [], 'question': None, 'wake_due': None, 'wake_to_arm': None, **more}

    def test_a_story_change_a_switch_and_a_wake_up(self):
        watcher = termwatch.Watcher(self.flow, self.keyboard, self.screen)
        wake = {'at_iso': '10:02', 'reset_iso': '10:00'}
        limit = {'tool': 'claude', 'reset_iso': '10:00', 'at_iso': '10:02', 'long': False}
        switch = {'old': 'a', 'new': 'b', 'stage': 'run', 'story': '1', 'sessions': [
            {'session': 's1', 'outcome': 'failed', 'text': 'no login', 'at': None, 'step': '1',
             'kind': 'run', 'user_step': None, 'new_session': None}]}
        for out in (
                self.report(steps_changed=[{'step': '1', 'from': 'running', 'to': 'merging',
                                            'title': 'Api'}], wake_to_arm=limit),
                self.report(wake_due=wake, wake_to_arm=limit), self.report(),
                self.report(switches=[switch])):
            self.assertIsNone(watcher.on_report(out))
        self.assertEqual(self.count('stage steps'), 1)
        self.assertIn('Story 1: Api: running → merging\n', self.text())
        self.assertEqual(self.count(f'autopilot flow wake --flow {self.flow} --fire'), 1)
        self.assertIn('run autopilot resume s1\n', self.text())
        self.assertNotIn('LIMIT', self.text())
        self.assertNotIn('AP ', self.text())

    def test_an_epic_that_was_not_accepted_is_news_also_after_a_reply(self):
        watcher = termwatch.Watcher(self.flow, self.keyboard, self.screen)
        watcher.told = {'f.q1', 'f.q2'}
        answer = {'by': 'auto', 'summary': 'accept', 'waited_min': 15, 'reason': 'no reply'}
        closed = [{'qid': qid, 'state': 'answered', 'question': 'Accept?', 'answer': answer,
                   'stale_reason': None, 'accept_error': error}
                  for qid, error in (('f.q1', 'the file changed'), ('f.q2', None))]
        self.assertIsNone(watcher.on_report(self.report(closed=closed)))
        self.assertIn('f.q1: the epic was not accepted: the file changed\n', self.text())
        self.assertNotIn('f.q2', self.text())


class Ends(WatcherCase):
    """A takeover, an interrupt, the end of the flow and an error."""

    def open_lease(self, owner):
        """The lease of a watch that still waits."""
        self.put_lease(pid=os.getpid(), proc=common.own_token(), owner=owner)

    def test_a_chat_takes_the_flow_over_and_the_terminal_answers_nothing(self):
        qid = self.add()
        calls, real = [], flowwatch.flow_next

        def counted(*args, **kw):
            calls.append(kw.get('owner'))
            return real(*args, **kw)

        def take():
            with mock.patch.object(flowwatch, 'flow_next', real):
                self.assertTrue(self.chat()['question']['replay'])
            self.keyboard.type('2')
        with mock.patch.object(flowwatch, 'flow_next', counted):
            self.assertEqual(self.watch(self.until(f'Question {qid}'), take, lambda: None), 0)
            self.assertEqual(set(calls), {self.me})
            self.assertLessEqual(len(calls), 2)
        self.assertTrue(self.text().endswith(
            f'flow {self.flow}: a chat watches it now. This watch ends, and the flow goes on.\n'
            f'To take it back, run autopilot flow watch --flow {self.flow}\n'))
        self.assertEqual(self.count('watches it now'), 1)
        self.assertEqual((self.question(qid)['state'], self.answers(qid)), ('open', []))
        self.assertEqual(self.lease()['owner'], 'chat-1')

    def test_a_typed_line_after_a_takeover_ends_the_watch(self):
        qid = self.add()

        def take():
            self.open_lease('chat-1')
            self.keyboard.type('2')
            self.watcher.stop.wait(WAIT_S)  # the poll thread does not see the takeover first
        self.assertEqual(self.watch(self.until(f'Question {qid}'), take), 0)
        self.assertIn('a chat watches it now', self.text())
        self.assertEqual(self.answers(qid), [])
        self.assertEqual(self.lease()['owner'], 'chat-1')

    def test_a_terminal_stops_a_live_chat_call_and_the_answer_is_there_once(self):
        qid = self.add()
        self.assertEqual(self.chat()['question']['qid'], qid)
        questions.shown(qid)
        codes = []
        self.polls = [lambda: codes.append(self.watch(
            self.until(f'Question {qid}'), self.types('2'), self.until(f'{qid} is answered'),
            self.keyboard.interrupt))]
        self.assertIsNone(self.chat(timeout=60))
        self.assertEqual(codes, [0])
        self.assertEqual(self.answers(qid), ['Files'])
        self.assertFalse(questions.same_answer(self.question(qid), 'user', choice=1))

    def test_an_interrupt_ends_the_lease_only(self):
        qid, self.screen.tty = self.add(), True
        before = self.files('flow.json')
        self.assertEqual(self.watch(
            self.until(f'Question {qid}'),
            lambda: self.assertEqual(self.lease()['pid'], os.getpid()),
            self.keyboard.interrupt), 0)
        self.assertEqual(self.lease(), {'pid': None, 'owner': self.me, 'ended': self.clock})
        self.assertEqual(self.files('flow.json'), before)
        self.assertTrue(self.text().endswith(
            'The watch ended. The flow goes on.\nTo watch it again, run autopilot flow watch '
            f'--flow {self.flow}\n'))

    def test_an_interrupt_leaves_the_lease_and_the_news_of_a_chat(self):
        names, seen = ('watcher.json', 'seen.json', 'flow.json'), []

        def take():
            self.open_lease('chat-1')
            self.add()  # news that the stopped call must not report
            seen.append(self.files(*names))
            self.keyboard.interrupt()
            self.assertTrue(self.watcher.stop.wait(WAIT_S))
        self.assertEqual(self.watch(lambda: None, take), 0)
        self.assertEqual(self.files(*names), seen[0])
        self.assertNotIn('Question', self.text())

    def test_the_news_of_a_report_that_the_main_loop_did_not_reach_is_printed(self):
        self.make_session(self.flow, 's1')
        real = termwatch.Watcher.next_event

        def interrupted(watcher):
            event, value = real(watcher)
            if event == termwatch.REPORT and value['lost']:
                watcher.events.put((event, value))  # Ctrl+C comes while the report still waits
                raise KeyboardInterrupt
            return event, value
        with mock.patch.object(termwatch.Watcher, 'next_event', interrupted), \
                mock.patch.object(common, 'owner_gone', return_value=True):
            self.assertEqual(self.watch(), 0)
        news, end = self.text().split('The watch ended.')
        self.assertIn('LOST session s1', news)
        self.assertNotIn('LOST', end)

    def test_an_interrupt_says_that_it_waits_for_a_long_check(self):
        def long_check():
            self.keyboard.interrupt()
            self.until('The watch ends after its last check of the flow. Please wait.\n')()
        with mock.patch.object(termwatch, 'CLOSE_S', 0.01):
            self.assertEqual(self.watch(long_check), 0)
        self.assertEqual(self.count('Please wait'), 1)

    def epic(self, record, **steps):
        self.flow = flows.start_flow('complex', 'add users', str(self.repo))['flow']
        self.folder, self.screen = common.flow_dir(self.flow), Screen()
        self.edit_flow_json(self.flow, steps={
            sid[1:]: {'title': 'Api', 'state': state} for sid, state in steps.items()})
        conductrec.update(self.flow, state=record)

    def test_an_epic_that_ended_with_a_failed_story_gives_its_report(self):
        self.epic('running', s1='done', s2='running')

        def end():
            self.edit_flow_json(self.flow, steps={'1': {'title': 'Api', 'state': 'done'},
                                                  '2': {'title': 'Web', 'state': 'failed'}},
                                state='done', result='incomplete')
            conductrec.update(self.flow, state='done')
        self.assertEqual(self.watch(end, lambda: None), 1)
        line = ('The epic ended, but these stories are not done: 2 (failed). Correct the cause, then '
                f'queue a story again: `autopilot design step <id> --flow {self.flow} --state queued`')
        for text in ('# Autopilot report: add users\n\n**Result:** partly done · ',
                     '**Pull request:** not published\n', '| Story 2: Web | failed | ', line,
                     '**Next step:** Correct the cause of each story that is not done'):
            self.assertIn(text, self.text())
        self.assertTrue(flows.load_flow(self.flow)['reported'])
        self.screen = Screen()
        self.assertEqual(self.watch(), 1)  # the next watch
        self.assertIn(line, self.text())

    def printed(self, flow, option):
        """What the command prints for the flow."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(['report', '--flow', flow, option])
        return out.getvalue()

    def test_the_terminal_and_the_command_give_the_same_text(self):
        """The first line of the report must be there too: an old flow has fewer records."""
        steps = {'1': {'title': 'Api', 'state': 'done', 'depends_on': []},
                 '2': {'title': 'Web', 'state': 'failed', 'reason': 'no Redis', 'depends_on': ['1']},
                 '3': {'title': 'Mail', 'state': 'blocked', 'blocked_by': ['2']}}
        old = {'flow': None, 'state': 'done'}
        for name, code, first, fields in (
                ('an incomplete epic', 1, 'partly done', {
                    'kind': 'complex', 'state': 'done', 'result': 'incomplete', 'steps': steps}),
                ('a stopped flow', 1, 'stopped (enough)', {
                    'state': 'stopped', 'stop': {'reason': 'enough', 'stopped': self.clock}}),
                ('a failed end', 1, 'failed', {'state': 'done', 'result': 'incomplete'}),
                ('an older flow with missing records', 0, 'done', old)):
            with self.subTest(name):
                self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
                self.folder, self.screen = common.flow_dir(self.flow), Screen()
                if fields is old:
                    common.write_json(self.folder / 'flow.json', dict(old, flow=self.flow))
                else:
                    self.edit_flow_json(self.flow, **fields)
                text = self.printed(self.flow, '--text')
                self.assertIn(f'\n\n**Result:** {first} · ', text)
                self.assertEqual(self.watch(), code)
                self.assertEqual(self.text(), f'\n{text}\n')
                self.assertEqual('these stories are not done: 2 (failed), 3 (blocked)' in text,
                                 'steps' in fields)

    def test_the_last_flow_of_a_group_prints_each_report_and_marks_only_itself(self):
        first, start = self.flow, self.clock
        self.flow = flows.start_flow('simple', 'add users', str(self.repo))['flow']
        self.folder = common.flow_dir(self.flow)
        self.edit_flow_json(first, state='done', done_at=start + 50)
        self.edit_flow_json(self.flow, state='done', done_at=start + 60)
        text = self.printed(self.flow, '--group')
        self.assertEqual(text.count('# Autopilot report: '), 2)
        self.assertEqual(self.watch(), 0)
        self.assertEqual(self.text(), f'\n{text}\n')
        self.assertTrue(flows.load_flow(self.flow)['reported'])
        self.assertNotIn('reported', flows.load_flow(first))

    def test_an_epic_with_work_goes_on_after_a_failed_story(self):
        self.epic('running', s1='failed', s2='running')
        self.assertEqual(flowgroup.unfinished(self.flow), {})
        conductrec.update(self.flow, state='done')  # an older conductor left the flow active
        self.assertEqual(flowgroup.unfinished(self.flow), {'1': 'failed', '2': 'running'})
        self.make_session(self.flow, 's1')  # the user resumed the run
        self.assertEqual(flowgroup.unfinished(self.flow), {})

    def test_a_second_interrupt_does_not_stop_the_end_of_the_lease(self):
        class Impatient(threading.Thread):
            pressed = False

            def join(self, timeout=None):
                if not Impatient.pressed:
                    Impatient.pressed = True
                    raise KeyboardInterrupt
                super().join(timeout)
        with mock.patch.object(termwatch.threading, 'Thread', Impatient):
            self.assertEqual(self.watch(self.keyboard.interrupt), 0)
        self.assertTrue(Impatient.pressed)
        self.assertIsNone(self.lease()['pid'])

    def test_the_end_of_the_flow_gives_the_final_report_while_the_input_blocks(self):
        for state, result, code in (('done', 'complete', 0), ('done', 'incomplete', 1),
                                    ('stopped', None, 1)):
            with self.subTest(state, result=result):
                self.screen = Screen()
                self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
                self.folder = common.flow_dir(self.flow)
                self.assertEqual(self.watch(
                    lambda: self.edit_flow_json(self.flow, state=state, result=result),
                    lambda: None), code)
                self.assertTrue(self.blocked and self.watcher.reader.daemon)
                self.assertTrue(flows.load_flow(self.flow)['reported'])
                word = {'complete': 'done', 'incomplete': 'failed'}.get(result, 'stopped')
                report_text = f'# Autopilot report: add caching\n\n**Result:** {word} · no branch · '
                self.assertIn(report_text, self.text())
                lease, self.screen = self.lease(), Screen()
                self.assertEqual(self.watch(), code)  # again: the report and no new lease
                self.assertIn(report_text, self.text())
                self.assertEqual(self.lease(), lease)

    def test_an_error_of_the_poll_thread_ends_the_watch(self):
        def broken():
            raise common.LockTimeout('flow.lock is still locked')
        with self.assertRaisesRegex(common.LockTimeout, 'still locked'):
            self.watch(broken)
        self.assertIsNone(self.lease()['pid'])

    def test_an_unknown_flow_is_an_error_that_writes_nothing(self):
        with self.assertRaisesRegex(flows.FlowError, 'unknown flow'):
            termwatch.Watcher(FLOW, self.keyboard, self.screen).run()
        self.assertFalse(common.flow_dir(FLOW).exists())


class Commands(WatcherCase):
    """`flow watch` and `flow start --watch`, through the command line."""
    ASK = termwatch.TRIAGE['question']

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        (self.repo / 'p.md').write_text('### Task 1: a\n- [ ] a\n', encoding='utf-8')

    def command(self, *words, polls=()):
        """The exit code of a flow command at this keyboard and screen, while the poll thread of its
        watcher does these steps."""
        self.polls, self.watcher, real = list(polls), None, termwatch.Watcher

        def made(flow):
            self.flow, self.folder = flow, common.flow_dir(flow)
            self.watcher = real(flow, poll_s=60)
            return self.watcher
        with self.ended(), mock.patch.object(termwatch, 'Watcher', made), \
                mock.patch.object(sys, 'stdin', self.keyboard), \
                mock.patch.object(sys, 'stdout', self.screen), \
                self.assertRaises(SystemExit) as end:
            cli.main(['flow', *words])
        return end.exception.code

    def watch_flow(self, *polls):
        self.screen = Screen()
        return self.command('watch', '--flow', self.flow, polls=polls)

    def pending(self):
        self.flow = flows.start_flow(None, 'add caching', str(self.repo))['flow']

    def error(self):
        """The error of the last line on the screen."""
        return json.loads(self.text().splitlines()[-1])['error']

    def flows(self):
        return sorted(p.name for p in (self.state / 'flows').glob('*'))

    def test_a_start_prints_a_header_and_the_triage_question_and_no_json(self):
        self.assertEqual(self.command('start', '--watch', '--task', 'add users', polls=[
            self.until(self.ASK), self.types('1'), self.until('The flow starts as one story.'),
            self.keyboard.interrupt]), 0)
        self.assertTrue(self.text().startswith(
            f'Flow: {self.flow}\nKind: pending\nState folder: {self.folder}\n'
            f'flow {self.flow} · pending · stage triage\n'), self.text())
        self.assertNotIn('{', self.text())
        self.assertNotIn('watched this flow', self.text())
        info = flows.load_flow(self.flow)
        self.assertEqual((info['task'], info['kind'], info['owner']), ('add users', 'simple', None))
        self.launch.assert_called_once_with(self.flow, 'flow-kind')

    def test_a_start_with_a_plan_file_asks_no_triage_question(self):
        self.launch.side_effect = OSError('no launchd')
        self.assertEqual(self.command('start', '--watch', '--task', 'x', '--plan', 'p.md', polls=[
            self.until('· simple · stage plan\n'), self.keyboard.interrupt]), 0)
        self.assertIn('Kind: simple\n', self.text())
        self.assertIn('Its conductor did not start (OSError: no launchd). The watchdog starts it '
                      'again.\n', self.text())
        self.assertEqual(flows.flow_questions(self.flow), [])

    def test_a_refused_start_is_an_error_and_makes_no_flow(self):
        before = self.flows()
        self.assertEqual(self.command('start', '--watch', '--task', 'x', '--plan', 'p.md',
                                      '--kind', 'complex'), 1)
        self.assertIn('--watch --plan starts one story', self.error())
        self.assertEqual((self.flows(), self.watcher), (before, None))

    def test_a_watch_of_an_unknown_flow_is_an_error(self):
        before, self.flow = self.flows(), FLOW
        self.assertEqual(self.watch_flow(), 1)
        self.assertIn(f'unknown flow {FLOW}', self.error())
        self.assertEqual(self.flows(), before)

    def test_a_busy_lock_is_an_error_and_ends_the_lease(self):
        def busy():
            raise common.LockTimeout('flow.lock is still locked')
        self.assertEqual(self.watch_flow(busy), 1)
        self.assertEqual(self.error(), 'flow.lock is still locked')
        self.assertIsNone(self.lease()['pid'])

    def test_a_watch_of_a_finished_flow_prints_the_report_and_takes_no_lease(self):
        self.edit_flow_json(self.flow, state='done')
        self.put_lease(pid=os.getpid(), proc=common.own_token(), owner='chat-1')
        lease = self.lease()
        self.assertEqual(self.watch_flow(), 0)
        self.assertIn('# Autopilot report: add caching\n', self.text())
        self.assertNotIn('watched this flow', self.text())
        self.assertEqual(self.lease(), lease)

    def test_a_watch_of_a_pending_flow_asks_only_with_no_triage_item(self):
        self.pending()
        self.assertEqual(self.watch_flow(self.until(self.ASK), self.keyboard.interrupt), 0)
        questions.answer(self.question()['qid'], choice=1)
        self.assertEqual(self.watch_flow(
            self.until('The flow starts as one story.'), self.keyboard.interrupt), 0)
        self.assertNotIn(self.ASK, self.text())
        self.assertEqual(len(flows.flow_questions(self.flow)), 1)
        self.assertEqual(flows.load_flow(self.flow)['kind'], 'simple')

    def test_a_watch_names_the_live_watcher_that_it_replaces(self):
        me = {'pid': os.getpid(), 'proc': common.own_token()}
        line = '{} watched this flow. This terminal takes the watch over.\n'
        for lease, who in (({**me, 'owner': 'chat-1'}, 'A chat'), (me, 'A chat'),
                           ({**me, 'owner': 'terminal:7'}, 'Another terminal (terminal:7)'),
                           ({'pid': None, 'owner': 'chat-1', 'ended': self.clock}, None)):
            with self.subTest(lease):
                self.put_lease(**lease)
                self.assertEqual(self.watch_flow(self.keyboard.interrupt), 0)
                self.assertEqual(self.count('watched this flow'), int(bool(who)))
                if who:
                    self.assertTrue(self.text().startswith(line.format(who)), self.text())

    def test_a_refused_epic_takes_the_watch_from_nobody(self):
        self.pending()
        questions.answer(questions.add(self.flow, **termwatch.TRIAGE)['qid'], choice=2)
        common.write_json(common.flow_dir(self.flow) / 'watcher.json', {
            'pid': os.getpid(), 'proc': common.own_token(), 'owner': 'chat-1'})
        with mock.patch.object(gate, 'epic_refusal', return_value='- upgrade the runner'):
            self.assertEqual(self.watch_flow(), 1)
        self.assertNotIn('watched this flow', self.text())
        self.assertEqual(self.lease()['owner'], 'chat-1')


if __name__ == '__main__':
    unittest.main()

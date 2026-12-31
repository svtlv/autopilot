"""The explanation in the final report of whole flows (`reportmodel` and `report`), from `flow start` to
`AP report --text`, with a real conductor, a real supervisor and fake programs.

    Simple    a SIMPLE flow on Claude Code: the report with the text of the model, and the report of a
              flow whose model failed
    Codex     the same flow with the Codex executor: no model starts, and the report has no explanation
    Epic      the base moves while the model runs: the gate merges it, and the report lists the merge

The fixtures are the ones of test_autopilot_simple_scenario and test_autopilot_epic_scenario. The fake
`claude` is their decision model with one more part: with `--safe-mode` it is the report model. It keeps
its input in a file, and with FAKE_REPORT_GATE it waits for that file before it answers. No test starts a
real model, and none reads the login or the administrator settings of this computer. This file starts
real processes, so it is in INTEGRATION of scripts/run_tests.py.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import autopilot_ready  # noqa: E402
from autopilot_driver import common, flowdone, flows, reportlaunch, reportmodel  # noqa: E402
from test_autopilot_conductor_end_git import lines  # noqa: E402
import test_autopilot_epic_scenario as epic  # noqa: E402  (a module import: no test runs twice)
from test_autopilot_flows import DRIVER, git  # noqa: E402
import test_autopilot_simple_scenario as simple  # noqa: E402  (a module import: no test twice)

ANSWER = '''# Summary
The reader gets a cache.

```
reader ─► cache ─► store
```
**Note:** the reader asks the cache first.
'''
SHOWN = ANSWER.replace('# Summary', '**Summary**')  # no heading: it would be a part of the report
NO_TOOLS = ['-p', '--safe-mode', '--strict-mcp-config', '--tools', '', '--no-session-persistence',
            '--session-id']
MODEL = f'''\
import json, os, sys, time
if 'auth' in sys.argv:
    print(os.environ['FAKE_LOGIN'])
    sys.exit(0)
if '--safe-mode' in sys.argv:
    given = sys.stdin.buffer.read().decode('utf-8')
    with open(os.environ['FAKE_REPORTS'], 'a', encoding='utf-8') as calls:
        calls.write(json.dumps({{'argv': sys.argv[1:], 'files': os.listdir(), 'input': given}}) + '\\n')
    while not os.path.exists(os.environ['FAKE_REPORT_GATE']):
        time.sleep(0.1)
    sys.stdout.buffer.write({ANSWER!a}.encode('utf-8'))
    sys.exit(int(os.environ['FAKE_REPORT_EXIT']))
''' + simple.MODEL


class ReportFlow:
    """The report model of a scenario case is on, and its fake `claude` has a personal login."""

    model = MODEL

    def setUp(self):
        super().setUp()
        base = Path(self.tmp.name)
        self.reports, self.gate = base / 'reports.jsonl', base / 'report-gate'
        self.gate.touch()  # the model answers at once
        self.env.pop(reportlaunch.SWITCH, None)
        self.env.update({
            reportlaunch.ADMIN_ROOT: str(base / 'admin'), 'FAKE_REPORTS': str(self.reports),
            'FAKE_REPORT_GATE': str(self.gate), 'FAKE_REPORT_EXIT': '0',
            'FAKE_LOGIN': json.dumps({
                'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty',
                'subscriptionType': 'max', 'configDirectory': str(base / 'claude-login')})})

    def explanation(self):
        return self.flow_json(self.flow).get(flowdone.EXPLANATION) or {}

    def part_3(self):
        """The part "Goal and what was done" of the text of `AP report`, and the row of the report model
        in the table of the decision models, or None. The command starts no model."""
        started = len(lines(self.reports))
        res = subprocess.run([sys.executable, str(DRIVER), 'report', '--flow', self.flow, '--text'],
                             cwd=self.repo, env=self.env, capture_output=True, text=True,
                             encoding='utf-8', timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(lines(self.reports)), started)
        work, _, rest = res.stdout.partition('## 3. Goal and what was done\n')[2].partition(
            '\n## Decision models\n')
        return work, next((line for line in rest.splitlines() if reportmodel.EVENT in line), None)

    def assert_no_file_of_the_model(self):
        """No input and no answer as it came stays."""
        found = [path.name for path in self.state.rglob('*')
                 if path.name in (reportmodel.INPUT, reportlaunch.ANSWER)]
        self.assertEqual(found, [])


class SimpleCase(ReportFlow, simple.ScenarioCase):
    def run_flow(self):
        """The flow goes from a plan file to its request with no question; its flow.json."""
        self.config('[timeouts]\ndecide = 0\n')
        self.given()
        self.assertEqual(self.ended(), {'flow': self.flow, 'conductor': 'done'})
        info = self.flow_json(self.flow)
        self.assertEqual((info['state'], info['result'], len(self.creates())),
                         (flows.DONE, flowdone.COMPLETE, 1))
        self.assert_no_file_of_the_model()
        return info

    def template(self, reason):
        """The flow ends with no text, for this reason: the report has each other fact. The row of the
        report model."""
        rec = self.run_flow()['explanation']
        self.assertEqual((rec['state'], rec['reason']), ('none', reason))
        self.assertIsNone(self.ap('report', '--flow', self.flow)['explanation'])
        work, row = self.part_3()
        self.assertNotIn('Explanation', work)
        for text in ('**What was done:** 2 files changed', '**Tasks:**', '**Final request:** not a draft'):
            self.assertIn(text, work)
        return row


class Simple(SimpleCase):
    def test_the_report_shows_the_text_of_a_model_that_has_no_tools(self):
        info = self.run_flow()
        [call] = lines(self.reports)
        self.assertEqual((call['argv'][:-1], call['files']), (NO_TOOLS, []))
        for text in (simple.TASK, simple.GOAL, '- feat: add the cache', '- src/cache.py', '+cache = {}'):
            with self.subTest(input=text):
                self.assertIn(text, call['input'])
        commit = git(self.repo, 'rev-parse', simple.BRANCH)
        self.assertEqual(self.ap('report', '--flow', self.flow)['explanation'],
                         {'text': SHOWN, 'commit': commit, 'corrections': []})
        work, row = self.part_3()
        self.assertIn(f'\n\n**Explanation:** a model wrote this text. It describes the commit {commit[:10]}.'
                      f'\n\n{SHOWN}\n**Tasks:**\n', work)
        self.assertEqual(row, '| report-explanation | Flow | host default | host default | rule (no '
                              'router in this repository) |')
        [session] = [s for s in flows.flow_sessions(self.flow) if s['kind'] == 'report']
        self.assertEqual((session['session'], session['alive']), (info['explanation']['session'], False))

    def test_a_failed_model_holds_no_end_and_the_report_has_no_explanation(self):
        self.env['FAKE_REPORT_EXIT'] = '3'
        self.assertIsNotNone(self.template('exit'))
        self.assertEqual(len(lines(self.reports)), 1)  # and no second start


class Codex(SimpleCase):
    """The executor of the repository is Codex: its sandbox can read local files, so no model starts."""

    def setUp(self):
        super().setUp()
        self.env.update(autopilot_ready.NO_SANDBOX_CHECK)
        self.write('.ralphex/config', 'executor = codex\ncodex_sandbox = workspace-write\n')
        git(self.repo, 'commit', '-qam', 'use codex')
        git(self.repo, 'push', '-q', str(self.remote), self.branch)

    def test_no_model_starts_and_the_report_has_no_explanation(self):
        self.assertIsNone(self.template('host'))
        self.assertEqual(lines(self.reports), [])
        self.assertNotIn('report', [s['kind'] for s in flows.flow_sessions(self.flow)])


class Epic(ReportFlow, epic.EpicCase):
    """An epic of one story. Its questions take their recommendation at a timer."""

    # with a plan overview, so the input shows that it reads the fields that the conductor wrote
    runner = epic.runner_for(epic.many_text(1, 1)).replace(
        '### Task 1: Write the code',
        '## Overview\\n\\nThe overview of story {sid}.\\n\\n### Task 1: Write the code')

    def test_the_report_lists_a_correction_that_came_after_the_text(self):
        self.gate.unlink()  # the model waits
        self.env.update(FAKE_NO_QUESTION='1', AUTOPILOT_TIMEOUTS=f'design={simple.TIMER_S}s,'
                                                                 f'draft={simple.TIMER_S}s')
        self.begin()
        self.wait_for(lambda: lines(self.reports), 'start of the report model')
        described = self.remote_sha(epic.EPIC)
        self.assertEqual(self.explanation()['commit'], described)
        self.write('base.txt', 'x\n')
        git(self.repo, 'add', '--', 'base.txt')
        git(self.repo, 'commit', '-qm', 'the base moves', '--', 'base.txt')
        git(self.repo, 'push', '-q', str(self.remote), self.branch)
        base = git(self.repo, 'rev-parse', 'HEAD')
        self.gate.touch()
        self.assertEqual(self.ended(), {'flow': self.flow, 'conductor': 'done'})
        info = self.flow_json(self.flow)
        self.assertEqual((info['state'], info['result']), (flows.DONE, flowdone.COMPLETE))
        merge = self.remote_sha(epic.EPIC)
        self.assertEqual(git(self.epic_wt(self.flow), 'rev-parse', f'{merge}^1', f'{merge}^2').split(),
                         [described, base])
        [call] = lines(self.reports)  # the correction starts no second model
        for part in ('Story 1: Part 1', 'The overview of story 1.', '- Task 1: story 1',
                     '- src/story1.py', "+STORY = '1'"):
            with self.subTest(input=part):
                self.assertIn(part, call['input'])
        self.assertNotIn('base.txt', call['input'])
        subject = git(self.epic_wt(self.flow), 'log', '-1', '--format=%s', merge)
        work, row = self.part_3()
        self.assertIn(f'\n\n**Explanation:** a model wrote this text. It describes the commit '
                      f'{described[:10]}.\n\nThe code changed after this commit. The text does not '
                      f'describe these later commits:\n- {merge[:10]} {subject}\n\n{SHOWN}\n| Story |', work)
        self.assertIsNotNone(row)
        self.assert_no_file_of_the_model()


if __name__ == '__main__':
    unittest.main()

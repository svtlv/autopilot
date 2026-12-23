"""retry: the limits of `[limits]`, their sources, the bad keys and the repository of the limits.

Each test has its own temporary state folder, user config and repository. No model, no host.
"""
import json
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
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import common, retry  # noqa: E402

FLOW = 'flow-retry'
H = 3600


class Case(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.user = self.tmp / 'user-config'
        self.repo = self.tmp / 'repo'
        self.repo.mkdir()
        patcher = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.tmp / 'state'),
                                               'AUTOPILOT_CONFIG': str(self.user)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def config(self, path, *lines):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('\n'.join(('[limits]', *lines)) + '\n', encoding='utf-8')

    def user_config(self, *lines):
        self.config(self.user, *lines)

    def repo_config(self, *lines, repo=None):
        self.config((repo or self.repo) / '.autopilot/config', *lines)

    def value(self, step, field, flow=None):
        return retry.lookup(step, field, str(self.repo), flow)

    def make_flow(self, repo=None):
        common.write_json(common.flow_dir(FLOW, create=True) / 'flow.json',
                          {'flow': FLOW, 'repo': str(repo or self.repo)})

    def notes(self):
        log = common.flow_dir(FLOW) / 'decisions.jsonl'
        return [d for d in common.read_jsonl(log) if d.get('limit')]


class SearchOrder(Case):

    def test_no_file_gives_the_shipped_value_else_the_default(self):
        self.assertEqual(self.value('plan', 'retries'), (2, 'default'))
        self.assertEqual(self.value('plan', 'retry_delay'), (300, 'default'))
        self.assertEqual(self.value('plan', 'wait'), (1800, 'default'))
        self.assertEqual(self.value('decision', 'retries'), (1, 'shipped'))
        self.assertEqual(self.value('decision', 'wait'), (2400, 'shipped'))
        self.assertEqual(self.value('fix', 'retry_delay'), (0, 'shipped'))
        self.assertEqual(self.value('ci', 'wait'), (4 * H, 'shipped'))
        self.assertEqual(self.value('run', 'retries'), (5, 'shipped'))
        self.assertEqual(retry.story_start_limit(str(self.repo)), (40, 'default'))

    def test_a_common_key_changes_each_step_with_no_value_of_its_own(self):
        self.user_config('retries = 7', 'retry_delay = 2m', 'wait = 3h')
        common_values = {'retries': 7, 'retry_delay': 120, 'wait': 3 * H}
        for step in retry.STEPS:
            for field in retry.FIELDS:
                with self.subTest(step=step, field=field):
                    shipped = retry.SHIPPED.get(step, {})
                    expected = (shipped[field], 'shipped') if field in shipped \
                        else (common_values[field], 'user file')
                    self.assertEqual(self.value(step, field), expected)

    def test_a_step_key_wins_over_the_shipped_and_the_common_value(self):
        self.user_config('retries = 7', 'ci_wait = 2h', 'run_retries = 9', 'plan_retries = 4',
                         'no_checks_wait = 90', 'agent_exit_wait = 1h30m',
                         'story_decision_starts = 12')
        self.assertEqual(self.value('ci', 'wait'), (2 * H, 'user file'))
        self.assertEqual(self.value('run', 'retries'), (9, 'user file'))
        self.assertEqual(self.value('plan', 'retries'), (4, 'user file'))
        self.assertEqual(self.value('no_checks', 'wait'), (90, 'user file'))
        self.assertEqual(self.value('agent_exit', 'wait'), (5400, 'user file'))
        self.assertEqual(retry.story_start_limit(str(self.repo)), (12, 'user file'))

    def test_the_repository_file_wins_key_by_key(self):
        self.user_config('retries = 1', 'plan_retries = 4', 'design_wait = 5h')
        self.repo_config('retries = 9', 'design_wait = 6h')
        self.assertEqual(self.value('publish', 'retries'), (9, 'repository file'))
        self.assertEqual(self.value('design', 'wait'), (6 * H, 'repository file'))
        # the step key of the user still wins over the common key of the repository
        self.assertEqual(self.value('plan', 'retries'), (4, 'user file'))

    def test_no_repository_never_reads_the_current_folder(self):
        self.repo_config('retries = 9')
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.repo)
        self.assertEqual(retry.lookup('plan', 'retries', None), (2, 'default'))


class BadKeys(Case):

    BAD = ('ci_wait = never', 'run_retries = 51', 'plan_retries = -1', 'wait = 30s',
           'fix_retry_delay = -5m', 'decision_wait = 5mwrong', 'host_retry_delay = 25h',
           'story_decision_starts = 0', 'conductor_retries =', 'ci_retry = 1')

    def test_a_bad_or_unknown_key_gives_the_default_and_one_note(self):
        self.make_flow()
        self.repo_config(*self.BAD)
        for _ in range(2):
            self.assertEqual(self.value('ci', 'wait', FLOW), (4 * H, 'shipped'))
            self.assertEqual(self.value('run', 'retries', FLOW), (5, 'shipped'))
            self.assertEqual(self.value('plan', 'retries', FLOW), (2, 'default'))
            self.assertEqual(self.value('plan', 'wait', FLOW), (1800, 'default'))
            self.assertEqual(self.value('fix', 'retry_delay', FLOW), (0, 'shipped'))
            self.assertEqual(self.value('decision', 'wait', FLOW), (2400, 'shipped'))
            self.assertEqual(self.value('host', 'retry_delay', FLOW), (60, 'shipped'))
            self.assertEqual(self.value('conductor', 'retries', FLOW), (5, 'shipped'))
            self.assertEqual(retry.story_start_limit(str(self.repo), FLOW), (40, 'default'))
        keys = [note['limit'][0] for note in self.notes()]
        self.assertEqual(sorted(keys), sorted(line.split(' =')[0] for line in self.BAD))
        self.assertIn(['ci_retry', 'repository file', retry.UNKNOWN],
                      [note['limit'] for note in self.notes()])

    def test_a_bad_value_of_the_repository_does_not_bring_back_the_user_value(self):
        self.user_config('retries = 7')
        self.repo_config('retries = many')
        self.assertEqual(self.value('plan', 'retries'), (2, 'default'))

    def test_a_bad_value_of_the_user_is_listed_also_when_the_repository_wins(self):
        self.user_config('retries = many')
        self.repo_config('retries = 3')
        self.assertEqual(self.value('plan', 'retries'), (3, 'repository file'))
        self.assertEqual(retry.read(str(self.repo))[1],
                         [('retries', 'user file', retry.REASONS['retries'])])

    def test_no_note_holds_a_value_or_a_secret(self):
        self.make_flow()
        self.repo_config('retries = hunter2value', 'api_key: sk-hidden1=2',
                         '--api-key sk-hidden2 = 3', 'x' * 200 + ' = 4')
        self.value('plan', 'retries', FLOW)
        log = (common.flow_dir(FLOW) / 'decisions.jsonl').read_text(encoding='utf-8')
        for raw in ('hunter2value', 'sk-hidden1', 'sk-hidden2'):
            self.assertNotIn(raw, log)
        self.assertTrue(all(len(note['limit'][0]) <= retry.KEY_CHARS for note in self.notes()))

    def test_a_config_that_cannot_be_read_never_raises(self):
        self.make_flow()
        (self.repo / '.autopilot/config').mkdir(parents=True)
        self.user.write_bytes(b'[limits]\nretries = \xff\xfe\n')
        self.assertEqual(self.value('plan', 'retries', FLOW), (2, 'default'))
        self.assertEqual([note['limit'] for note in self.notes()],
                         [['[limits]', 'user file', retry.UNREADABLE],
                          ['[limits]', 'repository file', retry.UNREADABLE]])

    def test_a_key_of_another_section_is_not_a_limit(self):
        self.user.write_text('[timeouts]\nretries = 9\nbogus = 1\n', encoding='utf-8')
        self.assertEqual(retry.read(str(self.repo)), ({}, []))

    def test_no_flow_record_gets_no_note_and_no_folder(self):
        self.repo_config('bogus = 1')
        self.value('plan', 'retries', FLOW)
        self.assertFalse(common.flow_dir(FLOW).exists())

    def test_two_processes_write_one_note_with_no_raw_value(self):
        self.make_flow()
        self.repo_config('ci_wait = rawvalue')
        code = ('import sys; sys.path.insert(0, sys.argv[1]); '
                'from autopilot_driver import retry; '
                'print(retry.lookup("ci", "wait", sys.argv[2], sys.argv[3])[0])')
        checks = [subprocess.Popen(
            [sys.executable, '-c', code, str(ROOT / 'cli'), str(self.repo), FLOW],
            stdout=subprocess.PIPE, text=True) for _ in range(2)]
        for check in checks:
            out, _ = check.communicate(timeout=60)
            self.assertEqual((check.returncode, out.strip()), (0, str(4 * H)))
        self.assertEqual(len(self.notes()), 1)
        self.assertNotIn('rawvalue', json.dumps(self.notes()))


class RepositoryOfTheLimits(Case):

    def setUp(self):
        super().setUp()
        self.git('init', '-q')
        self.git('commit', '-q', '--allow-empty', '-m', 'start')
        self.story = self.tmp / 'story'
        self.git('worktree', 'add', '-q', '-b', 'story', str(self.story))
        self.repo_config('retries = 9', repo=self.story)

    def git(self, *args):
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args],
                       cwd=self.repo, check=True, capture_output=True)

    def test_a_story_worktree_file_has_no_effect(self):
        self.make_flow()
        for flow in (FLOW, None):
            with self.subTest(flow=flow):
                repo = retry.repo_of(flow, {'repo': str(self.story)})
                self.assertEqual(Path(repo), self.repo)
                self.assertEqual(retry.lookup('plan', 'retries', repo), (2, 'default'))

    def test_the_flow_wins_then_the_source_checkout_of_the_session(self):
        meta = {'repo': str(self.story), 'source_repo': str(self.tmp / 'source')}
        self.assertEqual(retry.repo_of(None, meta), str(self.tmp / 'source'))
        self.make_flow(self.tmp / 'of-the-flow')
        self.assertEqual(retry.repo_of(FLOW, meta), str(self.tmp / 'of-the-flow'))

    def test_no_flow_and_no_session_gives_no_repository(self):
        self.assertIsNone(retry.repo_of(None))
        self.assertIsNone(retry.repo_of('unknown-flow', {}))


if __name__ == '__main__':
    unittest.main()

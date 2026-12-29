"""retry: the limits of `[limits]`, their sources, the bad keys and the repository of the limits;
the count of the tries and the problem record.

Each test has its own temporary state folder, user config and repository. No model, no host.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import test_autopilot_netwait as netcase  # noqa: E402  (the supervisor with scripted runs)
from autopilot_driver import (  # noqa: E402
    ciwait, common, conductgiveup, conductor, control, finalpr, mirror, retry, templates)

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

    def test_the_limits_of_a_ci_wait_are_the_host_no_checks_and_ci_keys(self):
        self.make_flow()
        self.assertEqual(retry.ci_limits(FLOW), ciwait.Limits(30, 60, 300, 4 * H))
        self.user_config('host_retries = 3', 'host_retry_delay = 2m', 'no_checks_wait = 10m',
                         'ci_wait = 90m')
        self.assertEqual(retry.ci_limits(FLOW), ciwait.Limits(3, 120, 600, 5400))

    def test_no_file_gives_the_shipped_value_else_the_default(self):
        self.assertEqual(self.value('plan', 'retries'), (2, 'default'))
        self.assertEqual(self.value('plan', 'retry_delay'), (300, 'default'))
        self.assertEqual(self.value('plan', 'wait'), (1800, 'default'))
        self.assertEqual(self.value('decision', 'retries'), (1, 'shipped'))
        self.assertEqual(self.value('decision', 'wait'), (H, 'shipped'))
        self.assertEqual(self.value('fix', 'retry_delay'), (0, 'shipped'))
        self.assertEqual(self.value('runner', 'retry_delay'), (1800, 'shipped'))
        self.assertEqual(self.value('ci', 'wait'), (4 * H, 'shipped'))
        self.assertEqual(self.value('run', 'retries'), (5, 'shipped'))
        self.assertEqual(retry.story_start_limit(str(self.repo)), (40, 'default'))

    def test_the_shipped_ci_wait_holds_each_runner_try_each_delay_and_the_test_time(self):
        shipped = {key: retry.value_of({}, key)[0] for key in
                   ('runner_retries', 'runner_retry_delay', 'runner_wait', 'ci_wait')}
        tries = shipped['runner_retries'] + 1
        need = (tries * shipped['runner_wait']
                + shipped['runner_retries'] * shipped['runner_retry_delay']
                + 35 * 60)  # the longest CI job of one commit
        self.assertLessEqual(need, shipped['ci_wait'])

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


class Template(Case):

    def test_the_template_shows_each_key_with_its_reason_and_its_value(self):
        parsed = templates.parse_template(templates.autopilot_template())['limits']['keys']
        self.assertEqual(list(parsed), list(retry.ABOUT))
        shipped = {f'{step}_{field}' for step, fields in retry.SHIPPED.items() for field in fields}
        self.assertLessEqual(shipped | set(retry.EFFECTIVE), set(retry.ABOUT))
        for key, entry in parsed.items():
            with self.subTest(key=key):
                self.assertIn(f'{key}: {retry.ABOUT[key]}', entry['text'])
                self.assertEqual('(no effect yet)' in entry['text'], key not in retry.EFFECTIVE)

    def test_each_template_line_is_a_good_line_of_a_config(self):
        lines = [line[2:] for line in templates.limits_template()
                 if line.startswith('# ') and ' = ' in line]
        self.user_config(*lines)
        values, bad = retry.read(None)
        self.assertEqual(bad, [])
        self.assertEqual({key: number for key, (number, _label) in values.items()},
                         {key: retry.value_of({}, key)[0] for key in retry.ABOUT})


class Documents(unittest.TestCase):
    """Each document that lists the keys in force names the ones that code reads, and no other."""

    KEY_RE = re.compile(r'`([a-z_]+)`')

    def keys(self, text):
        return sorted(key for key in self.KEY_RE.findall(text) if key in retry.KEYS)

    def test_driver_md_lists_each_key_that_code_reads(self):
        text = (ROOT / 'plugin/skills/autopilot/references/driver.md').read_text(encoding='utf-8')
        part = text.split('\n## The Retry Limits\n', 1)[1].split('\n## ', 1)[0]
        table = part.split('| Keys that code reads now |', 1)[1].split('\n\n', 1)[0]
        steps = [row.rsplit('|', 2)[1] for row in table.splitlines() if row.startswith('| `')]
        common_keys = [*retry.FIELDS, retry.STORY_STARTS]
        self.assertEqual(self.keys(' '.join(steps)),
                         sorted(set(retry.EFFECTIVE) - set(common_keys)))

    def test_agents_md_lists_each_key_in_force(self):
        text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        listed = text.split('The limits in force are ', 1)[1].split('. ', 1)[0]
        self.assertEqual(self.keys(listed), sorted(retry.EFFECTIVE))


class Ranges(Case):

    def test_each_end_of_a_range_is_a_good_value(self):
        for field, texts in (('retries', ('0', '50')), ('retry_delay', ('0s', '24h')),
                             ('wait', ('1m', '168h')), (retry.STORY_STARTS, ('1', '200')),
                             ('final_check_wait', ('1m', '720h'))):
            for text in texts:
                with self.subTest(field=field, text=text):
                    self.assertIsNotNone(retry.parse(field, text))


    def test_the_final_check_wait_has_its_own_range_and_no_other_key_gets_it(self):
        self.assertEqual((self.value('final_check', 'wait'), self.value('final_check', 'retry_delay')),
                         ((336 * H, 'shipped'), (H, 'shipped')))
        self.user_config('final_check_wait = 720h', 'final_check_retry_delay = 25h', 'wait = 720h',
                         'answer_wait = 169h')
        self.assertEqual(self.value('final_check', 'wait'), (720 * H, 'user file'))
        self.assertEqual(self.value('final_check', 'retry_delay'), (H, 'shipped'))
        self.assertEqual([(key, reason) for key, _file, reason in retry.read(None)[1]],
                         [('final_check_retry_delay', retry.REASONS['retry_delay']),
                          ('wait', retry.REASONS['wait']), ('answer_wait', retry.REASONS['wait'])])
        for text in ('59s', '721h'):
            self.user_config(f'final_check_wait = {text}')
            self.assertEqual(self.value('final_check', 'wait'), (336 * H, 'shipped'))
            self.assertEqual(retry.read(None)[1],
                             [('final_check_wait', 'user file', 'not a time from 1m to 720h')])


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
            self.assertEqual(self.value('decision', 'wait', FLOW), (H, 'shipped'))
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


# run one retry operation in a new process
CHILD = ('import json, sys; sys.path.insert(0, sys.argv[1]); '
         'from autopilot_driver import retry; '
         'print(json.dumps(getattr(retry, sys.argv[2])(*json.loads(sys.argv[3]))))')


class Tries(Case):

    def setUp(self):
        super().setUp()
        self.make_flow()
        self.now = 1000.0
        patcher = mock.patch.object(common, 'now', lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def child(self, operation, *args, crash=None):
        env = dict(os.environ, AUTOPILOT_LOCK_STALE='0')
        if crash:
            env['AUTOPILOT_CRASH_AT'] = crash
        run = subprocess.run([sys.executable, '-c', CHILD, str(ROOT / 'cli'), operation,
                              json.dumps(args)], env=env, capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(run.returncode, 137 if crash else 0, run.stderr)
        return None if crash else json.loads(run.stdout)

    def entries(self):
        return common.read_json(common.flow_dir(FLOW) / retry.TRIES_FILE)['entries']


class Count(Tries):

    def test_a_try_counts_once_and_the_last_failed_try_spends_the_step(self):
        key = (FLOW, 'plan', '1', 'commit-a')
        self.assertEqual(retry.check(*key)['state'], 'new')
        self.assertFalse((common.flow_dir(FLOW) / retry.TRIES_FILE).exists())
        for number in (1, 2, 3):  # 2 retries permit 3 tries
            for _ in range(2):  # a second call after a kill counts nothing twice
                view = retry.start(*key, f'try-{number}')
                self.assertEqual((view['state'], view['used']), ('trying', number))
            for _ in range(2):
                view = retry.failed(*key, f'try-{number}')
                self.now += 1
            self.assertEqual(view['state'], 'waiting' if number < 3 else 'spent')
            self.now += 300
        self.assertEqual((view['used'], view['retries'], view['next']), (3, 2, None))
        self.assertEqual(view['started'], 1000.0)

    def test_two_causes_of_one_story_count_apart(self):
        retry.start(FLOW, 'decision', '1', f'{FLOW}.d1', 'a')
        retry.failed(FLOW, 'decision', '1', f'{FLOW}.d1', 'a')
        other = retry.start(FLOW, 'decision', '1', f'{FLOW}.d2', 'b')
        self.assertEqual((other['used'], other['state']), (1, 'trying'))
        self.assertEqual(retry.check(FLOW, 'decision', '1', f'{FLOW}.d1')['used'], 1)

    def test_a_new_delay_and_a_new_count_apply_at_the_next_check(self):
        key = (FLOW, 'plan', '1', 'commit-a')
        retry.start(*key, 'a')
        self.assertEqual(retry.failed(*key, 'a')['next'], 1300.0)
        self.now += 60
        self.user_config('plan_retry_delay = 30s')
        view = retry.check(*key)
        self.assertEqual((view['state'], view['next']), ('ready', 1030.0))
        self.assertEqual(self.entries()['plan|1|commit-a']['next'], 1030.0)
        self.user_config('plan_retries = 0')
        view = retry.check(*key)
        self.assertEqual((view['state'], view['used'], view['started']), ('spent', 1, 1000.0))
        self.user_config('plan_retries = 5', 'plan_retry_delay = 1h')
        self.assertEqual(retry.check(*key)['state'], 'waiting')

    def test_the_wait_ends_a_try(self):
        key = (FLOW, 'decision', '1', f'{FLOW}.d1')
        retry.start(*key, 'a')
        self.now += H - 1
        self.assertFalse(retry.check(*key)['over'])
        self.now += 1
        self.assertTrue(retry.check(*key)['over'])

    def test_a_fatal_failure_and_a_success_end_the_tries(self):
        view = retry.fatal(FLOW, 'decision', '1', 'no-start')
        self.assertEqual((view['state'], view['used']), ('spent', 0))
        key = (FLOW, 'decision', '1', 'one-try')
        retry.start(*key, 'a')
        self.assertEqual(retry.fatal(*key, 'a')['state'], 'spent')
        key = (FLOW, 'run', '2', 'good')
        retry.start(*key, 'a')
        self.assertEqual(retry.succeed(*key)['state'], 'done')
        self.assertEqual(retry.check(*key)['state'], 'done')

    def test_earlier_tries_count_for_a_new_entry_only(self):
        key = (FLOW, 'decision', '1', 'old')
        view = retry.start(*key, 'b', ['a', 'b'])
        self.assertEqual((view['used'], view['tries']), (2, [None, 1000.0]))
        self.assertEqual(retry.start(*key, 'c', ['x', 'y'])['used'], 3)

    def test_a_second_process_reads_the_same_count_and_times(self):
        key = (FLOW, 'ci', '1', 'commit-a')
        retry.start(*key, 'a')
        here = retry.failed(*key, 'a')
        there = self.child('check', *key)
        for field in ('used', 'started', 'tries'):
            self.assertEqual(there[field], here[field])

    def test_an_unknown_step_is_an_error(self):
        with self.assertRaises(ValueError):
            retry.start(FLOW, 'nothing', '1', 'c', 'a')


class Waits(Tries):
    """A wait with no tries: the lost network of a publish or a merge."""

    KEY = (FLOW, 'network', '1', 'publish')

    def looks(self, *minutes):
        """One look after each number of minutes; the answers."""
        out = []
        for number in minutes:
            self.now += number * 60
            out.append(retry.wait_for(*self.KEY))
        return out

    def test_the_first_loss_is_the_start_and_the_wait_has_one_end(self):
        self.user_config('network_wait = 1h')
        self.assertEqual(self.looks(0, 20, 20), [(1000.0, False)] * 3)
        self.assertEqual(self.looks(20, 5), [(1000.0, True)] * 2)
        self.user_config('network_wait = 2h')  # a new time applies at the next look
        self.assertEqual(self.looks(5), [(1000.0, False)])

    def test_a_long_gap_between_two_looks_does_not_count(self):
        self.user_config('network_wait = 1h')
        self.assertEqual(self.looks(0, 600, 30, 29), [(1000.0, False)] * 4)  # the machine slept
        self.assertEqual(self.looks(1), [(1000.0, True)])

    def test_clear_removes_the_waits_of_the_step_only(self):
        retry.clear_step(FLOW, 'network')
        self.assertFalse((common.flow_dir(FLOW) / retry.TRIES_FILE).exists())
        retry.start(FLOW, 'plan', '1', 'commit-a', 'a')
        self.looks(0)
        retry.wait_for(FLOW, 'network', '2', 'merge')
        retry.clear_step(FLOW, 'network')
        self.assertEqual(list(self.entries()), ['plan|1|commit-a'])
        self.assertEqual(self.looks(5), [(1300.0, False)])


class NextTry(Tries):

    KEY = (FLOW, 'plan', '1', 'commit-a')

    def notes(self):
        log = common.flow_dir(FLOW) / 'decisions.jsonl'
        return [d for d in common.read_jsonl(log) if d.get('next_try')]

    def test_a_try_that_waits_has_one_note_with_the_time_of_the_next_one(self):
        retry.start(*self.KEY, 'a')
        for _ in range(2):  # a second call after a kill or a restart writes nothing
            retry.failed(*self.KEY, 'a')
            self.now += 10
        note, = self.notes()
        self.assertEqual(note['next_try'], ['plan', '1', 'commit-a', 1300.0])
        when = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(1300.0))
        self.assertEqual(note['text'], f'next try of step plan for 1: {when}')
        retry.start(*self.KEY, 'b')  # the next try waits too: it has its own note
        retry.failed(*self.KEY, 'b')
        self.assertEqual([n['next_try'][3] for n in self.notes()], [1300.0, 1320.0])

    def test_a_spent_try_and_a_try_with_no_delay_have_no_note(self):
        self.user_config('plan_retries = 0')
        retry.start(*self.KEY, 'a')
        self.assertEqual(retry.failed(*self.KEY, 'a')['state'], 'spent')
        self.user_config('plan_retry_delay = 0s')
        self.assertEqual(retry.failed(*self.KEY, 'a')['state'], 'ready')
        self.assertEqual(self.notes(), [])


class Problems(Tries):

    PID = 'decision:1:commit-a'

    def record(self, tries=(1.0, 2.0), **fields):
        return retry.problem(FLOW, 'decision', '1', 'commit-a', 'no result', tries=tries,
                             **fields)

    def notes_of_problems(self):
        log = common.flow_dir(FLOW) / 'decisions.jsonl'
        return [d['problem'] for d in common.read_jsonl(log) if d.get('problem')]

    def test_one_problem_record_also_after_a_repeat(self):
        for _ in range(2):
            note = self.record(skipped='the merge', action='run `AP status`')
        self.assertEqual(len(self.notes_of_problems()), 1)
        self.assertEqual((note['id'], note['number'], note['state'], note['count']),
                         (self.PID, 1, retry.OPEN, 2))
        self.assertEqual(self.record(tries=(1.0, 2.0, 3.0))['number'], 2)
        self.assertEqual(retry.problems(FLOW)[self.PID]['number'], 2)
        self.assertEqual(common.read_json(common.flow_dir(FLOW) / retry.TRIES_FILE)['pending'],
                         {})

    def test_solved_gets_the_next_number_and_a_problem_can_come_back(self):
        self.assertIsNone(retry.solved(FLOW, self.PID, 'decision d2'))
        self.record()
        for _ in range(2):
            note = retry.solved(FLOW, self.PID, 'decision d2')
        self.assertEqual((note['number'], note['state'], note['solved_by'], note['what']),
                         (2, retry.SOLVED, 'decision d2', 'no result'))
        note = self.record()
        self.assertEqual((note['number'], note['state']), (3, retry.OPEN))
        self.assertNotIn('solved_by', note)
        self.assertEqual(len(self.notes_of_problems()), 3)

    def test_each_name_is_one_line_with_no_secret(self):
        note = self.record(names=['unit\ntests', 'Secret scan', 'x --api-key=sk-one',
                                  'password: sk-two', 'https://me:sk-three@host/repo', 'n' * 900])
        self.assertEqual(note['names'][:5], [
            'unit tests', 'Secret scan', 'x --api-key=<set>', 'password: <set>',
            'https://<set>@host/repo'])
        self.assertEqual(len(note['names'][5]), retry.NAME_CHARS)
        log = (common.flow_dir(FLOW) / 'decisions.jsonl').read_text(encoding='utf-8')
        self.assertNotIn('sk-', log)

    def test_a_kill_before_and_after_the_log_write_gives_one_record(self):
        for point, written in (('retry.pending', 0), ('retry.noted', 1)):
            with self.subTest(point=point):
                cause = point.replace('.', '-')
                self.child('problem', FLOW, 'decision', '1', cause, 'no result', crash=point)
                of_this = lambda: [n for n in self.notes_of_problems() if n['cause'] == cause]
                self.assertEqual(len(of_this()), written)
                with mock.patch.dict(os.environ, {'AUTOPILOT_LOCK_STALE': '0'}):
                    retry.flush(FLOW)
                    retry.flush(FLOW)
                self.assertEqual(len(of_this()), 1)

    def test_each_operation_and_each_conductor_pass_complete_a_pending_note(self):
        for cause, complete in (
                ('one', lambda: retry.check(FLOW, 'plan', '1', 'c')),
                ('two', lambda: conductor.Conductor(FLOW).step())):
            with self.subTest(cause=cause):
                self.child('problem', FLOW, 'decision', '1', cause, 'no result',
                           crash='retry.pending')
                if cause == 'two':  # a quiet flow ends the pass early
                    common.write_json(common.flow_dir(FLOW) / 'flow.json',
                                      {'flow': FLOW, 'repo': str(self.repo), 'state': 'stopped'})
                with mock.patch.dict(os.environ, {'AUTOPILOT_LOCK_STALE': '0'}):
                    complete()
                self.assertIn(f'decision:1:{cause}',
                              [n['id'] for n in self.notes_of_problems()])


    def test_a_long_action_keeps_its_command_and_a_second_end_writes_no_note(self):
        command = f'AP design publish --flow {FLOW}'
        action = f"read the log in {self.repo / ('a' * 250)}, then: {command}"
        note = self.record(action=action)
        self.assertEqual(note['action'], action)
        self.assertEqual(retry.act(FLOW, self.PID, f'{action} now')['action'], f'{action} now')
        self.assertEqual(len(retry.act(FLOW, self.PID, 'y' * 900)['action']), retry.ACTION_CHARS)
        given = {'subject': 'epic', 'reason': 'no answer', 'cause': 'q1', 'action': action}
        for _ in range(2):  # a second end pass
            conductgiveup.write_problem(FLOW, 'epic', given)
        mine = [n for n in self.notes_of_problems() if n['id'] == 'question:epic:q1']
        self.assertEqual([(n['state'], n['action']) for n in mine], [(retry.OPEN, action)])
        body = finalpr.part({'flow': FLOW, 'repo': str(self.repo)}, mine)
        self.assertIn(f"`read the log in <local path>, then: {command}`", body)
        self.assertNotIn(str(self.repo), body)


class RequestText(Tries):
    """The final request holds no local data (`finalpr.private`)."""

    def test_each_local_path_goes_and_a_url_and_a_relative_path_stay(self):
        spaced = self.tmp / 'my repo'
        info = {'repo': str(spaced), 'epic': {'worktree': str(self.tmp / 'epic one')},
                'steps': {'1': {'worktree': '/srv'}}}
        roots = finalpr.local_roots(info)
        for text, want in (
                (f'in {spaced}/notes.txt and {Path.home()}.', 'in <local path> and <local path>.'),
                (f'{self.tmp}/epic one/a: denied', '<local path>: denied'),
                (f'{common.state_root()}/flows', '<local path>'),
                ('at /srv and /opt/data/x, ~/secret', 'at <local path> and <local path>, <local path>'),
                ("fatal: '/Volumes/My Drive/a b' is no tree", "fatal: '<local path>' is no tree"),
                (r'C:\Users\Bob\x and c:/users/bob', '<local path> and <local path>'),
                (r"open \\server\share\dir or 'C:\\Users\\Bob Smith'",
                 "open <local path> or '<local path>'"),
                ('file:///opt/x/remote.git error:/var/log/x', 'file://<local path> error:<local path>'),
                ('run 2>/var/tmp/x.log >/var/y/z {/var/log/x}',
                 'run 2><local path> ><local path> {<local path>}'),
                (f'cc -I/opt/inc/a and git -C{spaced} status',
                 'cc -I<local path> and git -C<local path> status')):
            with self.subTest(text):
                self.assertEqual(finalpr.private(text, roots), want)
        for text in ('https://github.com/o/r/pull/7', 'https://host/home/u/x ssh://git@host/srv/r.git',
                     'git@github.com:o/r.git', 'docs/plans/x.md ./a/b ../c/d origin/epic/a',
                     'run /autopilot-setup, and/or a // b',
                     '<plans_dir>/completed/x.md ${HOME}/a/b {flow}/c/d a-I/b/c'):
            with self.subTest(text):
                self.assertEqual(finalpr.private(text, roots), text)

    def test_the_root_of_the_file_system_is_no_local_folder(self):
        # as `HOME=/` in a container: a pattern for it would replace each word of the text
        roots = finalpr.local_roots({'repo': '/'})
        text = 'a / b, see docs/plans/x.md'
        self.assertEqual(finalpr.private(text, roots), text)

    def test_a_dirty_worktree_shows_fixed_words_and_the_number_of_files(self):
        wt = str(self.tmp / 'epic one')
        for files, action in ((2, finalpr.COMMIT), (0, finalpr.UNREAD)):
            with self.subTest(files=files):
                note = retry.problem(
                    FLOW, finalpr.WORKTREE, 'epic', f'c{files}', 'the worktree is dirty',
                    names=['secret.txt', 'backlog item that did not land: docs/backlog/x.md'],
                    action=f'commit or remove the files in {wt}', dirty_files=files)
                body = finalpr.part({'flow': FLOW, 'epic': {'worktree': wt}}, [note])
                self.assertIn(f"- **the epic**: `the worktree is dirty`"
                              f"{f' (files: {files})' if files else ''}\n", body)
                self.assertIn(f'What to do: `{action}`', body)
                for private in ('secret.txt', 'docs/backlog', 'epic one'):
                    self.assertNotIn(private, body)


class LostFile(Tries):

    def setUp(self):
        super().setUp()
        self.fence = self.tmp
        patcher = mock.patch.dict(os.environ, {mirror.FENCE: str(self.fence)})
        patcher.start()
        self.addCleanup(patcher.stop)
        subprocess.run(['git', 'init', '-q'], cwd=self.repo, check=True, capture_output=True)
        self.make_flow()  # written again: now the mirror takes it

    def test_a_lost_retry_file_comes_back_from_the_mirror_while_flow_json_exists(self):
        key = (FLOW, 'plan', '1', 'commit-a')
        retry.start(*key, 'a')
        path = common.flow_dir(FLOW) / retry.TRIES_FILE
        self.assertTrue((self.repo / '.git' / mirror.MIRROR_DIR / 'flows' / FLOW
                         / retry.TRIES_FILE).is_file())
        self.assertIn(self.fence, path.resolve().parents)  # the test's own folder
        path.unlink()
        self.assertEqual(retry.check(*key)['used'], 1)
        self.assertTrue(path.is_file())
        log = common.read_jsonl(path.with_name('decisions.jsonl'))
        self.assertEqual([d['kind'] for d in log if d.get('restored')], ['recovery'])


class RestartLimit(Case):
    """The restarts of a runner session: `max_restarts`, else `<retry_step>_retries`."""

    def limit(self, **meta):
        return retry.restart_limit({'repo': str(self.repo), **meta})

    def test_the_defaults_and_a_config_value_of_each_step(self):
        steps = ('plan', 'run', 'design')
        self.assertEqual([self.limit(retry_step=s) for s in steps], [2, 5, 2])
        self.user_config('retries = 4', 'run_retries = 7')
        self.assertEqual([self.limit(retry_step=s) for s in steps], [4, 7, 4])

    def test_the_number_of_a_flag_or_of_an_old_session_wins(self):
        self.user_config('run_retries = 7')
        self.assertEqual(self.limit(retry_step='run', max_restarts=0), 0)
        self.assertEqual(self.limit(max_restarts=3), 3)  # an old session has no retry_step
        self.assertEqual(self.limit(), 5)

    def test_a_session_with_no_flow_reads_its_limits_repository_after_a_resume(self):
        worktree = self.tmp / 'worktree'
        self.repo_config('run_retries = 9')
        self.repo_config('run_retries = 1', repo=worktree)
        first = {'repo': str(worktree), 'source_repo': str(self.repo),
                 'limits_repo': str(self.repo), 'retry_step': 'run'}
        resumed = dict(control.resume_extra(first), repo=str(worktree), retry_step='run')
        self.assertNotIn('source_repo', resumed)
        self.assertEqual(retry.restart_limit(resumed), 9)


class LiveRestartLimit(netcase.WaitCase):

    def test_a_new_value_applies_to_a_live_session_and_keeps_the_used_restarts(self):
        config = self.dir / 'user-config'
        patcher = mock.patch.dict(os.environ, {'AUTOPILOT_CONFIG': str(config)})
        patcher.start()
        self.addCleanup(patcher.stop)

        def set_limit(retries):
            config.write_text(f'[limits]\nrun_retries = {retries}\n', encoding='utf-8')

        set_limit(1)
        sup = self.session('error: one', ('error: two', 1, lambda sup: set_limit(3)),
                           'error: three', 'error: four', max_restarts=None, retry_step='run')
        sup.run()
        self.assertEqual((sup.state['status'], len(self.attempts)), ('failed', 4))
        self.assertEqual(self.event(sup, 'failed')['reason'], 'restart limit reached (3)')


if __name__ == '__main__':
    unittest.main()

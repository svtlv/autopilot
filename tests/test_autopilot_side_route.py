"""Story 4: `side start` routes the brief of a side task (type `side`) through agrouter.

A fake agrouter answers: `common.run_quiet` handles a run of the fake program and passes every
other process on. No test calls the real agrouter. Every test has its own temporary state folder
and repository (`test_autopilot_side.SideCase`).
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import test_autopilot_side as base  # noqa: E402  (a module import: no test runs twice)
from autopilot_driver import busrules, common, routing, side  # noqa: E402
from autopilot_driver.flows import FlowError  # noqa: E402

CLAUDE = [{'name': 'claude-opus-5-5', 'aliases': 'opus', 'efforts': ['low', 'high'], 'about': ''}]
CODEX = [{'name': 'gpt-6.2-sol', 'aliases': '', 'efforts': ['low', 'high'], 'about': ''}]
CATALOG = {'claude': CLAUDE, 'codex': CODEX}
ROUTER_PATH = str(Path(tempfile.gettempdir()) / 'ap-fake-bin' / 'agrouter')  # no file
MARKER = 'GLACIER-MARKER-4471'


def answer(model='claude-opus-5-5', effort='high', cli='claude', **more):
    return (0, json.dumps({'cli': cli, 'model': model, 'effort': effort, **more}))


class RouteCase(base.SideCase):
    """A routed start: the router check says "a router is used", and a fake agrouter answers."""

    def setUp(self):
        super().setUp()
        self.runs, self.answers = [], []  # the agrouter runs; the next answers, then the default
        real = common.run_quiet
        self.router_on = mock.Mock(return_value=True)
        for name, value in (
                ('uses_router', self.router_on),
                ('router_catalog', lambda repo: (CATALOG, [])),
                ('find_program', lambda name, repo: ROUTER_PATH)):
            patcher = mock.patch.object(routing, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(common, 'run_quiet', self.fake_run(real))
        patcher.start()
        self.addCleanup(patcher.stop)
        env = {'AGROUTER_CONFIG_DIR': str(self.tmp / 'ar'),
               'RALPHEX_CONFIG_DIR': str(self.tmp / 'rx')}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, real):
        def run(argv, *args, **kwargs):
            if argv and argv[0] == ROUTER_PATH:
                brief = Path(argv[argv.index('--prompt-file') + 1])
                self.runs.append({'argv': list(argv), 'brief': brief.read_text(encoding='utf-8'),
                                  'cwd': kwargs.get('cwd')})
                return self.answers.pop(0) if self.answers else answer()
            return real(argv, *args, **kwargs)
        return run

    def route_lines(self):
        path = self.folder / 'decisions.jsonl'
        if not path.is_file():
            return []
        lines = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        return [line for line in lines if line.get('kind') == 'route']

    def files_text(self):
        """The record and the log of the flow: the places that must hold no agrouter text."""
        return self.record_text() + (self.folder / 'decisions.jsonl').read_text(encoding='utf-8')


class Routed(RouteCase):
    def test_an_answer_gives_the_route_of_the_task_and_one_log_line(self):
        out = self.start()
        route = {'host': 'claude', 'model': 'opus', 'effort': 'high', 'source': 'agrouter'}
        self.assertEqual(out['route'], route)
        self.assertEqual(side.tasks_of(self.flow)['s1']['route'], route)
        lines = self.route_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]['role'], lines[0]['type'], lines[0]['host']),
                         ('side-s1', 'side', 'claude'))
        self.assertEqual((lines[0]['model'], lines[0]['effort'], lines[0]['source']),
                         ('opus', 'high', 'agrouter'))
        self.assertEqual(lines[0]['reason'], 'routed by agrouter')

    def test_agrouter_gets_the_stored_brief_and_the_right_cli(self):
        self.start()
        self.assertEqual(len(self.runs), 1)
        run = self.runs[0]
        self.assertEqual(run['argv'][1:3], ['--cli', 'claude'])
        stored = side.task_dir(self.flow, 's1') / side.BRIEF
        self.assertEqual(run['argv'][run['argv'].index('--prompt-file') + 1], str(stored))
        self.assertEqual(run['brief'], base.BRIEF)  # the chat rules come after the route
        self.assertIn(busrules.HEADING, stored.read_text(encoding='utf-8'))

    def test_codex_keeps_the_model_id_and_claude_gets_the_family_word(self):
        self.answers.append(answer('gpt-6.2-sol', 'low', cli='codex'))
        codex = self.start(host='codex')
        self.assertEqual((codex['route']['model'], codex['route']['effort']), ('gpt-6.2-sol', 'low'))
        self.assertEqual(self.runs[0]['argv'][1:3], ['--cli', 'codex'])
        claude = self.start(host='claude')
        self.assertEqual(claude['route']['model'], 'opus')
        self.assertEqual([line['role'] for line in self.route_lines()], ['side-s1', 'side-s2'])

    def test_the_route_is_stored_after_the_task_is_running_and_holds_no_lock(self):
        seen = {}
        real = routing.route_agent

        def spy(*args, **kwargs):
            seen['state'] = self.state_of('s1')
            seen['lock'] = self.lock_held()
            return real(*args, **kwargs)
        with mock.patch.object(routing, 'route_agent', spy):
            self.start()
        self.assertEqual(seen['state'], 'running')
        self.assertFalse(seen['lock'])

    def test_a_stop_during_the_call_refuses_the_start(self):
        real = routing.route_agent

        def stop_then_route(*args, **kwargs):
            side.mark_stopped(self.flow)  # `flow stop` comes while agrouter is called
            return real(*args, **kwargs)
        with mock.patch.object(routing, 'route_agent', stop_then_route):
            self.refused(self.start, base.BRIEF, text='start no subagent')
        self.assertEqual(self.state_of('s1'), 'stopped')
        self.assertEqual(self.route_lines(), [])

    def lock_held(self):
        """True when a second take of the record lock times out."""
        try:
            with common.file_lock(self.folder / side.LOCK, wait=0.2):
                return False
        except common.LockTimeout:
            return True


class Fallbacks(RouteCase):
    def assert_host_default(self, out):
        self.assertEqual(out['state'], 'running')
        self.assertEqual(out['route'], {'host': 'claude', 'model': None, 'effort': None,
                                        'source': 'host-default'})
        self.assertEqual(self.route_lines()[-1]['reason'], 'host default')

    def test_a_timeout_gives_the_host_default_and_the_task_starts(self):
        self.answers.append((None, common.TIMED_OUT))
        self.assert_host_default(self.start())

    def test_an_exit_code_other_than_0_gives_the_host_default(self):
        self.answers.append((3, f'router failed: {MARKER}'))
        self.assert_host_default(self.start())

    def test_a_bad_answer_gives_the_host_default(self):
        self.answers.append((0, 'not json at all'))
        self.assert_host_default(self.start())

    def test_no_router_gives_the_host_default_with_no_call(self):
        self.router_on.return_value = False
        out = self.start()
        self.assert_host_default(out)
        self.assertEqual(self.runs, [])
        self.assertEqual(self.route_lines()[-1]['by'], 'rule')

    def test_a_classifier_key_of_the_repository_skips_the_call(self):
        config = self.repo / '.agrouter' / 'config'
        config.parent.mkdir()
        config.write_text('[classifier]\nurl = https://classifier.example/v1\n', encoding='utf-8')
        self.assert_host_default(self.start())
        self.assertEqual(self.runs, [])


class NoAgrouterText(RouteCase):
    def test_the_record_and_the_log_hold_no_text_of_agrouter(self):
        self.answers.append((7, f'stderr {MARKER}'))
        self.start()
        self.answers.append(answer(reason={'message': f'classifier down {MARKER}'}))
        self.start()
        self.assertEqual(len(self.runs), 2)
        self.assertNotIn(MARKER, self.files_text())
        self.assertNotIn('exited with', self.files_text())
        for line in self.route_lines():
            self.assertIn(line['reason'], ('routed by agrouter', 'host default'))


class Refused(RouteCase):
    def assert_nothing(self):
        self.assertEqual(self.runs, [])
        self.assertEqual(self.route_lines(), [])
        self.assertEqual(side.tasks_of(self.flow), {})
        self.assertFalse((self.folder / side.FOLDER).exists())

    def test_a_brief_with_a_secret_value_makes_no_call_no_line_no_task_no_folder(self):
        with mock.patch.object(side.decidejob, 'known_secrets', return_value=['hunter2-secret']):
            self.refused(self.start, 'Use the password hunter2-secret to log in.\n',
                         text='holds a secret')
        self.assert_nothing()

    def test_a_brief_with_the_name_of_a_secret_key_makes_no_call(self):
        self.refused(self.start, 'Read the api_key of the service.\n', text='holds a secret')
        self.assert_nothing()

    def test_a_refused_dir_makes_no_call(self):
        self.refused(self.start, base.BRIEF, text='', dir_=str(self.tmp / 'no-such-folder'))
        self.assert_nothing()


class Killed(RouteCase):
    def test_a_kill_during_the_call_leaves_a_running_task_with_no_route(self):
        with mock.patch.object(routing, 'route_agent', side_effect=base.Killed):
            with self.assertRaises(base.Killed):
                self.start()
        task = side.tasks_of(self.flow)['s1']
        self.assertEqual((task['state'], task['route']), ('running', {'host': 'claude'}))
        self.assertEqual(self.route_lines(), [])
        self.assertTrue(isinstance(side.public(self.flow, task)['route'], dict))


if __name__ == '__main__':
    unittest.main()

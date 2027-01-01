"""The rules of the team chat (`busrules`): the text, and who gets it.

`Starts` runs each start up to the supervisor, which is a fake one. No test runs Git or a runner. Each
test has its own temporary repository folder and state folder.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent / 'cli'))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    busrules, busshim, common, control, designsession, hostenv, layout, outbox, plancheck, plancmd,
    runcmd, sessions, uncommitted)

FLOW = 'flow-rules'
PLAN = 'docs/plans/p.md'
TEXT = '# Plan\n\n## Implementation Steps\n\n### Task 1: a\n- [ ] a\n\n### Task 2: b\n- [ ] b\n'
SECTION = busrules.HEADING + '\n\n' + ''.join(f'- {rule}\n' for rule in busrules.RULES)


class Text(unittest.TestCase):
    """The fixed text fits the command line, the plan and the command that it explains."""

    def test_the_prompt_text_goes_through_cmd_exe(self):
        self.assertLessEqual(len(busrules.PROMPT), 500)
        self.assertEqual(re.findall(r'["%<>|&^\r\n]', busrules.PROMPT), [])
        # it names the variable and no path form: each shell has its own one
        self.assertIn(hostenv.BUS_ENV, busrules.PROMPT)
        self.assertEqual(re.findall(r'[$/\\]', busrules.PROMPT), [])

    def test_the_command_takes_each_call_of_the_rules(self):
        calls = re.findall(r'`autopilot-bus ([^`]+)`', SECTION)
        asked = []
        for call in calls:
            words = [word.strip('"') for word in call.split()]
            with mock.patch.object(busshim, '_typed', return_value='TEXT'):
                asked.append(busshim.parse(words))  # it raises for an unknown call
        self.assertEqual({request['command'] for request in asked}, set(outbox.COMMANDS))
        self.assertIn('ADDRESS', [request.get('to') for request in asked])
        for name in ('who', 'read', 'read --search', 'say', 'say --to'):
            self.assertRegex(busrules.PROMPT, rf'\b{name}\b')

    def test_a_side_task_gets_the_common_rules_and_its_own_path(self):
        section = busrules.side_section('/state/side/s1/bin/autopilot-bus', False)
        for rule in (*busrules.COMMON, *busrules.SIDE):
            self.assertIn(f'- {rule}\n', section)
        for rule in busrules.RUN_PATHS:
            self.assertNotIn(rule, section)
        self.assertTrue(section.startswith(busrules.HEADING + '\n\n'))
        self.assertIn('`/state/side/s1/bin/autopilot-bus read`', section)
        self.assertEqual(busrules.RULES, busrules.COMMON + busrules.RUN_PATHS)

    @unittest.skipIf(os.name == 'nt', 'the path form of a POSIX shell')
    def test_the_path_of_the_rules_finds_the_command_with_no_path_variable(self):
        folder = Path(tempfile.mkdtemp(prefix='ap-rules-')).resolve()
        self.addCleanup(shutil.rmtree, folder, True)
        box = folder / outbox.FOLDER
        box.mkdir()
        sessions.write_shims(folder, folder / 'bin', str(box))
        [call] = re.findall(r'Git Bash: `([^`]+)`', SECTION)
        # the outbox has no folder for requests, as after the end of a run: the answer comes at once
        done = subprocess.run(['/bin/sh', '-c', call], capture_output=True, text=True, timeout=60,
                              env={**os.environ, hostenv.BUS_ENV: str(box)})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, busshim.NO_CHAT + '\n', ''))


class Prompts(unittest.TestCase):
    """The end of a prompt: the rules one time, then the parts for the owner."""

    def test_a_long_prompt_on_windows_goes_with_no_rules(self):
        extra = len(f' {busrules.PROMPT} END')
        fits, over = ('x' * (plancmd.WINDOWS_PROMPT_CHARS - extra + more) for more in (0, 1))
        for windows, prompt, there in ((True, fits, True), (True, over, False), (False, over, True)):
            with self.subTest(windows=windows, chars=len(prompt)), \
                    mock.patch.object(common, 'WINDOWS', windows):
                self.assertEqual(plancmd.with_chat(prompt, 'END'),
                                 f'{prompt} {busrules.PROMPT} END' if there else f'{prompt} END')


class Section(unittest.TestCase):
    """The section in the plan file."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='ap-rules-')).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.plan = self.dir / 'p.md'

    def test_it_goes_above_the_first_task_one_time_and_adds_no_task(self):
        for text in (TEXT, TEXT.replace('## Implementation Steps\n\n', '')):
            for end in ('\n', '\r\n'):
                with self.subTest(text=text, end=end):
                    self.plan.write_bytes(text.replace('\n', end).encode())
                    self.assertTrue(layout.ensure_safety_rules(self.plan))
                    self.assertTrue(layout.ensure_chat_rules(self.plan))
                    found = self.plan.read_bytes().decode()
                    self.assertEqual(found.count('\n'), found.count(end))
                    found = found.replace(end, '\n')
                    at = found.index(SECTION)
                    self.assertLess(found.index(layout.SAFETY_HEADING), at)
                    self.assertEqual(found[at + len(SECTION):], '\n' + text[len('# Plan\n\n'):])
                    self.assertEqual(list(plancheck.plan_boxes(found)),
                                     list(plancheck.plan_boxes(text)))
                    self.assertFalse(layout.ensure_chat_rules(self.plan))

    def test_a_plan_outside_the_worktree_gets_nothing(self):
        self.plan.write_text(TEXT, encoding='utf-8')
        (self.dir / 'worktree').mkdir()
        with self.assertRaises(ValueError):
            layout.ensure_chat_rules(self.plan, self.dir / 'worktree')
        self.assertEqual(self.plan.read_text(encoding='utf-8'), TEXT)


class Starts(unittest.TestCase):
    """Each start of a runner session, up to its supervisor."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='ap-rules-')).resolve()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.repo, self.state = self.dir / 'repo', self.dir / 'state'
        self.plan = self.repo / PLAN
        self.plan.parent.mkdir(parents=True)
        self.plan.write_text(TEXT, encoding='utf-8')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        usable = {'usable': True, 'fallback': None, 'reason': None, 'tool': 'claude'}
        for patcher in (
                mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)}),
                mock.patch.multiple(common, git_root=lambda *_: str(self.repo),
                                    run_quiet=lambda *_, **__: (0, '')),  # no Git process
                mock.patch.multiple(
                    sessions, require_setup=lambda *_: None, dirty_snapshot=lambda *_: {},
                    require_tools=lambda *_: sys.executable,  # a runner that is there
                    review_capability=lambda *_: dict.fromkeys(
                        ('execution', 'code_review', 'codex_executor'), usable),
                    runner_has_plan_review=lambda *_: True, runner_has_design=lambda *_: True,
                    launch_supervisor=lambda *_: types.SimpleNamespace(pid=4242, method='popen')),
                mock.patch.multiple(designsession, require_setup=lambda *_: None),
                mock.patch.multiple(runcmd, plan_checks=lambda *_: None,
                                    place_check=lambda *_: None),
                mock.patch.object(uncommitted, 'resume_lost', lambda *_, **__: None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def text(self):
        return self.plan.read_text(encoding='utf-8')

    def meta(self, sid):
        return common.read_json(self.state / 'sessions' / sid / 'session.json')

    def end(self, sid, status):
        """The session ended with this status."""
        common.write_json(self.state / 'sessions' / sid / 'state.json', {'status': status})

    def end_all(self, status):
        for path in (self.state / 'sessions').iterdir():
            self.end(path.name, status)

    def run_plan(self):
        """A new start of the plan; its session."""
        return sessions.start_session('run', PLAN, [], 1, FLOW, report=False)['session']

    def resume(self, sid):
        """The session.json of `AP resume`."""
        self.end(sid, 'stopped')
        sdir = self.state / 'sessions' / sid
        return self.meta(control.resume_session(sdir, self.meta(sid))['session'])

    def test_a_planner_and_a_design_session_get_the_rules_one_time(self):
        for start, parts, args in (
                (plancmd.start_plan, plancmd.OWNER_PARTS, (FLOW, None)),
                (designsession.start_create, designsession.OWNER_PARTS, (FLOW,))):
            for no_context in (False, True):
                with self.subTest(start.__name__, no_context=no_context):
                    sid = start(*args, desc='add a cache', no_context=no_context)
                    meta = self.meta(sid)
                    [prompt] = [arg for arg in meta['argv'] if arg.startswith('add a cache ')]
                    self.assertEqual(prompt.count(busrules.PROMPT), 1)
                    self.assertTrue(prompt.endswith(f' {busrules.PROMPT} {parts}'))
                    self.assertEqual(meta['target'], 'add a cache')  # the launcher compares it
                    again = self.resume(sid)
                    self.assertEqual((again['restore_from'], again['argv']), (sid, meta['argv']))
                    self.end_all('done')

    def test_a_new_run_gets_the_section_and_a_resume_adds_nothing(self):
        sid = self.run_plan()
        text = self.text()
        self.assertEqual(text.count(SECTION), 1)
        self.assertLess(text.index(SECTION), text.index('### Task 1'))
        again = self.resume(sid)
        self.assertEqual((again['restore_from'], again['argv'], self.text()),
                         (sid, self.meta(sid)['argv'], text))

    def test_a_run_of_an_older_cli_goes_on_with_the_same_plan(self):
        """The runner continues its session only with the same plan, also after a new start."""
        layout.ensure_safety_rules(self.plan)
        text = self.text()
        with mock.patch.object(sessions, 'ensure_chat_rules'):  # as the older CLI
            sid = self.run_plan()
        self.resume(sid)
        self.assertEqual(self.text(), text)
        for status in ('stopped', 'failed'):
            self.end_all(status)
            self.run_plan()
            self.assertEqual(self.text(), text)
        self.end_all('done')
        sessions.start_session('run', PLAN, [], 1, FLOW, extra={'restore_from': sid}, report=False)
        self.assertEqual(self.text(), text)  # a resume, whatever its source says
        self.end_all('done')
        self.run_plan()  # nothing is left to continue
        self.assertEqual(self.text().count(SECTION), 1)

    def test_a_review_session_gets_no_rules(self):
        for mode, flag in (('review', '--plan-review'), ('design-review', '--design-review')):
            with self.subTest(mode):
                sid = sessions.start_session('plan', PLAN, [], 1, FLOW, extra={'mode': mode},
                                             report=False)['session']
                argv = self.meta(sid)['argv']
                self.assertEqual(argv[argv.index(flag) + 1], PLAN)
                self.assertNotIn('autopilot-bus', ' '.join(argv))
                self.assertEqual(self.text(), TEXT)


if __name__ == '__main__':
    unittest.main()

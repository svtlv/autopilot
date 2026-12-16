"""The paths that the plugin uses to start the driver in `cli/`, in a checkout: the `Driver` row of
each skill, the text of the orchestrator and `hooks/hook.sh`. Story 8 removes these paths and this
file. The driver reads no file of the plugin any more (`test_autopilot_resources.py`).

Every folder comes from `tempfile.mkdtemp`. A child process gets its own state folder, and no
command here touches the state folder of a user, a flow of a user or another worktree.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import common, flows  # noqa: E402

PLUGIN = ROOT / 'plugin'
HOOK = PLUGIN / 'hooks/hook.sh'
SKILLS = PLUGIN / 'skills'
DRIVER_SKILLS = ('autopilot-design', 'autopilot-plan', 'autopilot-run', 'autopilot-setup')
# the variables with which the hook finds the plugin folder; the tests need its own place
PLUGIN_VARS = ('PLUGIN_ROOT', 'CLAUDE_PLUGIN_ROOT')
DRIVER_ROW = re.compile(r'^\| Driver \| `([^`]+)`', re.MULTILINE)


class TempCase(unittest.TestCase):
    """A test with temporary folders; they go at its end, and the current folder comes back first
    (Windows cannot remove the current folder)."""

    def setUp(self):
        self.folders, self.start = [], os.getcwd()
        self.addCleanup(self.clean)

    def clean(self):
        os.chdir(self.start)
        for folder in self.folders:
            shutil.rmtree(folder, True)

    def temp(self):
        """A new empty folder from mkdtemp."""
        path = Path(tempfile.mkdtemp(prefix='ap-plugin-path-')).resolve()
        self.folders.append(path)
        return path

    def env(self, **extra):
        """The environment of a child: no variable of the plugin folder."""
        env = {k: v for k, v in os.environ.items() if k not in PLUGIN_VARS}
        env.update(extra)
        return env


class FlowCase(TempCase):
    """A repository, a state folder and a flow of their own."""

    def flow(self):
        """A repository, a state folder and a flow that is active with no chat that watches it."""
        base = self.temp()
        repo, state = base / 'repo', base / 'state'
        repo.mkdir()
        state.mkdir()
        subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
        os.chdir(repo)
        with mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(state)}):
            flow = flows.start_flow('simple', 'add caching', str(repo))['flow']
            flows.claim(flow, 'plan-1', 'plan')  # an active claim keeps the flow active
        return repo, state, flow


class DriverPath(FlowCase):
    """The plugin names the driver in `cli/`, next to `plugin/`."""

    def test_each_driver_row_of_a_skill_gives_the_driver(self):
        for skill in DRIVER_SKILLS:
            with self.subTest(skill=skill):
                folder = SKILLS / skill
                rows = DRIVER_ROW.findall((folder / 'SKILL.md').read_text(encoding='utf-8'))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0], '../../../cli/autopilot.py')
                self.assertEqual((folder / rows[0]).resolve(), common.SCRIPT)

    def test_the_text_of_the_orchestrator_names_the_same_path(self):
        for name in ('orchestrator', 'driver'):
            with self.subTest(reference=name):
                text = (SKILLS / f'autopilot/references/{name}.md').read_text(encoding='utf-8')
                [word] = re.findall(r'python3 (<autopilot-skill-dir>/\S+?autopilot\.py)', text)
                found = SKILLS / 'autopilot' / word.split('>/', 1)[1]
                self.assertEqual(found.resolve(), common.SCRIPT)

    def test_a_driver_row_gives_a_command_that_runs(self):
        repo, state, flow = self.flow()
        row = DRIVER_ROW.search(
            (SKILLS / 'autopilot-run/SKILL.md').read_text(encoding='utf-8')).group(1)
        driver = (SKILLS / 'autopilot-run' / row).resolve()
        found = subprocess.run(
            [sys.executable, str(driver), 'flow', 'list', '--active'], cwd=repo,
            env=self.env(AUTOPILOT_STATE_DIR=str(state)), capture_output=True, text=True,
            encoding='utf-8', timeout=60)
        self.assertEqual(found.returncode, 0, found.stderr)
        listed = json.loads(found.stdout)
        self.assertEqual((listed['count'], [f['flow'] for f in listed['flows']]), (1, [flow]))


def working_bash():
    """A bash that runs a script, or None. On Windows, `bash` on PATH can be the WSL launcher
    (System32), which fails with no distribution: use the bash of Git for Windows first."""
    found = []
    if os.name == 'nt':
        git = shutil.which('git')
        if git:
            root = Path(git).resolve().parent.parent
            found += [str(root / 'bin' / 'bash.exe'), str(root / 'usr' / 'bin' / 'bash.exe')]
    found.append(shutil.which('bash'))
    for candidate in found:
        if not candidate or not Path(candidate).is_file():
            continue
        try:
            probe = subprocess.run([candidate, '-c', 'echo ok'], capture_output=True, text=True,
                                   encoding='utf-8', errors='replace', timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0 and probe.stdout.strip() == 'ok':
            return candidate
    return None


BASH = working_bash()

FAKE_DRIVER = '''\
import json, sys
from pathlib import Path
here = Path(__file__).resolve()
record = {'script': str(here), 'argv': sys.argv[1:], 'stdin': sys.stdin.read()}
here.with_name('record.json').write_text(json.dumps(record), encoding='utf-8')
print('fake driver ran')
'''


@unittest.skipUnless(BASH, 'no working bash')
class Hook(FlowCase):
    """`hooks/hook.sh` starts the driver in `cli/`."""

    def bash(self, script, *args, stdin='', cwd=None, **env):
        return subprocess.run([BASH, Path(script).as_posix(), *args], input=stdin, cwd=cwd,
                              env=self.env(**env), capture_output=True, text=True,
                              encoding='utf-8', timeout=60)

    def checkout(self):
        """A small checkout: a copy of the hook in `plugin/hooks/` and a fake driver in `cli/`."""
        base = self.temp()
        (base / 'plugin/hooks').mkdir(parents=True)
        (base / 'cli').mkdir()
        shutil.copyfile(HOOK, base / 'plugin/hooks/hook.sh')
        (base / 'cli/autopilot.py').write_text(FAKE_DRIVER, encoding='utf-8')
        # the old place of the driver: the hook must not start it
        old = base / 'plugin/skills/autopilot/scripts'
        old.mkdir(parents=True)
        (old / 'autopilot.py').write_text(FAKE_DRIVER, encoding='utf-8')
        return base

    def record(self, base, place='cli'):
        path = base / place / 'record.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None

    def test_the_hook_runs_the_driver_in_cli_with_the_event_and_the_input(self):
        base = self.checkout()
        found = self.bash(base / 'plugin/hooks/hook.sh', 'prompt', stdin='{"session_id": "c"}')
        self.assertEqual((found.returncode, found.stdout.strip()), (0, 'fake driver ran'))
        record = self.record(base)
        self.assertEqual(Path(record['script']), (base / 'cli/autopilot.py').resolve())
        self.assertEqual((record['argv'], record['stdin']), (['hook', 'prompt'], '{"session_id": "c"}'))
        self.assertIsNone(self.record(base, 'plugin/skills/autopilot/scripts'))

    def test_the_event_stop_and_the_default_event(self):
        base = self.checkout()
        for args, event in (('stop', 'stop'), ('', 'prompt')):
            with self.subTest(event=event):
                self.bash(base / 'plugin/hooks/hook.sh', *([args] if args else []))
                self.assertEqual(self.record(base)['argv'], ['hook', event])

    def test_a_root_of_the_environment_finds_the_driver_next_to_it(self):
        base = self.checkout()
        found = self.bash(base / 'plugin/hooks/hook.sh', 'prompt',
                          CLAUDE_PLUGIN_ROOT=str(base / 'plugin'))
        self.assertEqual(found.stdout.strip(), 'fake driver ran')
        self.assertEqual(self.record(base)['argv'], ['hook', 'prompt'])

    def test_no_driver_means_no_output_and_no_error(self):
        base = self.checkout()
        (base / 'cli/autopilot.py').unlink()
        found = self.bash(base / 'plugin/hooks/hook.sh', 'prompt')
        self.assertEqual((found.returncode, found.stdout, found.stderr), (0, '', ''))
        self.assertIsNone(self.record(base))
        self.assertIsNone(self.record(base, 'plugin/skills/autopilot/scripts'))

    def test_the_real_hook_says_what_the_driver_says(self):
        """An empty output proves nothing: the hook prints nothing when the driver fails. So the
        run has an active flow that no chat watches, and its text is the check."""
        repo, state, flow = self.flow()
        data = json.dumps({'session_id': 'chat-1', 'cwd': str(repo)})
        env = {'AUTOPILOT_STATE_DIR': str(state)}
        direct = subprocess.run([sys.executable, str(common.SCRIPT), 'hook', 'prompt'], cwd=repo,
                                input=data, env=self.env(**env), capture_output=True, text=True,
                                encoding='utf-8', timeout=60)
        self.assertEqual(direct.returncode, 0, direct.stderr)
        hooked = self.bash(HOOK, 'prompt', stdin=data, cwd=repo, **env)
        self.assertEqual(hooked.returncode, 0, hooked.stderr)
        text = json.loads(hooked.stdout)['hookSpecificOutput']
        self.assertEqual(text['hookEventName'], 'UserPromptSubmit')
        self.assertIn(f'autopilot simple flow {flow} (add caching) is at stage plan '
                      '(active worker(s) plan-1); no chat is watching it', text['additionalContext'])
        self.assertIn('flow next --flow <flow>', text['additionalContext'])
        self.assertIn(str(common.LAUNCHER), text['additionalContext'])  # the launcher in `cli/`
        self.assertEqual(json.loads(direct.stdout), json.loads(hooked.stdout))


if __name__ == '__main__':
    unittest.main()

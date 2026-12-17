"""Story 8: the plugin calls the installed CLI (the hook part: task 4; the skills: task 5).

`plugin/hooks/hook.sh` finds a Python and starts `plugin/scripts/find_cli.py run hook <event>`. The
finder finds the installed `autopilot` command and runs `autopilot hook <event>` with the hook
input. These tests run the real `hook.sh` with a fake `autopilot` on `PATH`, and once with a command
that starts the real CLI of this checkout.

Each skill runs `find_cli.py where` once and then the printed path as `AP`. The second part of the
file checks that, with a fake `autopilot`: the commands of the skill documents call the fake, the
step works from the skill folder of an installed copy (only `plugin/`), and no file of `plugin/`
names a driver path, `autopilot.py` or a `python3 <path>` form other than the finder step.

Every folder comes from `tempfile.mkdtemp`. A child process gets its own state folder, its own home
and a `PATH` that the test names. No command here touches the state folder of a user, a flow of a
user or another worktree.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (a temporary home; the mirror and the watchdog are off)

ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import common, flows  # noqa: E402
from test_plugin_find_cli import (  # noqa: E402
    NAME, POSIX, base_folders, fake_cli, marker_cli, same_case)

PLUGIN = ROOT / 'plugin'
HOOK = PLUGIN / 'hooks/hook.sh'
HOOKS_JSON = PLUGIN / 'hooks/hooks.json'
EVENTS = ('prompt', 'stop', 'session-start')
# the variables with which the hook finds the plugin folder; the tests need their own place
PLUGIN_VARS = ('PLUGIN_ROOT', 'CLAUDE_PLUGIN_ROOT')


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

# a finder that only records how it was called, for the tests of the folder of the plugin
RECORDING_FINDER = '''\
import json, sys
from pathlib import Path
Path(__file__).resolve().parents[1].joinpath('ran.json').write_text(json.dumps(sys.argv[1:]))
'''


def installed_driver(folder):
    """An `autopilot` command that starts the real CLI of this checkout. It lives in folder, which
    is outside the checkout, as the command of an install does."""
    path = Path(folder) / NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    if POSIX:
        path.write_bytes(f'#!/bin/sh\nexec "{sys.executable}" "{common.SCRIPT}" "$@"\n'.encode())
        path.chmod(0o755)
    else:
        path.write_bytes(f'@echo off\r\n"{sys.executable}" "{common.SCRIPT}" %*\r\n'.encode())
    return path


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
        path = Path(tempfile.mkdtemp(prefix='ap-plugin-cli-')).resolve()
        self.folders.append(path)
        return path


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


@unittest.skipUnless(BASH, 'no working bash')
class Hook(FlowCase):
    """`hooks/hook.sh` starts the finder, and the finder starts the installed CLI."""

    def setUp(self):
        super().setUp()
        self.tmp = self.temp()
        self.home = self.folder('home')
        self.bin = self.folder('system/bin')
        self.other = self.folder('system/other')
        self.repo = self.folder('repo')
        self.work = self.folder('work')  # the folder of the chat, outside the repository
        self.record = str(self.tmp / 'record')
        for folder in self.system_folders():
            if any(os.path.isfile(os.path.join(folder, n))
                   for n in ('autopilot', 'autopilot.cmd', 'autopilot.exe')):
                self.skipTest(f'a real autopilot is in {folder}')

    def folder(self, name):
        path = self.tmp / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def system_folders(self):
        """The folders that hook.sh (a Python) and the finder (`git`, a shell) need on PATH."""
        return list(dict.fromkeys([os.path.dirname(sys.executable)] + base_folders()))

    def env(self, folders, **extra):
        """The environment of a hook: no variable of the plugin folder, a PATH of the folders that
        the test names and the system folders, and a home with no installed command."""
        env = {k: v for k, v in os.environ.items()
               if k not in PLUGIN_VARS and k.upper() != 'PATH'}
        env['PATH'] = os.pathsep.join([str(f) for f in folders] + self.system_folders())
        env['LOCALAPPDATA'] = str(self.tmp / 'local')
        env['HOME'] = env['USERPROFILE'] = str(self.home)
        env.update(extra)
        return env

    def hook(self, *args, stdin='', folders=(), cwd=None, script=HOOK, **extra):
        return subprocess.run(
            [BASH, Path(script).as_posix(), *args], input=stdin, cwd=str(cwd or self.work),
            env=self.env(folders, **extra), capture_output=True, text=True, encoding='utf-8',
            timeout=60)

    def assert_silent(self, done):
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))

    def recorded(self):
        """(the arguments, the input) of the last call of the fake CLI, or None."""
        args = Path(self.record + '.args')
        if not args.is_file():
            return None
        return args.read_text(encoding='utf-8').split(), Path(self.record + '.stdin').read_text(
            encoding='utf-8')

    def copy_hook(self, name='plugin', finder=None):
        """A copy of hook.sh in `<tmp>/<name>/hooks/`, with a finder next to it, or with none."""
        root = self.folder(name)
        (root / 'hooks').mkdir()
        shutil.copyfile(HOOK, root / 'hooks/hook.sh')
        if finder is not None:
            (root / 'scripts').mkdir()
            (root / 'scripts/find_cli.py').write_text(finder, encoding='utf-8')
        return root

    def test_each_event_calls_the_cli_with_hook_and_the_event_and_the_input(self):
        fake_cli(self.bin, record=self.record)
        for event in EVENTS:
            with self.subTest(event=event):
                data = json.dumps({'session_id': f'chat-{event}', 'cwd': str(self.work)})
                done = self.hook(event, stdin=data, folders=[self.bin])
                self.assertEqual((done.returncode, done.stderr), (0, ''))
                self.assertIn('out line', done.stdout)  # the output of the CLI reaches the host
                args, stdin = self.recorded()
                self.assertEqual(args, ['hook', event])
                self.assertEqual(json.loads(stdin), {'session_id': f'chat-{event}',
                                                     'cwd': str(self.work)})
                for arg in args:
                    self.assertNotIn('autopilot.py', arg)
                    self.assertNotIn('cli/', arg)
                Path(self.record + '.args').unlink()

    def test_the_default_event_is_prompt(self):
        fake_cli(self.bin, record=self.record)
        self.assertEqual(self.hook(folders=[self.bin]).returncode, 0)
        self.assertEqual(self.recorded()[0], ['hook', 'prompt'])

    def test_the_exit_code_of_the_hook_is_always_0(self):
        fake_cli(self.bin, record=self.record, exit_code=9)
        done = self.hook('stop', folders=[self.bin])
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.recorded()[0], ['hook', 'stop'])

    def test_with_no_cli_the_hook_prints_nothing_and_exits_0(self):
        for event in EVENTS:
            with self.subTest(event=event):
                self.assert_silent(self.hook(event, stdin='{}', folders=[self.other]))

    def test_with_a_cli_outside_the_range_the_hook_prints_nothing(self):
        for name, version in (('below', 'autopilot 0.9.9'), ('above', 'autopilot 2.0.0'),
                              ('no parse', 'hello')):
            with self.subTest(name=name):
                fake_cli(self.bin, version=version, record=self.record)
                self.assert_silent(self.hook('stop', stdin='{}', folders=[self.bin]))
                self.assertIsNone(self.recorded())  # only `--version` ran
        fake_cli(self.bin, version_exit=3, record=self.record)
        self.assert_silent(self.hook('stop', stdin='{}', folders=[self.bin]))
        self.assertIsNone(self.recorded())

    def test_a_cli_that_hangs_in_version_does_not_hold_the_hook(self):
        """The hook timeout is 15 s: the finder spends 2 s (git) and 4 s (`--version`) at most."""
        fake_cli(self.bin, hang=True, record=self.record)
        start = time.monotonic()
        done = self.hook('stop', stdin='{}', folders=[self.bin])
        self.assertLess(time.monotonic() - start, 8)
        self.assert_silent(done)
        self.assertIsNone(self.recorded())

    def test_a_file_of_the_checkout_never_runs(self):
        """A file named `autopilot` in a PATH folder of the checkout, in a relative entry, in an
        empty entry, in the dot entry or in the folder of the chat never starts."""
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True, capture_output=True)
        sub = self.folder('repo/sub')
        markers = []
        for where in ('tools', 'sub/tools', 'sub', 'other-tools', '.'):
            marker = self.tmp / f'marker-{len(markers)}'
            markers.append(marker)
            marker_cli(self.repo / where / NAME, marker)
        folders = [self.repo / 'tools', 'tools', '', '.', '../other-tools', self.repo / 'sub']
        for cwd in (sub, self.repo):  # the second folder holds such a file itself
            for event in EVENTS:
                with self.subTest(cwd=cwd.name, event=event):
                    self.assert_silent(self.hook(event, stdin='{}', folders=folders, cwd=cwd))
                    for marker in markers:
                        self.assertFalse(marker.exists(), marker)

    @unittest.skipUnless(POSIX, 'a link needs the link right of Windows')
    def test_a_link_into_the_checkout_never_runs(self):
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True, capture_output=True)
        marker = self.tmp / 'marker'
        target = marker_cli(self.repo / 'real' / NAME, marker)
        (self.other / NAME).symlink_to(target)
        self.assert_silent(self.hook('stop', stdin='{}', folders=[self.other], cwd=self.repo))
        self.assertFalse(marker.exists())

    def test_the_folder_of_the_plugin_comes_from_the_variables_then_from_its_place(self):
        first, second = self.copy_hook('first', RECORDING_FINDER), self.copy_hook(
            'second', RECORDING_FINDER)
        own = self.copy_hook('own', RECORDING_FINDER)
        ran = lambda root: (root / 'ran.json').is_file() and json.loads(  # noqa: E731
            (root / 'ran.json').read_text())
        self.hook('stop', PLUGIN_ROOT=str(first), CLAUDE_PLUGIN_ROOT=str(second))
        self.assertEqual((ran(first), ran(second)), (['run', 'hook', 'stop'], False))
        self.hook('prompt', CLAUDE_PLUGIN_ROOT=str(second))
        self.assertEqual(ran(second), ['run', 'hook', 'prompt'])
        self.hook('session-start', script=own / 'hooks/hook.sh')
        self.assertEqual(ran(own), ['run', 'hook', 'session-start'])

    def test_no_finder_means_no_output_and_no_error(self):
        own = self.copy_hook('lonely')  # a hook with no scripts folder
        self.assert_silent(self.hook('prompt', script=own / 'hooks/hook.sh'))

    def test_the_hook_names_no_driver_path(self):
        text = HOOK.read_text(encoding='utf-8')
        for word in ('autopilot.py', '../cli', 'cli/'):
            self.assertNotIn(word, text)
        self.assertIn('scripts/find_cli.py', text)

    def test_hooks_json_registers_the_three_events_for_both_hosts(self):
        data = json.loads(HOOKS_JSON.read_text(encoding='utf-8'))['hooks']
        self.assertEqual(sorted(data), ['SessionStart', 'Stop', 'UserPromptSubmit'])
        for name, event in (('SessionStart', 'session-start'), ('UserPromptSubmit', 'prompt'),
                            ('Stop', 'stop')):
            with self.subTest(event=name):
                [group] = data[name]
                [hook] = group['hooks']
                self.assertEqual(hook['type'], 'command')
                self.assertEqual(hook['command'],
                                 f'bash "${{CLAUDE_PLUGIN_ROOT}}/hooks/hook.sh" {event}')
                self.assertEqual(hook['timeout'], 15)
        # the Codex manifest names this one file (Claude Code reads `hooks/hooks.json` itself)
        codex = json.loads((PLUGIN / '.codex-plugin/plugin.json').read_text(encoding='utf-8'))
        self.assertEqual(codex['hooks'], './hooks/hooks.json')

    def test_the_real_cli_answers_through_the_hook(self):
        """An empty output proves nothing: the hook prints nothing when the CLI fails. So the run
        has an active flow that no chat watches, and its text is the check. The command is a script
        outside the checkout that starts the real CLI of the checkout."""
        repo, state, flow = self.flow()
        installed_driver(self.bin)
        data = json.dumps({'session_id': 'chat-1', 'cwd': str(repo)})
        extra = {'AUTOPILOT_STATE_DIR': str(state)}
        for event, name in (('prompt', 'UserPromptSubmit'), ('session-start', 'SessionStart')):
            with self.subTest(event=event):
                direct = subprocess.run(
                    [sys.executable, str(common.SCRIPT), 'hook', event], cwd=repo, input=data,
                    env=self.env([self.bin], **extra), capture_output=True, text=True,
                    encoding='utf-8', timeout=60)
                self.assertEqual(direct.returncode, 0, direct.stderr)
                hooked = self.hook(event, stdin=data, cwd=repo, folders=[self.bin], **extra)
                self.assertEqual(hooked.returncode, 0, hooked.stderr)
                found = json.loads(hooked.stdout)['hookSpecificOutput']
                self.assertEqual(found['hookEventName'], name)
                self.assertIn(
                    f'autopilot simple flow {flow} (add caching) is at stage plan '
                    '(active worker(s) plan-1); no chat is watching it', found['additionalContext'])
                self.assertIn('flow next --flow <flow>', found['additionalContext'])
                self.assertEqual(json.loads(direct.stdout), json.loads(hooked.stdout))


SKILLS = PLUGIN / 'skills'
# the one `python3 <path>` form that the plugin allows: the step that finds the CLI
FINDER_STEP = '<skill-dir>/../../scripts/find_cli.py'
GROUPS = ('flow', 'question', 'design', 'backlog', 'watchdog', 'decide', 'change')
AP_RE = re.compile(r'\bAP ([a-z][a-z-]*)(?: ([a-z][a-z-]*))?')
# the old ways to name the driver: its file, its folder, its placeholder and its description
DRIVER_RES = (re.compile(r'(?<![\w-])autopilot\.py\b'),
              re.compile(r'\bcli/autopilot(?![\w])'),  # the launchers and the entry file
              re.compile(r'\.\./cli\b'),
              re.compile(r'<driver>|driver path', re.I))
# an interpreter and the word after it; only a word that looks like a path counts
INTERPRETER_RE = re.compile(r'\b(?:python3?|py(?: -3)?)\s+"?([^\s`"]+)')
PATH_LIKE_RE = re.compile(r'[/\\<$]|\.py$')
SUFFIXES = ('.md', '.sh', '.py', '.json', '.cmd')


def driver_forms(text):
    """The old forms in text: a driver name, and a `python3 <path>` that is no finder step."""
    found = [m.group(0) for pattern in DRIVER_RES for m in pattern.finditer(text)]
    for m in INTERPRETER_RE.finditer(text):
        word = m.group(1)
        if not PATH_LIKE_RE.search(word):
            continue
        if word == FINDER_STEP and text[m.end():].startswith(' where'):
            continue
        found.append(m.group(0))
    return found


def plugin_files():
    return [path for path in sorted(PLUGIN.rglob('*'))
            if path.is_file() and path.suffix in SUFFIXES and '__pycache__' not in path.parts]


def document_set(skill):
    """The documents that a skill reads: its own folder, and the references of the `autopilot`
    skill that it names."""
    own = sorted((SKILLS / skill).rglob('*.md'))
    named = set(re.findall(r'\.\./autopilot/references/([\w-]+\.md)',
                           ''.join(path.read_text(encoding='utf-8') for path in own)))
    shared = [SKILLS / 'autopilot/references' / name for name in sorted(named)]
    return own + [path for path in shared if path not in own]


def ap_commands(paths):
    """The distinct words after `AP` in the documents: ('flow', 'next') or ('doctor',)."""
    found = set()
    for path in paths:
        for m in AP_RE.finditer(path.read_text(encoding='utf-8')):
            if m[1] != 'commands':  # a label in a diagram of control.md
                found.add(tuple([m[1], m[2]] if m[1] in GROUPS and m[2] else [m[1]]))
    return sorted(found)


class DriverForms(unittest.TestCase):
    """The scan that the next class uses finds each old form and lets the finder step pass."""

    def test_each_old_form_is_found(self):
        for text in ('python3 ../../../cli/autopilot.py flow next', 'py -3 "<driver>" doctor',
                     'python3 <absolute driver path>', 'python3 /abs/path/x', 'cli/autopilot.cmd',
                     'run autopilot.py hook', 'python3 "$root/hooks/x.py"',
                     'python3 <skill-dir>/../../scripts/find_cli.py run hook stop',
                     'python3 <skill-dir>/../../scripts/other.py where', '../cli/x', 'py -3 C:\\x\\y'):
            with self.subTest(text=text):
                self.assertTrue(driver_forms(text), text)

    def test_the_finder_step_and_the_plain_words_pass(self):
        for text in ('python3 <skill-dir>/../../scripts/find_cli.py where',
                     'py -3 <skill-dir>/../../scripts/find_cli.py where',
                     '`python3` (`py -3` on Windows)', 'brew install python3', 'python3 --version',
                     'py -3 --version', 'python -m unittest discover', 'use Python 3.9 or newer',
                     'cli/autopilot_driver/data/', 'tests/test_autopilot.py', 'with python and git'):
            with self.subTest(text=text):
                self.assertEqual(driver_forms(text), [])


class SkillsCallTheCli(TempCase):
    """Each skill finds the CLI with the finder, and `AP` is the path that the finder prints."""

    SKILL_NAMES = ('autopilot', 'autopilot-design', 'autopilot-plan', 'autopilot-run',
                   'autopilot-setup')

    def setUp(self):
        super().setUp()
        self.tmp = self.temp()
        self.bin = self.folder('system/bin')
        self.other = self.folder('system/other')
        self.work = self.folder('work')  # the project folder of the chat
        self.home = self.folder('home')
        for name in base_folders():
            if any(os.path.isfile(os.path.join(name, n))
                   for n in ('autopilot', 'autopilot.cmd', 'autopilot.exe')):
                self.skipTest(f'a real autopilot is in {name}')

    def folder(self, name):
        path = self.tmp / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def env(self, folders):
        env = {k: v for k, v in os.environ.items()
               if k not in PLUGIN_VARS and k.upper() != 'PATH'}
        env['PATH'] = os.pathsep.join([str(f) for f in folders] + [os.path.dirname(sys.executable)]
                                      + base_folders())
        env['LOCALAPPDATA'] = str(self.tmp / 'local')
        env['HOME'] = env['USERPROFILE'] = str(self.home)
        return env

    def installed_copy(self):
        """The plugin as a marketplace installs it: only `plugin/`, in a folder with no `cli/`."""
        root = self.folder('installed') / 'plugin'
        shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns('__pycache__'))
        self.assertEqual(sorted(p.name for p in root.parent.iterdir()), ['plugin'])
        return root

    def where(self, skill_dir, folders):
        """The `where` step of a skill, with the path written as the skill writes it."""
        finder = str(skill_dir) + FINDER_STEP[len('<skill-dir>'):]
        return subprocess.run(
            [sys.executable, finder, 'where'], cwd=str(self.work), env=self.env(folders),
            capture_output=True, text=True, encoding='utf-8', timeout=60)

    def test_each_skill_has_one_finder_step_and_no_other_python_path(self):
        for name in self.SKILL_NAMES:
            text = (SKILLS / name / 'SKILL.md').read_text(encoding='utf-8')
            with self.subTest(skill=name):
                self.assertEqual(text.count(f'python3 {FINDER_STEP} where'), 1)
                self.assertIn('py -3', text)
                self.assertIn('exit code 0', text)
                self.assertIn('update Python to the', text)  # the rule for a Python error
                self.assertIn('`../../scripts/find_cli.py`', text)  # the row of the path table
                self.assertEqual(driver_forms(text), [])

    def test_no_file_of_the_plugin_names_a_driver_path(self):
        files = plugin_files()
        self.assertGreater(len(files), 30)
        names = {path.name for path in files}
        for name in ('find_cli.py', 'hook.sh', 'hooks.json', 'README.md', 'windows.md'):
            self.assertIn(name, names)
        for path in files:
            with self.subTest(file=path.relative_to(PLUGIN).as_posix()):
                self.assertEqual(driver_forms(path.read_text(encoding='utf-8')), [])

    def test_the_hook_runs_only_the_finder(self):
        text = HOOK.read_text(encoding='utf-8')
        self.assertRegex(text, r'"\$py" "\$finder" run hook "\$\{1:-prompt\}"')
        self.assertIn('finder="$root/scripts/find_cli.py"', text)

    def test_the_finder_step_works_from_each_skill_folder_of_an_installed_copy(self):
        fake = fake_cli(self.bin)
        root = self.installed_copy()
        for name in self.SKILL_NAMES:
            with self.subTest(skill=name):
                done = self.where(root / 'skills' / name, [self.bin])
                self.assertEqual((done.returncode, same_case(done.stdout.strip()), done.stderr),
                                 (0, same_case(fake), ''))

    def test_without_a_cli_each_skill_gets_the_install_message_and_exit_3(self):
        root = self.installed_copy()
        for name in self.SKILL_NAMES:
            with self.subTest(skill=name):
                done = self.where(root / 'skills' / name, [self.other])
                self.assertEqual((done.returncode, done.stdout), (3, ''))
                self.assertIn('https://github.com/svtlv/autopilot', done.stderr)
                self.assertIn('Install it', done.stderr)

    def test_a_file_of_the_checkout_never_answers_the_step(self):
        """The skill runs from a project that holds a file named `autopilot`: the step never
        starts it, and says that no CLI was found."""
        root = self.installed_copy()
        project = self.folder('project')
        subprocess.run(['git', 'init', '-q', str(project)], check=True, capture_output=True)
        marker = self.tmp / 'marker'
        marker_cli(project / 'tools' / NAME, marker)
        marker_cli(project / NAME, marker)
        done = subprocess.run(
            [sys.executable, str(root / 'skills/autopilot' / FINDER_STEP[len('<skill-dir>/'):]),
             'where'], cwd=str(project), env=self.env([project / 'tools', '.', '']),
            capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual((done.returncode, done.stdout), (3, ''))
        self.assertFalse(marker.exists())
        self.assertNotIn(str(project), done.stderr)

    def test_the_ap_commands_of_each_skill_call_the_fake_cli(self):
        """`AP` is the path that the finder prints. For each skill, each command of its documents
        runs with that path: the fake CLI gets exactly its words."""
        fake = fake_cli(self.bin, record=str(self.tmp / 'record'))
        done = self.where(PLUGIN / 'skills/autopilot', [self.bin])
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        ap = done.stdout.strip()
        self.assertEqual(same_case(ap), same_case(fake))
        record = self.tmp / 'record.args'
        seen = {}
        for name in self.SKILL_NAMES:
            commands = ap_commands(document_set(name))
            self.assertGreater(len(commands), 3 if name != 'autopilot-design' else 2, name)
            for words in commands:
                with self.subTest(skill=name, command=' '.join(words)):
                    if words not in seen:
                        run = subprocess.run([ap, *words], cwd=str(self.work),
                                             env=self.env([self.bin]), input='',
                                             capture_output=True, text=True, encoding='utf-8',
                                             timeout=60)
                        seen[words] = (run.returncode, record.read_text(encoding='utf-8').split())
                    code, args = seen[words]
                    self.assertEqual((code, args), (0, list(words)))
                    for arg in args:
                        self.assertNotIn('autopilot.py', arg)
                        self.assertNotIn('cli/', arg)

    def test_the_document_sets_cover_each_skill_and_the_shared_references(self):
        sets = {name: {p.name for p in document_set(name)} for name in self.SKILL_NAMES}
        for name in self.SKILL_NAMES:
            self.assertIn('SKILL.md', sets[name])
        self.assertTrue({'driver.md', 'orchestrator.md', 'windows.md'} <= sets['autopilot'])
        self.assertTrue({'install.md', 'tool-check.md', 'windows.md'} <= sets['autopilot-setup'])
        self.assertIn('driver.md', sets['autopilot-plan'])
        self.assertIn(('flow', 'next'), ap_commands(document_set('autopilot')))
        self.assertIn(('install-wrapper',), ap_commands(document_set('autopilot-setup')))


if __name__ == '__main__':
    unittest.main()

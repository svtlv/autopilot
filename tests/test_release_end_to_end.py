"""The release end to end (Story 14): the archive, the install, the fixed-model setup and a terminal
flow, all on the installed CLI and never on the checkout.

    build_release.build ──► archive of this OS ──► install script ──► <install>/autopilot (+ lib/)
                                                                            │
                          the installed launcher runs each command below ◄──┘
                            1. `--version`                   prints `autopilot <VERSION>`
                            2. `setup repo --models fixed`   writes the fixed models, no key
                            3. `flow start --watch --task`   a terminal flow to its pull request

Note: the checkout is read by this test process only (to read the state folder and to build the
archive). A child process gets `AUTOPILOT_DRIVER_DIR` of the install and no `PYTHONPATH`, so the
conductor and each supervisor run `lib/autopilot.py` of the install.

The environment of each child is `build_release.smoke_env(work)` (the temporary home and config
folders, the mirror fence, no watchdog, no wake, a passing network check) plus the variables of
`EndToEnd` (the fake runner, fake `gh`, fake model CLIs and the bare remote). Its state folder is the
state folder of the test, which this process reads. `AUTOPILOT_LAUNCH_METHOD=popen` starts the
conductor as a plain child. The watch is a real process with an open input pipe: the test is the
person and types each answer into the pipe. No test touches the real home, the real state folder or
a real tool. This file starts real processes and makes real repositories, so it is in INTEGRATION of
scripts/run_tests.py. Each test deletes only its own folder.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import autopilot_route  # noqa: E402
import temp_home  # noqa: E402
import build_release  # noqa: E402
from autopilot_driver import (  # noqa: E402
    common, flows, flowtext, ini, setupmodels, simpleexplain, termwatch)
import test_autopilot_setup_flow as setup_flow  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_simple_scenario as scenario  # noqa: E402
import test_install_scripts as installs  # noqa: E402

WINDOWS = os.name == 'nt'
WAIT_S = scenario.WAIT_S  # for one step of the flow
RUN_S = 120  # for one command of the installed CLI
DRAFT = 'Accept the plan draft?'
TRIAGE = termwatch.TRIAGE['question']
PR = 'https://github.com/o/r/pull/11'
# the variables that smoke_env sets to a folder below the work folder (and its fixed ones)
ISOLATED = ('HOME', 'USERPROFILE', 'CODEX_HOME', 'AGROUTER_CONFIG_DIR', 'RALPHEX_CONFIG_DIR',
            'AUTOPILOT_CONFIG', 'AUTOPILOT_MIRROR_FENCE', *build_release.SMOKE_FIXED)
# no path of the checkout or of a host may lead a child to another Python or another driver
PYTHON_VARS = ('PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONUSERBASE')
PLUGIN_NAMES = ('plugin', '.claude-plugin', '.codex-plugin', 'skills', 'tests')
DRIVER_LINE = re.compile(r'^- `"(.+?)" "(.+?)" answer`$', re.M)  # the driver command of a job file


class Watch:
    """A watch process, `autopilot flow start --watch` of the installed launcher, with an open input
    pipe. The test types into the pipe and reads what the process prints, as a person does."""

    def __init__(self, case, *argv):
        self.case, self.read, self.lines, self.code = case, 0, [], None
        self.proc = subprocess.Popen(
            [str(case.launcher), *argv], cwd=case.repo, env=case.child(), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        self.thread = threading.Thread(target=self.pump, daemon=True)
        self.thread.start()

    def pump(self):
        """The reader thread: each output line goes to the list, until the process closes it."""
        try:
            for line in self.proc.stdout:
                self.lines.append(line)
        except (OSError, ValueError):  # a closed pipe
            pass

    def text(self):
        return ''.join(list(self.lines))

    def sees(self, text):
        """Wait until the text is on the screen, below what the person read before."""
        end = time.monotonic() + WAIT_S
        while True:
            running = self.proc.poll() is None  # before the look: the last lines count
            at = self.text().find(text, self.read)
            if at >= 0:
                self.read = at + len(text)
                return
            if not running or time.monotonic() > end:
                self.case.fail(f'{text!r} is not on the screen (exit code {self.proc.poll()}):\n'
                               f'{self.text()}\n{self.case.output() if self.case.flow else ""}')
            time.sleep(0.05)

    def type(self, text):
        self.proc.stdin.write(text + '\n')
        self.proc.stdin.flush()

    def asks(self, question):
        """Wait until the screen shows this question of the flow; its record."""
        self.sees(f': {question}\n')
        return self.case.asked(question)[-1]

    def chooses(self, q, option):
        """Type the number of the option that starts with this text, and see that it counts."""
        n = next(n for n, o in enumerate(q['options'], 1) if o.startswith(option))
        self.type(str(n))
        self.sees(f"{q['qid']} is answered: {option}")

    def ended(self):
        """Wait for the end of the process; its exit code."""
        try:
            self.code = self.proc.wait(WAIT_S)
        except subprocess.TimeoutExpired:
            self.case.fail(f'the watch did not end:\n{self.text()}')
        self.thread.join(WAIT_S)
        return self.code

    def close(self):
        """End what a failed test left, and let the reader thread go."""
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(WAIT_S)
        for pipe in (self.proc.stdin, self.proc.stdout):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass
        self.thread.join(WAIT_S)


class InstalledCase(scenario.ScenarioCase):
    """The repository, bare remote and fake programs of ScenarioCase, a release built into the work
    folder and installed there. `child()` is the environment of the installed CLI."""

    def setUp(self):
        super().setUp()
        self.work = Path(self.tmp.name).resolve()
        self.lib = self.launcher = self.root = None
        (self.work / 'home').mkdir(exist_ok=True)
        (self.work / 'home' / '.gitconfig').write_text(temp_home.GIT_CONFIG, encoding='utf-8')
        # a `python3` of this test for the launcher: the same Python as this process, on each system
        if WINDOWS:
            self.python = Path(sys.executable).parent
        else:
            self.python = self.work / 'python'
            self.python.mkdir()
            (self.python / 'python3').write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n',
                                                 encoding='utf-8')
            (self.python / 'python3').chmod(0o755)
        self.release = self.work / 'release'
        build_release.build(self.release)
        self.version = build_release.read_version()
        self.tag = 'v' + self.version
        self.install()

    # --- the environment of a child -----------------------------------------------------------

    def child(self, **more):
        """The environment of a process of the installed CLI: the smoke isolation, the variables of
        EndToEnd, the state folder of this test and the `lib/` folder of the install."""
        smoke = build_release.smoke_env(self.work)
        env = dict(self.env)
        for name in ISOLATED:
            env[name] = smoke[name]
        for name in (*build_release.SMOKE_REMOVED, *PYTHON_VARS):
            env.pop(name, None)
        env['AUTOPILOT_STATE_DIR'] = str(self.state)
        env['PATH'] = os.pathsep.join([str(self.python), env['PATH']])
        if self.lib:
            env['AUTOPILOT_DRIVER_DIR'] = str(self.lib)
        env.update(more)
        return env

    def install(self):
        """Install the archive of this OS with the install script of this OS."""
        extra = {'AUTOPILOT_RELEASE_DIR': str(self.release), 'AUTOPILOT_VERSION': self.tag}
        if WINDOWS:
            if not installs.POWERSHELL:
                self.skipTest('install-windows.ps1 needs powershell')
            self.root = self.work / 'install'
            for name in ('tmp', 'local app data'):
                (self.work / name).mkdir(exist_ok=True)
            extra.update(AUTOPILOT_INSTALL_DIR=str(self.root), AUTOPILOT_NO_PATH_UPDATE='1',
                         LOCALAPPDATA=str(self.work / 'local app data'),
                         TMPDIR=str(self.work / 'tmp'), TEMP=str(self.work / 'tmp'),
                         TMP=str(self.work / 'tmp'))
            argv = [installs.POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass',
                    '-File', str(installs.INSTALL_PS1)]
            self.launcher = self.root / 'autopilot.cmd'
        else:
            if not shutil.which('sh'):
                self.skipTest('install.sh needs a POSIX shell')
            bin_dir, data_dir = self.work / 'install bin', self.work / 'install data'
            extra.update(AUTOPILOT_BIN_DIR=str(bin_dir), AUTOPILOT_DATA_DIR=str(data_dir))
            argv = ['sh', str(installs.INSTALL_SH)]
            self.root = data_dir / self.version
            self.launcher = bin_dir / 'autopilot'
        done = subprocess.run(argv, cwd=self.work, env=self.child(**extra), capture_output=True,
                              text=True, encoding='utf-8', timeout=installs.RUN_TIMEOUT_S)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.lib = self.root / 'lib'
        self.entry = self.lib / 'autopilot.py'

    # --- the installed CLI --------------------------------------------------------------------

    def ap(self, *args, cwd=None, env=None, ok=True):
        """The installed launcher (not the checkout): the last JSON line (ok), else (code, line).
        ScenarioCase calls this for the commands that read the flow."""
        done = subprocess.run([str(self.launcher), *args], cwd=cwd or self.repo,
                              env=env or self.child(), capture_output=True, text=True,
                              encoding='utf-8', timeout=RUN_S)
        lines = done.stdout.strip().splitlines()
        out = json.loads(lines[-1]) if lines else None
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
            return out
        return done.returncode, out

    def assert_no_worker(self):
        """Nobody but the driver worked on the done flow, seen through the installed CLI (the
        ScenarioCase check runs the checkout): `flow recover` has no item, and `flow next` ends
        with `FLOW done`."""
        self.assertEqual(self.flow_json(self.flow)['state'], 'done')
        self.assertEqual(self.ap('flow', 'recover', '--flow', self.flow, '--json')['items'], [])
        done = subprocess.run([str(self.launcher), 'flow', 'next', '--flow', self.flow,
                               '--timeout', '5'], cwd=self.repo, env=self.child(),
                              capture_output=True, text=True, encoding='utf-8', timeout=RUN_S)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-1], flowtext.FLOW_DONE)
        for mark in ('WORKER NEEDED', 'NO WORKER', 'QUIET WORKER', 'LOST'):
            self.assertNotIn(mark, done.stdout)


class TheInstall(InstalledCase):
    """The archive, the install and the environment of a child."""

    def test_the_installed_launcher_prints_the_version_of_the_release(self):
        done = subprocess.run([str(self.launcher), '--version'], cwd=self.work, env=self.child(),
                              capture_output=True, text=True, encoding='utf-8', timeout=RUN_S)
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr.strip()),
                         (0, f'autopilot {self.version}', ''))
        self.assertTrue(self.entry.is_file())
        self.assertEqual(self.entry.read_text(encoding='utf-8'),
                         (ROOT / 'cli' / 'autopilot.py').read_text(encoding='utf-8'))
        self.assertEqual((self.lib / 'autopilot_driver' / 'data' / 'VERSION')
                         .read_text(encoding='utf-8').strip(), self.version)

    def test_the_archive_and_the_install_hold_no_plugin_and_no_test(self):
        archive = self.release / build_release.archive_name(self.version, build_release.current_os())
        names = build_release.unpack(archive, self.work / 'unpacked')
        self.assertIn(build_release.LAUNCHER[build_release.current_os()], names)
        for name in names:
            with self.subTest(member=name):
                self.assertFalse(set(Path(name).parts) & set(PLUGIN_NAMES), name)
        found = sorted(path.relative_to(self.root).as_posix() for path in self.root.rglob('*')
                       if path.name in PLUGIN_NAMES)
        self.assertEqual(found, [])
        self.assertTrue((self.root / 'LICENSE').is_file())
        self.assertTrue((self.root / 'README.md').is_file())

    def test_a_child_has_no_path_of_the_checkout_and_no_python_path(self):
        env = self.child()
        for name in PYTHON_VARS:
            self.assertNotIn(name, env)
        self.assertEqual(Path(env['AUTOPILOT_DRIVER_DIR']), self.lib)
        for value in env.values():
            for folder in (ROOT / 'cli', ROOT / 'plugin'):
                self.assertNotIn(str(folder), value)
        for folder in env['PATH'].split(os.pathsep):
            if folder:
                self.assertFalse(Path(folder).resolve().is_relative_to(ROOT / 'plugin'), folder)
        for name in ('HOME', 'USERPROFILE', 'CODEX_HOME', 'AGROUTER_CONFIG_DIR',
                     'RALPHEX_CONFIG_DIR', 'AUTOPILOT_CONFIG', 'AUTOPILOT_STATE_DIR',
                     'AUTOPILOT_MIRROR_FENCE'):
            with self.subTest(name=name):
                self.assertTrue(Path(env[name]).resolve().is_relative_to(self.work), env[name])
        self.assertEqual({n: env[n] for n in ('AUTOPILOT_LAUNCH_METHOD', 'AUTOPILOT_WATCHDOG',
                                              'AUTOPILOT_WAKE', 'AUTOPILOT_NET_CHECK')},
                         {'AUTOPILOT_LAUNCH_METHOD': 'popen', 'AUTOPILOT_WATCHDOG': 'off',
                          'AUTOPILOT_WAKE': 'off', 'AUTOPILOT_NET_CHECK': 'on'})
        for name in ('ORCA_AGENT_SESSION_ID', 'ORCA_CLI_COMMAND', 'ORCA_TERMINAL_HANDLE',
                     'CLAUDE_CONFIG_DIR', 'AUTOPILOT_SESSION'):
            self.assertNotIn(name, env)


class TheSetup(InstalledCase):
    """`autopilot setup` with the fixed models, run by the installed CLI in its own repository."""

    def test_setup_with_fixed_models_writes_the_models_and_no_key(self):
        repo, tools = self.work / 'setup repo', self.work / 'setup tools'
        repo.mkdir()
        tools.mkdir()
        script = self.work / 'fake_tool.py'
        script.write_text(setup_flow.FAKE, encoding='utf-8')
        setup_flow.write_fake_tools(tools, script, ('ralphex.windows', 'gh', 'claude', 'codex'))
        path = os.pathsep.join([str(tools), autopilot_route.path_without_router(self.env['PATH'])])
        env = self.child(PATH=os.pathsep.join([str(self.python), path]),
                         AP_FIXTURES=str(setup_flow.FIXTURES),
                         AP_RALPHEX_VERSION=setup_flow.RALPHEX_VERSION)
        for name in ('AGROUTER_CLASSIFIER_API_KEY', 'AUTOPILOT_CLI'):
            env.pop(name, None)  # no key, and no fake runner of the flow tests
        (repo / 'README.md').write_text('readme\n', encoding='utf-8')
        for args in (('init', '-q'), ('add', '.'), ('commit', '-qm', 'init')):
            subprocess.run(['git', *args], cwd=repo, env=env, check=True, capture_output=True)
        done = subprocess.run(
            [str(self.launcher), 'setup', 'repo', '--json', '--executor', 'claude', '--models',
             'fixed'], cwd=repo, env=env, capture_output=True, text=True, encoding='utf-8',
            timeout=RUN_S)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        result = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual((result['ok'], result['models']), (True, 'fixed'))
        ralphex = setup_flow.active_keys(repo / '.ralphex/config')
        autopilot = setup_flow.active_keys(repo / '.autopilot/config')
        row = setupmodels.for_executor('claude')
        for key in setupmodels.PHASE_KEYS:  # the fixed table, not a routed ":" value
            self.assertEqual(ralphex[('', key)], row['phases'][key])
        self.assertEqual(autopilot[('decision', 'claude_model')], row['decision'])
        self.assertFalse((repo / '.agrouter').exists())
        for config in (ralphex, autopilot):  # no key of any kind in a written config
            self.assertEqual([key for _, key in config if ini.SECRET_KEY.search(key)], [])
        check = subprocess.run(
            [str(self.launcher), 'setup', 'check', '--json', '--executor', 'claude'], cwd=repo,
            env=env, capture_output=True, text=True, encoding='utf-8', timeout=RUN_S)
        self.assertEqual(check.returncode, 0, check.stderr + check.stdout)
        report = json.loads(check.stdout.strip().splitlines()[-1])
        self.assertEqual((report['models'], report['items']), ('fixed', []))
        self.assertNotIn('agrouter', [tool['name'] for tool in report['tools']])
        self.assertNotIn(str(ROOT / 'cli'), done.stdout + done.stderr + check.stdout)


class TheFlow(InstalledCase):
    """A terminal flow of the installed CLI, from its task to its pull request."""

    def watch(self, *argv):
        watch = Watch(self, *argv)
        self.addCleanup(watch.close)  # first: ScenarioCase ends the conductor after it
        return watch

    def find_flow(self):
        found = sorted((self.state / 'flows').glob('*/flow.json'))
        return found[0].parent.name if found else None

    def live_commands(self):
        """The command line of each live process of the flow (POSIX): the conductor and the
        supervisors."""
        commands = []
        for pid, token in self.owners():
            if pid and not common.owner_gone(pid, token):
                done = subprocess.run(['ps', '-o', 'command=', '-p', str(pid)],
                                      capture_output=True, text=True)
                line = done.stdout.strip()
                # a process that ended and that nobody waited for: `<defunct>` on macOS, and
                # `[python] <defunct>` on Linux
                if line and not line.endswith('<defunct>'):
                    commands.append((pid, line))
        return commands

    def assert_runs_the_install(self):
        """Each live process of the flow runs `lib/autopilot.py` of the install, not the checkout."""
        if WINDOWS:  # no `ps`: the model jobs and the state hold the same proof
            return
        commands = self.live_commands()
        self.assertIn(self.pid, [pid for pid, _ in commands], commands)
        for pid, line in commands:
            with self.subTest(pid=pid):
                self.assertIn(str(self.entry), line)
                self.assertNotIn(str(ROOT / 'cli'), line)
        self.assertTrue([line for _, line in commands if '_supervise' in line], commands)

    def assert_nothing_names_the_checkout(self):
        """No record, log or job file of the flow names the checkout, and each driver command that
        a decision model got names `lib/autopilot.py` of the install."""
        forms = {str(ROOT / 'cli'), str(ROOT / 'plugin'),
                 json.dumps(str(ROOT / 'cli'))[1:-1], json.dumps(str(ROOT / 'plugin'))[1:-1]}
        for path in sorted(self.state.rglob('*')) + [self.runs_file, self.model_calls]:
            if path.is_file():
                text = path.read_text(encoding='utf-8', errors='replace')
                for form in forms:
                    with self.subTest(file=path.name):
                        self.assertNotIn(form, text)
        scripts = {Path(script) for call in scenario.lines(self.model_calls)
                   for _, script in DRIVER_LINE.findall(call['job'])}
        self.assertEqual({path.resolve() for path in scripts}, {self.entry.resolve()})

    def test_a_task_goes_to_its_pull_request_on_the_installed_driver(self):
        watch = self.watch('flow', 'start', '--watch', '--task', scenario.TASK)
        self.flow = self.wait_for(self.find_flow, 'the flow')
        watch.chooses(watch.asks(TRIAGE), 'One story')
        watch.sees('The flow starts as one story.')
        self.pid = self.wait_for(lambda: self.record().get('pid'), 'the conductor')
        draft = watch.asks(DRAFT)
        # an answer that comes before the driver checked the outcome of its model is lost: see
        # docs/backlog/20261211-autopilot-answer-before-asked-check.md
        self.wait_for(lambda: self.decisions() and self.decisions()[-1][1:3] == ('settled', 'asked'),
                      'the outcome')
        self.assert_runs_the_install()  # the plan session of the runner waits for the draft
        watch.chooses(draft, 'accept')
        watch.chooses(watch.asks(simpleexplain.QUESTION), scenario.WORKTREE)
        self.assertEqual(watch.ended(), 0, watch.text())
        watch.sees(f'# Autopilot report: {scenario.TASK}\n')
        watch.sees('**Result:** done · ')
        watch.sees(f'Goal: {scenario.TASK}\n')
        watch.sees(f'Pull request:\nOpened pull request {PR}')
        self.assertTrue(self.flow_json(self.flow)['reported'])
        self.assert_published('worktree')  # the request, the branch, the run and no worker
        [plan], [run] = self.runs()
        self.assertEqual(Path(plan['cwd']).resolve(), self.repo.resolve())
        self.assertTrue(Path(run['cwd']).is_dir())
        self.assertEqual([(q['question'], q['answer']['by']) for q in
                          flows.flow_questions(self.flow)],
                         [(text, 'user') for text in (TRIAGE, DRAFT, simpleexplain.QUESTION)])
        self.assert_nothing_names_the_checkout()


if __name__ == '__main__':
    unittest.main()

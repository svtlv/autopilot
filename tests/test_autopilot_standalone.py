"""The CLI runs on its own (Story 7): a copy of `cli/` alone, with no `plugin/` and no sibling file.

The test copies only `cli/` into a new folder from `tempfile.mkdtemp` and runs each command from
that copy. A child process gets `PYTHONPATH` and `AUTOPILOT_DRIVER_DIR` of the copy and no other
`cli/` folder, so a read of a file of `plugin/` (or of the repository) fails the test. What it runs:

    the launcher       `autopilot --version` (the `.cmd` file on Windows) and `doctor --json`
    a run              `flow start`, then `run --plan` with the fake runner (`AUTOPILOT_CLI`)
    a decision job     the fake `claude` reads the job file that its prompt names: the job holds
                       the text of `data/decision-model.md` of the copy
    the wrapper, the   one child script (`python -I`) that imports `autopilot_driver` from the copy
    watchdog job and   only: `write_wrapper` equals the data files, the job record of the watchdog
    the conductor      (a fake job manager) names the Python and the `autopilot.py` of the copy, and
                       a real detached conductor has that `autopilot.py` in its command line

The checks of the child script run in a child process, never here: the repository `autopilot_driver`
is already imported in this process, and a second import of the copy under the same name would
clash. Each child has its own state folder, its own temporary home and the fences of "Autopilot
Test Isolation" of AGENTS.md. This file starts real processes, so it is in INTEGRATION of
scripts/run_tests.py. The test deletes only its own folder.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the fences of every autopilot test: set first)
import autopilot_ready  # noqa: E402
import temp_home  # noqa: E402
from test_autopilot import FAKE, python_tool  # noqa: E402  (a module import: no test runs twice)

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == 'nt'
WAIT_S = 90  # for one step: a busy machine needs time for its processes
GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
          'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
# the variables of the chat of a host: a child never sees one
HOST_VARS = ('CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID', 'TMUX', 'TMUX_PANE', 'WEZTERM_PANE',
             'KITTY_WINDOW_ID', 'KITTY_LISTEN_ON', 'ITERM_SESSION_ID', 'AUTOPILOT_WATCH_GAP_S',
             'PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP', 'PYTHONUSERBASE', 'FAKE_FATAL')
# the fake decision model (`claude`): it copies the job file that its prompt names to FAKE_JOB_COPY
# and writes a result file into the folder of its --add-dir
FAKE_MODEL = '''\
import json, os, re, sys
from pathlib import Path
if '--version' in sys.argv:
    print('cli 0.169.0')
    sys.exit(0)
if 'auth' in sys.argv:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)
prompt = next(a for a in sys.argv[1:] if 'decision job file' in a)
job = Path(re.search(r'decision job file (.+?) and do exactly', prompt).group(1))
Path(os.environ['FAKE_JOB_COPY']).write_text(job.read_text(encoding='utf-8'), encoding='utf-8')
result = Path(sys.argv[sys.argv.index('--add-dir') + 1]) / 'result.json'
result.write_text(json.dumps({'outcome': 'gave-up', 'summary': 'the standalone test'}),
                  encoding='utf-8')
'''
# the child script of the checks that patch the driver: it imports the copy only (`python -I`).
# argv: part, the copy, the state root of the watchdog, the flow of the conductor. It prints one
# JSON line.
CHILD = textwrap.dedent('''\
    import sys
    sys.path.insert(0, {copy!r})
    import argparse, contextlib, io, json, os, shutil, subprocess, tempfile, types
    from pathlib import Path
    from unittest import mock
    import autopilot_driver
    from autopilot_driver import common, conductlaunch, jobs, resources, templates, watchdogjob

    COPY = Path({copy!r}).resolve()
    assert Path(autopilot_driver.__file__).resolve().is_relative_to(COPY), autopilot_driver.__file__
    assert Path(common.SCRIPT).resolve() == COPY / 'autopilot.py', common.SCRIPT
    part = sys.argv[1]
    out = {{'part': part, 'package': str(Path(autopilot_driver.__file__).resolve())}}


    def wrapper():
        """write_wrapper (both systems) into a new folder of this child."""
        work = Path(tempfile.mkdtemp(prefix='ap-standalone-wrapper-')).resolve()
        start = os.getcwd()
        os.chdir(work)
        try:
            for windows in (False, True):
                args = argparse.Namespace(docs=[], doc_dirs=[], force=True, windows=windows)
                # write_wrapper reads common.WINDOWS too: fix it, so the .sh file also comes on Windows
                with contextlib.redirect_stdout(io.StringIO()), \\
                        mock.patch.object(common, 'WINDOWS', windows):
                    templates.write_wrapper(args)
            files = {{path.name: path.read_bytes().decode('utf-8')
                     for path in (work / '.ralphex/scripts').iterdir()}}
        finally:
            os.chdir(start)
        asset = {{name: resources.asset(name).read_bytes().decode('utf-8').replace('\\r\\n', '\\n')
                 for name in ('codex-agrouter.sh', 'codex-agrouter.py', 'codex-agrouter.cmd')}}
        asset['codex-agrouter.sh'] = (asset['codex-agrouter.sh']
                                      .replace('(\\n__DOCS__\\n)', '()')
                                      .replace('(\\n__DOC_DIRS__\\n)', '()'))
        asset['codex-agrouter.cmd'] = asset['codex-agrouter.cmd'].replace('\\n', '\\r\\n')
        out['equal'] = {{name: files.get(name) == text for name, text in asset.items()}}
        out['files'] = sorted(files)
        out['data'] = str(resources.DATA)
        shutil.rmtree(work, True)


    def watchdog():
        """ensure() with a fake job manager: the job record that it writes."""
        root = Path(sys.argv[3])
        calls = []

        def manager(argv, **kwargs):
            calls.append(argv[0])
            word = argv[2] if argv[1] == '--user' else argv[1]
            if word in ('bootstrap', 'start', 'kickstart', 'load', 'enable'):
                common.write_json(watchdogjob.run_lock(root), {{
                    'pid': os.getpid(), 'proc': common.own_token(), 'started': 1.0}})
            return (113 if word == 'print' else 0), ''

        def no_process(*args, **kwargs):
            raise AssertionError('a real process start')

        with mock.patch.object(watchdogjob, 'auto_start_allowed', return_value=True), \\
                mock.patch.object(common, 'run_quiet', manager), \\
                mock.patch.object(jobs, 'system', return_value='darwin'), \\
                mock.patch.object(jobs, 'user_domain', return_value='gui/501'), \\
                mock.patch.object(jobs, 'subprocess', types.SimpleNamespace(
                    Popen=no_process, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT)):
            out['method'] = watchdogjob.ensure(root)
        out['job'] = watchdogjob.read_job(root)
        out['own'] = watchdogjob.own_job()
        out['calls'] = len(calls)
        out['version'] = watchdogjob.cli_version()
        out['home'] = os.environ['HOME']


    def conductor():
        """conductlaunch.start with a real detached process: keep its handle, read its command line,
        end it and wait for it."""
        flow = sys.argv[3]
        kept = []
        real = conductlaunch.jobs.launch_job

        def keep(argv, *args, **kwargs):
            job = real(argv, *args, **kwargs)
            kept.append((argv, job.proc))
            return job

        with mock.patch.object(conductlaunch.jobs, 'launch_job', keep):
            started = conductlaunch.start(flow, 'user')
        [(argv, proc)] = kept
        line = None
        if os.name != 'nt' and proc is not None:
            done = subprocess.run(['ps', '-o', 'command=', '-p', str(proc.pid)],
                                  capture_output=True, text=True)
            line = done.stdout.strip() or None
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=60)
        out.update(argv=argv, command_line=line, method=started['method'],
                   script=str(common.SCRIPT))


    {{'wrapper': wrapper, 'watchdog': watchdog, 'conductor': conductor}}[part]()
    print(json.dumps(out))
    ''')


def copy_cli(destination):
    """Copy only `cli/` of the repository into `destination/cli`; the path of that folder. No
    `__pycache__`, no `plugin/`, no sibling file."""
    target = Path(destination) / 'cli'
    shutil.copytree(ROOT / 'cli', target, symlinks=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    return target


class StandaloneCase(unittest.TestCase):
    """A copy of `cli/`, a repository, a state folder and a home folder: all new, all removed at
    the end of the test. Each child process runs the copy only, with the fences."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix='ap-standalone-')).resolve()
        self.addCleanup(shutil.rmtree, self.base, True)
        self.copy_root = self.base / 'copy'
        self.copy_root.mkdir()
        self.cli = copy_cli(self.copy_root)
        self.driver = self.cli / 'autopilot.py'  # the COPY_DRIVER of this test
        self.launcher = self.cli / ('autopilot.cmd' if WINDOWS else 'autopilot')
        self.state = self.base / 'state'
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        self.sessions = []
        self.addCleanup(self.stop_sessions)
        self.env = self.child_env()
        self.git('init', '-q')
        autopilot_ready.configs(self.repo)
        (self.repo / 'README.md').write_text('readme\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'init')

    # --- the child process --------------------------------------------------------------------

    def child_env(self):
        """The environment of each child, built from os.environ after the import of the fence:
        its own state, home and mirror folders, the fences, the fake programs and the copy only."""
        base = self.base
        env = dict(os.environ)
        for name in [n for n in env if n.startswith('ORCA_')] + list(HOST_VARS):
            env.pop(name, None)
        home = base / 'home'
        home.mkdir()
        (home / '.gitconfig').write_text(temp_home.GIT_CONFIG, encoding='utf-8')
        for name in ('HOME', 'USERPROFILE', temp_home.MARK):
            env[name] = str(home)
        for name, parts in temp_home.CONFIG_PATHS.items():
            env[name] = str(Path(home, *parts))
        for name in temp_home.REMOVED:
            env.pop(name, None)
        fence = base / 'mirror-fence'
        fence.mkdir()
        fake = base / ('fake-cli.py' if WINDOWS else 'fake-cli')
        fake.write_text(f'#!{sys.executable}\n' + FAKE, encoding='utf-8')
        fake.chmod(0o755)
        tools = base / 'tools'
        tools.mkdir()
        for name in ('claude', 'codex'):
            python_tool(tools / name, FAKE_MODEL)
        # a `python3` for the shell launcher; Windows finds the Python of this test by its folder
        python = base / 'python'
        python.mkdir()
        if WINDOWS:
            python_folder = str(Path(sys.executable).parent)
        else:
            (python / 'python3').write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n',
                                            encoding='utf-8')
            (python / 'python3').chmod(0o755)
            python_folder = str(python)
        path = os.pathsep.join([str(tools), python_folder, autopilot_fence.path_without(
            'agrouter', autopilot_ready.tool_path(os.environ['PATH']))])
        env.update(GIT_ID)
        env.update(
            PATH=path, PYTHONUTF8='1', PYTHONPATH=str(self.cli),
            AUTOPILOT_DRIVER_DIR=str(self.cli), AUTOPILOT_STATE_DIR=str(self.state),
            AUTOPILOT_CLI=str(fake), AUTOPILOT_LAUNCH_METHOD='popen', AUTOPILOT_WATCHDOG='off',
            AUTOPILOT_MIRROR_FENCE=str(fence), AUTOPILOT_NET_CHECK='on', AUTOPILOT_WAKE='off',
            AUTOPILOT_END_STAGES='off', AUTOPILOT_DESIGN='1', AUTOPILOT_NO_ROUTER='1',
            AUTOPILOT_BACKOFF='0', AUTOPILOT_SLEEP_GUARD='off', AUTOPILOT_LIMIT_MIN='1',
            AUTOPILOT_CODEX_LOGIN_OK='1', FAKE_COUNTER=str(base / 'counter'),
            FAKE_JOB_COPY=str(base / 'job-copy.md'), **autopilot_ready.NO_SANDBOX_CHECK)
        return env

    def run_child(self, argv, cwd=None, timeout=WAIT_S):
        return subprocess.run(argv, cwd=cwd or self.repo, env=self.env, capture_output=True,
                              text=True, encoding='utf-8', timeout=timeout)

    def ap(self, *args, ok=True, **env):
        """The last JSON line of a command of the copy (`COPY_DRIVER`): a dict, or (code, dict)."""
        saved = self.env
        self.env = dict(saved, **env)
        try:
            done = self.run_child([sys.executable, str(self.driver), *args])
        finally:
            self.env = saved
        lines = done.stdout.strip().splitlines()
        out = json.loads(lines[-1]) if lines else None
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
            return out
        return done.returncode, out

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def stop_sessions(self):
        """End each session that this test started and that still lives: through the driver."""
        for sid in self.sessions:
            try:
                self.run_child([sys.executable, str(self.driver), 'stop', sid], timeout=60)
            except (OSError, subprocess.SubprocessError):
                pass

    def until(self, sid, status):
        """Wait until the session is in `status`; its last `wait` report."""
        end, since, report = time.monotonic() + WAIT_S, 0, None
        while time.monotonic() < end:
            report = self.ap('wait', sid, '--timeout', '20', '--since', str(since))
            if report['status'] == status:
                return report
            since = report['seq']
        self.fail(f'{sid} never reached {status}: {report}')

    def flow_start(self, triaged=True):
        """A flow made with `flow start --task`: with no kind, so no conductor starts. A triaged flow
        gets its kind written by `autopilot_ready.record_kind` (no `flow kind`, no conductor); a
        flow that waits for triage refuses a run and a decision."""
        flow = self.ap('flow', 'start', '--task', 'check the standalone CLI')['flow']
        if triaged:
            autopilot_ready.record_kind(self.state, flow)
        return flow

    def script(self, name, part, *extra):
        """Run the child script `part` (`python -I`); its JSON line. The script lies in its own
        folder, beside no file of the copy."""
        folder = self.base / 'scripts'
        folder.mkdir(exist_ok=True)
        path = folder / f'{name}.py'
        path.write_text(CHILD.format(copy=str(self.cli)), encoding='utf-8')
        done = self.run_child([sys.executable, '-I', str(path), part, str(self.cli), *extra])
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        out = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(out['part'], part)
        self.assertTrue(Path(out['package']).is_relative_to(self.cli), out['package'])
        return out


class TheCopy(StandaloneCase):
    """The copy holds only `cli/`, and its launcher and `doctor` work from it."""

    def test_the_copy_holds_cli_only(self):
        self.assertEqual([p.name for p in self.copy_root.iterdir()], ['cli'])
        self.assertFalse(any(p.name == 'plugin' for p in self.base.rglob('plugin')))
        self.assertTrue((self.cli / 'autopilot_driver/data/VERSION').is_file())
        self.assertFalse(list(self.cli.rglob('__pycache__')))

    def test_the_child_sees_the_copy_and_no_other_cli_folder(self):
        for name in ('PYTHONPATH', 'AUTOPILOT_DRIVER_DIR'):
            self.assertEqual(self.env[name], str(self.cli))
        everything = ' '.join(self.env.values())
        self.assertNotIn(str(ROOT / 'cli'), everything)
        for name in ('HOME', 'USERPROFILE', 'AGROUTER_CONFIG_DIR', 'RALPHEX_CONFIG_DIR',
                     'AUTOPILOT_CONFIG', 'CODEX_HOME', 'AUTOPILOT_STATE_DIR',
                     'AUTOPILOT_MIRROR_FENCE'):
            with self.subTest(name=name):
                self.assertTrue(Path(self.env[name]).is_relative_to(self.base), self.env[name])
        for name in ('CLAUDE_CONFIG_DIR', 'AUTOPILOT_SESSION', 'ORCA_AGENT_SESSION_ID',
                     'ORCA_CLI_COMMAND', 'ORCA_TERMINAL_HANDLE'):
            self.assertNotIn(name, self.env)
        self.assertEqual({n: self.env[n] for n in ('AUTOPILOT_LAUNCH_METHOD', 'AUTOPILOT_WATCHDOG',
                                                   'AUTOPILOT_NET_CHECK', 'AUTOPILOT_WAKE',
                                                   'AUTOPILOT_END_STAGES', 'AUTOPILOT_DESIGN')},
                         {'AUTOPILOT_LAUNCH_METHOD': 'popen', 'AUTOPILOT_WATCHDOG': 'off',
                          'AUTOPILOT_NET_CHECK': 'on', 'AUTOPILOT_WAKE': 'off',
                          'AUTOPILOT_END_STAGES': 'off', 'AUTOPILOT_DESIGN': '1'})

    def test_the_launcher_prints_the_version(self):
        version = (self.cli / 'autopilot_driver/data/VERSION').read_text(encoding='utf-8').strip()
        done = self.run_child([str(self.launcher), '--version'], cwd=self.base)
        self.assertEqual((done.returncode, done.stdout, done.stderr),
                         (0, f'autopilot {version}\n', ''))

    def test_doctor_runs_from_the_copy(self):
        report = self.ap('doctor', '--json')
        self.assertEqual(report['repo'], str(self.repo))
        self.assertTrue(report['python'].startswith(f'{sys.version_info[0]}.{sys.version_info[1]}'))
        for key in ('host', 'os', 'cli', 'tools'):
            self.assertIn(key, report)
        self.assertIn('git', report['tools'])


class TheRun(StandaloneCase):
    """A flow and a run with the fake runner, and a decision job, from the copy."""

    def test_a_run_of_the_flow_ends(self):
        flow = self.flow_start()
        (self.repo / 'p.md').write_text('### Task 1: a\n- [ ] a\n', encoding='utf-8')
        started = self.ap('run', '--plan', 'p.md', '--flow', flow, FAKE_MODE='env')
        self.sessions.append(started['session'])
        report = self.until(started['session'], 'done')
        self.assertIn('HOSTVARS=', Path(report['log']).read_text(encoding='utf-8'))
        listed = self.ap('flow', 'status', '--flow', flow)
        self.assertEqual(listed['flow'], flow)

    def test_a_decision_job_holds_the_decision_model_of_the_copy(self):
        flow = self.flow_start()
        # a line in the data of the copy only: the job must hold it, so the job text comes from
        # the copy and not from the repository
        mark = 'A line of the standalone copy, in no other file.'
        model = self.cli / 'autopilot_driver/data/decision-model.md'
        model.write_text(model.read_text(encoding='utf-8').rstrip() + f'\n\n{mark}\n',
                         encoding='utf-8')
        config = Path(self.env['AUTOPILOT_CONFIG'])  # of the copy: a retry starts at once
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('[limits]\ndecision_retry_delay = 0s\n', encoding='utf-8')
        event = self.base / 'event.txt'
        event.write_text('the epic has a problem\n', encoding='utf-8')
        epic = self.repo / 'docs/designs/20261216-standalone.md'
        epic.parent.mkdir(parents=True)
        epic.write_text('# Epic\n', encoding='utf-8')
        started = self.ap('decide', 'start', '--flow', flow, '--event', 'design-format',
                          '--text-file', str(event), '--file', 'docs/designs/20261216-standalone.md')
        self.sessions.append(started['session'])
        settled = self.ap('decide', 'wait', started['decision'], '--timeout', '60')
        self.assertEqual(settled['state'], 'settled', settled)
        self.assertEqual(settled['outcome'], 'gave-up', settled)
        self.assertEqual(settled['starts'][0]['problem'], 'gave-up')  # the model wrote this result
        job = (self.base / 'job-copy.md').read_text(encoding='utf-8')
        self.assertIn(model.read_text(encoding='utf-8').rstrip(), job)
        self.assertIn(mark, job)
        design = (self.cli / 'autopilot_driver/data/design-format.md').read_text(encoding='utf-8')
        self.assertIn(design.rstrip(), job)
        self.assertIn('## The Decision Model', job)
        self.assertIn('## The Design Format', job)


class TheChildScript(StandaloneCase):
    """The checks that patch the driver: a child script of its own, never this process."""

    def test_write_wrapper_equals_the_data_files_of_the_copy(self):
        out = self.script('wrapper', 'wrapper')
        self.assertEqual(out['equal'], {'codex-agrouter.sh': True, 'codex-agrouter.py': True,
                                        'codex-agrouter.cmd': True})
        self.assertEqual(out['files'],
                         ['codex-agrouter.cmd', 'codex-agrouter.py', 'codex-agrouter.sh'])
        self.assertEqual(Path(out['data']), self.cli / 'autopilot_driver/data')

    def test_the_watchdog_job_names_the_python_and_the_driver_of_the_copy(self):
        root = self.base / 'watchdog-state'
        out = self.script('watchdog', 'watchdog', str(root))
        version = (self.cli / 'autopilot_driver/data/VERSION').read_text(encoding='utf-8').strip()
        self.assertGreater(out['calls'], 0)  # the fake job manager did the work
        self.assertEqual(out['version'], version)
        for job in (out['job'], out['own']):
            self.assertEqual(job['driver'], str(self.driver))
            self.assertEqual((job['version'], job['cli']), ('2.2.1', version))
            if WINDOWS:  # pythonw.exe stands for python.exe
                self.assertEqual(Path(job['python']).stem.lower().rstrip('w'),
                                 Path(sys.executable).stem.lower().rstrip('w'))
            else:
                self.assertEqual(os.path.realpath(job['python']), os.path.realpath(sys.executable))
        self.assertTrue(Path(out['home']).is_relative_to(self.base))

    def test_the_detached_conductor_runs_the_driver_of_the_copy(self):
        flow = self.flow_start(triaged=False)
        out = self.script('conductor', 'conductor', flow)
        self.assertEqual(out['script'], str(self.driver))
        self.assertEqual(out['method'], 'popen')
        self.assertEqual(out['argv'][:2], [sys.executable, str(self.driver)])
        self.assertEqual(out['argv'][2:4], ['flow', 'conduct'])
        if out['command_line']:  # POSIX: the command line of the live process
            self.assertIn(str(self.driver), out['command_line'])
            self.assertNotIn(str(ROOT / 'cli'), out['command_line'])


if __name__ == '__main__':
    unittest.main()

"""The launchers of the CLI and the two constants for its entry file (Story 7).

`cli/autopilot` (POSIX shell) and `cli/autopilot.cmd` (Windows) find a Python 3.9+ and run the
entry file by its real path. `common.SCRIPT` is that Python entry file (`cli/autopilot.py`):
a process starts it with `sys.executable`. `common.LAUNCHER` is the launcher: only a text for the
user and a hook name it. These tests check the files, the two layouts of `LAUNCHER`, the real
launcher in a copy of `cli/`, and a scan of `cli/` that lists each use of the two constants.

Every folder comes from `tempfile.mkdtemp`. A child process runs with a PATH of its own, so it
finds no Python of the user, and with the temporary home of `tests/autopilot_fence.py`.
No test here writes the state folder of a user, a flow file or another worktree.
"""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import common, conductlaunch, decidejob, hooks, resources, watchdogjob  # noqa: E402

CLI = ROOT / 'cli'
PACKAGE = CLI / 'autopilot_driver'
POSIX_ONLY = unittest.skipIf(common.WINDOWS, 'the shell launcher runs on POSIX only')
WINDOWS_ONLY = unittest.skipUnless(common.WINDOWS, 'the .cmd launcher runs on Windows only')

# --- the scan of the two constants ----------------------------------------------------------------

# Each use of SCRIPT in `cli/`, by module and function, with its reason. A new use needs a new row.
# Each use starts a process with the Python of this process, or only holds the path.
SCRIPT_USES = {
    ('busshim', 'write'): 'the shim of the team chat, also of a side task, starts the entry file',
    ('cleanwatch', 'clean_child'): 'the child `AP flow cleanup` of the watchdog for a later merge',
    ('common', '<module>'): 'feeds LAUNCHER; it starts no process',
    ('conductentry', 'cmd_flow_conduct'): 'the conductor starts its own child conductor',
    ('conductlaunch', 'argv'): 'the command of the detached conductor',
    ('decidejob', 'command_line'): 'the command line that a decision job names',
    ('docsconfig', 'regenerate_wrapper'): 'the wrapper rewrite runs `set-docs` again',
    ('endpass', 'clean_up'): 'the child `AP flow cleanup --no-host` before the last end of the flow',
    ('endpass', 'stop_on_answer'): 'the child `AP flow stop` after a stop answer of the user',
    ('endpass', 'settle_stopped'): 'the child `AP flow status` after that stop, with no lock held',
    ('endpass', 'end_report'): 'the child `_report_end` of a report model, when the flow ends',
    ('endpass', 'stop_session'): 'the child `AP stop` of a session, when the flow ends',
    ('jobs', 'reexec_supervisor'): 'the detached supervisor of a session',
    ('probe', 'start_dummy'): 'the beat command of a probe',
    ('qnudge', 'launch'): 'the detached nudge of a question',
    ('qnudge', 'launch_timer'): 'the detached nudge of a timer',
    ('reportline', 'end_stop'): 'the child `AP flow status` of the watchdog that ends a stop with no chat',
    ('sessions', 'write_shims'): 'the shims of a run start the entry file with this Python',
    ('sessionlaunch', 'start_job'): 'the detached supervisor of a session',
    ('watchdog', 'child'): 'one child command of the watchdog',
    ('watchdogjob', 'own_job'): 'the job record names the Python and the entry file',
    ('watchdogjob', 'session_start'): 'the detached `watchdog ensure`',
    ('updates', '<module>'): 'the path that names the install way of the CLI; it starts no process',
}
# LAUNCHER only in text for the user and in hooks: never in an argument list or a subprocess call.
LAUNCHER_USES = {
    ('hooks', '<module>'): 'AP: the command that each hook line names',
}
SHELL_PROGRAMS = {'sh', 'bash', 'zsh', 'cmd', 'cmd.exe', '/bin/sh', '/bin/bash', 'powershell',
                  'powershell.exe', 'pwsh'}
SPAWN_CALLS = {'Popen', 'run', 'call', 'check_call', 'check_output', 'system', 'startfile',
               'run_quiet', 'run_child', 'launch_job', 'detach', 'spawnv', 'execv'}


def walk(node, parents=()):
    """Each node of a tree with the tuple of its parents (the root first)."""
    yield node, parents
    for child in ast.iter_child_nodes(node):
        yield from walk(child, parents + (node,))


def bound_names(tree, name):
    """`name`, and each other name that `from ... import name as other` binds."""
    found = {name}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            found.update(alias.asname for alias in node.names if alias.name == name and alias.asname)
    return found


def uses_of(tree, name):
    """(the node, its parents) of each use of the constant `name`. A use is a read of the name, of
    an attribute with the name (`common.SCRIPT`), or a string `'SCRIPT'` (for `getattr`). A part
    of an f-string is a node of the tree, so it counts too."""
    names = bound_names(tree, name)
    for node, parents in walk(tree):
        if isinstance(node, ast.Name) and node.id in names and isinstance(node.ctx, ast.Load):
            yield node, parents
        elif isinstance(node, ast.Attribute) and node.attr == name and isinstance(node.ctx, ast.Load):
            yield node, parents
        elif isinstance(node, ast.Constant) and node.value == name:
            yield node, parents


def function_of(parents):
    """(the name with its classes, the innermost function node) around a node; `<module>` and None
    for a node outside each function."""
    scopes = [p for p in parents if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    functions = [p for p in scopes if not isinstance(p, ast.ClassDef)]
    if not functions:
        return '<module>', None
    return functions[-1].name, functions[-1]


def is_python(node):
    """`sys.executable`, `str(sys.executable)` or a call of `console_python()`."""
    if isinstance(node, ast.Call):
        func = node.func
        if getattr(func, 'id', getattr(func, 'attr', None)) == 'console_python':
            return True
        return getattr(func, 'id', None) == 'str' and bool(node.args) and is_python(node.args[0])
    return (isinstance(node, ast.Attribute) and node.attr == 'executable'
            and isinstance(node.value, ast.Name) and node.value.id == 'sys')


def call_name(call):
    return getattr(call.func, 'id', getattr(call.func, 'attr', None))


def head_problem(parents):
    """The reason when the nearest list, tuple or f-string around a use does not start with the
    Python of this process; None when it does, or when the use sits in none of them."""
    for parent in reversed(parents):
        if isinstance(parent, (ast.List, ast.Tuple)):
            return None if parent.elts and is_python(parent.elts[0]) else \
                'its list or tuple does not start with sys.executable or console_python()'
        if isinstance(parent, ast.JoinedStr):
            shown = [v.value for v in parent.values if isinstance(v, ast.FormattedValue)]
            return None if shown and is_python(shown[0]) else \
                'its f-string does not start with sys.executable or console_python()'
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            break
    return None


def scan(module, source, script_uses=None, launcher_uses=None):
    """(the set of (constant, function) pairs that the source uses, the problems) of one module."""
    script_uses = SCRIPT_USES if script_uses is None else script_uses
    launcher_uses = LAUNCHER_USES if launcher_uses is None else launcher_uses
    tree, found, problems = ast.parse(source), set(), []
    for name, allowed in (('SCRIPT', script_uses), ('LAUNCHER', launcher_uses)):
        for node, parents in uses_of(tree, name):
            qual, function = function_of(parents)
            found.add((name, module, qual))
            where = f'{module}:{node.lineno} ({qual})'
            if (module, qual) not in allowed:
                problems.append(f'{where}: a new use of {name}: add it to the list with its reason')
            if name == 'SCRIPT':
                if function is not None and not any(
                        is_python(n) for n in ast.walk(function)):
                    problems.append(f'{where}: SCRIPT without sys.executable or console_python()')
                reason = head_problem(parents)
                if reason:
                    problems.append(f'{where}: {reason}')
                if function is not None:
                    problems += shell_problems(where, function, 'SCRIPT')
            else:
                problems += launcher_problems(where, parents)
    return found, problems


def shell_problems(where, function, name):
    """A start with a shell: `shell=True`, or a shell program as a string, in the same function."""
    out = []
    for node in ast.walk(function):
        if isinstance(node, ast.keyword) and node.arg == 'shell' \
                and isinstance(node.value, ast.Constant) and node.value.value:
            out.append(f'{where}: {name} with shell=True')
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value in SHELL_PROGRAMS:
            out.append(f'{where}: {name} next to the shell program {node.value!r}')
    return out


def launcher_problems(where, parents):
    """LAUNCHER never sits in an argument list, a tuple or a call that starts a process."""
    out = []
    for parent in parents:
        if isinstance(parent, (ast.List, ast.Tuple, ast.Set)):
            out.append(f'{where}: LAUNCHER in a list or tuple (an argument list?)')
        if isinstance(parent, ast.Call) and call_name(parent) in SPAWN_CALLS:
            out.append(f'{where}: LAUNCHER in a call of {call_name(parent)}')
    return out


def cli_sources():
    """(the module name, the source) of each Python file of `cli/` (no data file holds code)."""
    files = sorted(path for path in PACKAGE.rglob('*.py') if 'data' not in path.relative_to(PACKAGE).parts) \
        + [CLI / 'autopilot.py']
    return [(path.stem, path.read_text(encoding='utf-8')) for path in files]


class EntryFileGuard(unittest.TestCase):
    """Each use of `SCRIPT` and of `LAUNCHER` in `cli/` is on a list, with its reason."""

    def test_each_use_is_on_the_list_and_starts_python(self):
        found, problems = set(), []
        for module, source in cli_sources():
            used, bad = scan(module, source)
            found |= used
            problems += bad
        self.assertEqual(problems, [])
        listed = {('SCRIPT', *key) for key in SCRIPT_USES} | {('LAUNCHER', *key) for key in LAUNCHER_USES}
        self.assertEqual(found, listed, 'each row of the lists is used, and each use has a row')

    def test_each_row_has_a_reason(self):
        for rows in (SCRIPT_USES, LAUNCHER_USES):
            for key, reason in rows.items():
                self.assertTrue(reason.strip(), key)

    # the scan itself: it sees an alias, an f-string and a string, and it refuses each bad start

    def problems(self, source, **lists):
        return scan('x', source, lists.get('script', {('x', 'f'): 'test'}),
                    lists.get('launcher', {('x', '<module>'): 'test'}))[1]

    def test_the_scan_accepts_a_start_with_python(self):
        for source in ("def f():\n    return [sys.executable, str(common.SCRIPT), 'a']",
                       "def f():\n    return [console_python(), str(SCRIPT)]",
                       "def f():\n    return f'\"{sys.executable}\" \"{common.SCRIPT}\" run'",
                       "def f():\n    py, me = sys.executable, str(common.SCRIPT)"):
            with self.subTest(source=source):
                self.assertEqual(self.problems(source), [])

    def test_the_scan_sees_an_alias_an_attribute_and_a_string(self):
        for source in ("from .common import SCRIPT as ME\ndef g():\n    return [sys.executable, str(ME)]",
                       "def g():\n    return [sys.executable, str(c.SCRIPT)]",
                       "def g():\n    return [sys.executable, getattr(common, 'SCRIPT')]"):
            with self.subTest(source=source):
                self.assertTrue(any('a new use' in p for p in self.problems(source)))

    def test_the_scan_refuses_a_start_that_is_not_python(self):
        cases = {
            'no python in the function': "def f():\n    return [str(common.SCRIPT)]",
            'a shell first': "def f():\n    py = sys.executable\n    return ['sh', str(common.SCRIPT)]",
            'an f-string with no python first': "def f():\n    py = sys.executable\n"
                                                "    return f'\"{common.SCRIPT}\" run'",
            'shell=True': "def f():\n    subprocess.run([sys.executable, str(SCRIPT)], shell=True)",
            'a shell program': "def f():\n    run(['cmd', '/c', str(SCRIPT)], sys.executable)",
        }
        for label, source in cases.items():
            with self.subTest(label):
                self.assertNotEqual(self.problems(source), [])

    def test_the_scan_refuses_the_launcher_in_an_argument_list(self):
        for source in ("def f():\n    subprocess.run([str(common.LAUNCHER), 'x'])",
                       "def f():\n    return (common.LAUNCHER, 'x')",
                       "def f():\n    return common.LAUNCHER"):  # a function is no row of the list
            with self.subTest(source=source):
                self.assertNotEqual(self.problems(source), [])
        self.assertEqual(self.problems("AP = f'\"{LAUNCHER}\" run'"), [])  # the row of a hook text


class EntryFileAndLauncherStaySeparate(unittest.TestCase):
    """Run time: the Python entry file goes to Python, and no start gets the launcher."""

    def test_the_conductor_start_hands_the_entry_file_to_python(self):
        argv = conductlaunch.argv('flow-1', 'user')
        self.assertEqual(argv[:2], [sys.executable, str(common.SCRIPT)])
        self.assertTrue(argv[1].endswith('.py'))
        self.assertNotIn(str(common.LAUNCHER), argv)

    def test_the_watchdog_job_and_the_decision_command_name_the_entry_file(self):
        job = watchdogjob.own_job()
        self.assertEqual((job['python'], job['driver']), (watchdogjob.console_python(), str(common.SCRIPT)))
        self.assertTrue(job['driver'].endswith('.py'))
        line = decidejob.command_line('flow next')
        self.assertTrue(line.startswith(f'"{sys.executable}" "{common.SCRIPT}" '), line)
        self.assertNotIn(f'"{common.LAUNCHER}"', line)  # a path prefix of the entry file is no hit

    def test_the_launcher_is_no_python_file(self):
        self.assertNotEqual(common.LAUNCHER.suffix, '.py')
        self.assertEqual(common.SCRIPT.suffix, '.py')


class LauncherConstant(unittest.TestCase):
    """`common.LAUNCHER` follows the two layouts of the launcher script."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-launcher-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def entry(self, *parts):
        path = self.tmp.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('# entry\n', encoding='utf-8')
        return path

    def test_a_checkout_has_its_launcher_beside_the_entry_file(self):
        entry = self.entry('cli', 'autopilot.py')
        self.assertEqual(common.launcher_of(entry, windows=False), self.tmp / 'cli' / 'autopilot')
        self.assertEqual(common.launcher_of(entry, windows=True), self.tmp / 'cli' / 'autopilot.cmd')

    def test_an_archive_has_its_launcher_one_folder_above_lib(self):
        entry = self.entry('release', 'lib', 'autopilot.py')
        self.assertEqual(common.launcher_of(entry, windows=False), self.tmp / 'release' / 'autopilot')
        self.assertEqual(common.launcher_of(entry, windows=True), self.tmp / 'release' / 'autopilot.cmd')

    def test_this_checkout(self):
        self.assertEqual(common.SCRIPT, CLI / 'autopilot.py')
        self.assertEqual(common.LAUNCHER, CLI / ('autopilot.cmd' if common.WINDOWS else 'autopilot'))
        self.assertTrue(common.LAUNCHER.is_file())

    def test_the_hooks_name_the_launcher_and_not_the_entry_file(self):
        self.assertEqual(hooks.AP, f'"{common.LAUNCHER}"')
        self.assertNotIn('python', hooks.AP)
        self.assertNotIn(str(common.SCRIPT), hooks.AP)


class LauncherFiles(unittest.TestCase):
    """The files: the mode in the Git index, the line endings, and no override variable."""

    def git(self, *args):
        try:
            done = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True,
                                  encoding='utf-8', timeout=60)
        except (OSError, subprocess.SubprocessError):
            self.skipTest('no git')
        if done.returncode:
            self.skipTest('not a Git checkout')
        return done.stdout

    def test_the_shell_launcher_is_executable_in_the_index(self):
        row = self.git('ls-files', '-s', 'cli/autopilot')
        if not row:
            self.skipTest('cli/autopilot is not in a Git index')
        self.assertEqual(row.split()[0], '100755')

    def test_git_applies_them_and_leaves_the_wrapper_template_alone(self):
        asset = 'cli/autopilot_driver/data/assets/codex-agrouter.cmd'
        out = self.git('check-attr', 'eol', '--', 'cli/autopilot', 'cli/autopilot.cmd', asset)
        got = dict(line.rsplit(': eol: ', 1) for line in out.strip().splitlines())
        self.assertEqual(got, {'cli/autopilot': 'lf', 'cli/autopilot.cmd': 'crlf', asset: 'unspecified'})

    def test_neither_launcher_has_an_override_variable_or_readlink_f(self):
        for name in ('autopilot', 'autopilot.cmd'):
            text = (CLI / name).read_text(encoding='utf-8')
            with self.subTest(name):
                for banned in ('AUTOPILOT_', 'getenv', 'readlink -f', 'realpath'):
                    self.assertNotIn(banned, text)

    def test_both_launchers_search_python_39_and_the_two_layouts(self):
        shell = (CLI / 'autopilot').read_text(encoding='utf-8')
        cmd = (CLI / 'autopilot.cmd').read_text(encoding='utf-8')
        self.assertTrue(shell.startswith('#!/bin/sh\n'))
        for text, lib in ((shell, 'lib/autopilot.py'), (cmd, 'lib\\autopilot.py')):
            self.assertIn(lib, text)
            self.assertIn('(3, 9)', text)
            self.assertIn('py -3', text)
            self.assertIn('python3', text)
            self.assertIn('Python 3.9', text)
        self.assertIn('%~dp0', cmd)
        self.assertIn('exit /b 1', cmd)


def entry_copy(target, layout='checkout'):
    """Copy `cli/` to `target`. The `checkout` layout keeps `cli/` as it is. The `archive` layout
    puts the launcher in `target` and the entry file and the package in `target/lib`. It returns
    the launcher."""
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc')
    if layout == 'checkout':
        shutil.copytree(CLI, target, ignore=ignore)
        return Path(target) / ('autopilot.cmd' if common.WINDOWS else 'autopilot')
    target = Path(target)
    shutil.copytree(CLI, target / 'lib', ignore=ignore)
    for name in ('autopilot', 'autopilot.cmd'):
        shutil.move(str(target / 'lib' / name), str(target / name))
    return target / ('autopilot.cmd' if common.WINDOWS else 'autopilot')


class LauncherRuns(unittest.TestCase):
    """The real launcher of a copy of `cli/`, with a PATH of its own: it holds only the tools of the
    launcher (`dirname`, `readlink`) and the Pythons that a test makes."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-launcher-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.tools = self.tmp / 'tools'
        self.tools.mkdir()
        if common.WINDOWS:  # only the .cmd test runs here, and it needs no fake tool
            return
        for name in ('dirname', 'readlink'):
            os.symlink(shutil.which(name), self.tools / name)
        self.old, self.good = self.tmp / 'old', self.tmp / 'good'
        self.log = self.tmp / 'old-python.log'
        self.program(self.old / 'python3', f'echo "$*" >> "{self.log}"\nexit 1')  # a Python 3.8
        self.program(self.good / 'python3', f'exec "{sys.executable}" "$@"')

    def program(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\n{body}\n', encoding='utf-8')
        path.chmod(0o755)

    def run_launcher(self, launcher, *args, path=None):
        env = dict(os.environ)
        env['PATH'] = os.pathsep.join(str(p) for p in (path or [self.good, self.tools]))
        return subprocess.run([str(launcher), *args], env=env, cwd=self.tmp, capture_output=True,
                              text=True, encoding='utf-8', timeout=120)

    def version(self):
        return f'autopilot {resources.cli_version()}\n'

    @POSIX_ONLY
    def test_runs_the_entry_file_of_a_checkout_copy(self):
        launcher = entry_copy(self.tmp / 'copy')
        done = self.run_launcher(launcher, '--version')
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, self.version(), ''))

    @POSIX_ONLY
    def test_passes_its_arguments_and_its_exit_code(self):
        launcher = entry_copy(self.tmp / 'copy')
        done = self.run_launcher(launcher, 'guide', 'design-format')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, resources.read_text('design-format.md'))
        done = self.run_launcher(launcher, 'guide', 'no such topic')
        self.assertEqual((done.returncode, done.stdout), (2, ''))
        self.assertIn('unknown topic', done.stderr)

    @POSIX_ONLY
    def test_a_folder_with_a_space_in_its_name(self):
        launcher = entry_copy(self.tmp / 'a folder' / 'copy')
        self.assertEqual(self.run_launcher(launcher, '--version').stdout, self.version())

    @POSIX_ONLY
    def test_finds_its_real_path_through_each_link(self):
        launcher = entry_copy(self.tmp / 'copy')
        links = self.tmp / 'bin'
        links.mkdir()
        os.symlink(launcher, links / 'absolute')  # an absolute target
        os.symlink(os.path.relpath(launcher, links), links / 'relative')  # a relative target
        os.symlink('relative', links / 'chain')  # a link to a link, in the same folder
        for name in ('absolute', 'relative', 'chain'):
            with self.subTest(name):
                done = self.run_launcher(links / name, '--version')
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, self.version(), ''))

    @POSIX_ONLY
    def test_the_archive_layout_runs_lib_and_not_a_file_beside_it(self):
        launcher = entry_copy(self.tmp / 'archive', 'archive')
        self.assertFalse((self.tmp / 'archive' / 'autopilot.py').exists())
        (self.tmp / 'archive' / 'autopilot.py').write_text(  # a decoy beside the launcher
            'import sys\nprint("decoy")\nsys.exit(3)\n', encoding='utf-8')
        os.makedirs(self.tmp / 'bin')
        os.symlink(launcher, self.tmp / 'bin' / 'autopilot')
        for start in (launcher, self.tmp / 'bin' / 'autopilot'):
            with self.subTest(start=str(start)):
                done = self.run_launcher(start, '--version')
                self.assertEqual((done.returncode, done.stdout), (0, self.version()))

    @POSIX_ONLY
    def test_skips_a_python_before_39(self):
        launcher = entry_copy(self.tmp / 'copy')
        os.rename(self.good / 'python3', self.good / 'python')  # the old one is first, as python3
        done = self.run_launcher(launcher, '--version', path=[self.old, self.good, self.tools])
        self.assertEqual((done.returncode, done.stdout), (0, self.version()))
        calls = self.log.read_text(encoding='utf-8').splitlines()
        self.assertTrue(calls)
        self.assertTrue(all(call.startswith('-c ') for call in calls), calls)  # only the check ran

    @POSIX_ONLY
    def test_no_python_gives_the_hint_and_exit_1(self):
        launcher = entry_copy(self.tmp / 'copy')
        for path in ([self.tools], [self.old, self.tools]):  # none at all, and only a 3.8
            with self.subTest(path=[p.name for p in path]):
                done = self.run_launcher(launcher, '--version', path=path)
                self.assertEqual((done.returncode, done.stdout), (1, ''))
                self.assertIn('needs Python 3.9 or newer', done.stderr)
                self.assertIn('python.org', done.stderr)

    @WINDOWS_ONLY
    def test_the_cmd_launcher_runs_the_entry_file(self):
        for layout in ('checkout', 'archive'):
            with self.subTest(layout):
                launcher = entry_copy(self.tmp / layout, layout)
                env = dict(os.environ)
                env['PATH'] = os.path.dirname(sys.executable) + os.pathsep + env.get('PATH', '')
                done = subprocess.run([str(launcher), '--version'], env=env, cwd=self.tmp,
                                      capture_output=True, text=True, encoding='utf-8', timeout=120)
                self.assertEqual((done.returncode, done.stdout.strip()),
                                 (0, self.version().strip()), done.stderr)


if __name__ == '__main__':
    unittest.main()

"""The autopilot driver stays a thin entry file over a package of small, portable modules."""
import argparse
import ast
import contextlib
import functools
import io
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'cli'
ENTRY = SCRIPTS / 'autopilot.py'
PACKAGE = SCRIPTS / 'autopilot_driver'
FINDER = ROOT / 'plugin/scripts/find_cli.py'  # the plugin finds the installed CLI with it
BUS_HOOK = ROOT / 'plugin/scripts/bus_hook.py'  # it runs after each tool call of an agent
sys.path.insert(0, str(SCRIPTS))
from autopilot_driver import hostenv, supervisor  # noqa: E402
from autopilot_driver.cli import build_parser  # noqa: E402

SKILLS = ROOT / 'plugin/skills'
DRIVER_REFERENCE = SKILLS / 'autopilot/references/driver.md'

MAX_MODULE_LINES = 600
MAX_ENTRY_LINES = 40

# the modules outside the package that the driver imports. Each one is in the standard library of
# Python 3.9 and of every newer version; a list here works on each Python version that runs the tests
STANDARD_MODULES = frozenset((
    'argparse', 'ast', 'base64', 'codecs', 'collections', 'concurrent', 'contextlib', 'csv',
    'ctypes', 'dataclasses', 'datetime', 'difflib', 'email', 'errno', 'fcntl', 'functools',
    'hashlib', 'http', 'io', 'json', 'math', 'os', 'pathlib', 'plistlib', 'posixpath',
    'queue', 're', 'secrets', 'shlex', 'shutil', 'signal', 'smtplib', 'socket', 'ssl', 'stat',
    'subprocess', 'sys', 'tempfile', 'termios', 'threading', 'time', 'traceback', 'typing', 'urllib',
    'uuid', 'winreg', 'xml'))


# every method of the Supervisor class (1.x and v2), by the mixin module that holds it now
SUPERVISOR_METHODS = {
    'core': ['__init__', 'register', 'save', 'replay_events', 'event', 'spawn',
             'break_external_review', 'kill_child', 'safe_point', 'attempt', 'run',
             'sleep_interruptible'],
    'bus': ['add_chat', 'runner_env', 'remove_runner_folder', 'open_bus', 'serve_bus', 'close_bus', 'bus_note',
            'bus_fault', 'bus_pass', 'save_hook_marks', 'save_read_marks', 'answer_requests',
            'bus_answer',
            'refresh_bus', 'write_new', 'take_back_new'],
    'failure': ['note_lost_reader', 'lost_reader', 'reader_gone', 'drain_reader', 'classify',
                'tries_used'],
    'launch': ['worktree_mode', 'run_branch', 'launch'],
    'scan': ['reader', 'read_output', 'take_output', 'read_line', 'next_attempt', 'scan_line',
             'hold_or_join_warning', 'flush_warning', 'post_warning',
             'scan_review', 'scan_design', 'take_epic_file', 'scan_epic_problems',
             'scan_draft_problems',
             'scan_model', 'codex_step', 'router_log',
             'router_log_mark', 'take_selection', 'use_logged_selection', 'selection_from_log',
             'use_selection', 'count_model', 'record_router_pids'],
    'limits': ['new_limit', 'drop_old_reset', 'scan_limit', 'end_limit', 'record_resumed', 'wait_out_limit',
               'restored_limit', 'late_reset', 'restored_wait', 'wait_restored_limit', 'reset_ahead',
               'reset_came', 'late_limit', 'review_skip_reason', 'skip_limited_review',
               'sleep_for_limit', 'cut_short', 'skip_in_wait', 'give_up_limit', 'end_waiting_runner'],
    'login': ['wait_out_login', 'wait_restored_login', 'login_flow', 'ask_login',
              'login_answered', 'login_pause', 'login_question_over', 'login_renewed',
              'end_login', 'give_up_login', 'leave_login'],
    'network': ['wait_out_network', 'wait_restored_network', 'network_pause', 'give_up_network',
                'note_progress', 'end_network'],
    'waits': ['note_loss', 'forget_loss', 'note_work', 'sections', 'past_loss', 'wait_limit',
              'wait_end', 'wait_over', 'no_return', 'end_wait', 'wait_subject', 'write_problem',
              'solve_waits'],
    'hang': ['watch_agent', 'slept', 'hang_wait', 'check_agent', 'end_agent', 'exit_after_hang',
             'go_on_after_hang'],
    'prompts': ['send', 'detect_prompt', 'extract_draft', 'publish_draft', 'clean_draft', 'own_answer', 'handle_prompt',
                'review_prompt', 'review_plan_file', 'process_inbox', 'take_stop', 'take_switch',
                'take_answer', 'queue_answer_line', 'deliver', 'set_deadline', 'check_deadline',
                'extend_pending', 'answer_at_deadline'],
    'pause': ['queue_stop', 'runner_waits', 'pause_stop'],
    'progress': ['plan_progress', 'task_position', 'phase_event', 'name_late_model',
                 'announce_step', 'agent_activity_age',
                 'heartbeat', 'git_here', 'new_commits', 'track_progress',
                 'check_overlap', 'flush_done',
                 'commit_changes', 'emit_done', 'end_waits', 'emit_waiting', 'report_stop'],
    'attention': ['needs_chat', 'check_wake', 'left_to_wake_up', 'late_end', 'left_to_idle_wake',
                  'superseded_in_flow', 'linger'],
    'survive': ['start_watch', 'watch_checkout', 'worktree_gone', 'leave_worktree',
                'records_lost', 'check_loss', 'restore_records', 'reopen_log', 'rewrite_events',
                'rewrite_shims', 'give_up_state', 'give_up_worktree'],
    'restore': ['prior_state', 'drop_ended_state', 'drop_old_stop', 'restore_state',
                'restore_losses',
                'report_restart',
                'release_dropped_login', 'other_account', 'report_restored', 'match_restored',
                'settle_question'],
    'decision': ['run_model', 'decide_env', 'run_decide', 'run_report', 'report_streams',
                 'start_decision', 'one_attempt', 'end_decision', 'delete_texts', 'model_name'],
}


def package_files(package=PACKAGE):
    """The Python files of the package. Its `data/` folder holds text and templates (one of them is
    a Python file for the Windows wrapper), no module of the driver."""
    return sorted(path for path in package.rglob('*.py')
                  if path.relative_to(package).parts[0] != 'data')


def package_modules():
    return package_files()


def line_count(path):
    return len(path.read_text(encoding='utf-8').splitlines())


class DriverLayout(unittest.TestCase):
    def test_the_package_has_the_supervisor_mixins(self):
        names = {p.relative_to(PACKAGE).as_posix() for p in package_modules()}
        for module in SUPERVISOR_METHODS:
            self.assertIn(f'supervisor/{module}.py', names)

    def test_every_package_module_is_small(self):
        for path in package_modules():
            with self.subTest(module=path.relative_to(PACKAGE).as_posix()):
                self.assertLessEqual(line_count(path), MAX_MODULE_LINES)

    def test_the_entry_file_stays_thin(self):
        self.assertLessEqual(line_count(ENTRY), MAX_ENTRY_LINES)

    def test_only_timing_and_templates_name_the_default_limit_of_stories(self):
        # each other module reads the limit in use with flows.max_active, not the default
        named = {path.relative_to(PACKAGE).as_posix() for path in package_modules()
                 if re.search(r'\bMAX_ACTIVE\b', path.read_text(encoding='utf-8'))}
        self.assertEqual(named, {'timing.py', 'templates.py'})

    def test_every_module_parses_as_python_3_9(self):
        for path in [ENTRY, FINDER, BUS_HOOK, *package_modules()]:
            with self.subTest(module=path.name):
                ast.parse(path.read_text(encoding='utf-8'), str(path), feature_version=(3, 9))

    def test_the_finder_imports_the_standard_library_only(self):
        tree = ast.parse(FINDER.read_text(encoding='utf-8'), str(FINDER))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = [alias.name.split('.')[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                self.assertFalse(node.level, 'the finder is one file: no relative import')
                roots = [node.module.split('.')[0]]
            else:
                continue
            for root in roots:
                with self.subTest(line=node.lineno, imports=root):
                    self.assertIn(root, STANDARD_MODULES)

    def test_design_merge_lives_in_epicmerge_and_steps_does_not_import_it(self):
        from autopilot_driver import epicmerge, steps
        tree = ast.parse((PACKAGE / 'steps.py').read_text(encoding='utf-8'))
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                    for alias in node.names} | \
            {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertNotIn('epicmerge', imported)  # epicmerge imports steps: no cycle
        moved = ('last_run', 'check_run', 'begin_merge', 'merge_commit',
                 'update_epic_files', 'finish_merge', 'merge_step', 'merge_locked',
                 'cmd_design_merge')
        for name in moved:
            with self.subTest(name=name):
                self.assertFalse(hasattr(steps, name))
                self.assertEqual(getattr(epicmerge, name).__module__,
                                 'autopilot_driver.epicmerge')
        merge = subparsers(subparsers(build_parser())['design'])['merge']
        self.assertIs(merge.get_default('fn'), epicmerge.cmd_design_merge)

    def test_every_import_is_the_standard_library_or_the_package(self):
        # Python 3.10 and newer can check the list itself
        self.assertLessEqual(STANDARD_MODULES,
                             getattr(sys, 'stdlib_module_names', STANDARD_MODULES))
        allowed = STANDARD_MODULES | {'autopilot_driver'}
        for path in [ENTRY, *package_modules()]:
            tree = ast.parse(path.read_text(encoding='utf-8'), str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    roots = [alias.name.split('.')[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    roots = [node.module.split('.')[0]]
                else:
                    continue  # a relative import stays inside the package
                for root in roots:
                    with self.subTest(module=path.name, line=node.lineno, imports=root):
                        self.assertIn(root, allowed)

    def test_no_file_imports_itself_through_other_files(self):
        imports = file_imports()
        self.assertEqual(len(imports), len(package_modules()))
        self.assertLess({'common', 'supervisor.prompts', 'supervisor.restore'},
                        imports['supervisor.core'])
        self.assertIsNone(import_cycle(imports))

    def test_the_code_layout_of_the_reference_shows_each_module_above_its_imports(self):
        text = DRIVER_REFERENCE.read_text(encoding='utf-8').split('\n## Code Layout\n')[1]
        modules = {path.relative_to(PACKAGE).with_suffix('').as_posix() for path in package_modules()}
        rows = re.findall(r'^\| `([\w/]+)\.py` \|', text, re.M)
        self.assertEqual(sorted(rows), sorted(modules - {'__init__'}))  # one row for each module
        diagram = text.split('entry file\n')[1].split('```')[0]
        lines = [re.findall(r'\w+', line) for line in diagram.splitlines()]
        level = {name: n for n, names in enumerate(lines) for name in names}
        self.assertEqual(sum(map(len, lines)), len(level))  # no module is there two times
        uses = {}  # the diagram shows the supervisor as one module
        for name, used in file_imports().items():
            uses.setdefault(name.split('.')[0], set()).update(use.split('.')[0] for use in used)
        del uses['']
        self.assertEqual(set(level), set(uses))
        wrong = [f'{name} imports {use}' for name, used in uses.items()
                 for use in used - {name, ''} if level[use] <= level[name]]
        self.assertEqual(sorted(wrong), [])

    def test_the_finder_of_import_cycles(self):
        init = 'sub/__init__.py'
        cases = (
            ({'a.py': 'from . import b', 'b.py': 'from .a import x'}, ['a', 'b', 'a']),
            ({'a.py': 'import os, pkg.b', 'b.py': 'from pkg import a'}, ['a', 'b', 'a']),
            ({'a.py': 'from .a import x'}, ['a', 'a']),
            ({'a.py': 'def f():\n    from . import b', 'b.py': 'from . import c',
              'c.py': 'try:\n    from .a import x\nexcept ImportError:\n    pass'},
             ['a', 'b', 'c', 'a']),
            # inside a package, to its __init__ and through the package around it
            ({init: '', 'sub/x.py': 'from . import y', 'sub/y.py': 'from .x import z'},
             ['sub.x', 'sub.y', 'sub.x']),
            ({init: 'from .x import z', 'sub/x.py': 'from . import helper'},
             ['sub', 'sub.x', 'sub']),
            ({init: 'from ..a import z', 'sub/x.py': '', 'a.py': 'from .sub.x import z'},
             ['a', 'sub', 'a']),
            ({init: '', 'sub/x.py': 'from .. import a', 'a.py': 'from .sub import x'},
             ['a', 'sub.x', 'a']),
            # no cycle: a module with the same name one folder up, and another library
            ({init: 'from .x import z', 'sub/x.py': 'from ..x import z\nfrom a import b',
              'x.py': 'import a', 'a.py': 'from .sub import x\nfrom . import x'}, None),
        )
        for files, cycle in cases:
            with self.subTest(files=files), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp) / 'pkg'
                for name, text in {'__init__.py': '', **files}.items():
                    (package / name).parent.mkdir(parents=True, exist_ok=True)
                    (package / name).write_text(text, encoding='utf-8')
                self.assertEqual(import_cycle(file_imports(package)), cycle)


class SupervisorComposition(unittest.TestCase):
    def test_the_supervisor_keeps_every_v1_method_in_its_mixin(self):
        for module, methods in SUPERVISOR_METHODS.items():
            for name in methods:
                with self.subTest(method=name):
                    found = inspect.getattr_static(supervisor.Supervisor, name)
                    func = getattr(found, '__func__', found)
                    self.assertEqual(func.__module__, f'autopilot_driver.supervisor.{module}')

    def test_no_mixin_defines_a_method_twice(self):
        seen = {}
        for klass in supervisor.Supervisor.__mro__[1:-1]:
            for name, value in vars(klass).items():
                if callable(value) or isinstance(value, staticmethod):
                    self.assertNotIn(name, seen, f'{name}: {seen.get(name)} and {klass.__name__}')
                    seen[name] = klass.__name__
        self.assertEqual(sorted(seen), sorted(m for ms in SUPERVISOR_METHODS.values() for m in ms))

    def test_the_package_keeps_its_v1_names(self):
        self.assertEqual(supervisor.Supervisor.__module__, 'autopilot_driver.supervisor')
        for name in ('ResumeBlocked', 'describe_prompt', 'fallback_answer', 'cmd_supervise'):
            self.assertTrue(callable(getattr(supervisor, name)), name)
        self.assertTrue(issubclass(supervisor.ResumeBlocked, Exception))
        self.assertIsInstance(inspect.getattr_static(supervisor.Supervisor, 'set_deadline'),
                              staticmethod)


def subparsers(parser):
    """{name: parser} of the subcommands of parser."""
    action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return action.choices


class NoWorkerFlag(unittest.TestCase):
    def test_the_watch_commands_refuse_the_worker_flag(self):
        for argv in (['next', 's1', '--worker', 'w'], ['wait', 's1', '--worker', 'w'],
                     ['question', 'wait', 'f.q1', '--worker', 'w']):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    build_parser().parse_args(argv)
                self.assertEqual(raised.exception.code, 2)

    def test_no_command_takes_the_worker_flag(self):
        def walk(parser, path):
            for a in parser._actions:
                self.assertNotIn('--worker', a.option_strings, ' '.join(path))
                if isinstance(a.choices, dict):
                    for name, sub in a.choices.items():
                        if isinstance(sub, argparse.ArgumentParser):
                            walk(sub, path + [name])
        walk(build_parser(), ['autopilot'])


TEST_ONLY_HOOKS = re.compile(
    r'\b(AUTOPILOT_AGENT_EXIT_WAIT_S|AUTOPILOT_AGENT_WAIT_S|AUTOPILOT_CRASH_AT|AUTOPILOT_END_STAGES|'
    r'AUTOPILOT_FSYNC|AUTOPILOT_LOCK_STALE|AUTOPILOT_MIRROR_FENCE|AUTOPILOT_NET_CHECK|AUTOPILOT_REPORT_ADMIN_ROOT|'
    r'AUTOPILOT_REPORT_MODEL|AUTOPILOT_WATCHDOG)\b')


class TestOnlyHooksStayHidden(unittest.TestCase):
    """The hooks of TEST_ONLY_HOOKS are for the tests: no --help text offers them to a user."""

    def test_no_help_text_names_a_test_only_hook(self):
        helps = list(help_texts(build_parser(), 'autopilot.py'))
        self.assertGreater(len(helps), 50)
        for name, text in helps:
            with self.subTest(command=name):
                self.assertIsNone(TEST_ONLY_HOOKS.search(text))


# the names of the plugin in a string of the CLI (Task 4 of Story 7): a reference file of a skill,
# a skill, a heading of a skill, a manifest and the `plugin` folder of a host. README.md is no name
# here: the repository holds its own docs/backlog/README.md
PLUGIN_NAME_PARTS = (
    r'references/', r'\bSKILL\.md\b', r'\bStaying in Charge\b', r'\.claude-plugin',
    r'\.codex-plugin', r'\bplugin\.json\b', r'\b(?:CLAUDE_)?PLUGIN_ROOT\b',
    r'\bautopilot(?:-(?:setup|plan|run|design)(?![\w-])|[- ]skill\b)',
    r'(?:^|[\\/])plugins?(?:[\\/]|$)')
# each entry: (module, the whole string constant) -> why that module may hold it. A new entry
# needs a reason. A module that reads the installed plugin of a host (`.claude-plugin`,
# `.codex-plugin`, `plugin.json`) is listed here by module and constant; none does now
PLUGIN_NAME_ALLOWED = {
    ('hostenv', 'plugins'): 'a fact of the host table (`SESSION_ROOTS`): the folder below '
                            '`CLAUDE_CONFIG_DIR` where Claude Code puts the plugins on PATH',
    ('updates', 'plugin'): 'the key of the lookup and the tool name of the plugin update: `doctor` '
                           'reports it and `--skip-updates` takes it',
    ('updates', 'https://raw.githubusercontent.com/svtlv/autopilot/master/plugin/'
                '.claude-plugin/plugin.json'):
        'the public address of the newest plugin version; the CLI reads no local plugin file',
    ('updates', 'see install.md of the autopilot plugin'):
        'a plugin update with no known command, and a CLI of an unknown install way: only the '
        'skill document has the upgrade steps for them',
}


def plugin_name_re():
    docs = sorted({p.name for p in SKILLS.rglob('*.md')} - {'SKILL.md'})
    files = r'(?<![\w.-])(?:' + '|'.join(re.escape(name) for name in docs) + r')(?![\w.-])'
    return re.compile('|'.join(PLUGIN_NAME_PARTS) + '|' + files), docs


def plugin_names_in(source, pattern):
    """The string constants of the source with a plugin name; a docstring is no message."""
    tree = ast.parse(source)
    docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                       ast.AsyncFunctionDef))
                  and node.body and isinstance(node.body[0], ast.Expr)
                  and isinstance(node.body[0].value, ast.Constant)}
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and id(node) not in docstrings and pattern.search(node.value)]


class MessagesNameNoPluginFile(unittest.TestCase):
    """Each message of the CLI names a CLI command or carries its short text: the driver runs with
    no plugin (the answer to epic question 4)."""

    def modules(self):
        return sorted(path for path in PACKAGE.rglob('*.py')
                      if path.relative_to(PACKAGE).parts[0] != 'data')

    def test_the_scan_finds_each_kind_of_name(self):
        pattern, docs = plugin_name_re()
        self.assertGreater(len(docs), 20)
        for text in ('see references/limits.md', 'run the autopilot-setup skill', 'autopilot skill',
                     'the autopilot-run skill', 'follow "Staying in Charge"', 'in control.md',
                     '"Update Formats" of monitoring.md', 'SKILL.md', '.claude-plugin/plugin.json',
                     '${CLAUDE_PLUGIN_ROOT}/hooks', 'a/plugins/b', 'plugin', 'autopilot-skill'):
            with self.subTest(text=text):
                self.assertTrue(plugin_names_in(f'X = {text!r}', pattern))
        for text in ('autopilot-setup-check-1', 'autopilot-run-', 'docs/backlog/README.md',
                     'run `autopilot setup-check`', 'pr-report.md', 'job.md', 'draft-problems.md'):
            with self.subTest(text=text):
                self.assertEqual(plugin_names_in(f'X = {text!r}', pattern), [])
        self.assertEqual(plugin_names_in('"""see driver.md"""\nX = 1', pattern), [])
        self.assertTrue(plugin_names_in('def f():\n    """doc"""\n    return "driver.md"', pattern))

    def test_no_string_of_the_cli_names_a_plugin_file_or_a_skill(self):
        pattern, _ = plugin_name_re()
        for path in self.modules():
            with self.subTest(module=path.name):
                found = [(line, text) for line, text
                         in plugin_names_in(path.read_text(encoding='utf-8'), pattern)
                         if (path.stem, text) not in PLUGIN_NAME_ALLOWED]
                self.assertEqual(found, [])

    def test_each_allowed_name_is_still_used_and_has_a_reason(self):
        pattern, _ = plugin_name_re()
        used = set()
        for path in self.modules():
            used |= {(path.stem, text) for _, text
                     in plugin_names_in(path.read_text(encoding='utf-8'), pattern)}
        self.assertEqual(sorted(PLUGIN_NAME_ALLOWED), sorted(used & set(PLUGIN_NAME_ALLOWED)))
        for key, reason in PLUGIN_NAME_ALLOWED.items():
            with self.subTest(entry=key):
                self.assertTrue(reason.strip())


def help_texts(parser, name):
    """(command, --help text) of parser and of every subcommand under it."""
    yield name, parser.format_help()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for sub, child in action.choices.items():
                yield from help_texts(child, f'{name} {sub}')


@functools.lru_cache(maxsize=1)  # two tests read the whole package
def file_imports(package=PACKAGE):
    """{file: the files of the package that it imports}, also inside a function. The name of a file
    is its path with dots: `supervisor.core`, `supervisor` (its __init__.py) and '' (the package)."""
    files = {}
    for path in package_files(package):
        parts = path.relative_to(package).with_suffix('').parts
        files[parts[:-1] if path.stem == '__init__' else parts] = path

    def targets(node, home):
        """The files that one statement of a file in the package home names."""
        if isinstance(node, ast.Import):
            names = [tuple(alias.name.split('.')) for alias in node.names]
            return [name[1:] for name in names if name[0] == package.name]
        base = tuple(node.module.split('.')) if node.module else ()
        if node.level:
            base = home[:len(home) - node.level + 1] + base
        elif base[0] == package.name:
            base = base[1:]
        else:
            return []
        return [(*base, alias.name) if (*base, alias.name) in files else base
                for alias in node.names]

    out = {}
    for name, path in files.items():
        home, found = name if path.stem == '__init__' else name[:-1], set()
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'), str(path))):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for target in targets(node, home):
                    # Python also runs the __init__.py of each package that the file is not in
                    found.update(target[:n] for n in range(1, len(target)) if target[:n] != name[:n])
                    found.add(target)
        out['.'.join(name)] = {'.'.join(target) for target in found}
    return out


def import_cycle(imports):
    """The files of one import cycle, with the first one again at the end; None without a cycle."""
    clean = set()

    def follow(name, way):
        if name in way:
            return [*way[way.index(name):], name]
        for other in sorted(imports.get(name, ())) if name not in clean else ():
            found = follow(other, [*way, name])
            if found:
                return found
        clean.add(name)
        return None

    return next(filter(None, (follow(name, []) for name in sorted(imports))), None)


# the modules that may name Orca, the terminal app: each one works without it too
ORCA_MODULES = {'wake', 'account', 'hostenv', 'probe', 'jobs', 'chataccount', 'cli', 'watchdog',
                'watchdogjob', 'wakeplan', 'wakecmd', 'supervisor/attention', 'doctor'}


class AnyTerminalAndHost(unittest.TestCase):
    """Autopilot needs no Orca and no tool of one agent host."""

    def modules_with(self, pattern):
        return {path.relative_to(SCRIPTS).with_suffix('').as_posix().replace('autopilot_driver/', '')
                for path in [ENTRY, *package_modules()]
                if re.search(pattern, path.read_text(encoding='utf-8'))}

    def test_only_the_listed_modules_name_orca(self):
        named = self.modules_with('(?i)orca')
        self.assertIn('wake', named)
        self.assertEqual(sorted(named - ORCA_MODULES), [])

    def test_the_host_table_is_the_only_place_of_the_host_variables(self):
        names = {name for host in hostenv.HOSTS
                 for name in (*host.markers, *host.sandbox, *host.no_network, host.session_id)
                 if name}
        self.assertIn('CODEX_THREAD_ID', names)
        for name in sorted(names):
            with self.subTest(variable=name):
                # capabilities: the sandbox check of the Codex CLI, also in another host
                self.assertLessEqual(self.modules_with(rf'\b{name}\b'),
                                     {'hostenv'} | ({'capabilities'} if name == 'CODEX_SANDBOX'
                                                    else set()))


class TestFence(unittest.TestCase):
    """Each autopilot test module runs in its own temporary home with its own config folders."""
    TESTS = ROOT / 'tests'
    SIX = ('HOME', 'USERPROFILE', 'AGROUTER_CONFIG_DIR', 'RALPHEX_CONFIG_DIR', 'AUTOPILOT_CONFIG',
           'CODEX_HOME')
    PROBE = ('import json, os, sys; sys.path.insert(0, sys.argv[1]); import autopilot_fence; '
             'print(json.dumps({k: os.environ.get(k) for k in sys.argv[2:]}))')

    def imports(self, path):
        names = set()
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                names.update(alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.add(node.module.split('.')[0])
        return names

    def fenced(self, name, seen=None):
        """True when the test module `name` imports the fence or the temporary home, also by
        another module of `tests/`."""
        seen = set() if seen is None else seen
        if name in seen:
            return False
        seen.add(name)
        if name in ('autopilot_fence', 'temp_home'):
            return True
        path = self.TESTS / (name + '.py')
        return path.is_file() and any(self.fenced(other, seen) for other in self.imports(path))

    def test_each_autopilot_test_module_has_the_fence(self):
        missing = [path.name for path in sorted(self.TESTS.glob('test_autopilot*.py'))
                   if not self.fenced(path.stem)]
        self.assertEqual(missing, [])

    def run_probe(self, env):
        done = subprocess.run([sys.executable, '-c', self.PROBE, str(self.TESTS), *self.SIX],
                              env=env, capture_output=True, text=True, check=True)
        return json.loads(done.stdout)

    def base_env(self):
        return {k: v for k, v in os.environ.items() if k not in self.SIX + ('AUTOPILOT_TEST_HOME',)}

    def test_no_test_replaces_the_sleep_of_the_time_module(self):
        # a subprocess that a test waits for sleeps with it too: under load that moves a fake clock
        shared = re.compile(r"patch\.object\(\s*(?:\w+\.)*time,\s*'sleep'|patch\('time\.sleep'")
        found = [path.name for path in sorted(self.TESTS.glob('*.py'))
                 if shared.search(path.read_text(encoding='utf-8'))]
        self.assertEqual(found, [])

    def test_the_six_variables_point_below_the_temporary_home(self):
        env = self.base_env()
        for name in self.SIX:  # the parent sets each variable to a fake "real" path
            env[name] = str(Path(tempfile.gettempdir()) / 'not-the-test-home' / name)
        values = self.run_probe(env)
        home = Path(values['HOME'])
        self.assertNotIn('not-the-test-home', values['HOME'])
        self.assertEqual(values['USERPROFILE'], values['HOME'])
        for name in self.SIX[2:]:
            with self.subTest(name=name):
                self.assertIn(home, Path(values[name]).parents)

    def test_a_child_of_a_fenced_process_keeps_the_variables(self):
        first = self.run_probe(self.base_env())
        env = self.base_env()
        env.update(first)
        env['AUTOPILOT_TEST_HOME'] = first['HOME']
        self.assertEqual(self.run_probe(env), first)


if __name__ == '__main__':
    unittest.main()

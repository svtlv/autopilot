"""The autopilot driver stays a thin entry file over a package of small, portable modules."""
import argparse
import ast
import contextlib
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
sys.path.insert(0, str(SCRIPTS))
from autopilot_driver import (  # noqa: E402
    agentproc, cihost, ciwait, conductasks, hostenv, probe, resources, retry, supervisor)
from autopilot_driver.cli import build_parser  # noqa: E402
from autopilot_driver.supervisor import hang, waits  # noqa: E402

SKILLS = ROOT / 'plugin/skills'
DRIVER_DOC = SKILLS / 'autopilot/references/driver.md'
# the commands with their own subcommands
GROUPS = ('flow', 'question', 'design', 'backlog', 'watchdog', 'decide', 'change', 'setup', 'side')
# a path in a SKILL.md that the skill reads: its references, sibling skills and scripts
SKILL_PATH_RE = re.compile(r'`((?:references/|scripts/|\.\./)[^`\s<>*]+)`')

MAX_MODULE_LINES = 600
MAX_ENTRY_LINES = 40

# the modules outside the package that the driver imports. Each one is in the standard library of
# Python 3.9 and of every newer version; a list here works on each Python version that runs the tests
STANDARD_MODULES = frozenset((
    'argparse', 'ast', 'base64', 'codecs', 'collections', 'concurrent', 'contextlib', 'csv',
    'ctypes', 'dataclasses', 'datetime', 'difflib', 'email', 'errno', 'fcntl', 'functools',
    'hashlib', 'http', 'io', 'json', 'math', 'os', 'pathlib', 'plistlib', 'posixpath',
    'queue', 're', 'secrets', 'shlex', 'shutil', 'signal', 'smtplib', 'socket', 'ssl', 'stat',
    'subprocess', 'sys', 'tempfile', 'termios', 'threading', 'time', 'traceback', 'typing', 'urllib', 'xml'))

# every method of the Supervisor class (1.x and v2), by the mixin module that holds it now
SUPERVISOR_METHODS = {
    'core': ['__init__', 'register', 'save', 'replay_events', 'event', 'runner_env',
             'remove_runner_folder', 'spawn', 'break_external_review', 'kill_child',
             'safe_point', 'attempt', 'classify', 'run', 'tries_used', 'sleep_interruptible'],
    'launch': ['worktree_mode', 'run_branch', 'launch'],
    'scan': ['reader', 'take_output', 'read_line', 'scan_line', 'hold_or_join_warning', 'flush_warning',
             'post_warning',
             'scan_review', 'scan_design', 'take_epic_file', 'scan_epic_problems',
             'scan_draft_problems',
             'scan_model', 'codex_step', 'router_log',
             'router_log_mark', 'take_selection', 'use_logged_selection', 'selection_from_log',
             'use_selection', 'count_model', 'record_router_pids'],
    'limits': ['new_limit', 'scan_limit', 'end_limit', 'record_resumed', 'wait_out_limit',
               'restored_limit', 'late_reset', 'restored_wait', 'wait_restored_limit', 'reset_ahead',
               'give_up_limit',
               'end_waiting_runner'],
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
    'progress': ['plan_progress', 'task_position', 'phase_event', 'name_late_model',
                 'announce_step', 'agent_activity_age',
                 'heartbeat', 'git_here', 'new_commits', 'track_progress', 'flush_done',
                 'commit_changes', 'emit_done', 'end_waits', 'emit_waiting', 'report_stop'],
    'attention': ['needs_chat', 'check_wake', 'left_to_wake_up', 'late_end', 'left_to_idle_wake',
                  'superseded_in_flow', 'linger'],
    'survive': ['start_watch', 'watch_checkout', 'worktree_gone', 'leave_worktree',
                'records_lost', 'check_loss', 'restore_records', 'reopen_log', 'rewrite_events',
                'rewrite_shims', 'give_up_state', 'give_up_worktree'],
    'restore': ['prior_state', 'drop_ended_state', 'restore_state', 'restore_losses',
                'report_restart',
                'release_dropped_login', 'other_account', 'report_restored', 'match_restored',
                'settle_question'],
    'decision': ['decide_env', 'start_decision', 'run_decide', 'end_decision'],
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
        for path in [ENTRY, FINDER, *package_modules()]:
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


def documented_commands():
    """(command words, the first cell) of every row of the Commands table in driver.md."""
    text = DRIVER_DOC.read_text(encoding='utf-8')
    table = text.split('## Commands', 1)[1].split('\n## ', 1)[0]
    for line in table.splitlines():
        m = re.match(r'\| `([^`]+)`', line)
        if not m or m[1].startswith('--'):  # a row about a flag of many commands
            continue
        words = m[1].replace('\\|', '|').split()
        yield (words[:2] if words[0] in GROUPS else words[:1]), m[1]


def named_commands():
    """(file, words) of every `AP <command> [<subcommand>]` that the skills and references name.

    `AP commands` (a label in a diagram of control.md) is no command.
    """
    docs = sorted(SKILLS.glob('*/SKILL.md')) + sorted(SKILLS.glob('autopilot/references/*.md')) \
        + sorted(SKILLS.glob('autopilot-design/references/*.md')) \
        + sorted(SKILLS.glob('autopilot-setup/references/*.md'))
    for path in docs:
        for m in re.finditer(r'\bAP ([a-z][a-z-]*)(?: ([a-z][a-z-]*))?',
                             path.read_text(encoding='utf-8')):
            if m[1] != 'commands':
                yield path.name, [m[1], m[2]] if m[1] in GROUPS else [m[1]]


class DocsMatchTheDriver(unittest.TestCase):
    def setUp(self):
        self.top = subparsers(build_parser())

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

    def parser_of(self, words):
        found = self.top.get(words[0])
        if found is not None and len(words) > 1:
            found = subparsers(found).get(words[1])
        return found

    def test_every_command_in_driver_md_exists_in_the_parser(self):
        rows = list(documented_commands())
        self.assertGreater(len(rows), 40)
        for words, cell in rows:
            with self.subTest(command=' '.join(words)):
                parser = self.parser_of(words)
                self.assertIsNotNone(parser, f'driver.md names {cell!r}')
                flags = {o for a in parser._actions for o in a.option_strings}
                for flag in re.findall(r'(?<![\w-])(--[a-z][a-z-]*)', cell):
                    self.assertIn(flag, flags, f'{flag} of {cell!r}')
        named = list(named_commands())
        self.assertGreater(len(named), 100)
        for name, words in named:
            with self.subTest(doc=name, named=' '.join(words)):
                self.assertIsNotNone(self.parser_of(words), f"{name}: AP {' '.join(words)}")

    def test_each_command_of_the_parser_is_in_driver_md(self):
        documented = {' '.join(words) for words, _ in documented_commands()}
        for name, parser in self.top.items():
            if name.startswith('_'):  # the driver starts it itself
                continue
            for full in [f'{name} {sub}' for sub in subparsers(parser)] if name in GROUPS else [name]:
                with self.subTest(command=full):
                    self.assertIn(full, documented)

    def test_the_readme_names_each_module(self):
        text = (ROOT / 'plugin/README.md').read_text(encoding='utf-8')
        table = text.split('### Code Layout', 1)[1].split('\n## ', 1)[0]
        for path in package_modules():
            if path.stem != '__init__':
                with self.subTest(module=path.relative_to(PACKAGE).as_posix()):
                    self.assertIn(f'`{path.stem}`', table)

    def test_the_new_flow_commands_are_documented(self):
        documented = {' '.join(words) for words, _ in documented_commands()}
        for name in ('flow kind', 'flow stop', 'flow next', 'flow list', 'question add'):
            self.assertIn(name, documented)
        self.assertIn('--approve-design', DRIVER_DOC.read_text(encoding='utf-8'))

    def test_every_reference_path_a_skill_names_exists(self):
        skills = sorted(SKILLS.glob('*/SKILL.md'))
        self.assertGreaterEqual(len(skills), 4)
        for skill in skills:
            text = skill.read_text(encoding='utf-8')
            paths = SKILL_PATH_RE.findall(text)
            self.assertTrue(paths, skill)
            for rel in paths:
                with self.subTest(skill=skill.parent.name, path=rel):
                    self.assertTrue((skill.parent / rel).exists(), f'{skill}: {rel}')

    def test_every_relative_path_a_setup_reference_names_exists(self):
        found = [(path, rel) for path in sorted(SKILLS.glob('autopilot-setup/references/*.md'))
                 for rel in SKILL_PATH_RE.findall(path.read_text(encoding='utf-8'))
                 if rel.startswith('../')]
        self.assertIn('repo-config.md', {path.name for path, _ in found})
        for path, rel in found:  # a reference starts a path at its own folder
            with self.subTest(reference=path.name, path=rel):
                self.assertTrue((path.parent / rel).exists(), f'{path.name}: {rel}')

    def test_the_orchestrator_skill_links_its_new_references(self):
        text = (SKILLS / 'autopilot/SKILL.md').read_text(encoding='utf-8')
        for name in ('orchestrator.md', 'backlog.md', 'docs-layout.md'):
            self.assertIn(f'`references/{name}`', text)

    def test_each_line_of_the_code_layout_imports_only_from_the_lines_below(self):
        level = layout_levels()
        imports = package_imports()
        self.assertEqual(sorted(level), sorted(imports), 'the diagram lists every module once')
        for module, deps in sorted(imports.items()):
            for dep in sorted(deps - {module}):
                with self.subTest(module=module, imports=dep):
                    self.assertLess(level[module], level[dep],
                                    f'{module} imports {dep} from its own line or above')

    def test_the_journaled_operations_table_lists_the_steps_of_the_code(self):
        from autopilot_driver import (
            acctswitch, control, delivery, designstart, epicmerge, publish, runcmd, steps,
            wakeplan)
        code = {runcmd.NEW_WORKTREE_STEPS, publish.PUBLISH_STEPS, designstart.DESIGN_START_STEPS,
                steps.DESIGN_WORKTREE_STEPS, runcmd.RUN_STEP_STEPS, epicmerge.MERGE_STEPS,
                delivery.ANSWER_STEPS, control.RESUME_STEPS, acctswitch.SWITCH_STEPS,
                wakeplan.STEPS}
        text = DRIVER_DOC.read_text(encoding='utf-8')
        table = text.split('### The Journaled Operations', 1)[1].split('\n#', 1)[0]
        rows = [line for line in table.splitlines() if line.startswith('|')][2:]
        documented = {tuple(re.findall(r'`([a-z-]+)`', row.split('|')[3])) for row in rows}
        self.assertEqual(len(rows), len(code))
        self.assertEqual(documented, code)


TEST_ONLY_HOOKS = re.compile(
    r'\b(AUTOPILOT_AGENT_EXIT_WAIT_S|AUTOPILOT_AGENT_WAIT_S|AUTOPILOT_CRASH_AT|AUTOPILOT_END_STAGES|'
    r'AUTOPILOT_LOCK_STALE|AUTOPILOT_MIRROR_FENCE|AUTOPILOT_NET_CHECK|AUTOPILOT_WATCHDOG)\b')


class TestOnlyHooksStayHidden(unittest.TestCase):
    """The hooks of TEST_ONLY_HOOKS are for the tests: driver.md documents them as test-only
    hooks, and no skill, --help text or config template offers them to a user."""

    def test_no_skill_names_a_test_only_hook(self):
        skills = sorted(SKILLS.glob('*/SKILL.md'))
        self.assertGreaterEqual(len(skills), 4)
        for path in skills:
            with self.subTest(skill=path.parent.name):
                self.assertIsNone(TEST_ONLY_HOOKS.search(path.read_text(encoding='utf-8')))

    def test_no_config_template_names_a_test_only_hook(self):
        from autopilot_driver import templates
        texts = {'autopilot config template': templates.autopilot_template()}
        for path in sorted(resources.DATA.rglob('*')):  # the templates and the texts of the CLI
            if path.is_file():
                texts[path.name] = path.read_text(encoding='utf-8')
        for name, text in texts.items():
            with self.subTest(template=name):
                self.assertIsNone(TEST_ONLY_HOOKS.search(text))

    def test_no_help_text_names_a_test_only_hook(self):
        helps = list(help_texts(build_parser(), 'autopilot.py'))
        self.assertGreater(len(helps), 50)
        for name, text in helps:
            with self.subTest(command=name):
                self.assertIsNone(TEST_ONLY_HOOKS.search(text))

    def test_driver_md_has_the_default_of_each_poll_time(self):
        from autopilot_driver import flowwatch, termwatch
        text = DRIVER_DOC.read_text(encoding='utf-8')
        hooks = text.split('### Test-Only Hooks', 1)[1].split('\n#', 1)[0]
        for name, module, value in (
                ('AUTOPILOT_FLOW_POLL_S', 'flowwatch.py', flowwatch.POLL_S),
                ('AUTOPILOT_TERM_POLL_S', 'termwatch.py', termwatch.TERM_POLL_S)):
            with self.subTest(variable=name):
                row = next(x for x in hooks.splitlines() if x.startswith(f'| `{name}='))
                self.assertIn(f'(default {value:g} s). `{module}` reads it.', row)
                self.assertIn(f"'{name}'", (PACKAGE / module).read_text(encoding='utf-8'))

    def test_driver_md_documents_each_hook_as_test_only(self):
        text = DRIVER_DOC.read_text(encoding='utf-8')
        hooks = text.split('### Test-Only Hooks', 1)[1].split('\n#', 1)[0]
        for name in ('AUTOPILOT_AGENT_EXIT_WAIT_S', 'AUTOPILOT_AGENT_WAIT_S', 'AUTOPILOT_CRASH_AT',
                     'AUTOPILOT_END_STAGES', 'AUTOPILOT_LOCK_STALE', 'AUTOPILOT_MIRROR_FENCE',
                     'AUTOPILOT_NET_CHECK', 'AUTOPILOT_WATCHDOG'):
            self.assertIn(f'`{name}=', hooks)


class OneLockStaleName(unittest.TestCase):
    """The lock stale time has one variable. The old name is built from two parts, so this file
    does not hold it."""

    def test_the_old_lock_stale_name_is_gone(self):
        old = re.compile(r'\bAUTOPILOT_LOCK_' + r'STALE_S\b')
        root = ROOT
        for folder in ('cli', 'plugin', 'tests', 'scripts'):
            for path in sorted((root / folder).rglob('*')):
                if path.is_file() and path.suffix in {'.py', '.md', '.json', '.sh', '.toml'}:
                    with self.subTest(path=str(path.relative_to(root))):
                        self.assertIsNone(old.search(path.read_text(encoding='utf-8')))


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

    def test_no_data_file_names_a_plugin_file_or_a_skill(self):
        """The texts and the wrapper templates of `data/` reach the user too (`guide`, a wrapper
        in a repository)."""
        pattern, _ = plugin_name_re()
        files = [path for path in sorted(resources.DATA.rglob('*')) if path.is_file()]
        self.assertGreaterEqual(len(files), 6)
        for path in files:
            with self.subTest(file=path.name):
                lines = [line for line in path.read_text(encoding='utf-8').splitlines()
                         if pattern.search(line)]
                self.assertEqual(lines, [])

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


def layout_levels():
    """{module: line number} of the Code Layout diagram in driver.md (`supervisor/` is the
    supervisor package); a smaller number is a line higher up."""
    block = DRIVER_DOC.read_text(encoding='utf-8').split('## Code Layout', 1)[1]
    block = block.split('```', 2)[1]
    rows = block.split('└─► cli', 1)[1].splitlines()
    level = {'cli': 0}
    for n, row in enumerate((r for r in rows if r.strip()), start=1):
        for name in re.split(r'\s*·\s*', row.strip()):
            level[name.rstrip('/')] = n
    return level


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


def package_imports():
    """{module: package modules it imports}; the supervisor package counts as one module."""
    out = {}
    for name, found in file_imports().items():
        if name:
            out.setdefault(name.split('.')[0], set()).update(
                other.split('.')[0] for other in found if other)
    return out


class RouteAgentDocs(unittest.TestCase):
    """The driver reference describes `AP route-agent`. The orchestrator starts no worker (Story
    14), so it names the route of the decision model instead."""

    def text(self, name):
        return (SKILLS / 'autopilot/references' / name).read_text(encoding='utf-8')

    def test_the_driver_names_the_command_and_its_flags(self):
        text = self.text('driver.md')
        self.assertIn('route-agent', text)
        for flag in ('--flow', '--role', '--type', '--brief-file', '--host'):
            self.assertIn(flag, text)
        for value in ('plan', 'run', 'review', 'side'):
            self.assertIn(value, text)
        self.assertNotIn('route-agent', self.text('orchestrator.md'))
        parser = subparsers(build_parser())['route-agent']
        flags = {o for a in parser._actions for o in a.option_strings}
        for flag in ('--flow', '--role', '--type', '--brief-file', '--host'):
            self.assertIn(flag, flags)

    def test_the_allowed_types_in_the_docs_are_the_types_of_the_parser(self):
        parser = subparsers(build_parser())['route-agent']
        action = next(a for a in parser._actions if '--type' in a.option_strings)
        self.assertEqual(sorted(action.choices), ['plan', 'review', 'run', 'side'])
        self.assertIn('plan\\|run\\|review\\|side', self.text('driver.md'))

    def test_the_orchestrator_names_the_route_of_each_decision_model(self):
        text = ' '.join(self.text('orchestrator.md').split())
        self.assertIn('with no cache between starts', text)
        self.assertIn('"Routing of a Decision Model" in `driver.md`', text)
        self.assertNotIn('briefs/<label>.md', text)
        self.assertNotIn('first brief decides', text)
        self.assertIn('--timeout 60', text)  # the watcher of a host with no background command

    def test_no_reference_names_the_watch_rule_of_route_agent(self):
        driver = self.text('driver.md')
        row = next(r for r in driver.splitlines() if r.startswith('| `route-agent'))
        for word in ('Type `watch`', 'gpt-6-luna', 'the watch rule', '`watch` rule'):
            self.assertNotIn(word, row)
        self.assertNotIn('the watch rule', driver)
        self.assertNotIn('--type watch', driver)


# what each item of `flow recover` can ask for; recover.py and recovertext.py write these words
RECOVER_ACTIONS = ('finish-op', 'watch', 'resume', 'continue', 'blocked')
# the texts of `flow recover` that a chat meets with the conductor (Story 14), and where the code
# writes each one
RECOVER_WORDS = {'run here': 'recovertext.py', 'nothing to recover': 'recovertext.py',
                 'its conductor runs it': 'recover.py', 'its conductor stopped': 'recover.py',
                 'no conductor runs it': 'recover.py',
                 'AP flow conduct --flow': 'recover.py'}
# the texts for a chat worker of the old path: the orchestrator names none of them
WORKER_WORDS = ('start worker', 'lives: send it this brief', 'was silent since the account change',
                'start no new worker', 'flow release')


class RecoveryDocs(unittest.TestCase):
    """The references send a kill to `AP flow recover` and `AP resume`."""

    def text(self, name):
        return (SKILLS / 'autopilot/references' / name).read_text(encoding='utf-8')

    def section(self, name, heading):
        """The text under a heading, to the next heading of its level or above, in one line."""
        head, _, body = self.text(name).partition(f'\n{heading}\n')
        self.assertTrue(body, f'{name} has no {heading!r}')
        level = len(heading) - len(heading.lstrip('#'))
        return ' '.join(re.split(rf'\n#{{1,{level}}} ', body)[0].split())

    def test_no_reference_commits_before_a_resume(self):
        docs = sorted((ROOT / 'plugin').rglob('*.md')) + package_modules()
        self.assertGreater(len(docs), 50)
        for path in docs:
            with self.subTest(file=path.name):
                text = ' '.join(path.read_text(encoding='utf-8').split())
                self.assertNotIn('wip: autopilot recovery', text)
        for name, heading in (('recovery.md', '### Exact Resume Lost'),
                              ('driver.md', '### Resume and Recovery')):
            body = self.section(name, heading)
            self.assertIn('no commit, no rebase and no plan edit', body)
            self.assertIn('exact resume lost: ', body)

    def test_the_orchestrator_recovers_the_flow_with_flow_recover(self):
        body = self.section('orchestrator.md', '## Recover the Flow')
        for text in ('It changes the flow in two cases only:',
                     'A decision model whose job names a gone plugin path gets a new `job.md` and '
                     'starts again.', 'A flow whose conductor the watchdog gave up goes on to its end'):
            self.assertIn(text, body)
        self.assertIn('Write no command by hand', body)
        self.assertIn('exact resume lost: <reason>', body)
        self.assertIn('run `AP flow conduct --flow <flow>` in the background', body)
        self.assertNotIn('flow status', body)
        self.assertIn('| `LOST`, `QUIET WORKER` | Run `AP flow recover --flow <flow>`',
                      self.section('orchestrator.md', '## Watch the Flow'))

    def test_the_orchestrator_knows_every_text_of_flow_recover(self):
        body = self.section('orchestrator.md', '## Recover the Flow')
        for word, module in RECOVER_WORDS.items():
            with self.subTest(word=word):
                self.assertIn(word, (PACKAGE / module).read_text(encoding='utf-8'))
                self.assertIn(word, body)
        text = self.text('orchestrator.md')
        for word in WORKER_WORDS:
            with self.subTest(word=word):
                self.assertNotIn(word, text, 'a text of the old worker path')

    def test_recovery_md_has_every_action_of_flow_recover(self):
        code = (PACKAGE / 'recover.py').read_text(encoding='utf-8')
        body = self.section('recovery.md', '## After a Kill')
        self.assertIn('AP flow recover --flow <flow>', body)
        self.assertIn('for a run and for a plan session', body)
        for action in RECOVER_ACTIONS:
            with self.subTest(action=action):
                self.assertIn(f"'{action}'", code)
                self.assertIn(f'`{action}`', body)
        # the action of a side task comes from recoverchat.py
        self.assertIn("'side'", (PACKAGE / 'recoverchat.py').read_text(encoding='utf-8'))
        self.assertIn('`side`', body)
        table = self.section('recovery.md', '## Flows, Workers and Conflicts')
        for problem in ('The chat ends while the flow runs', '`LOST session`',
                        '`flow next` reports `QUIET WORKER`'):
            row = next(r for r in self.text('recovery.md').splitlines()
                       if r.startswith('|') and problem in r)
            with self.subTest(problem=problem):
                self.assertIn('`AP flow recover --flow <flow>`', row)
                self.assertIn(' '.join(row.split()), table)

    def test_the_restored_state_is_for_a_lost_session_only(self):
        from autopilot_driver.supervisor import restore
        body = self.section('recovery.md', '### What a Resume Restores')
        self.assertIn('For a lost session only', body)
        self.assertIn('`stopped` or `failed` restores nothing', body)
        for part in ('| Limit wait |', '| Queued stop |', '| Open prompt |', '| Counters |'):
            self.assertIn(part, body)
        driver = self.section('driver.md', '### Resume and Recovery')
        for key in restore.RESTORED_KEYS:
            with self.subTest(key=key):
                self.assertIn(f'`{key}`', driver)

    def test_monitoring_resumes_a_run_or_a_plan_session(self):
        body = self.section('monitoring.md', '### A Lost Supervisor')
        self.assertIn('`AP resume <session>` takes a run or a plan session', body)

    def test_resume_takes_a_plan_session_in_the_control_reference(self):
        body = ' '.join(self.text('control.md').split())
        self.assertIn('`AP resume <session>` (a run or a plan session)', body)
        self.assertIn('AP flow recover --flow <flow>', body)

    def test_the_readme_has_the_recovery_commands_and_the_restored_state(self):
        readme = (ROOT / 'plugin/README.md').read_text(encoding='utf-8')
        rows = [r for r in readme.splitlines() if r.startswith('|')]
        command = next(r for r in rows if r.startswith('| `flow recover` |'))
        for action in RECOVER_ACTIONS:
            with self.subTest(action=action):
                self.assertIn(f'`{action}`', command)
        self.assertIn('a run or a plan session', next(r for r in rows
                                                      if r.startswith('| `resume` |')))
        self.assertIn('`AP flow recover`', next(r for r in rows
                                                if r.startswith('| A session is lost |')))
        body = self.section(ROOT / 'plugin/README.md', '### After a Kill')
        self.assertIn('AP flow recover --flow <flow>', body)
        self.assertIn('AP resume <session>', body)
        for part in ('A usage-limit wait', 'A queued "stop after this task"', 'An open question',
                     'The restart counters'):
            with self.subTest(state=part):
                self.assertIn(f'| {part} |', body)
        self.assertIn('`stopped` or `failed` restores nothing', body)
        self.assertIn('exact resume lost: <reason>', body)

    def test_the_code_layout_has_the_recovery_modules(self):
        levels = layout_levels()
        self.assertLess(levels['recover'], levels['flowwatch'])  # it imports flowwatch
        self.assertLess(levels['recovertext'], levels['recover'])  # it imports recover
        self.assertLess(levels['flowwatch'], levels['flowtext'])  # no cycle: flowtext is below
        self.assertLess(levels['supervisor'], levels['questions'])  # restore imports questions
        table = self.section('driver.md', '## Code Layout')
        for path in package_modules():
            name = path.relative_to(PACKAGE).as_posix()
            if name != '__init__.py':
                with self.subTest(module=name):
                    self.assertIn(f'| `{name}` |', table)


class WatchdogDocs(unittest.TestCase):
    """The references and the README describe the watchdog as the code has it."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

    def test_driver_md_has_each_watchdog_command(self):
        documented = {' '.join(words) for words, _ in documented_commands()}
        commands = subparsers(subparsers(build_parser())['watchdog'])
        self.assertEqual({c for c in documented if c.startswith('watchdog ')},
                         {f'watchdog {name}' for name in commands})

    def test_driver_md_has_the_fixed_values(self):
        from autopilot_driver import watchdog
        body = self.section('driver.md', '### The Watchdog')
        for row in (f'| {watchdog.CHECK_S // 60} min | From one check to the next |',
                    f'| {watchdog.START_GRACE_S // 60} min | A younger session starts now',
                    f'| {watchdog.LIMIT_MARGIN_S // 60} min | Margin after the reset',
                    f'| {watchdog.CHILD_TIMEOUT_S // 60} min | Longest time of the `resume`',
                    f'| {watchdog.MAX_RESTARTS} | Restarts with no progress',
                    f'| {watchdog.MAX_CRASHES} | Crashes of the child',
                    f'| {watchdog.IDLE_S // 60} min | The watchdog ends'):
            with self.subTest(row=row):
                self.assertIn(row, body)

    def test_driver_md_has_the_state_files(self):
        from autopilot_driver import guard, watchdogjob
        body = self.section('driver.md', '### The Watchdog')
        for name in (f'sessions/<id>/{guard.GUARD_FILE}', f'sessions/<id>/{guard.MOVE_LOCK}',
                     *(f'watchdog/{name}' for name in (
                         'run.lock', 'state.json', 'watchdog.log', 'job.json', 'env.json',
                         'install.lock', 'errors.json', 'output.log'))):
            with self.subTest(file=name):
                self.assertIn(f'| `{name}` |', body)
        for name in watchdogjob.ENV_NAMES:
            with self.subTest(variable=name):
                self.assertIn(f'`{name}`', body)

    def test_driver_md_has_the_event_the_lock_and_the_crash_points(self):
        driver = self.text('driver.md')
        self.assertIn('`supervisor-restarted` (old, new', driver)
        self.assertIn('move.lock', self.section('driver.md', '### Journals and Step Markers'))
        hooks = self.section('driver.md', '### Test-Only Hooks')
        code = (PACKAGE / 'watchdog.py').read_text(encoding='utf-8')
        points = re.findall(r"crash_point\('([^']+)'\)", code)
        self.assertEqual(len(points), 2)
        for point in points:
            with self.subTest(point=point):
                self.assertIn(f'`{point}`', hooks)

    def test_the_chat_wake_cron_is_not_the_watchdog(self):
        docs = sorted((ROOT / 'plugin').rglob('*.md'))
        self.assertGreater(len(docs), 20)
        for path in docs:
            with self.subTest(file=path.name):
                text = ' '.join(path.read_text(encoding='utf-8').split())
                self.assertNotIn('watchdog cron', text.lower())
                self.assertNotIn('No automatic restart exists', text)
        self.assertIn('chat wake cron', self.section('control.md', '### The Watchdog'))
        self.assertIn('chat wake cron', self.text('hosts.md'))

    def test_the_readme_has_the_job_of_each_system_and_the_two_commands(self):
        body = self.section(ROOT / 'plugin/README.md', '### The Watchdog')
        for text in ('| macOS |', '| Linux |', '| Windows |', '`AP watchdog status`',
                     '`AP watchdog stop`'):
            with self.subTest(text=text):
                self.assertIn(text, body)

    def test_the_fixed_error_of_a_used_budget_has_its_recovery_row(self):
        from autopilot_driver import watchdog
        self.assertIn(f'| `the watchdog restarted this work {watchdog.MAX_RESTARTS} times with no '
                      'progress` |', self.section('recovery.md', '## Known Problems'))


class FlowEndAndNetworkDocs(unittest.TestCase):
    """The README and driver.md describe the end of a flow, a lost network and an idle flow."""

    text, section = RecoveryDocs.text, RecoveryDocs.section
    README = ROOT / 'plugin/README.md'

    def test_the_readme_has_the_done_state_and_the_completed_epics(self):
        from autopilot_driver import layout
        body = self.section(self.README, '## The End of a Flow')
        for text in ('| The flow is `done` |', 'stops its watcher', '`AP flow done --flow <flow>`',
                     f'`{layout.DESIGNS_COMPLETED}/`', 'A new run, also after `AP resume`, opens it'):
            with self.subTest(text=text):
                self.assertIn(text, body)
        self.assertIn(f'| `{layout.DESIGNS_COMPLETED}/` |',
                      self.section(self.README, '## Docs Layout'))
        commands = self.section(self.README, '### Driver Commands')
        for command in ('flow done', 'mark-reported --flow'):
            with self.subTest(command=command):
                self.assertIn(f'| `{command}` |', commands)

    def test_the_readme_has_the_network_wait_and_the_idle_wake_up(self):
        from autopilot_driver import idlewake
        from autopilot_driver.supervisor import network
        body = self.section(self.README, '### Sleep and Network Loss')
        for text in (f'after {network.FIRST_PAUSE_S} seconds',
                     f'pauses of up to {network.LONGEST_PAUSE_S // 60} minutes',
                     f"After {retry.SHIPPED['network']['wait'] // 3600} hours with no progress",
                     f'After {idlewake.IDLE_S // 60} minutes the watchdog sends a wake line, then '
                     f'{idlewake.RESENDS} more, {idlewake.RESEND_S // 60} minutes apart',
                     f'no activity for {idlewake.OLD_S // 3600} hours', 'no restart used'):
            with self.subTest(text=text):
                self.assertIn(text, body)
        self.assertIn('| A wait for the network |', self.section(self.README, '### After a Kill'))

    def test_driver_md_has_each_state_of_a_flow_and_each_record_of_its_end(self):
        from autopilot_driver import flows
        start = next(line for line in self.text('driver.md').splitlines()
                     if line.startswith('| `flow start '))
        for name in ('active', *flows.QUIET_STATES, 'reported', 'reopened'):
            with self.subTest(name=name):
                self.assertIn(f'`{name}`', start)

    def test_driver_md_has_the_restart_rule_and_the_end_of_each_long_wait(self):
        policy = self.section('driver.md', '## Restart Policy')
        self.assertIn('| network | a network error of the Claude or Codex CLI |', policy)
        shown = {kind: retry.show(f'{kind}_wait', retry.SHIPPED[kind]['wait'])
                 for kind in waits.KINDS}
        for kind in ('network', 'usage'):
            self.assertIn(f'`{kind}_wait` ({shown[kind]})', policy)
        for heading, kind in (('## The Expired Login', 'login'), ('## The Lost Network', 'network')):
            self.assertIn(f'| Limit | `{kind}_wait` ({shown[kind]}) after the first loss',
                          self.section('driver.md', heading))
        report = ' '.join(self.section('driver.md', '## The `wait` Report').split())
        for text in (f"`no network for {shown['network']}` (`category: network`)",
                     f"`no claude login for {shown['login']}` (`category: login`",
                     f"`no reset of the usage limit for {shown['usage']}`"):
            with self.subTest(text=text):
                self.assertIn(text, report)
        for name in waits.PROBLEMS:  # the classes of the problem records
            with self.subTest(problem=name):
                self.assertRegex(self.text('driver.md'),
                                 rf'(?m)^\| [^|\n]*`{name}`[^|\n]* \| The story, `design` or `flow`')

    def test_driver_md_has_the_rule_of_an_agent_process_that_hangs(self):
        body = self.section('driver.md', '## The Hung Agent')
        for case in (agentproc.ENDED, agentproc.WORKS, agentproc.SILENT):
            self.assertIn(f'`{case}`', body)
        for step in ('agent', 'agent_exit'):
            value = retry.show(f'{step}_wait', retry.SHIPPED[step]['wait'])
            self.assertIn(f'`{step}_wait` ({value})', body)
        for text in (f'SIGKILL after {hang.GRACE_S} s', f'more than {hang.SLEEP_S} s between',
                     f'category `{hang.CATEGORY}`', 'event `agent-ended`', 'class `agent`'):
            with self.subTest(text=text):
                self.assertIn(text, body)
        self.assertIn(f'| {hang.CATEGORY} |', self.section('driver.md', '## Restart Policy'))
        for name, heading in (('monitoring.md', '## Failure Triage'),
                              ('recovery.md', '## Known Problems')):
            with self.subTest(file=name):
                self.assertIn('| `agent-ended` event', self.section(name, heading))

    def test_no_document_asks_the_user_for_a_far_reset(self):
        # the supervisor waits up to `usage_wait` and goes on by itself, also for a far reset
        for path in sorted((ROOT / 'plugin').rglob('*.md')):
            text = ' '.join(path.read_text(encoding='utf-8').split())
            with self.subTest(file=path.name):
                self.assertNotIn('LONG LIMIT', text)
                self.assertNotRegex(text, r'(?i)no network for 24 hours|\b6 h away|6 h \|')
        limits = self.section('limits.md', '## Long Limits: After the End of the Wait')
        self.assertIn('While the wait lasts, ask nothing', limits)
        self.assertIn('`usage_wait`', limits)

    def test_the_final_report_comes_at_each_end_complete_or_incomplete(self):
        # Story 8 of the retry epic: the chat reports each `FLOW done`. In a `complete` epic, a
        # conflict or a failed check after `done` is work to do, not an open item and not a question
        docs = {'../SKILL.md': (SKILLS / 'autopilot/SKILL.md'),
                'autopilot-design': (SKILLS / 'autopilot-design/SKILL.md'),
                'orchestrator.md': (SKILLS / 'autopilot/references/orchestrator.md'),
                'report.md': (SKILLS / 'autopilot/references/report.md')}
        for name, path in docs.items():
            text = re.sub(r'\s+', ' ', path.read_text(encoding='utf-8')).lower()
            for need in ('ready to merge', 'work to do', 'between `done` and the report',
                         'correct it first', '`complete`', '`incomplete`', '`result`'):
                with self.subTest(file=name, need=need):
                    self.assertIn(need, text)
        end = re.sub(r'\s+', ' ', self.section('orchestrator.md', '## End the Flow'))
        for need in ('work to do', 'at each end, `complete` or `incomplete`', '`◆ ready to merge',
                     'Correct nothing in its draft', 'When a flow is `stopped`',
                     'normal merge', 'Never rebase', 'never force a push',
                     'never write to the base branch', 'ask no question'):
            with self.subTest(end=need):
                self.assertIn(need, end)
        line = next(row for row in self.text('report.md').splitlines()
                    if row.startswith('**Pull request:**'))
        self.assertIn('`ready to merge`', line)
        self.assertIn('only the user can act', line)
        done = self.section('driver.md', '## The Done State')
        for need in ('The epic gate of the conductor', '`design publish` by hand',
                     'ready to merge', '| `complete` |', '| `incomplete` |', '| The end pass'):
            with self.subTest(done=need):
                self.assertIn(need, done)
        ended = self.section(self.README, '## The End of a Flow')
        self.assertIn('only when the request can merge', ended)
        self.assertIn('not an open item', ended)
        self.assertIn('`incomplete`', ended)

    def test_no_document_says_that_a_driver_question_waits_with_no_end(self):
        value = retry.show('answer_wait', retry.SHIPPED['answer']['wait'])
        intro = ' '.join(self.text('response-times.md').split('## Critical or Trivial')[0].split())
        for need in ('No question holds a flow with no end', '`answer_wait`', '`recovery = never`',
                     'SIMPLE flow, of the design stage or of the epic step', 'one time'):
            with self.subTest(need=need):
                self.assertIn(need, intro)
        for heading in ('### The Story Stages', '### The End Stages', '### The SIMPLE Stages'):
            with self.subTest(heading=heading):
                body = ' '.join(self.section('driver.md', heading).split())
                self.assertRegex(body, r'`recovery`.{0,40} last deadline|`answer_wait` '
                                       rf'\({value}\) is its last deadline')
        login = self.section('driver.md', '## The Expired Login')
        self.assertIn('`recovery` and `answer_wait` do not end it', login)
        for path in sorted(SKILLS.rglob('*.md')):
            text = ' '.join(path.read_text(encoding='utf-8').split())
            with self.subTest(file=path.relative_to(SKILLS).as_posix()):
                self.assertNotRegex(text, r'asks the user, with no timer|other story to go on has no '
                                          r'timer|has no recommendation and no timer: it waits')

    def test_each_heading_of_a_reference_is_there_once(self):
        # the references name a part by its heading
        for path in sorted(SKILLS.rglob('references/*.md')):
            text = re.sub(r'(?ms)^ *(`{3,}).*?^ *\1`*$', '', path.read_text(encoding='utf-8'))
            headings = re.findall(r'(?m)^#{1,6} .+$', text)
            with self.subTest(file=path.relative_to(SKILLS).as_posix()):
                self.assertEqual([h for h in headings if headings.count(h) > 1], [])


class AccountSwitchDocs(unittest.TestCase):
    """The references follow a change of the chat account, and never wait for the old reset."""

    text, section = RecoveryDocs.text, RecoveryDocs.section
    OUTCOMES = {'moved', 'blocked', 'held', 'failed', 'ended', 'long-limit'}

    def test_each_outcome_of_a_session_is_documented(self):
        from autopilot_driver import acctswitch as code
        self.assertEqual(self.OUTCOMES, {code.MOVED, code.BLOCKED, code.HELD, code.FAILED,
                                         code.ENDED, code.LONG_LIMIT})
        driver = self.section('driver.md', '### The Account Switch')
        chat = self.section('orchestrator.md', '## After an Account Change')
        for outcome in self.OUTCOMES:
            with self.subTest(outcome=outcome):
                self.assertIn(f'| `{outcome}` |', driver)
                self.assertIn(f'| `{outcome.upper()}` |', chat)

    def test_the_stored_keys_and_files_are_documented(self):
        from autopilot_driver import account, chataccount, switchreport
        old = {'claude_config_dir': '/a', 'codex_home': 'default', 'orca_profile': 'default',
               'account_id': 'unknown'}
        info = {}
        for record in (old, dict(old, claude_config_dir='/b')):
            chataccount.note_account(info, record, 'chat')
        self.assertIn('account_switch', info)
        record = self.section('driver.md', '## The Account Record')
        fields = [field for part in account.PARTS.values() for field in part]
        for name in (*info, *fields, chataccount.CHAT_ACCOUNT):
            with self.subTest(name=name):
                self.assertRegex(record, rf'[`{{ ]{re.escape(name)}[`,}}]')
        switch = self.section('driver.md', '### The Account Switch')
        for key in (*info['account_switch'], 'settled'):
            with self.subTest(key=key):
                self.assertIn(f'| `{key}` |', switch)
        for name in (chataccount.SWITCH_FILE, chataccount.MOVE_LOCK, switchreport.SEEN):
            with self.subTest(file=name):
                self.assertIn(f'{name}`', switch)

    def test_each_crash_point_of_the_switch_is_documented(self):
        from autopilot_driver import acctswitch, journal
        body = self.section('driver.md', '### The Account Switch After a Kill')
        self.assertEqual(re.findall(r'\| `(account-switch\.[^`]+)` \|', body), journal.crash_points(
            acctswitch.KIND, [f'{step}-<session>' for step in acctswitch.SWITCH_STEPS]))

    def test_a_chat_that_comes_back_checks_the_account_then_the_quota(self):
        rule = self.section('limits.md', '## Check the Account First')
        places = [rule.index(text) for text in (
            '1. **Account:** run `AP flow next --flow <flow> --timeout 0`',
            '2. **Quota:** run `AP quota-probe`',
            '3. **Continue:** run `AP flow recover --flow <flow>`')]
        self.assertEqual(places, sorted(places))
        for body in (rule, self.section('orchestrator.md', '## Reattach'),
                     self.section('recovery.md', '## After a Kill')):
            for part in ('new chat', '"Continue where you left off"', 'wake-up'):
                self.assertIn(part, body)
        for name in ('orchestrator.md', 'recovery.md', 'control.md'):
            with self.subTest(file=name):
                self.assertIn('"Check the Account First" in `limits.md`',
                              ' '.join(self.text(name).split()))

    def test_after_a_change_nobody_waits_for_the_old_reset(self):
        for name in ('orchestrator.md', 'recovery.md', 'control.md'):
            body = self.section(name, '## After an Account Change')
            with self.subTest(file=name):
                self.assertRegex(body, 'Do not wait for the reset of the old account')
                if name != 'control.md':  # it sends a long limit to the line of the block
                    self.assertIn('does not move by itself', body)
                    self.assertIn('`AP resume <session>`', body)
        for name in ('recovery.md', 'control.md'):
            with self.subTest(file=name):
                self.assertRegex(self.section(name, '## After an Account Change'),
                                 'Do not run [^.]*`AP resume`[^.]* that the driver moves')
        self.assertIn('It does not move by itself. Run `AP resume <session>`',
                      self.section('limits.md', '## Check the Account First'))
        self.assertIn('| `ACCOUNT CHANGED: <old> → <new> ...` |',
                      self.section('orchestrator.md', '## Watch the Flow'))

    def test_the_watcher_of_a_session_follows_its_new_id(self):
        self.assertIn('AP next <new id> --catch-up',
                      self.section('control.md', '## After an Account Change'))

    def test_the_report_has_one_line_for_each_change(self):
        self.assertIn('`switches`, one entry for each change of the chat account',
                      self.section('report.md', '## Gather'))
        line = next(x for x in self.text('report.md').splitlines()
                    if x.startswith('**Account change:**'))
        self.assertIn('one line for each entry of `switches`', line)

    def test_the_readme_has_the_change_in_short_form(self):
        body = self.section(ROOT / 'plugin/README.md', '### After an Account Change')
        self.assertIn('`AP resume <session>`', body)
        self.assertIn('never stores the id, the email or a token', body)

    def test_the_test_rules_name_the_temporary_home(self):
        rules = self.section(ROOT / 'AGENTS.md', '## Autopilot Test Isolation')
        self.assertIn('`tests/temp_home.py`', rules)
        self.assertTrue((ROOT / 'tests/temp_home.py').is_file())

    def test_no_test_replaces_the_sleep_of_the_time_module(self):
        # a subprocess that a test waits for sleeps with it too: under load that moves a fake clock
        shared = re.compile(r"patch\.object\(\s*(?:\w+\.)*time,\s*'sleep'|patch\('time\.sleep'")
        found = [path.name for path in sorted((ROOT / 'tests').glob('*.py'))
                 if shared.search(path.read_text(encoding='utf-8'))]
        self.assertEqual(found, [])
        self.assertIn('`own_sleep`', self.section(ROOT / 'AGENTS.md', '## Autopilot Test Isolation'))


class ChangeRequestDocs(unittest.TestCase):
    """driver.md and limits.md describe the change requests as the code has them (Story 13)."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

    def body(self):
        return self.section('driver.md', '## Change Requests')

    def test_the_section_has_each_state_reason_phase_and_field(self):
        from autopilot_driver import changerun, changes, conductrec
        body = self.body()
        for name in (*changes.REASONS, *conductrec.CHANGE_PHASES):
            with self.subTest(row=name):
                self.assertIn(f'| `{name}` |', body)
        for name in (*changes.STATES, *conductrec.CHANGE_DEFAULTS, changes.BLOCK, changerun.EVENT,
                     f'flows/<flow>/{changes.RECORD}', f'flows/<flow>/{changes.LOCK}',
                     f'flows/<flow>/{changerun.COPIES}/<id>/<story>.md',
                     f'at most {changes.TEXT_CHARS} characters'):
            with self.subTest(name=name):
                self.assertIn(name, body)

    def test_the_section_has_the_update_lines_of_the_code(self):
        from autopilot_driver import changes
        rows = changes.update_lines('flow-1', [
            {'id': 'c7', 'story': '3', 'state': 'recorded'},
            {'id': 'c7', 'story': '3', 'state': 'applied', 'task': 4},
            {'id': 'c7', 'story': '3', 'state': 'refused', 'reason': 'no-edit'}])
        self.assertEqual(len(rows), 3)
        for row, names in zip(rows, ((), (('Task 4', 'Task <n>'),),
                                     (('no-edit', '<reason class>'),))):
            for value, name in (('flow-1.c7', '<flow>.c<N>'), ('Story 3', 'Story <id>'), *names):
                row = row.replace(value, name)
            with self.subTest(row=row):
                self.assertIn(f'| `{row}` |', self.body())

    def test_the_section_has_each_crash_point(self):
        from autopilot_driver import changeresume, changerun
        points = (*changerun.CRASH_POINTS, *changeresume.CRASH_POINTS)
        self.assertEqual(sorted(set(re.findall(r'`(change\.[a-z]+)`', self.body()))),
                         sorted(points))

    def test_the_decision_model_has_the_row_of_plan_change(self):
        from autopilot_driver import changerun, decidejob
        self.assertTrue(decidejob.EVENTS[changerun.EVENT].skill)
        self.assertIn('| `plan-change` | `story`, `file` (the plan) | Not allowed | The plan '
                      'differs', self.section('driver.md', '## The Decision Model'))

    def test_limits_md_has_the_one_commit_before_a_resume(self):
        body = self.section('limits.md', '## The Session Resume')
        self.assertIn('it makes no commit before a restart', body)  # the rule stays
        self.assertIn('A change request of the user ("Change Requests" in `driver.md`) does both '
                      'on purpose', body)
        self.assertIn('makes one commit of the plan path for each change', body)
        self.assertIn('no session resume is lost. No fetch, pull, rebase or merge of the base '
                      'happens.', body)


# the modules that may name Orca, the terminal app: each one works without it too
ORCA_MODULES = {'wake', 'account', 'hostenv', 'probe', 'jobs', 'chataccount', 'cli', 'watchdog',
                'watchdogjob', 'wakeplan', 'wakecmd', 'supervisor/attention', 'doctor'}
# the tools of one agent host that a text can name with no other mark
HOST_TOOL_RE = re.compile(
    r'\b(AskUserQuestion|CronCreate|CronDelete|CronList|PushNotification|ScheduleWakeup|SendMessage|'
    r'TaskOutput|TaskStop|TodoWrite|ToolSearch|WebFetch|WebSearch|run_in_background|subagent_type|'
    r'apply_patch|exec_command|request_user_input|spawn_agent|update_plan|wait_agent|write_stdin)\b')
# a tool with a name of one common word counts as `Name` and as "the Name tool"
WORD_TOOL_RE = re.compile(r'`(Agent|Bash|Edit|Glob|Grep|Monitor|Read|Skill|Task|Write)`|'
                          r'\b(Agent|Bash|Edit|Glob|Grep|Monitor|Read|Skill|Task|Write) tool\b')
# `TwoWords` in a skill is a host tool, when it is no name of the driver and none of these examples
CODE_NAME_RE = re.compile(r'`([A-Z][a-z]+(?:[A-Z][a-z]+)+)`')
EXAMPLE_NAMES = {'SaveDigest', 'TriggerDigest'}
# the last column of a table in hosts.md that says what a host without the tool does
FALLBACK_HEADS = ('Fallback', 'When missing', 'Another host or terminal')


def host_tools(text, code):
    """The host tools that a skill or a reference names. code: the source of the driver."""
    found = set(HOST_TOOL_RE.findall(text))
    found.update(a or b for a, b in WORD_TOOL_RE.findall(text))
    found.update(name for name in CODE_NAME_RE.findall(text)
                 if name not in EXAMPLE_NAMES and not re.search(rf'\b{name}\b', code))
    for line in re.findall(r'(?m)^allowed-tools: (.+)$', text):
        found.update(name.strip() for name in line.split(','))
    return found


class LostDecisionDocs(unittest.TestCase):
    """The documents describe a decision whose record is lost, and the review findings of a job, as the
    code has them."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

    def test_the_driver_doc_has_each_state_and_reason_class(self):
        from autopilot_driver import decide, decidecheck, decidejob, decidelaunch, decidelost
        body = self.section('driver.md', '## The Decision Model')
        lost = self.section('driver.md', '### A Lost Decision Record')
        for state in (decidelost.UNREADABLE, decidelaunch.CLOSED, decidelaunch.UNRECOVERED):
            with self.subTest(state=state):
                self.assertIn(f'| `{state}` |', lost)
        pointer = body.split('| `replaced.json` |', 1)[1].split('| ', 2)[2]
        question = body.split('**The driver question.**', 1)[1].split('**The debug commands.**')[0]
        classes = body.split('These reason classes settle at once', 1)[1].split('A result file')[0]
        for where, names in ((pointer, decidelaunch.POINTER_STATES), (classes, decide.NO_RETRY),
                             (question, decidecheck.REFUTED + decidecheck.NEEDS_USER)):
            for name in names:
                with self.subTest(name=name):
                    self.assertIn(f'`{name}`', where)
        self.assertIn(f'more than {decidejob.FINDINGS_LIMIT} characters of all findings', body)

    def test_each_document_names_the_modules_the_keys_and_the_findings_section(self):
        section = decidejob_heading()
        for path in (DRIVER_DOC, ROOT / 'AGENTS.md', ROOT / 'plugin/README.md'):
            text = path.read_text(encoding='utf-8')
            for name in ('`decidelost', '`decideask', '`record_retries`', '`record_retry_delay`',
                         section):
                with self.subTest(document=path.name, name=name):
                    self.assertIn(name, text)


def decidejob_heading():
    """The heading of the section of a job that holds the review findings."""
    from autopilot_driver import decidejob
    job = decidejob.findings_section([{'n': 1, 'severity': 'MAJOR', 'text': 'a finding'}])
    return re.search(r'^## (.+)$', job, re.MULTILINE)[1]


def fallback_rows(text):
    """The cells before the fallback, as one text, of each table row of hosts.md that has one."""
    head = None
    for line in text.splitlines():
        if not line.startswith('|'):
            head = None
            continue
        cells = [cell.strip() for cell in line.replace('\\|', '/').strip('|').split('|')]
        if head is None:
            head = cells[-1]
        elif head in FALLBACK_HEADS and cells[-1].strip('-— '):
            yield ' '.join(cells[:-1])


class AnyTerminalAndHost(unittest.TestCase):
    """Autopilot needs no Orca and no tool of one agent host."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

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

    def test_each_host_tool_has_a_row_with_a_fallback(self):
        code = '\n'.join(path.read_text(encoding='utf-8') for path in package_modules())
        rows = list(fallback_rows(self.text('hosts.md')))
        self.assertGreater(len(rows), 10)
        used = {}
        for path in sorted(SKILLS.rglob('*.md')):
            for name in host_tools(path.read_text(encoding='utf-8'), code):
                used.setdefault(name, path.relative_to(SKILLS).as_posix())
        # no `SendMessage` since Story 14: no chat continues a worker subagent
        self.assertLess({'Agent', 'AskUserQuestion', 'Bash', 'CronDelete', 'run_in_background'},
                        set(used))
        self.assertNotIn('SendMessage', used)
        for name, path in sorted(used.items()):
            with self.subTest(tool=name, named_in=path):
                self.assertTrue(any(re.search(rf'\b{name}\b', row) for row in rows),
                                f'hosts.md has no row with a fallback for {name}')

    def test_the_finder_of_host_tools(self):
        text = ('---\nallowed-tools: Bash, CronCreate\n---\nUse `NewHostTool`, the Agent tool or '
                '`Monitor`; run it with run_in_background. Read the file. `FlowError` and '
                '`SaveDigest` are no tools.')
        self.assertEqual(host_tools(text, 'class FlowError'), {
            'Bash', 'CronCreate', 'NewHostTool', 'Agent', 'Monitor', 'run_in_background'})
        table = ('| Tool | Use | Fallback |\n|---|---|---|\n| A | x | plain text |\n| B | x | — |\n'
                 '\n| Tool | Use |\n|---|---|\n| C | x |\n')
        self.assertEqual(list(fallback_rows(table)), ['A x'])

    def test_the_documents_say_that_any_terminal_works(self):
        for path in (ROOT / 'plugin/README.md', *(SKILLS / 'autopilot/references' / name for name
                     in ('hosts.md', 'control.md', 'recovery.md'))):
            with self.subTest(file=path.name):
                text = ' '.join(path.read_text(encoding='utf-8').split())
                self.assertRegex(text, r'(?i)\bany terminal\b[^.]*\.?[^.]*Orca is optional')

    def test_the_lifetime_check_ends_a_chat_of_any_host(self):
        steps = self.section('recovery.md', '## Checking What Survives the End of a Chat')
        self.assertRegex(steps, r'2\. End the chat, [^.]*for example [^.]*switch the profile in Orca')
        self.assertTrue(probe.NEXT_STEP.startswith('End this chat (for example in Orca: '))

    def test_the_repository_rules_have_the_host_table(self):
        rules = self.section(ROOT / 'AGENTS.md', '## Large Helper Scripts')
        self.assertIn('the `HOSTS` table of `hostenv.py`', rules)
        self.assertIn('a row with a fallback in `hosts.md`', rules)

    def test_hosts_md_says_how_to_add_a_host(self):
        body = self.section('hosts.md', '## Add a New Host')
        for field in hostenv.Host._fields:
            with self.subTest(field=field):
                self.assertIn(f'| `{field}` |', body)
        self.assertIn('works with no change', body)
        self.assertIn('Change no other code', body)
        self.assertIn('`HOSTS` in `cli/autopilot_driver/hostenv.py`', body)


# each report for the user and the places that make it: the path
# from the folder of report.md, and the part that links to the rule (None: the part before the first)
REPORTS = {
    'Explanation of an epic (design) or a plan': (
        ('orchestrator.md', '## The Design-Review Question'),
        ('driver.md', '### The Conductor'),
        ('driver.md', '### The SIMPLE Stages'),
        ('../../autopilot-design/SKILL.md', '## Step 2 — Watch the Design Stage'),
        ('../../autopilot-plan/SKILL.md', '## Step 4 — Relay Until Done'),
        ('monitoring.md', '## Unattended Defaults')),
    'Final report': (
        ('orchestrator.md', '## End the Flow'),
        ('driver.md', '### The Terminal Flow'),
        ('../SKILL.md', '## Step 6 — Report'),
        ('../../autopilot-design/SKILL.md', '## Step 3 — End the Flow'),
        ('../../autopilot-plan/SKILL.md', '## Step 6 — Hand Over'),
        ('../../autopilot-run/SKILL.md', '## Step 5 — Final Report')),
    'Report of a setup': (
        ('preflight.md', '## Running Setup From Another Skill'),
        ('../../autopilot-setup/SKILL.md', '## Stage 7 — Final Check'),
        ('../../autopilot-setup/references/final-check.md', '## Setup Is Complete')),
    'Report of a failure or a recovery': (('recovery.md', '## Guardrails'),),
    'Report of a limit': (('limits.md', '## Long Limits: After the End of the Wait'),),
    'Report of a plan check': (('plan-check.md', '## Acting on the Verdict'),),
    'Report of a review': (('reviews.md', None),),
    '"What did it build?"': (('control.md', '## Mid-Run Requests'),)}
# the rows of the table that keep their own format
OTHER_TEXTS = {
    'Status of all stories': 'Its own short layout',
    'Update lines, questions, short answers and the pull request description':
    'Their own formats: they are not reports'}
REPORT_LINK_RE = re.compile(r'"Reports for the User" in `([^`]*report\.md)`')

# the start of each heading, field and table of the final report, in this order
FINAL_REPORT = (
    '# Autopilot report: <task in a few words>',
    '**Result:** done | partly done | failed | stopped · <branch> · <N> commits · <duration>',
    '**Owner actions:** one line for each entry of `owner_actions`',
    '**Epic:** <title> · `<design path>` · `epic/<slug>`',
    '**Pull request:** <link> into <base>',
    '**Worktree:** <path>',
    '**Account change:** <time> · <old> → <new>',
    '**Limit wait:** <waited_min> min',
    '**Decided without you:** <N> decisions',
    '## 1. Decided without you',
    '| When | Decision | Made by | Why | How to change it |',
    '## 2. Problems',
    '| Subject | What happened | Tries | Skipped work | State | Action |',
    '## 3. Goal and what was done',
    '**Goal:** one or two sentences',
    '**What was done:** explain and summarize the branch changes.',
    '### Summary',
    '### Explanation',
    '| Task | Status ✓/✗/– | What was done | Model and effort | Chosen by | Minutes | Commit |',
    '| Step | Model and effort | Chosen by |',
    '| Story | State | Plan | Pull request | Depends on |',
    '| Story | Conflict |',
    '| Story | Job | Commit | Tries | Result |',
    '| Story | Check | State | Required |',
    '| Story | Missing item | State |',
    '## Decision models',
    '| Event | Story | Model | Effort | Chosen by |',
    '## Backlog items added',
    '## 4. Open items')

# the layout of the status in monitoring.md: no report, so it stays short and the same
STATUS_EXAMPLE = '''
````markdown
2 of the 6 stories are done, and 2 are running. There are no open questions.

| # | Story | State | Now |
|---|---|---|---|
| 1 | Add the user table | ✅ done | PR #5 |
| 2 | Add the login page | ✅ done | PR #6 |
| 3 | Send the welcome mail | ▶ running | Task 3/8 |
| 4 | Show the profile | ▶ running | PR #8, waits for CI |
| 5 | Export the data | 🟢 ready | starts when a place opens |
| 6 | Release | ⏳ waiting | needs 3, 4, 5 |

```
3, 4, 5 ──▶ 6
```

**Note:** Each arrow points to a story that waits for the story before it.
Story 3 is the main blocker.
````
'''
STATUS_PARTS = ['First line', '`#`, `Story`', '`State`', '`Now`', 'Diagram', '**Note:**']


class ReportStyle(unittest.TestCase):
    """Each report for the user has one style, and its content stays."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

    def part(self, name, heading):
        """The lines under a heading, to the next heading of its level or above."""
        body = self.text(name).partition(f'\n{heading}\n')[2]
        self.assertTrue(body, f'{name} has no {heading!r}')
        return re.split(rf'(?m)^#{{1,{len(heading.split()[0])}}} ', body)[0]

    def fence(self, name, heading):
        """The first code block under a heading, as lines."""
        return self.text(name).split(f'\n{heading}\n', 1)[1].split('\n```', 2)[1].splitlines()[1:]

    def table(self):
        """The rows of the table of the rule: report -> its style and the files that make it."""
        rows = [[cell.strip() for cell in line.strip('|').split('|')]
                for line in self.part('report.md', '## Reports for the User').splitlines()
                if line.startswith('|')]
        self.assertEqual(rows[0], ['Report', 'Style', 'Made in'])
        return {name: (style, files) for name, style, files in rows[2:]}

    def test_each_skill_has_the_simplified_english_rule(self):
        skills = sorted(SKILLS.glob('*/SKILL.md'))
        self.assertEqual([path.parent.name for path in skills], [
            'autopilot', 'autopilot-design', 'autopilot-plan', 'autopilot-run', 'autopilot-setup'])
        for path in skills:
            with self.subTest(skill=path.parent.name):
                self.assertTrue(self.section(path, '## Output Language').startswith(
                    'Write all text for the user in ASD-STE100 Simplified Technical English:'))

    def test_the_rule_has_the_style_and_every_report(self):
        rule = self.section('report.md', '## Reports for the User')
        for text in ('Ask the host to explain and summarize the subject in plain language.',
                     'Choosing a Skill by Its Task', 'ASD-STE100 Simplified Technical English',
                     'The content of a report stays as its file says',
                     'The length follows the size of the subject. A small report has a few bullets '
                     'and one short explanation', 'With `decide = 0`, skip the explanation before '
                     'implementation. Show the draft summary if the review needs user input.'):
            with self.subTest(text=text):
                self.assertIn(text, rule)
        table = self.table()
        self.assertEqual(list(table), [*REPORTS, *OTHER_TEXTS])
        for name, places in REPORTS.items():
            style, files = table[name]
            with self.subTest(report=name):
                self.assertTrue(style.startswith('Explain and summarize'), style)
                self.assertEqual(set(re.findall('`([^`]+)`', files)), {path for path, _ in places})
        self.assertIn('"Decided without you" stays the first numbered part',
                      table['Final report'][0])
        for name, style in OTHER_TEXTS.items():
            with self.subTest(text=name):
                self.assertEqual(table[name][0], style)

    def test_each_report_links_to_the_rule(self):
        target = (SKILLS / 'autopilot/references/report.md').resolve()
        for report, places in REPORTS.items():
            for name, heading in places:
                with self.subTest(report=report, file=name, part=heading):
                    body = (self.section(name, heading) if heading else
                            ' '.join(self.text(name).split('\n## ', 1)[0].split()))
                    self.assertRegex(body, REPORT_LINK_RE)
                    folder = (target.parent / name).resolve().parent
                    for path in REPORT_LINK_RE.findall(body):
                        if '/' in path:  # a name with no folder is a file of the references
                            self.assertEqual((folder / path).resolve(), target)

    def test_the_final_report_keeps_each_part_and_field_in_its_order(self):
        parts = self.section('report.md', '## The Final Report')
        order = [parts.index(part) for part in (
            'result and the actions of the user', '1. **Decided without you:**',
            '2. **Problems:**', '3. **Goal and what was done:**', '4. **Open items:**')]
        self.assertEqual(order, sorted(order))
        layout = self.fence('report.md', '## Layout')
        found = [line for line in layout if re.match(r'#|\||\*\*[^*]+:\*\*', line)]
        self.assertEqual(len(found), len(FINAL_REPORT), found)
        for line, start in zip(found, FINAL_REPORT):
            with self.subTest(part=start):
                self.assertTrue(line.startswith(start), line)
        text = ' '.join(' '.join(layout).split())
        for field in ('Every entry of `without_user`, none skipped, oldest first',
                      '"autopilot, not asked"', '"autopilot, no reply in <N> min"',
                      '"agent, trivial"', '"model router"', '"plan runner"', '"⚠ review"',
                      'the task as the user gave it, and the plan file path',
                      'One row for each entry of `decision_starts`',
                      'One line per item of `backlog`',
                      'One row for each entry of `problems`, none skipped',
                      'with its full command or link',
                      'When `checks_unread` is true',
                      'Only items that need the user',
                      'Do not repeat a row of "Problems" or a line of **Owner actions**'):
            with self.subTest(field=field):
                self.assertIn(field, text)

    def test_the_final_report_has_a_linked_summary_then_an_explanation(self):
        text = ' '.join(' '.join(self.fence('report.md', '## Layout')).split())
        self.assertIn('### Summary Short bullets, each with a link to the code. ### Explanation '
                      'A diagram of the changes, with a **Note:** under it. Then the important '
                      'parts, with links and tables.', text)
        self.assertIn('For "what was done", explain and summarize the branch changes',
                      self.section('report.md', '## Gather'))

    def test_the_pull_request_description_keeps_its_format(self):
        lines = self.fence('report.md', '## Pull Request Description')
        self.assertEqual([line for line in lines if line.startswith('## ')], [
            '## Goal', '## What changed', '## Tasks', '## Decided without the user'])
        self.assertIn('<the summarize bullets for the branch>', lines)

    def test_the_status_of_all_stories_keeps_its_short_layout(self):
        body = self.part('monitoring.md', '### The Status of All Stories')
        self.assertIn(STATUS_EXAMPLE, body)
        rules = body.split('| Part | Rule |\n|---|---|\n')[1].strip().splitlines()
        self.assertEqual([line.split(' | ')[0].lstrip('| ') for line in rules], STATUS_PARTS)
        self.assertIn('✅ done, ▶ running (planning, running, merging), 🟢 ready, ⏳ waiting, '
                      '⛔ blocked, ❌ failed', body)
        self.assertNotIn('explain-summarize', body)
        self.assertNotIn('Reports for the User', body)
        self.assertIn('Answer a status request in the layout of "The Status of All Stories" in '
                      '`references/monitoring.md`',
                      self.section('../SKILL.md', '## Step 5 — Watch and Relay'))

    def test_the_built_in_report_has_the_same_layout(self):
        body = self.part('hosts.md', '## Choosing a Skill by Its Task')
        self.assertIn('Call skills in the Autopilot plugin by name or follow their direct links.', body)
        self.assertIn('For an external skill, describe the task to the host in plain language.', body)
        self.assertIn('write the compact report below', body)
        self.assertNotIn('code-explainer', body)
        self.assertNotIn('SKILL.md', body)
        layout = [line.strip() for line in body.split('````')[1].splitlines() if line.strip()]
        self.assertEqual(layout, [
            'markdown', '# <plain title>', '<One or two sentences: what it is and why it matters.>',
            '## Summary', '- **[<main point>](<file>:<line>)**, <short explanation>.',
            '## Explanation', '### <important part>', '```', '<diagram>', '```',
            '**Note:** <what the diagram shows>', '<table, with links>'])
        flat = ' '.join(body.split())
        self.assertIn('Put a **Note:** under each diagram', flat)
        self.assertIn('The length follows the size of the subject: a small report has a few bullets '
                      'and one short explanation', flat)

    def test_installation_leaves_report_skill_selection_to_the_host(self):
        readme = (ROOT / 'plugin/README.md').read_text(encoding='utf-8')
        manifest = json.loads((ROOT / 'plugin/.claude-plugin/plugin.json').read_text(
            encoding='utf-8'))
        dependencies = {item['name'] for item in manifest.get('optionalDependencies', [])}
        self.assertNotIn('code-explainer', dependencies)
        self.assertNotIn('code-explainer', readme)


class InstallDocWindowsRows(unittest.TestCase):
    """The Windows install rows tell the chat to run PowerShell with `pwsh` first."""

    TOKENS = ('pwsh', 'powershell.exe', 'PSModulePath')

    def setUp(self):
        path = SKILLS / 'autopilot-setup/references/install.md'
        self.text = path.read_text(encoding='utf-8')

    def windows_rows(self):
        rows = [line for line in self.text.splitlines()
                if line.startswith('| Windows (PowerShell)')]
        self.assertEqual(len(rows), 2)
        return rows

    def test_both_windows_rows_name_the_shell_order_and_the_variable(self):
        rows = self.windows_rows()
        self.assertIn('ralphex', rows[0])
        self.assertIn('agrouter', rows[1])
        for row in rows:
            for token in self.TOKENS:
                with self.subTest(row=row[:40], token=token):
                    self.assertIn(token, row)

    def test_the_note_under_the_tables_has_the_shared_explanation_and_examples(self):
        head = '## Windows PowerShell Commands'
        self.assertEqual(self.text.count(head), 1)
        note = self.text.split(head, 1)[1].split('\n## ', 1)[0]
        for token in self.TOKENS:
            with self.subTest(token=token):
                self.assertIn(token, note)
        self.assertIn('# Git Bash', note)
        self.assertIn('```powershell', note)
        for row in self.windows_rows():
            self.assertIn('Windows PowerShell Commands', row)


# the docs with no text of the old worker path (Story 14), from the folder of the skills. Each task
# of the story adds the files that it cleans
# the references of task 5 of the story, which name no worker at all
NO_WORKER_DOCS = ('hosts.md', 'control.md', 'plan-revision.md', 'response-times.md', 'reviews.md',
                  'report.md')
GUARDED = ('autopilot/references/orchestrator.md', 'autopilot/references/monitoring.md',
           'autopilot/references/recovery.md', 'autopilot/references/limits.md',
           'autopilot/references/driver.md',
           'autopilot/SKILL.md', 'autopilot-plan/SKILL.md', 'autopilot-run/SKILL.md',
           *(f'autopilot/references/{name}' for name in NO_WORKER_DOCS),
           'autopilot-design/SKILL.md',
           'autopilot/references/docs-layout.md', 'autopilot/references/preflight.md',
           'autopilot/references/backlog.md', 'autopilot/references/plan-check.md',
           'autopilot/references/windows.md',
           *sorted(path.relative_to(SKILLS).as_posix()
                   for path in (SKILLS / 'autopilot-setup').glob('**/*.md')))
# a text that sends a worker to run a story step, write the epic or relay a plan prompt of an epic
# flow
WORKER_PHRASES = ('WORKER NEEDED', 'Story Worker', 'Design Worker', 'Final Worker', 'SIMPLE Worker',
                  'The Handoff', 'Restart a Worker', 'Route the Worker', 'story-worker')
GONE_RE = re.compile(r'\bno longer\b', re.I)  # a line that says that the old line is gone


def worker_texts(text):
    """(line number, phrase) for each phrase of the old worker path in the text, in any case. A
    `WORKER NEEDED` on a line that says that it no longer exists does not count."""
    return [(n, phrase) for n, line in enumerate(text.splitlines(), 1) for phrase in WORKER_PHRASES
            if phrase.lower() in line.lower()
            and not (phrase == 'WORKER NEEDED' and GONE_RE.search(line))]


class WorkerPathGuard(unittest.TestCase):
    """No guarded doc tells a worker to run a story step, write the epic or relay a plan prompt:
    the conductor does that work (Story 14)."""

    def test_no_guarded_doc_names_the_worker_path(self):
        for rel in GUARDED:
            with self.subTest(doc=rel):
                self.assertEqual(worker_texts((SKILLS / rel).read_text(encoding='utf-8')), [])

    def test_no_data_text_of_the_cli_names_the_worker_path(self):
        """The decision model and the design format moved into the CLI: the guard follows them."""
        for name in ('decision-model.md', 'design-format.md'):
            with self.subTest(data=name):
                self.assertEqual(worker_texts(resources.read_text(name)), [])

    def test_the_guard_finds_each_phrase(self):
        for phrase in WORKER_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertEqual(worker_texts(f'one line\nthen {phrase} here'), [(2, phrase)])
                # also in a sentence: "a story worker", "the design worker"
                self.assertEqual(worker_texts(f'then {phrase.lower()} here'), [(1, phrase)])

    def test_the_guard_covers_every_doc_of_the_skills(self):
        """The "Done when" of Story 14 names every text of the skills and the references."""
        docs = {path.relative_to(SKILLS).as_posix() for path in SKILLS.glob('*/**/*.md')}
        self.assertEqual(sorted(docs - set(GUARDED)), [])
        self.assertEqual(sorted(set(GUARDED) - docs), [])
        self.assertIn('autopilot-setup/SKILL.md', GUARDED)

    def test_a_line_that_says_the_old_line_is_gone_passes(self):
        self.assertEqual(worker_texts('The `WORKER NEEDED` line no longer exists.'), [])
        self.assertEqual(worker_texts('`WORKER NEEDED`\nno longer exists'), [(1, 'WORKER NEEDED')])
        self.assertEqual(worker_texts('The Handoff no longer exists.'), [(1, 'The Handoff')])


class DesignSkillDocs(unittest.TestCase):
    """The autopilot-design skill starts an epic flow and watches it: the runner writes the epic,
    and the skill keeps only the epic format, the story rules and the svtlv conversion (Story 14)."""

    def text(self, rel):
        return (SKILLS / 'autopilot-design' / rel).read_text(encoding='utf-8')

    def flat(self, rel):
        return ' '.join(self.text(rel).split())

    def data(self, name):
        """A text of the CLI (`data/` of the driver package): the format and the decision model."""
        return resources.read_text(name)

    def headings(self, rel):
        return [line for line in self.text(rel).splitlines() if line.startswith('## ')]

    def data_headings(self, name):
        return [line for line in self.data(name).splitlines() if line.startswith('## ')]

    def test_the_worker_mode_and_the_self_writing_steps_are_gone(self):
        skill = self.text('SKILL.md')
        self.assertEqual(self.headings('SKILL.md'), [
            '## Modes', '## Paths', '## Step 0 — Setup Gate', '## Step 1 — Start the Flow',
            '## Step 2 — Watch the Design Stage', '## Step 3 — End the Flow',
            '## Convert an svtlv Design', '## Rules', '## Output Language'])
        for gone in ('| Worker |', '| Inline |', 'AP flow claim', 'AP flow handoff',
                     'AP flow release', 'AP question wait', '--worker', 'epic-draft-',
                     'Clarifying Questions', 'The Draft', 'Write and Check the Epic',
                     'Hand-Over', 'handed-off', 'subagent, with a brief', 'driver_steps'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, skill)

    def test_the_template_text_is_gone_from_the_format(self):
        fmt = self.data('design-format.md')
        for gone in ('## The Template', '## Writing Each Part', '````markdown', '<Epic title>'):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, fmt)
        self.assertNotIn('Writing Each Part', self.data('decision-model.md'))
        self.assertNotIn('the template', self.data('decision-model.md'))

    def test_the_story_format_and_the_conversion_stay(self):
        self.assertEqual(self.data_headings('design-format.md'), [
            '## The Required Parts', '## Story Rules', '## The Story Table',
            '## Convert an svtlv Design'])
        fmt = ' '.join(self.data('design-format.md').split())
        for part in ('`### Story <id> — <title>`', '`**Depends on:**`', '`**Done when:**`',
                     'about ten tasks or fewer', '<!-- autopilot:steps -->',
                     'AP design check <file>', 'The waves are then'):
            with self.subTest(part=part):
                self.assertIn(part, fmt)
        convert = self.flat('SKILL.md').split('## Convert an svtlv Design', 1)[1]
        for part in ('"Convert an svtlv Design" in the text of `AP guide design-format`', 'AP design check <file>',
                     'verdict is `ready`', 'format fix', '`AP design review <file>`',
                     'A converted epic starts no flow yet',
                     'The design review is new work: follow `preflight.md` first'):
            with self.subTest(convert=part):
                self.assertIn(part, convert)
        model = ' '.join(self.data('decision-model.md').split(
            '\n## Convert an svtlv Design\n', 1)[1].split('\n## ', 1)[0].split())
        self.assertIn('`AP design review <file>` is in no job', model)

    def test_standalone_starts_the_flow_and_the_chat_watches(self):
        skill = self.flat('SKILL.md')
        modes = skill.split('## Modes', 1)[1].split('## Paths', 1)[0]
        for row in ('| Standalone |', '| Convert |', '| Decision model |'):
            with self.subTest(row=row):
                self.assertEqual(modes.count(row), 1)
        for part in ('`AP flow start --kind complex --task "<task>"`', '`ralphex --design`',
                     'The chat is the watcher'):
            with self.subTest(standalone=part):
                self.assertIn(part, modes.split('| Standalone |', 1)[1].split('| Convert |')[0])
        start = skill.split('## Step 1 — Start the Flow', 1)[1].split('## Step 2', 1)[0]
        self.assertIn('AP flow start --kind complex --task', start)
        self.assertIn('Start no subagent and no session for the flow', start)
        watch = skill.split('## Step 2 — Watch the Design Stage', 1)[1].split('## Step 3', 1)[0]
        for part in ('from "Watch the Flow" to "End the Flow"', '"Relay a Question"',
                     '"The Design-Review Question"', 'a decision model fixes it (`design-format`)',
                     '`AP change add`', 'The conductor writes `<flow_dir>/epic-explain.md`'):
            with self.subTest(watch=part):
                self.assertIn(part, watch)
        self.assertIn('The runner drafts the design and writes the approved epic.', skill)

    def test_the_paths_table_names_files_that_exist(self):
        paths = self.text('SKILL.md').split('\n## Paths\n', 1)[1].split('\n## ', 1)[0]
        found = re.findall(r'^\| [^|]+ \| `([^`]+)` \|$', paths, re.M)
        self.assertEqual([rel for rel in found if 'decision-model' in rel or 'design-format' in rel],
                         [])  # the two texts are in the CLI: `AP guide <topic>`, not a path
        for rel in found:
            with self.subTest(path=rel):
                self.assertTrue((SKILLS / 'autopilot-design' / rel).exists(), rel)


class OrchestratorDocs(unittest.TestCase):
    """The chat starts the flow and only watches it; the conductor does the work (Story 14)."""

    text, section = RecoveryDocs.text, RecoveryDocs.section
    SECTIONS = ('## Start the Flow', '## Keep the Base Checkout Clean', '## Safety',
                '## The Conductor', '## Watch the Flow', '## Relay a Question',
                '## The Design-Review Question', '## The Decision Model', '## Change Requests',
                '## Side Work', '## Recover the Flow', '## The Wake Path', '## Expired Login',
                '## After an Account Change', '## Inline Mode', '## End the Flow',
                '## Stop the Flow', '## Reattach')
    REMOVED = ('## Start a Worker', '### The Story Worker Agent', '### Route the Worker',
               '## Restart a Worker', '## The Handoff', '## Parallel Stories')

    def headings(self):
        return [line for line in self.text('orchestrator.md').splitlines()
                if line.startswith('#') and not line.startswith('# ')]

    def test_the_sections_are_there_in_order_and_the_worker_sections_are_gone(self):
        self.assertEqual(self.headings(), list(self.SECTIONS))
        for heading in self.REMOVED:
            with self.subTest(heading=heading):
                self.assertNotIn(f'\n{heading}\n', self.text('orchestrator.md'))

    def test_the_chat_starts_the_flow_and_watches_flow_next(self):
        intro = ' '.join(self.text('orchestrator.md').split('\n## ', 1)[0].split())
        for words in ('It starts the flow and then only watches it',
                      'The chat starts no subagent for the flow',
                      # the settled answer of Q28
                      '`flow recover` reports a lost session and a dead conductor, and the '
                      'watchdog starts the conductor again'):
            with self.subTest(words=words):
                self.assertIn(words, intro)
        start = self.section('orchestrator.md', '## Start the Flow')
        self.assertIn('records the result once and starts the conductor', start)
        self.assertIn('The conductor checks the plan and continues from the explanation', start)
        self.assertIn('Run `AP flow next --flow <flow>` in the background',
                      self.section('orchestrator.md', '## Watch the Flow'))
        self.assertIn('The chat has one role: the watcher',
                      self.section('orchestrator.md', '## Inline Mode'))
        self.assertNotIn('both roles', self.text('orchestrator.md'))

    def test_the_decision_model_runs_with_no_chat(self):
        from autopilot_driver import decidejob, decideroute
        body = self.section('orchestrator.md', '## The Decision Model')
        for words in ('headless `claude -p` (Claude Code) or `codex exec` (Codex), not a subagent',
                      'A host with no subagents uses the same CLI of the executor',
                      'The driver starts it, never the chat',
                      'The driver routes each start with agrouter',
                      'The model still runs, so do nothing else'):
            with self.subTest(words=words):
                self.assertIn(words, body)
        for event in sorted(decidejob.EVENTS):
            with self.subTest(event=event):
                self.assertIn(f'`{event}`', body)
        line = decideroute.warning_line(
            {'flow': '<flow>', 'ref': '<flow>.d<N>', 'event': '<event>'}, '<class>')
        self.assertIn(line, body)

    def test_the_chat_records_a_change_request(self):
        from autopilot_driver import changes
        body = self.section('orchestrator.md', '## Change Requests')
        self.assertIn('AP change add --flow <flow> [--step <id>] --text "<the request of the user>"',
                      body)
        lines = changes.update_lines('<flow>', [
            {'id': 'c<N>', 'story': '<id>', 'state': 'recorded'},
            {'id': 'c<N>', 'story': '<id>', 'state': 'applied', 'task': '<n>'},
            {'id': 'c<N>', 'story': '<id>', 'state': 'refused', 'reason': '<reason class>'}])
        self.assertEqual(len(lines), 3)
        for line in lines:
            with self.subTest(line=line):
                self.assertIn(f'| `{line}` |', body)
        self.assertIn('"Mid-Run Requests" in `control.md`', body)
        self.assertIn('| `• Change ...`, `✓ Change ...`, `✗ Change ...` | Post it in the block, with '
                      'the other update lines', self.section('orchestrator.md', '## Watch the Flow'))

    def test_the_chat_stops_its_loop_when_a_terminal_takes_over(self):
        from autopilot_driver import termlease
        who = {'kind': termlease.TERMINAL, 'owner': 'terminal:<pid>', 'live': True}
        said = termlease.chat_takeover_text('<flow>', who)
        rule = self.section('orchestrator.md', '## Watch the Flow')
        row = '| `a newer watch took over`, then `a terminal (...) watches it now` | Stop the loop: '
        self.assertIn(row + 'do not run `flow next` again.', rule)
        self.assertIn(said.partition(' To take')[0],
                      self.section('driver.md', '### The Terminal Flow'))
        for words in ('watches it now', 'AP flow next --flow <flow>'):  # the text and the rule agree
            with self.subTest(words=words):
                self.assertIn(words, said)
                self.assertIn(words, rule)
        self.assertIn('leave the flow to the terminal', rule)

    def test_the_skill_runs_the_flow_on_the_driver(self):
        skill = (SKILLS / 'autopilot/SKILL.md').read_text(encoding='utf-8')
        front = skill.split('---', 2)[1]
        self.assertIn('the conductor of the driver does every step with no subagent', front)
        self.assertNotIn('worker', front)
        body = skill.split('---', 2)[2]
        for heading in ('## Step 3 — SIMPLE Path', '## Step 4 — COMPLEX Path'):
            with self.subTest(step=heading):
                part = self.section('../SKILL.md', heading)
                self.assertIn('The conductor', part)
                self.assertNotIn('worker', part)
        self.assertIn('a change of the plan goes to `AP change add`',
                      self.section('../SKILL.md', '## Step 5 — Watch and Relay'))
        self.assertIn('start no subagent for it', ' '.join(body.split()))


class ProgressBlockDocs(unittest.TestCase):
    """The chat posts all update lines of one return in ONE `text` block (user change c1): the
    table of "Watch the Flow", the three documents of the chat and the references of the driver
    say the same, and they match the markers that the CLI prints."""

    text, section = RecoveryDocs.text, RecoveryDocs.section
    # the first cell of a table row of "Watch the Flow", for the lines inside the block and for the
    # action lines outside it
    IN_BLOCK = ('`[Story 3: UserService · run] ...` or `[plan] ...`',
                '`Story 3: UserService: planning → running`',
                '`• Change ...`, `✓ Change ...`, `✗ Change ...`', '`⏱ <qid> no reply ...`',
                '`⏩ ... (decide = 0)`', '`ACCOUNT CHANGED: <old> → <new> ...`',
                '`⏸ The <tool> login does not work any more ...`')
    OUTSIDE = ('`LOST`, `QUIET WORKER`', '`LIMIT (...)`',
               '`WAKE: the usage limit reset ...`', '`FLOW stopping → stopped`',
               '`FLOW done ...`', '`NO NEWS`', '`SIDE s1 started ...`, `SIDE s1 ended ...`',
               '`waiting for you: <qid> (worker <label>)` in the flow line, or ` · waiting for you: '
               '<qid>` in an update tag')
    # the same rule in each of the three documents of the chat, as a pattern on the one-line text
    RULE = (r'(?i)\bone (fenced )?`text` (code )?block',
            r'1 to 3 short plain sentences below',
            r'question (still )?(comes|stays) last')

    def rows(self):
        body = self.text('orchestrator.md').partition('\n## Watch the Flow\n')[2]
        table = re.split(r'\n## ', body)[0]
        rows = {}
        for line in table.splitlines():
            cells = [cell.strip() for cell in line.strip().strip('|').split(' | ', 1)]
            if line.startswith('| `') and len(cells) == 2:
                rows[cells[0]] = cells[1]
        return rows

    def documents(self):
        return {'orchestrator.md': self.section('orchestrator.md', '## Watch the Flow'),
                'SKILL.md': self.section('../SKILL.md', '## Step 5 — Watch and Relay'),
                'monitoring.md': self.section('monitoring.md', '## Update Formats')}

    def test_each_block_line_says_block_and_none_says_one_line(self):
        rows = self.rows()
        for cell in self.IN_BLOCK:
            with self.subTest(row=cell):
                self.assertIn(cell, rows)
                self.assertIn('in the block', rows[cell])
        for cell in self.OUTSIDE:
            with self.subTest(row=cell):
                self.assertIn(cell, rows)
                self.assertIn('outside the block', rows[cell])
        flat = ' '.join(rows.values()) + ' '.join(rows)
        self.assertNotIn('as one line', flat)
        self.assertNotIn('Post nothing else for it', flat)

    def test_the_three_documents_hold_the_same_rule(self):
        for name, body in self.documents().items():
            for pattern in self.RULE:
                with self.subTest(doc=name, rule=pattern):
                    self.assertRegex(body, pattern)
        monitoring = self.documents()['monitoring.md']
        self.assertNotIn('Add no text around the block', monitoring)
        self.assertIn('Put nothing above the block', monitoring)
        self.assertIn('Never rewrite an update line into a sentence', monitoring)

    def test_the_example_has_a_block_two_sentences_and_a_question(self):
        body = self.text('orchestrator.md').partition('\n## Watch the Flow\n')[2]
        body = re.split(r'\n## ', body)[0]
        example = body.partition('````markdown\n')[2].partition('\n````\n')[0]
        block, _, after = example.partition('\n```\n')
        self.assertTrue(block.startswith('```text\n'))
        lines = block.splitlines()[1:]
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r'^Story \d+: .+: \w+ → \w+$')  # a story change line
        sentences, _, question = after.strip().partition('\n\n')
        self.assertEqual(len(re.findall(r'[.?!](\s|$)', sentences)), 2)
        self.assertTrue(question.startswith('<the question'))

    def test_the_reference_matches_the_markers_of_the_cli(self):
        from autopilot_driver import updateblock
        driver = self.text('driver.md')
        for marker in (updateblock.OPEN_MARK, updateblock.CLOSE_MARK):
            with self.subTest(marker=marker):
                self.assertIn(marker, driver)
        self.assertIn(updateblock.OPEN_MARK, self.section('driver.md', '## The `next` Report'))
        self.assertNotIn('with `--worker` they stay plain lines', driver)
        self.assertIn('The `Stop` hook checks the layout once for each turn',
                      self.documents()['orchestrator.md'])

    def test_control_md_describes_the_layout_check_of_the_stop_hook(self):
        body = self.section('control.md', '### Hooks (Claude Code, Codex)')
        for words in ('outside a fenced `text` block', 'inside a fenced code block',
                      'at most once for the layout', 'in one block, as the last message',
                      '`AP flow next`'):
            with self.subTest(words=words):
                self.assertIn(words, body)
        row = next(r for r in self.text('driver.md').splitlines() if r.startswith('| `hook prompt'))
        for words in ('every line of the update block', 'outside a block',
                      'post the lines again in one `text` block'):
            with self.subTest(words=words):
                self.assertIn(words, row)


class WorkerFilesGone(unittest.TestCase):
    """The worker brief, the story worker agent and its test are gone (Story 14); each rule that a
    chat or the driver still needs is in the doc that owns it."""

    GONE = ('plugin/skills/autopilot/references/worker.md', 'plugin/agents/story-worker.md',
            'tests/test_autopilot_story_worker.py')
    HOST_FILES = {'AGENTS.md', 'CLAUDE.md', 'README.md', 'SKILL.md'}
    text, section = RecoveryDocs.text, RecoveryDocs.section

    def test_the_three_files_are_gone(self):
        for rel in self.GONE:
            with self.subTest(path=rel):
                self.assertFalse((ROOT / rel).exists())

    def test_each_reference_that_a_skill_names_exists(self):
        names = {path.name for path in SKILLS.glob('*/references/*.md')}
        skills = sorted(SKILLS.glob('*/SKILL.md'))
        self.assertEqual(len(skills), 5)
        for skill in skills:
            text = skill.read_text(encoding='utf-8')
            for rel in SKILL_PATH_RE.findall(text):  # a path from the folder of the skill
                if 'references/' in rel:
                    with self.subTest(skill=skill.parent.name, path=rel):
                        self.assertTrue((skill.parent / rel).is_file(), rel)
            for name in re.findall(r'`([\w-]+\.md)`', text):  # a bare name of a reference
                if name not in self.HOST_FILES:
                    with self.subTest(skill=skill.parent.name, name=name):
                        self.assertIn(name, names)

    def test_the_plan_and_run_skills_have_no_worker_mode(self):
        for name in ('autopilot-plan', 'autopilot-run'):
            text = (SKILLS / name / 'SKILL.md').read_text(encoding='utf-8')
            with self.subTest(skill=name):
                self.assertNotIn('## Worker Mode', text)
                self.assertNotIn('--worker', text)
                self.assertNotIn('flow handoff', text)
                self.assertIn('(the inline mode of a flow)', ' '.join(text.split()))

    def test_the_run_skill_keeps_the_place_and_the_publish(self):
        rel = '../../autopilot-run/SKILL.md'
        place = self.section(rel, '### Where the Run Works')
        for words in ('`<parent>/workspaces/<repo>/<Summary>`', '`recommended: null`',
                      '`--branch <name>`', '`use_worktree = true`', '`AP flow cleanup`'):
            with self.subTest(words=words):
                self.assertIn(words, place)
        publish = self.section(rel, '### Publish')
        for words in ('`AP publish <session> --body-file <file>`', '`draft_reasons`',
                      '`--mode push`', '`--mode off`', '`--draft`',
                      '`AP flow publish-choice --flow <flow>`', 'run the same command again'):
            with self.subTest(words=words):
                self.assertIn(words, publish)
        self.assertIn('("Where the Run Works" below)', self.text(rel))

    def test_the_host_reference_names_no_story_agent(self):
        text = self.text('hosts.md')
        for words in ('autopilot:story-worker', 'cacheTtl', 'Handoff of a wait'):
            with self.subTest(words=words):
                self.assertNotIn(words, text)


class HostAndControlDocs(unittest.TestCase):
    """The host, control, revision, timer, review and report references name the decision model
    and the change requests, and no worker (Story 14)."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

    def lines(self, name, heading):
        """The text under a heading with its lines (section() gives one line)."""
        body = self.text(name).partition(f'\n{heading}\n')[2]
        self.assertTrue(body, f'{name} has no {heading!r}')
        return re.split(rf'\n#{{1,{len(heading.split()[0])}}} ', body)[0]

    def test_the_docs_name_no_worker(self):
        for name in NO_WORKER_DOCS:
            text = self.text(name)
            for words in ('worker', 'Worker', 'handoff', 'Handoff', 'SendMessage', 'route-agent'):
                with self.subTest(doc=name, words=words):
                    self.assertNotIn(words, text)

    def test_the_decision_model_rows_of_hosts_md_have_a_fallback(self):
        body = self.section('hosts.md', '## The Decision Model')
        self.assertIn('`hostenv.HOSTS` table', body)
        self.assertIn('not a subagent', body)
        # each row has a fallback cell
        rows = list(fallback_rows(self.lines('hosts.md', '## The Decision Model')))
        self.assertEqual(len(rows), 3)
        claude = next(row for row in rows if row.startswith('Claude Code '))
        codex = next(row for row in rows if row.startswith('Codex '))
        none = next(row for row in rows if row.startswith('A host with no subagents '))
        for host in hostenv.HOSTS:  # the command of each row is the `headless` of the table
            if host.headless:
                row = claude if host.executor == 'claude' else codex
                with self.subTest(host=host.name):
                    self.assertIn(f"`{' '.join(host.headless)}`", row)
                    self.assertIn(f'`executor = {host.executor}`', row)
        self.assertIn('The same CLI of the executor: `claude -p` or `codex exec`', none)
        self.assertIn('The executor of the effective config selects the CLI, not the host of the '
                      'chat', body)

    def test_hosts_md_has_no_worker_row_and_the_chat_waits(self):
        text = self.text('hosts.md')
        for heading in ('## Long Waits of a Worker', '## Waits, Handoffs and Logins'):
            with self.subTest(gone=heading):
                self.assertNotIn(f'\n{heading}\n', text)
        row = next(line for line in text.splitlines() if line.startswith('| Subagents '))
        self.assertIn('A flow uses no subagent: its conductor runs each step', row)
        waits = self.section('hosts.md', '## Long Waits of the Chat')
        for words in ('`flow next`', 'Bash timeout 7200000 ms', 'poll the same process',
                      '60 when the limit is unknown'):
            with self.subTest(words=words):
                self.assertIn(words, waits)
        table = self.section('hosts.md', '## Waits and Logins')
        self.assertIn('| Start of a dead conductor ("Recover the Flow" in `orchestrator.md`) | '
                      'The watchdog starts it again. The chat starts no subagent |', table)
        self.assertIn('| Long waits | "Long Waits of the Chat" |', table)

    def test_control_md_sends_a_change_of_the_plan_to_a_change_request(self):
        body = ' '.join(self.section('control.md', '## Mid-Run Requests').split())
        self.assertIn('a change request (`AP change add`) is the first answer for "Fix X", '
                      '"Change task N", "skip task N" and "add a task"', body)
        self.assertIn('The manual path (stop after the task, edit the plan, resume) is only the '
                      'fallback: for a run with no flow, or when `change add` refuses and says to '
                      'use it', body)
        table = self.lines('control.md', '## Mid-Run Requests')
        for ask in ('"Fix X", "change this code"', '"Change task N", "skip task N", "add a task"'):
            with self.subTest(ask=ask):
                row = table.split(f'\n| {ask} |', 1)[1].split('\n', 1)[0]
                self.assertTrue(row.lstrip().startswith('In a flow: `AP change add`'), row)
                self.assertIn('The fallback:', row)
        text = self.text('control.md')
        self.assertNotIn('\n## Flows With Workers\n', text)
        self.assertIn('| A change of the plan: stop, edit, resume | `AP change add --flow <flow>` '
                      '("Mid-Run Requests") |', self.section('control.md', '## A Flow'))

    def test_the_decision_model_revises_the_plan_with_the_rules_of_the_file(self):
        body = ' '.join(self.section('plan-revision.md', '## A Change Request in a Flow').split())
        for words in ('the decision model revises the plan for a change request at the safe point',
                      'The rules of this file stay the rules of the model',
                      '"Event `plan-change`" in `AP guide decision-model`',
                      'Never uncheck a checked box and never delete finished work',
                      'A change that loses finished work is refused'):
            with self.subTest(words=words):
                self.assertIn(words, body)
        self.assertIn('## Event `plan-change`', resources.read_text('decision-model.md'))
        manual = ' '.join(self.section('plan-revision.md', '## Changing a Plan During a Run')
                          .split())
        self.assertIn('This manual path is the fallback', manual)

    def test_the_queue_timers_belong_to_the_conductor(self):
        body = ' '.join(self.section('response-times.md', '## The Queue Head Timer').split())
        self.assertIn('The queue timers belong to the conductor and the driver. The chat only '
                      'shows each question (`question shown`) and reads the reply', body)
        rows = self.section('response-times.md', '### Implement Without Asking')
        self.assertIn('| The conductor | A SIMPLE flow skips the explanation and the question', rows)
        self.assertIn('The flow waits for this answer.', self.text('response-times.md'))

    def test_the_review_questions_of_a_flow_go_to_the_conductor(self):
        body = ' '.join(self.section('reviews.md', '## Plan Review').split())
        for words in ('the conductor answers these questions with no chat',
                      'a decision model (the event `review-choice`)',
                      '`AP log --flow <flow> --kind decision --by user --text "rule: '
                      'skip-plan-review"`'):
            with self.subTest(words=words):
                self.assertIn(words, body)

    def test_the_report_lists_the_decision_model_starts(self):
        gather = ' '.join(self.section('report.md', '## Gather').split())
        self.assertNotIn('`subagents`', gather)
        self.assertIn('`decision_starts`, one entry for each start of a decision model', gather)
        for field in ('`model`', '`effort`', '`source`'):
            with self.subTest(field=field):
                self.assertIn(field, gather.split('`decision_starts`', 1)[1])
        layout = self.text('report.md').split('\n## Layout\n', 1)[1]
        part = layout.split('## Decision models\n', 1)[1].split('\n## ', 1)[0]
        self.assertIn('One row for each entry of `decision_starts`', part)
        self.assertIn('"None. No decision model started."', part)
        self.assertIn('## 1. Decided without you', layout)  # the list of the decisions stays


class DriverDocs(unittest.TestCase):
    """driver.md: the driver runs each flow itself, no flow has a worker, and the docs of the chat
    name the decision model and the change requests (Story 14)."""

    text, section = RecoveryDocs.text, RecoveryDocs.section
    # the texts of the old worker path and of the key `driver_steps` that driver.md no longer has
    GONE = ('internal switch', 'until Story 14', 'driver_steps', 'new-worker', 'worker_silent',
            'handed off', 'agent type', 'worker brief')

    def test_the_conductor_runs_each_flow_with_no_worker_of_the_chat(self):
        intro = ' '.join(self.text('driver.md').split('\n## ', 1)[0].split())
        for words in ('the driver runs each flow itself, with no worker of the chat',
                      # the settled answer of Q28
                      '`flow recover` reports a lost session and a dead conductor, and the '
                      'watchdog starts the conductor again',
                      'A flow no longer has the `WORKER NEEDED` line or a worker restart'):
            with self.subTest(words=words):
                self.assertIn(words, intro)
        text = self.text('driver.md')
        for words in self.GONE:
            with self.subTest(gone=words):
                self.assertNotIn(words, text)
        stages = self.section('driver.md', '### The Story Stages')
        self.assertIn('`flow recover` reports a lost session and a dead conductor', stages)
        self.assertIn('No chat starts a worker for it', stages)
        self.assertIn('queues again after the record is `done` starts a conductor again', stages)

    def test_flow_recover_gives_no_worker_item_but_one_start_for_a_lost_conductor(self):
        row = next(line for line in self.text('driver.md').splitlines()
                   if line.startswith('| `flow recover --flow ID'))
        for words in ('`its conductor runs it`', '`its conductor stopped`',
                      'reports a lost session and a dead conductor', 'Only the items of the chat '
                      'stay', '`AP flow conduct --flow ID`', 'a lost conductor'):
            with self.subTest(words=words):
                self.assertIn(words, row)
                if words.startswith('`its'):
                    self.assertIn(words.strip('`'), (PACKAGE / 'recover.py').read_text(
                        encoding='utf-8'))
        for words in ('`new-worker`', '`brief`', 'handoff'):
            with self.subTest(gone=words):
                self.assertNotIn(words, row)

    def test_the_handoff_is_gone_and_the_ci_wait_belongs_to_the_conductor(self):
        text = self.text('driver.md')
        self.assertNotIn('\n## The Handoff\n', text)
        body = self.section('driver.md', '## The CI Wait')
        self.assertIn('The conductor reads the checks of the pull or merge request of a story', body)
        self.assertIn('`flow next` reads no checks', body)
        # the end stages and recovery.md still point to it
        self.assertIn('"The CI Wait"', self.section('driver.md', '### The End Stages'))
        self.assertIn('"The CI Wait" in `driver.md`', self.text('recovery.md'))

    def test_an_epic_does_not_start_with_no_request_tool(self):
        body = self.section('driver.md', '### The End Stages')
        for words in ('`design start` (`designstart.start_epic`) refuses a repository with no '
                      '`gh` or `glab`: the epic needs the request tool at its start',
                      'An epic does not start with no tool',
                      'A tool that goes away after the start of the epic merges nothing'):
            with self.subTest(words=words):
                self.assertIn(words, body)
        self.assertNotIn('the path with no CI wait', body)
        # the decision of the story: the code keeps the refusal
        self.assertIn('publish_access(', (PACKAGE / 'designstart.py').read_text(encoding='utf-8'))

    def test_the_ci_wait_names_each_result_each_state_and_each_limit_of_the_code(self):
        body = self.section('driver.md', '## The CI Wait')
        results = body.split('### The Result of a Commit', 1)[1]
        for result in (*ciwait.MERGEABLE, 'failed', *ciwait.NO_PROOF):
            with self.subTest(result=result):
                row = re.search(rf'\| `{result}` \| [^|]+ \| (Yes|No) \|', results)
                self.assertTrue(row, 'the result has no row')
                self.assertEqual(row[1] == 'Yes', result in ciwait.MERGEABLE)
        host = body.split('### The Host Interface', 1)[1].split('### The Result', 1)[0]
        for state in (*cihost.OPEN, cihost.PASSED, cihost.FAILED, cihost.SKIPPED, cihost.CANCELLED,
                      cihost.NO_RUNNER):
            with self.subTest(state=state):
                self.assertIn(f'`{state}`', host)
        limits = [key for key in retry.EFFECTIVE
                  if key.startswith(('runner_', 'ci_', 'no_checks_', 'host_'))]
        self.assertEqual(len(limits), 7)
        for key in limits:
            with self.subTest(limit=key):
                self.assertIn(f'`{key}`', body)

    def test_the_end_stages_name_each_cause_of_a_story_with_no_proof(self):
        body = self.section('driver.md', '### The End Stages')
        causes = body.split('**A story with no proof.**', 1)[1].split('**The last look.**', 1)[0]
        for key in ('failed', *ciwait.NO_PROOF, ciwait.OTHER_HEAD, '`no_proof`', 'asks no question'):
            with self.subTest(cause=key):
                self.assertIn(key, causes)
        questions = body.split('**The driver questions.**', 1)[1].split('**The epic step.**', 1)[0]
        asked = re.findall(r'\| `([a-z-]+)` \| ', questions)
        self.assertEqual(sorted(asked), sorted(set(conductasks.ASKS) - {conductasks.CI}))

    def test_the_docs_name_the_decision_model_and_the_change_requests(self):
        for name in ('driver.md', 'hosts.md', 'orchestrator.md'):
            model = self.section(name, '## The Decision Model')
            for words in ('`claude -p`', '`codex exec`', 'Claude Code', 'Codex', 'no subagents',
                          'not a subagent'):
                with self.subTest(doc=name, model=words):
                    self.assertIn(words, model)
            change = self.section(name, '## Change Requests')
            for words in ('AP change add', 'safe point', 'recorded', 'applied', 'refused'):
                with self.subTest(doc=name, change=words):
                    self.assertIn(words, change)

    def test_the_commands_of_the_old_path_send_no_flow_to_them(self):
        text = self.text('driver.md')
        rows = {line.split('`')[1].split(' --')[0]: line for line in text.splitlines()
                if line.startswith('| `route-agent')}
        self.assertEqual(sorted(rows), ['route-agent'])
        self.assertIn('No flow starts a subagent', rows['route-agent'])
        # the chat worker claims are gone: no row, no parser
        for gone in ('| `flow claim', '| `flow release'):
            self.assertNotIn(gone, text)
        for command in ('claim', 'release'):
            self.assertNotIn(f"flow.add_parser('{command}'",
                             (PACKAGE / 'cli.py').read_text(encoding='utf-8'))


class FinderDocs(unittest.TestCase):
    """The docs that list the files of the plugin name the finder and its range file (Story 8), and
    the docs of the hooks and of the host rows name the one way that the plugin calls the CLI."""

    def test_the_docs_of_the_plugin_files_name_the_finder_and_the_range_file(self):
        docs = {'plugin/README.md': ROOT / 'plugin/README.md', 'driver.md': DRIVER_DOC}
        for name, path in docs.items():
            text = path.read_text(encoding='utf-8')
            for word in ('scripts/find_cli.py', 'scripts/cli-versions.json'):
                with self.subTest(doc=name, word=word):
                    self.assertIn(word, text)
        for rel in ('scripts/find_cli.py', 'scripts/cli-versions.json'):
            self.assertTrue((ROOT / 'plugin' / rel).is_file(), rel)

    def test_the_driver_doc_says_how_a_skill_and_a_hook_find_the_cli(self):
        text = ' '.join(DRIVER_DOC.read_text(encoding='utf-8').split())
        for words in ('`python3 <skill-dir>/../../scripts/find_cli.py where`',
                      'A skill runs it once and then runs the printed path directly',
                      '`hooks/hook.sh` runs `find_cli.py run hook <event>`',
                      'never runs a file of the repository',
                      'The plugin reads no file of `cli/` and runs no file of the checkout'):
            with self.subTest(words=words):
                self.assertIn(words, text)

    def test_the_hook_docs_name_the_three_events_and_the_finder(self):
        text = ' '.join((SKILLS / 'autopilot/references/control.md').read_text(
            encoding='utf-8').split())
        for words in ('`UserPromptSubmit`, `Stop` and `SessionStart` hooks',
                      '`find_cli.py run hook <event>`', 'gives no output and exit code 0',
                      '| `SessionStart` |'):
            with self.subTest(words=words):
                self.assertIn(words, text)
        hosts = (SKILLS / 'autopilot/references/hosts.md').read_text(encoding='utf-8')
        self.assertIn('`hooks/hook.sh prompt`, `hook.sh stop` and `hook.sh session-start`', hosts)
        self.assertIn('through the finder', hosts)

    def test_the_setup_skill_guides_the_cli_install_with_the_finder_message(self):
        install = (SKILLS / 'autopilot-setup/references/install.md').read_text(encoding='utf-8')
        body = install.split('## Autopilot CLI', 1)[1].split('\n## ', 1)[0]
        for words in ('brew tap svtlv/autopilot https://github.com/svtlv/autopilot.git',
                      'brew install --cask autopilot', 'scripts/install.sh',
                      'scripts/install-windows.ps1', '%LOCALAPPDATA%\\Programs\\autopilot'):
            with self.subTest(words=words):
                self.assertIn(words, body)
        check = (SKILLS / 'autopilot-setup/references/tool-check.md').read_text(encoding='utf-8')
        section = check.split('### When the Driver Cannot Start', 1)[1]
        for code in ('| 3 |', '| 4 |', '| 5 |', '| 6 |'):
            with self.subTest(code=code):
                self.assertIn(code, section)
        self.assertIn('`find_cli.py where`', section)


class SetupSkillDocs(unittest.TestCase):
    """The setup skill uses the `setup` commands, in a lean `SKILL.md` (Story 9, task 8)."""
    SKILL = SKILLS / 'autopilot-setup/SKILL.md'
    SETUP_RE = re.compile(r'(?<![\w/.$-])AP setup ([a-z]+)\b')
    # a line that tells the user to give a key to the chat (a line with "never" or "not" is a rule)
    KEY_TO_CHAT_RE = re.compile(
        r'\b(give|send|paste|type|share|post|write)\b[^.\n`]{0,40}\bkey\b[^.\n`]{0,30}'
        r'\b(to|in|into) the (chat|conversation)\b', re.I)

    def skill_docs(self):
        return sorted((SKILLS / 'autopilot-setup').glob('**/*.md'))

    def test_skill_md_is_lean(self):
        words = len(self.SKILL.read_text(encoding='utf-8').split())
        self.assertTrue(1500 <= words <= 2000, f'SKILL.md has {words} words: keep 1,500 to 2,000')

    def test_the_setup_words_of_the_plugin_are_the_subcommands_of_the_parser(self):
        parser = build_parser()
        group = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        inner = next(a for a in group.choices['setup']._actions
                     if isinstance(a, argparse._SubParsersAction))
        found = {m[1] for path in (ROOT / 'plugin').rglob('*.md')
                 for m in self.SETUP_RE.finditer(path.read_text(encoding='utf-8'))}
        self.assertEqual(found, set(inner.choices))
        skill = self.SKILL.read_text(encoding='utf-8')
        for word in ('setup check --json', 'setup models --json', 'setup repo --executor'):
            self.assertIn(f'AP {word}', skill)

    def test_no_skill_document_calls_agrouter_advanced_or_opt_in(self):
        for path in self.skill_docs():
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                if re.search(r'agrouter', line, re.I):
                    with self.subTest(file=path.name, line=number):
                        self.assertIsNone(re.search(r'\badvanced\b|opt[- ]in', line, re.I), line)

    def test_no_skill_document_asks_for_a_key_in_the_chat(self):
        self.assertTrue(self.KEY_TO_CHAT_RE.search('Paste your key into the chat.'))
        for path in self.skill_docs():
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                if self.KEY_TO_CHAT_RE.search(line) and not re.search(r'\b(never|not|no)\b', line, re.I):
                    self.fail(f'{path.name}:{number}: {line}')

    def test_the_skills_show_one_codex_model_name(self):
        for path in sorted(SKILLS.glob('**/*.md')):
            with self.subTest(file=path.relative_to(SKILLS).as_posix()):
                self.assertNotIn('gpt-6.1-sol', path.read_text(encoding='utf-8'))
        recipes = (SKILLS / 'autopilot-setup/references/config-recipes.md').read_text(encoding='utf-8')
        self.assertIn('gpt-6.2-sol:high', recipes)


class BacklogLinks(unittest.TestCase):
    """Every relative link in the backlog points to a file."""
    BACKLOG = ROOT / 'docs/backlog'
    LINK_RE = re.compile(r'\]\(([^)#\s]+\.md)\)')

    def test_every_relative_link_in_the_backlog_resolves(self):
        for path in sorted(self.BACKLOG.glob('*.md')):
            for link in self.LINK_RE.findall(path.read_text(encoding='utf-8')):
                if link.startswith('http'):
                    continue
                with self.subTest(file=path.name, link=link):
                    target = path.parent / link
                    # the runner moves a finished plan to completed/ after the last test run
                    moved = target.parent / 'completed' / target.name
                    self.assertTrue(target.exists() or moved.exists())


class SideWorkDocs(unittest.TestCase):
    """The chat rule for side work (Story 6): the documents of the chat say the same, and the old
    rule "the chat starts no subagent for the flow" stays."""

    text, section = RecoveryDocs.text, RecoveryDocs.section

    def body(self):
        return self.section('orchestrator.md', '## Side Work')

    def test_the_section_holds_the_three_paths_and_the_work_places(self):
        body = self.body()
        for phrase in ('reply, status, stop, a task with no file change and a few reads',
                       'AP change add', 'AP side start',
                       'only when the task needs no file change and at most a few reads',
                       '`--worktree [--repo <path>] [--base <ref>]`', '`--dir <path>`',
                       'A task that changes files in the repository of the flow',
                       'none (default)'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, body)

    def test_the_host_option_and_the_order_of_show_then_done(self):
        body = self.body()
        self.assertIn('`--host` is required: it takes only `claude` or `codex`', body)
        self.assertIn('--host <claude|codex>', body)
        self.assertLess(body.index('`AP side show --flow <flow> --id <id>`'),
                        body.index('`AP side done --flow <flow> --id <id>`'))
        self.assertIn('`AP side done --flow <flow> --id <id>`. When the subagent wrote no file, '
                      'give its final message with `--result-file <file>`', body)
        self.assertIn('A `null` model or effort, or the source `host-default`, means pass nothing',
                      body)

    def test_the_brief_items(self):
        body = self.body()
        for phrase in ('new `mktemp -d` folder, outside each repository and outside the state folder',
                       'the words of the user', 'A `--worktree` path exists only after',
                       'the tools or agents that the user named',
                       'no merge, no push and no other outside action',
                       'the expected result, and the order to write the result file as the last act',
                       'no secret: the driver refuses one'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, body)

    def test_the_question_of_a_subagent_closes_before_the_new_start(self):
        body = self.body()
        part = body.partition('**The question of a subagent.**')[2]
        self.assertIn('`QUESTION: <text>` as the first line of the result file', part)
        self.assertIn('one question at a time, after any open question of the flow and never '
                      'instead of it', part)
        self.assertLess(part.index('Run `AP side done` for the asking task'),
                        part.index('Run a new `AP side start` for the follow-up'))
        self.assertIn('the follow-up uses `--dir <path of that worktree>`', part)
        self.assertIn('Never use a second `--worktree`', part)
        self.assertIn('only after the follow-up is `done`', part)

    def test_a_host_with_no_subagent_tool_still_makes_the_record(self):
        body = self.body()
        self.assertIn('A host with no subagent tool.', body)
        self.assertIn('it does the task itself in the work place that `start` printed', body)
        self.assertIn('`AP side done --flow <flow> --id <id> --result-file <file>`', body)

    def test_the_watch_rows_and_the_status_rule(self):
        row = ('`SIDE s1 started ...`, `SIDE s1 ended ...`')
        rows = ProgressBlockDocs('test_each_block_line_says_block_and_none_says_one_line').rows()
        self.assertIn(row, rows)
        self.assertIn('"Side Work"', rows[row])
        flow_loop = self.section('monitoring.md', '## Monitoring a Flow')
        self.assertIn('`SIDE s1 started ...`, `SIDE s1 ended ...`', flow_loop)
        self.assertIn('"Side Work" in `orchestrator.md`', flow_loop)
        status = self.section('monitoring.md', '### The Status of All Stories')
        self.assertIn('Name each side task under the stories table', status)
        self.assertIn('the id, the state and the work place', status)

    def test_the_skill_and_control_point_to_the_section(self):
        for name in ('../SKILL.md', 'control.md'):
            with self.subTest(file=name):
                text = ' '.join(self.text(name).split())
                self.assertIn('"Side Work" in `references/orchestrator.md`'
                              if name == '../SKILL.md' else '"Side Work" in `orchestrator.md`', text)
        skill = ' '.join(self.text('../SKILL.md').split())
        self.assertIn('start no subagent for it', skill)
        self.assertIn('The chat starts no subagent for the flow', self.body())
        control = self.section('control.md', '## Mid-Run Requests')
        self.assertIn('the watch of the flow goes on', control)

    def raw_side_work(self):
        """The lines of "## Side Work" in hosts.md, with the line breaks (for the tables)."""
        return self.text('hosts.md').partition('\n## Side Work\n')[2].partition('\n## ')[0]

    def test_the_host_rows_of_side_work(self):
        hosts = self.text('hosts.md')
        row = next(line for line in hosts.splitlines() if line.startswith('| Subagents '))
        self.assertIn('A flow uses no subagent: its conductor runs each step', row)
        self.assertIn('"Side Work" below', row)
        self.assertTrue(row.rstrip().endswith('| The chat does the same work itself |'))
        body = self.raw_side_work()
        rows = list(fallback_rows(body))
        self.assertEqual(len(rows), 3)
        joined = '\n'.join(rows)
        self.assertIn('`Agent`', rows[0])
        self.assertIn('`wait_agent`', rows[1])
        self.assertIn('The `SIDE <id> ended` line', joined)
        for case in ('| Claude Code |', '| Codex |', '| A host with no subagents |'):
            with self.subTest(case=case):
                self.assertIn(case, body)
        # the wait tool stands in the End signal cell, not in the Fallback cell
        codex = next(line for line in body.splitlines() if line.startswith('| Codex |'))
        self.assertNotIn('wait_agent', codex.rstrip().rpartition('|')[0].rpartition('|')[2])
        self.assertIn('Agent', '\n'.join(fallback_rows(hosts)))
        self.assertIn('wait_agent', '\n'.join(fallback_rows(hosts)))

    def test_the_host_option_and_the_fallback_of_a_host_with_no_subagents(self):
        body = ' '.join(self.raw_side_work().split())
        self.assertIn('`--host` is required, and `side start` takes only `claude` or `codex`', body)
        self.assertIn('also when it has no subagent tool', body)
        part = body.partition('A host with no subagents does these steps in this order:')[2]
        self.assertLess(part.index('`AP side start --flow <flow> --brief-file <file> --host <its host>`'),
                        part.index('Do the work in the work place that `side start` printed'))
        self.assertLess(part.index('Do the work in the work place'),
                        part.index('`AP side done --flow <flow> --id <id> --result-file <file>`'))
        self.assertIn('A failed route, or the source `host-default`, means no model and no effort',
                      body)
        row = next(line for line in self.raw_side_work().splitlines()
                   if line.startswith('| A host with no subagents |'))
        self.assertTrue(row.rstrip().endswith(
            '| The chat does the task itself, then closes it with `--result-file` |'))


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

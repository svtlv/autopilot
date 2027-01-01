"""The `PostToolUse` hook of the team chat: `plugin/hooks/bus.sh` and `plugin/scripts/bus_hook.py`.

The tests call the script in this process, with an outbox in a folder from `tempfile.mkdtemp`. Only
the tests of `bus.sh` start a shell.
"""
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (a temporary home; no variable of a real team chat)

ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'plugin/scripts'))
import bus_hook  # noqa: E402
from test_plugin_calls_cli import BASH  # noqa: E402

HOOK = ROOT / 'plugin/hooks/bus.sh'
ANSWER = b'{"hookSpecificOutput": {"additionalContext": "one message"}}'
CLAUDE = {'tool_name': 'Bash'}
CODEX = {'tool_name': 'Bash', 'turn_id': 't1'}


def can_link():
    folder = Path(tempfile.mkdtemp())
    try:
        os.symlink(folder / 'target', folder / 'link')
    except (OSError, NotImplementedError):
        return False
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return True


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.box = self.tmp / 'outbox'
        self.box.mkdir()
        self.new = self.box / 'new'

    def call(self, data=CLAUDE, box=None):
        """The output of one hook call. data: a hook input, or the raw bytes of one."""
        out = io.BytesIO()
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        bus_hook.main({'AUTOPILOT_BUS_DIR': str(box or self.box)}, io.BytesIO(raw), out)
        return out.getvalue()

    def entries(self):
        return sorted(os.listdir(self.box))


class TheScript(Case):
    def test_a_message_comes_one_time_and_the_mark_stays(self):
        self.new.write_bytes(ANSWER)
        self.assertEqual(self.call(), ANSWER)
        self.assertEqual(self.call(), b'')
        self.assertEqual(self.entries(), ['hook-claude'])

    def test_a_call_with_no_message_leaves_the_mark_only(self):
        self.assertEqual(self.call(), b'')
        self.assertEqual(self.entries(), ['hook-claude'])

    def test_each_host_leaves_its_own_mark(self):
        self.assertEqual(self.call(CODEX), b'')
        self.assertEqual(self.entries(), ['hook-codex'])
        self.call(CLAUDE)
        self.assertEqual(self.entries(), ['hook-claude', 'hook-codex'])

    def test_a_subagent_gets_nothing_and_leaves_the_message(self):
        self.new.write_bytes(ANSWER)
        for data in (CLAUDE, CODEX):
            self.assertEqual(self.call(dict(data, agent_id='a1')), b'')
        self.assertEqual(self.entries(), ['hook-claude', 'hook-codex', 'new'])
        self.assertEqual(self.call(), ANSWER)

    def test_no_outbox_does_nothing(self):
        gone = self.tmp / 'gone'
        self.assertEqual(self.call(box=gone), b'')
        self.assertFalse(gone.exists())
        out = io.BytesIO()
        bus_hook.main({}, io.BytesIO(b'{}'), out)
        self.assertEqual(out.getvalue(), b'')

    def test_bad_input_does_nothing(self):
        self.new.write_bytes(ANSWER)
        for raw in (b'', b'{', b'[]', b'"text"', b'\xff\xfe\x00', b'[' * 100_000):
            with self.subTest(raw=raw[:10]):
                self.assertEqual(self.call(raw), b'')
        self.assertEqual(self.entries(), ['new'])

    def test_a_large_file_is_not_printed(self):
        self.new.write_bytes(b'x' * bus_hook.MAX_BYTES)
        self.assertEqual(len(self.call()), bus_hook.MAX_BYTES)
        self.new.write_bytes(b'x' * (bus_hook.MAX_BYTES + 1))
        self.assertEqual(self.call(), b'')
        self.assertEqual(self.entries(), ['hook-claude'])

    @unittest.skipUnless(can_link(), 'no symlinks')
    def test_a_link_is_removed_and_its_target_is_not_printed(self):
        target = self.tmp / 'target'
        target.write_bytes(ANSWER)
        os.symlink(target, self.new)
        self.assertEqual(self.call(), b'')
        self.assertEqual(self.entries(), ['hook-claude'])
        self.assertEqual(target.read_bytes(), ANSWER)

    @unittest.skipUnless(can_link(), 'no symlinks')
    def test_the_mark_follows_no_link(self):
        target = self.tmp / 'target'
        target.write_bytes(b'text')
        os.symlink(target, self.box / 'hook-claude')
        os.symlink(self.tmp / 'absent', self.box / 'hook-codex')
        self.call(CLAUDE)
        self.call(CODEX)
        self.assertEqual(target.read_bytes(), b'text')
        self.assertFalse((self.tmp / 'absent').exists())

    def test_an_error_of_the_script_ends_with_exit_code_0(self):
        with mock.patch.dict(os.environ, AUTOPILOT_BUS_DIR=str(self.box)), \
                mock.patch.object(sys, 'stdin', None), self.assertRaises(SystemExit) as end:
            runpy.run_path(bus_hook.__file__, run_name='__main__')  # no stdin: `main` raises
        self.assertEqual(end.exception.code, 0)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'no FIFO')
    def test_a_fifo_is_removed_and_the_hook_does_not_wait(self):
        os.mkfifo(self.new)
        self.assertEqual(self.call(), b'')
        self.assertEqual(self.entries(), ['hook-claude'])


class TheManifest(unittest.TestCase):
    def test_each_tool_call_starts_bus_sh_and_nothing_else(self):
        hooks = json.loads((ROOT / 'plugin/hooks/hooks.json').read_text(encoding='utf-8'))['hooks']
        found = [(group['matcher'], [hook['command'] for hook in group['hooks']])
                 for group in hooks['PostToolUse']]
        self.assertEqual(found, [('*', ['bash "${CLAUDE_PLUGIN_ROOT}/hooks/bus.sh"'])])


@unittest.skipUnless(BASH, 'no working bash')
class TheShell(Case):
    """`bus.sh` with a fake Python first on `PATH`: it records that it started."""

    def run_hook(self, then='', only=False, **extra):
        """then: more shell text of the fake Python. only: PATH holds no other folder."""
        bindir = self.tmp / 'bin'
        bindir.mkdir(exist_ok=True)
        self.started = self.tmp / 'started'
        for name in ('python3', 'python', 'py'):
            fake = bindir / name
            fake.write_bytes(f'#!/bin/sh\n: > "{self.started.as_posix()}"\n{then}\n'.encode())
            fake.chmod(0o755)
        env = {name: value for name, value in os.environ.items() if name != 'AUTOPILOT_BUS_DIR'}
        env['PATH'] = str(bindir) + ('' if only else os.pathsep + env.get('PATH', ''))
        env.update(extra)
        return subprocess.run([BASH, HOOK.as_posix()], input='{}', env=env, cwd=str(self.tmp),
                              capture_output=True, text=True, encoding='utf-8', timeout=60)

    def test_another_chat_exits_before_a_python_starts(self):
        done = self.run_hook()
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))
        self.assertFalse(self.started.exists())

    def test_an_agent_of_a_run_starts_a_python(self):
        done = self.run_hook(AUTOPILOT_BUS_DIR=str(self.box))
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertTrue(self.started.exists(), 'the fake Python is not first: the check has no use')

    def assert_silent(self, root=ROOT / 'plugin', **how):
        done = self.run_hook(AUTOPILOT_BUS_DIR=str(self.box), PLUGIN_ROOT=str(root), **how)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))

    def test_each_problem_gives_no_output_and_exit_code_0(self):
        ran = self.tmp / 'ran'
        with self.subTest('the script fails'):  # the check of `bus.sh` (`-c`) passes
            self.assert_silent(then=f'[ "$1" = -c ] && exit 0\n: > "{ran.as_posix()}"\n'
                                    'echo problem >&2\nexit 2')
            self.assertTrue(ran.exists())
        with self.subTest('no working Python'):
            self.assert_silent(then='exit 1', only=True)
        with self.subTest('no script'):
            ran.unlink()
            self.assert_silent(self.tmp / 'empty',
                               then=f'[ "$1" = -c ] && exit 0\n: > "{ran.as_posix()}"')
            self.assertFalse(ran.exists())


if __name__ == '__main__':
    unittest.main()

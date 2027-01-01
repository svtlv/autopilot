"""The team chat of a side task: its shim, the rules in its brief and the command (`busside`).

Every test makes its own temporary folder with its own Git repository and state folder
(`test_autopilot_side.SideCase`). The commands run in this process. One test starts the real shim.

It makes real repositories and worktrees, so the file is in INTEGRATION of scripts/run_tests.py.
"""
import argparse
import contextlib
import errno
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import test_autopilot_side as base  # noqa: E402  (a module import: no test runs twice)
from autopilot_driver import (  # noqa: E402
    busagent, busfacts, busrules, busshim, busside, busstore, busview, cli, common, control, side)

SECRET = 'api_key = sk-live-1234567890'
NO_RIGHTS = os.name == 'nt' or os.geteuid() == 0  # root and Windows write in each folder


class BusSideCase(base.SideCase):
    def command(self, sid, *args, code=0, stdin=None):
        """What the command of the task prints; its exit code is checked."""
        out = io.StringIO()
        typed = contextlib.nullcontext() if stdin is None else \
            mock.patch.object(busshim, '_typed', return_value=stdin)
        with contextlib.redirect_stdout(out), typed:
            got = busside.main(busshim.SIDE, str(side.task_dir(self.flow, sid)), list(args))
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def address(self, sid):
        return f'{self.flow}/{sid}'

    def shim(self, sid):
        return side.task_dir(self.flow, sid) / side.BIN / busshim.file_names()[-1]

    def brief_of(self, sid):
        return (side.task_dir(self.flow, sid) / side.BRIEF).read_text(encoding='utf-8')

    def channel(self):
        return common.read_json(self.folder / 'flow.json')['git_dir']

    def log(self, *kinds):
        return [m for m in busstore.read()[0] if not kinds or m['kind'] in kinds]

    def owner_says(self, text, **fields):
        busstore.post({'channel': self.channel(), 'author': busview.OWNER, 'text': text,
                       'kind': busstore.DIRECT if 'to' in fields else busstore.MESSAGE, **fields})


class Start(BusSideCase):
    def test_start_writes_the_shim_and_adds_the_rules_to_the_brief(self):
        out = self.start()
        folder = side.task_dir(self.flow, 's1')
        text = self.shim('s1').read_text(encoding='utf-8')
        self.assertIn(busshim.SIDE, text)
        self.assertIn(folder.as_posix() if os.name == 'nt' else str(folder), text)
        self.assertNotIn('sessions', text)
        self.assertNotIn(str(busstore.folder()), text)
        command = str(folder / side.BIN / busshim.NAME)
        section = busrules.side_section(command, common.WINDOWS)
        self.assertEqual(self.brief_of('s1'), f'{base.BRIEF}\n{section}')
        self.assertEqual(Path(out['brief_file']), folder / side.BRIEF)
        self.assertIn(shlex.quote(command.replace('\\', '/')), section)
        self.assertIn('Never run `autopilot bus say`', section)
        self.assertNotIn('AUTOPILOT_BUS_DIR', section)
        # a follow-up task can reuse the stored brief: its rules must pass the brief check
        self.assertTrue(side.check_brief(self.brief_of('s1'), str(self.repo)))

    def test_the_route_gets_the_brief_with_no_rules(self):
        real, seen = side.routing.route_agent, []

        def spy(kind, brief, *args, **kwargs):
            seen.append(Path(brief).read_text(encoding='utf-8'))
            return real(kind, brief, *args, **kwargs)
        with mock.patch.object(side.routing, 'route_agent', spy):
            self.start()
        self.assertEqual(seen, [base.BRIEF])
        self.assertIn(busrules.HEADING, self.brief_of('s1'))

    def test_a_shim_that_cannot_be_written_stops_no_task(self):
        with mock.patch.object(busshim, 'write', side_effect=PermissionError(13, 'denied')):
            self.assertEqual(self.start()['state'], 'running')
        self.assertEqual(self.brief_of('s1'), base.BRIEF)

    def test_the_section_for_windows_gives_the_command_of_each_shell(self):
        command = r"C:\Users\o'neil\state\flows\f\side\s1\bin\autopilot-bus"
        section = busrules.side_section(command, True)
        quoted = command.replace("'", "''")
        bash = shlex.quote(command.replace('\\', '/'))
        for call in (f'{bash} read', f"& '{quoted}.cmd' read", f'"{command}.cmd" read',
                     f"'TEXT' | & '{quoted}.cmd' say", f'echo TEXT | "{command}.cmd" say'):
            with self.subTest(call=call):
                self.assertIn(f'`{call}`', section)


class Shim(BusSideCase):
    def test_the_shim_finds_the_task_from_another_folder_with_no_state_variable(self):
        self.start()
        env = {name: value for name, value in os.environ.items() if name != 'AUTOPILOT_STATE_DIR'}
        done = subprocess.run([str(self.shim('s1')), 'who'], cwd=str(self.tmp), env=env,
                              capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)
        self.assertIn(f'Your address: {self.address("s1")}', done.stdout)

    def test_cmd_shim_sends_both_names_to_busside(self):
        for name in busside.NAMES:
            args = argparse.Namespace(name=name, sdir='folder', rest=['who'])
            with mock.patch.object(busside, 'main', return_value=7) as main, \
                    self.assertRaises(SystemExit) as caught:
                control.cmd_shim(args)
            self.assertEqual(caught.exception.code, 7)
            main.assert_called_once_with(name, 'folder', ['who'])
        with mock.patch.object(busshim, 'main', return_value=0) as outbox_main:
            busside.main(busshim.NAME, 'box', ['who'])
        outbox_main.assert_called_once_with('box', ['who'])


class Commands(BusSideCase):
    def test_who_read_search_and_say(self):
        self.start()
        self.owner_says('Keep the reader')
        self.assertIn(self.address('s1'), self.command('s1', 'who'))
        self.assertIn('Posted.', self.command('s1', 'say', 'I read the zebra log'))
        [posted] = self.log(busstore.MESSAGE)[1:]
        self.assertEqual((posted['author'], posted['channel']),
                         (self.address('s1'), self.channel()))
        first = self.command('s1', 'read')
        self.assertIn('Keep the reader', first)
        self.assertNotIn('zebra log', first)  # no own message
        self.assertIn('No new message.', self.command('s1', 'read'))
        self.assertIn('zebra log', self.command('s1', 'read', '--search', 'ZEBRA'))
        self.assertIn('zebra log', self.command('s1', 'read', '--search', 'zebra', '--all'))
        self.assertIn('No message found.', self.command('s1', 'read', '--search', 'walrus'))
        self.assertIn('Posted.', self.command('s1', 'say', stdin='text from standard input'))
        self.start()
        self.assertIn('Posted.', self.command('s1', 'say', '--to', self.address('s2'), 'Wait'))
        self.assertIn('Wait', self.command('s2', 'read'))
        mark = common.read_json(self.folder / 'bus-read-s1.json')
        self.assertTrue(mark['ids'])

    def test_the_read_mark_is_saved_only_after_the_print(self):
        self.start()
        self.owner_says('Keep the reader')
        out, printed = io.StringIO(), []
        with contextlib.redirect_stdout(out), mock.patch.object(
                busagent.Agent, 'save', lambda *_: printed.append(out.getvalue())):
            busside.main(busshim.SIDE, str(side.task_dir(self.flow, 's1')), ['read'])
        self.assertIn('Keep the reader', printed[0])

    def test_a_task_in_another_repository_uses_its_channel(self):
        lib = base.make_repo(self.tmp / 'work' / 'lib')
        self.start(worktree=True, repo=str(lib))
        self.owner_says('A note for the flow repository')
        self.assertIn('Posted.', self.command('s1', 'say', 'I change the lib'))
        [posted] = [m for m in self.log(busstore.MESSAGE) if m['author'] == self.address('s1')]
        self.assertEqual(Path(posted['channel']), (lib / '.git').resolve())
        self.assertNotIn('A note for the flow repository', self.command('s1', 'read'))

    def test_the_limits_and_a_secret_give_no_post(self):
        self.start()
        self.start()
        for text, reason in (('x' * (busagent.MAX_CHARS + 1), 'the limit is'), (SECRET, 'secret')):
            out = self.command('s1', 'say', text)
            self.assertIn('Not posted', out)
            self.assertIn(reason, out)
        self.assertEqual(self.log(busstore.MESSAGE, busstore.DIRECT), [])
        for _ in range(busagent.MAX_DIRECT):
            self.command('s1', 'say', '--to', self.address('s2'), 'Ping')
        self.assertIn('this is the limit',
                      self.command('s1', 'say', '--to', self.address('s2'), 'Ping'))
        for _ in range(busagent.MAX_POSTS - busagent.MAX_DIRECT):
            self.assertIn('Posted.', self.command('s1', 'say', 'Note'))
        self.assertIn(f'{busagent.MAX_POSTS} messages', self.command('s1', 'say', 'One more'))

    def test_a_wrong_command_line_has_the_exit_code_2(self):
        self.start()
        for args in ((), ('post', 'x'), ('say', 'a', 'b'), ('who', 'x')):
            with self.subTest(args=args):
                self.assertIn('usage:', self.command('s1', *args, code=2))
        self.assertIn('too long', self.command('s1', 'say', 'x' * 9000, code=2))
        self.assertEqual(self.log(busstore.MESSAGE), [])

    def test_a_folder_that_is_no_task_and_a_bus_problem_say_not_available(self):
        self.start()
        self.assertEqual(self.command('s9', 'who'), busshim.NO_CHAT + '\n')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(busside.main(busshim.SIDE, str(self.tmp), ['who']), 0)
        self.assertEqual(out.getvalue(), busshim.NO_CHAT + '\n')
        # a folder that only looks like a task names no state folder
        flows_root = self.state / 'flows'
        for folder in (flows_root / self.flow / 'other' / 's1',
                       self.state / 'other' / self.flow / side.FOLDER / 's1'):
            with self.subTest(folder=folder), \
                    mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)}):
                os.environ['AUTOPILOT_STATE_DIR'] = 'untouched'
                out = io.StringIO()
                with contextlib.redirect_stdout(out), \
                        mock.patch.object(busfacts, 'side_place') as place:
                    busside.main(busshim.SIDE, str(folder), ['who'])
                self.assertEqual((out.getvalue(), os.environ['AUTOPILOT_STATE_DIR']),
                                 (busshim.NO_CHAT + '\n', 'untouched'))
                place.assert_not_called()
        for problem in (OSError('no disk'), SystemExit(1), ValueError('bad')):
            with self.subTest(problem=problem), \
                    mock.patch.object(busstore, 'read', side_effect=problem):
                self.assertEqual(self.command('s1', 'read'), busshim.NO_CHAT + '\n')


class ReadOnly(BusSideCase):
    def test_a_refused_write_of_a_say_gives_the_read_only_text(self):
        self.start()
        for problem in (PermissionError(13, 'denied'), OSError(errno.EROFS, 'read-only')):
            with self.subTest(problem=problem), \
                    mock.patch.object(busstore, 'post', side_effect=problem):
                self.assertEqual(self.command('s1', 'say', 'Hello'), busshim.READ_ONLY + '\n')
        with mock.patch.object(busstore, 'post', side_effect=OSError(errno.ENOSPC, 'full')):
            self.assertEqual(self.command('s1', 'say', 'Hello'), busshim.NO_CHAT + '\n')

    @unittest.skipIf(NO_RIGHTS, 'root and Windows can write in this folder')
    def test_a_read_only_state_folder_still_gives_who_read_and_search(self):
        self.start()
        self.owner_says('Keep the reader')
        folders = [self.state, *(p for p in self.state.rglob('*') if p.is_dir())]
        for folder in folders:
            folder.chmod(0o500)
            self.addCleanup(folder.chmod, 0o700)
        self.assertEqual(self.command('s1', 'say', 'Hello'), busshim.READ_ONLY + '\n')
        read = self.command('s1', 'read')
        self.assertIn('Keep the reader', read)
        self.assertIn(busside.NOT_SAVED, read)
        self.assertIn(self.address('s1'), self.command('s1', 'who'))
        self.assertIn('Keep the reader', self.command('s1', 'read', '--search', 'reader'))
        self.assertEqual([m['text'] for m in self.log(busstore.MESSAGE)], ['Keep the reader'])


class Overlap(BusSideCase):
    """Two worktree tasks that change one file."""

    def setUp(self):
        super().setUp()
        self.places = [Path(self.start(worktree=True)['work']['path']) for _ in range(2)]
        busfacts.sync(self.flow)

    def change(self, place):
        (place / 'common.py').write_text('x = 1\n', encoding='utf-8')

    def overlaps(self):
        return [m['to'] for m in self.log(busstore.OVERLAP)]

    def test_a_read_and_a_say_see_a_new_overlap_at_once(self):
        for place in self.places:
            self.change(place)
        busfacts.refresh(self.flow, 's2')
        self.assertEqual(self.overlaps(), [])  # the driver did not read the files of s1
        self.assertIn('common.py', self.command('s1', 'read'))
        self.assertEqual(self.overlaps(), [self.address('s1'), self.address('s2')])

    def test_a_say_with_no_read_sees_a_new_overlap_at_once(self):
        for place in self.places:
            self.change(place)
        busfacts.refresh(self.flow, 's2')
        self.assertIn('Posted.', self.command('s1', 'say', 'I change common.py'))
        self.assertEqual(self.overlaps(), [self.address('s1'), self.address('s2')])

    def test_side_done_reads_the_files_and_posts_the_overlap_before_the_end_fact(self):
        for place in self.places:
            self.change(place)
        busfacts.refresh(self.flow, 's2')
        self.result('s1')
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(['side', 'done', '--flow', self.flow, '--id', 's1'])
        tail = [(m['kind'], m.get('fact'), m.get('to')) for m in self.log()][-3:]
        self.assertEqual(tail, [(busstore.OVERLAP, None, self.address('s1')),
                                (busstore.OVERLAP, None, self.address('s2')),
                                (busstore.FACT, busfacts.END, None)])


if __name__ == '__main__':
    unittest.main()

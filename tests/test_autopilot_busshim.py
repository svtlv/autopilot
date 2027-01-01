"""The command `autopilot-bus` of an agent (`busshim`): its command lines, its wait, its read-only path
and the shim files.

Each test has its own temporary outbox. A thread is the supervisor: it answers with the request that it
got. The commands run through `cli.main`, as the shim starts them. One test starts the real shim file.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent / 'cli'))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import busshim, cli, common, outbox, sessions  # noqa: E402
from autopilot_driver.supervisor.survive import SurviveMixin  # noqa: E402


class Case(unittest.TestCase):
    PARSER = cli.build_parser()  # one for all calls: to build it takes most of the time of a call

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix='ap-busshim-'))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / 'outbox'
        self.box = outbox.Outbox(self.path, self.fail)
        self.addCleanup(self.box.close)
        self.patch(busshim, 'POLL_S', 0.005)
        self.patch(cli, 'build_parser', lambda description: self.PARSER)

    def patch(self, where, name, value):
        patcher = mock.patch.object(where, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    @contextlib.contextmanager
    def supervisor(self):
        """Answer each request with its own JSON text; the requests."""
        got, end = [], threading.Event()

        def serve():
            while not end.wait(0.002):
                for rid, request in self.box.requests():
                    got.append(request)
                    self.box.answer(rid, json.dumps(request))
        thread = threading.Thread(target=serve)
        thread.start()
        try:
            yield got
        finally:
            end.set()
            thread.join()

    def bus(self, *args, typed=None):
        """(exit code, output) of `autopilot-bus args`. typed: the bytes on standard input."""
        source = self.dir / 'typed'
        source.write_bytes(typed or b'')
        out = io.StringIO()
        with open(source) as stdin, mock.patch.object(sys, 'stdin', stdin), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as raised:
            cli.main(['_shim', busshim.NAME, str(self.path), *args])
        return raised.exception.code, out.getvalue()

    def left(self):
        """The names of the files in `req` and `ans`."""
        return os.listdir(self.path / 'req'), os.listdir(self.path / 'ans')

    def assert_request(self, args, typed=None, **want):
        """The command line args sends the request want and prints the answer."""
        want = {'text': None, 'to': None, 'all': False, **want}
        with self.subTest(args=args), self.supervisor() as got:
            code, out = self.bus(*args, typed=typed)
            self.assertEqual((code, got), (0, [want]))
            self.assertEqual(json.loads(out), want)
            self.assertEqual(self.left(), ([], []))


class CommandLines(Case):
    def test_each_command_sends_its_request_and_prints_the_answer(self):
        self.assert_request(['who'], command='who')
        self.assert_request(['read'], command='read')
        self.assert_request(['read', '--search', 'a b'], command='search', text='a b')
        self.assert_request(['read', '--search', 'a', '--all'], command='search', text='a', all=True)
        self.assert_request(['say', 'I do "this"'], command='say', text='I do "this"')
        self.assert_request(['say', '--to', 'f/1', 'why?'], command='say', text='why?', to='f/1')

    def test_a_text_can_start_with_a_dash_with_and_without_two_dashes_before_it(self):
        for text in ('-x is wrong', '-x', '--all', '--help', '--version', '--to', '-1', '-', '--=x'):
            for dashes in ([], ['--']):
                if text != '--to':  # with no address, it is the option
                    self.assert_request(['say', *dashes, text], command='say', text=text)
                self.assert_request(['say', '--to', 'f/1', *dashes, text],
                                    command='say', text=text, to='f/1')
                if text != '--all':  # alone, it is the option
                    self.assert_request(['read', '--search', *dashes, text],
                                        command='search', text=text)
                self.assert_request(['read', '--search', *dashes, text, '--all'],
                                    command='search', text=text, all=True)

    def test_with_no_text_argument_the_text_is_on_standard_input(self):
        typed, text = 'a 100% "text" →\nand more\n'.encode(), 'a 100% "text" →\nand more\n'
        for flag in ([], [busshim.NO_TEXT]):
            self.assert_request([*flag, 'say'], typed, command='say', text=text)
            self.assert_request([*flag, 'say', '--to', 'f/1'], typed, command='say', text=text,
                                to='f/1')
            self.assert_request([*flag, 'read', '--search'], typed, command='search', text=text)
            self.assert_request([*flag, 'read', '--search', '--all'], typed, command='search',
                                text=text, all=True)
        self.assert_request(['say'], b'\xef\xbb\xbfa \xff', command='say', text='a \ufffd')
        self.assert_request(['say'], b'', command='say', text='')

    def refused(self, *args, says='usage: autopilot-bus ', **kwargs):
        with self.subTest(args=args):
            code, out = self.bus(*args, **kwargs)
            self.assertEqual(code, 2)
            self.assertIn(says, out)
            self.assertEqual(self.left(), ([], []))

    def test_another_command_line_sends_nothing(self):
        for args in ([], ['write'], ['--help'], ['who', 'me'], ['read', 'x'], ['read', '--all'],
                     ['read', '--search', 'a', 'b'], ['say', 'I', 'do', 'this'], ['say', '--to'],
                     ['say', '--to', '', 'text'], [busshim.NO_TEXT]):
            self.refused(*args)

    def test_the_cmd_shim_takes_no_text_argument(self):
        for args in (['say', 'text'], ['say', '--to', 'f/1', 'text'], ['read', '--search', 'text'],
                     ['read', '--search', 'text', '--all']):
            self.refused(busshim.NO_TEXT, *args, says='Give the text on standard input.')
        self.assert_request([busshim.NO_TEXT, 'who'], command='who')
        self.assert_request([busshim.NO_TEXT, 'read'], command='read')

    def test_a_terminal_gives_no_text(self):
        with mock.patch.object(busshim.os, 'read', side_effect=AssertionError('it read a terminal')), \
                mock.patch.object(sys, 'stdin', mock.Mock(isatty=lambda: True)), \
                self.assertRaisesRegex(busshim.Refused, 'There is no text'):
            busshim._request(['say'])
        with mock.patch.object(sys, 'stdin', None), self.assertRaises(busshim.Refused):
            busshim._request(['say'])

    def test_a_text_over_8_kb_is_refused_and_no_more_is_read(self):
        self.refused('say', says='The text is too long.', typed=b'a' * 100_000)
        self.refused('say', 'a' * 9000, says='The text is too long.')

    def test_an_input_that_does_not_end_holds_no_agent(self):
        self.patch(busshim, 'WAIT_S', 0.05)
        source, target = os.pipe()
        self.addCleanup(os.close, target)  # the end of the reader thread
        with open(source, closefd=False) as stdin, mock.patch.object(sys, 'stdin', stdin), \
                self.assertRaisesRegex(busshim.Refused, 'did not end'):
            busshim._request(['say'])


class NoAnswer(Case):
    def setUp(self):
        super().setUp()
        self.patch(busshim, 'WAIT_S', 0.02)

    def test_a_message_waits_and_an_answer_that_comes_later_stays(self):
        self.assertEqual(self.bus('say', 'later'), (0, busshim.WAITS + '\n'))
        (rid, request), = self.box.requests()
        self.assertEqual(request['text'], 'later')
        self.box.answer(rid, 'posted')
        with self.supervisor():
            self.bus('who')
        self.assertTrue(self.box.has_answer(rid))

    def test_each_other_command_takes_its_request_back(self):
        for args in (['who'], ['read'], ['read', '--search', 'x']):
            with self.subTest(args=args):
                self.assertEqual(self.bus(*args), (0, busshim.NO_ANSWER + '\n'))
                self.assertEqual(self.left(), ([], []))

    def test_an_answer_that_no_agent_got_stays(self):
        self.patch(busshim, 'WAIT_S', 5)
        broken = mock.Mock(write=mock.Mock(side_effect=BrokenPipeError(32, 'closed')))
        with self.supervisor(), mock.patch.object(sys, 'stdout', broken), \
                self.assertRaises(BrokenPipeError):
            busshim.main(self.path, ['read'])
        self.assertEqual([len(names) for names in self.left()], [0, 1])


class ReadOnly(Case):
    def test_an_agent_with_no_right_to_write_gets_the_digest(self):
        self.box.write(outbox.WHO_TEXT, 'the live stories →\n')
        self.box.write(outbox.READ_TEXT, 'the last messages\n')
        with mock.patch.object(common, 'atomic_write', side_effect=PermissionError(1, 'no')):
            self.assertEqual(self.bus('who'), (0, 'the live stories →\n\n'))
            self.assertEqual(self.bus('read'), (0, 'the last messages\n\n'))
            for args in (['say', 'x'], ['say', '--to', 'f/1', 'x'], ['read', '--search', 'x']):
                with self.subTest(args=args):
                    self.assertEqual(self.bus(*args), (0, busshim.READ_ONLY + '\n'))
            (self.path / outbox.WHO_TEXT).unlink()
            self.assertEqual(self.bus('who'), (0, busshim.NO_CHAT + '\n'))
        self.assertEqual(self.left(), ([], []))

    @unittest.skipIf(common.WINDOWS or getattr(os, 'geteuid', int)() == 0,
                     'the mode of a folder stops no write here')
    def test_a_folder_that_the_agent_cannot_write(self):
        self.box.write(outbox.READ_TEXT, 'the last messages')
        (self.path / 'req').chmod(0o500)
        self.assertEqual(self.bus('read'), (0, 'the last messages\n'))
        self.assertEqual(self.bus('say', 'x'), (0, busshim.READ_ONLY + '\n'))

    def test_a_command_after_the_run_makes_no_folder_again(self):
        self.box.close()
        shutil.rmtree(self.path)
        for args in (['who'], ['say', 'x']):
            self.assertEqual(self.bus(*args), (0, busshim.NO_CHAT + '\n'))
        self.assertFalse(self.path.exists())


class ShimFiles(Case):
    SESSION = 'the-session-folder'

    def shims(self, folder, windows, **patches):
        """{name: text} of the files that `write_shims` makes for an outbox."""
        sdir, bindir = self.dir / self.SESSION, self.dir / f'bin-{windows}'
        with mock.patch.object(common, 'WINDOWS', windows), \
                mock.patch.multiple(sessions, **{'SCRIPT': sessions.SCRIPT, **patches}), \
                mock.patch.object(common, 'SCRIPT', patches.get('SCRIPT', common.SCRIPT)), \
                mock.patch.object(busshim, 'sys', patches.get('sys', busshim.sys)):
            sessions.write_shims(sdir, bindir, folder)
            names = sessions.shim_files(folder)
        found = {path.name: path.read_bytes().decode() for path in bindir.iterdir()}
        self.assertEqual(sorted(found), sorted(names))
        return found

    def test_the_posix_shim(self):
        texts = self.shims("/tmp/it's a run/outbox", False, SCRIPT='/opt/my cli/autopilot.py',
                           sys=SimpleNamespace(executable='/usr/bin/python3'))
        self.assertEqual(sorted(texts), ['autopilot-bus', 'autopilot-editor', 'fzf'])
        self.assertEqual(texts['autopilot-bus'], (
            "#!/bin/sh\nexec /usr/bin/python3 -X utf8 '/opt/my cli/autopilot.py' _shim autopilot-bus "
            "'/tmp/it'\"'\"'s a run/outbox' \"$@\"\n"))
        if not common.WINDOWS:
            self.assertEqual((self.dir / 'bin-False/autopilot-bus').stat().st_mode & 0o777, 0o755)

    def test_windows_gets_a_shim_for_git_bash_and_one_for_cmd(self):
        texts = self.shims(r'C:\Temp\100% run\outbox', True, SCRIPT=r'C:\cli\autopilot.py',
                           sys=SimpleNamespace(executable=r'C:\Py 3\python.exe'))
        self.assertEqual(sorted(texts), ['autopilot-bus', 'autopilot-bus.cmd',
                                         'autopilot-editor.cmd', 'fzf.cmd'])
        self.assertEqual(texts['autopilot-bus'], (
            "#!/bin/sh\nexport MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'\n"
            "exec 'C:/Py 3/python.exe' -X utf8 C:/cli/autopilot.py _shim autopilot-bus "
            "'C:/Temp/100% run/outbox' \"$@\"\n"))
        self.assertEqual(texts['autopilot-bus.cmd'], (
            '@echo off\r\n@"C:\\Py 3\\python.exe" "-X" "utf8" "C:\\cli\\autopilot.py" "_shim" '
            '"autopilot-bus" "C:\\Temp\\100%% run\\outbox" --no-text %*\r\nexit /b %ERRORLEVEL%\r\n'))

    def test_only_the_shims_of_the_runner_name_the_session(self):
        for windows in (False, True):
            for name, text in self.shims(self.path, windows).items():
                with self.subTest(name=name, windows=windows):
                    self.assertEqual(self.SESSION in text, 'bus' not in name)

    def test_a_run_with_no_outbox_gets_no_bus_command(self):
        self.assertEqual([name for name in self.shims(None, False) if 'bus' in name], [])

    @unittest.skipIf(common.WINDOWS, 'the shell runs this shim on POSIX only')
    def test_the_real_shim_of_a_run(self):
        self.shims(self.path, False)
        with self.supervisor() as got:
            done = subprocess.run([str(self.dir / 'bin-False/autopilot-bus'), 'say', '--', '-x "$HOME" →'],
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b''))
        self.assertEqual(got, [{'command': 'say', 'text': '-x "$HOME" →', 'to': None, 'all': False}])
        self.assertEqual(json.loads(done.stdout), got[0])

    def test_a_lost_shim_comes_back_with_the_command_when_the_run_has_an_outbox(self):
        run = self.dir / 'run'
        me = SimpleNamespace(run_tmp=run, sdir=self.dir / self.SESSION, bus=None, meta={})
        SurviveMixin.rewrite_shims(me)
        self.assertEqual(sorted(os.listdir(run / 'bin')), sorted(sessions.shim_files()))
        me.bus = SimpleNamespace(box=SimpleNamespace(path=str(run / 'outbox')))
        SurviveMixin.rewrite_shims(me)
        self.assertEqual(sorted(os.listdir(run / 'bin')), sorted(sessions.shim_files(self.path)))
        with mock.patch.object(sessions.common, 'write_text_atomic') as write:
            SurviveMixin.rewrite_shims(me)  # nothing is lost
        write.assert_not_called()


if __name__ == '__main__':
    unittest.main()

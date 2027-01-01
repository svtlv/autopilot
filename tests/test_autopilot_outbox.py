"""The outbox of a run (`outbox`): what the supervisor takes from it and writes into it.

The agent controls the outbox. So each test with a bad entry also checks a folder outside: nothing in it
changes. Each test runs two times: as on POSIX (open descriptors), and as on Windows (checked paths).
Each test has its own temporary folder.
"""
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
sys.path.insert(0, str(TESTS.parent / 'cli'))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import common, gitpath, outbox  # noqa: E402

MARK = 'text-of-the-agent'  # no line of the log holds it


def files(folder):
    """{path: content, None for a folder} of all that is in folder."""
    return {str(path.relative_to(folder)): None if path.is_dir() else path.read_bytes()
            for path in Path(folder).rglob('*')}


class Posix(unittest.TestCase):
    windows = False

    def setUp(self):
        if os.name == 'nt' and not self.windows:
            self.skipTest('Windows has no descriptor of a folder')
        self.dir = Path(tempfile.mkdtemp(prefix='ap-outbox-'))
        self.addCleanup(shutil.rmtree, self.dir, True)
        patcher = mock.patch.object(common, 'WINDOWS', self.windows)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.outside = self.dir / 'outside'
        self.outside.mkdir()
        (self.outside / 'file.txt').write_text(MARK)
        self.lines, self.last = [], 0
        self.path = self.dir / 'run' / 'outbox'
        self.path.parent.mkdir()
        self.box = self.make()
        self.req, self.ans = self.path / 'req', self.path / 'ans'

    def make(self):
        box = outbox.Outbox(self.path, self.lines.append)
        self.addCleanup(box.close)
        return box

    def link(self, place, target):
        try:
            os.symlink(target, place, target_is_directory=Path(target).is_dir())
        except OSError:
            self.skipTest('this user has no right to make a link')

    def new_id(self):
        """An id that sorts after each one before it."""
        self.last += 1
        return f'{self.last:013d}-0123abcd'

    def ask(self, text='hello', **fields):
        """Write a `say` request as the command does; its id."""
        rid = self.new_id()
        (self.req / f'{rid}.json').write_bytes(outbox.request('say', text, **fields))
        return rid

    def texts(self):
        return [request['text'] for _, request in self.box.requests()]

    def one_line(self, *words):
        """The one line of the log. It holds words and no text of the agent."""
        line, = self.lines
        self.lines.clear()
        self.assertNotIn(MARK, line)
        for word in words:
            self.assertIn(word, line)

    def nothing_outside(self):
        self.assertEqual(files(self.outside), {'file.txt': MARK.encode()})


class Exchange(Posix):
    def test_a_request_stays_until_its_answer(self):
        first, second = self.ask('one'), self.ask('two', to='far/3')
        want = [(first, {'command': 'say', 'text': 'one', 'to': None, 'all': False}),
                (second, {'command': 'say', 'text': 'two', 'to': 'far/3', 'all': False})]
        self.assertEqual(self.box.requests(), want)
        self.assertEqual(self.box.requests(), want)
        self.assertFalse(self.box.has_answer(first))
        self.box.answer(first, 'posted → ok')
        self.assertEqual(self.box.requests(), want[1:])
        self.assertTrue(self.box.has_answer(first))
        self.assertEqual(json.loads((self.ans / f'{first}.json').read_bytes()), {'text': 'posted → ok'})
        self.assertEqual(self.lines, [])

    def test_a_new_id_is_the_name_of_a_request(self):
        rid = outbox.new_id()
        (self.req / f'{rid}.json').write_bytes(outbox.request('who'))
        self.assertEqual(self.box.requests(), [
            (rid, {'command': 'who', 'text': None, 'to': None, 'all': False})])

    def test_a_file_of_the_outbox_is_replaced_and_no_temporary_file_stays(self):
        self.assertFalse(self.box.has(outbox.NEW))
        self.box.write(outbox.NEW, 'one')
        self.box.write(outbox.NEW, 'two \ud800')  # a text that UTF-8 cannot hold
        self.assertTrue(self.box.has(outbox.NEW))
        self.assertEqual(files(self.path), {'req': None, 'ans': None, 'new': b'two ?'})
        self.assertEqual([self.box.remove(outbox.NEW) for _ in range(2)], [True, False])
        self.assertEqual(files(self.path), {'req': None, 'ans': None})

    def test_the_folders_can_be_there(self):
        rid = self.ask()
        self.box = self.make()
        self.assertEqual([found for found, _ in self.box.requests()], [rid])


class BadEntries(Posix):
    def test_an_entry_that_is_no_request_goes_with_one_line(self):
        right = json.loads(outbox.request('say', MARK))
        cases = {
            'no JSON': MARK.encode(), 'no UTF-8': b'\xff\xfe', 'a list': b'[]',
            'deep': b'[' * 8000, 'one more key': json.dumps({**right, 'author': MARK}).encode(),
            'another command': json.dumps({**right, 'command': MARK}).encode(),
            'no text': json.dumps({**right, 'text': None}).encode(),
            'a text of who': json.dumps({**right, 'command': 'who'}).encode(),
            'a wrong address': json.dumps({**right, 'to': [MARK]}).encode(),
            'a wrong all': json.dumps({**right, 'all': MARK}).encode()}
        for name, raw in cases.items():
            with self.subTest(name):
                (self.req / f'{self.new_id()}.json').write_bytes(raw)
                self.assertEqual(self.box.requests(), [])
                self.one_line('removed an entry')
                self.assertEqual(files(self.req), {})

    def test_a_file_can_have_8_kb(self):
        room = outbox.MAX_BYTES - len(outbox.request('say', ''))
        self.ask('a' * room)
        self.assertEqual(self.texts(), ['a' * room])
        self.ask('b' * (room + 1))
        self.assertEqual(self.texts(), ['a' * room])
        self.one_line('larger than 8192 bytes')

    def test_only_the_name_of_a_request_counts(self):
        rid = self.ask('right')
        for name in (f'{MARK}.json', f'{rid}.txt', f'x{rid}.json'):
            with self.subTest(name):
                (self.req / name).write_bytes(outbox.request('say', 'wrong'))
                self.assertEqual(self.texts(), ['right'])
                self.one_line('name')
        (self.req / f'.{rid}.json.1.tmp').write_bytes(b'{')  # a command writes it now
        self.assertEqual(self.texts(), ['right'])
        self.assertEqual((len(files(self.req)), self.lines), (2, []))

    def test_a_link_gives_no_message_and_its_target_stays(self):
        (self.outside / 'request').write_bytes(outbox.request('say', 'from outside'))
        before = files(self.outside)
        for target in (self.outside / 'request', self.outside, self.dir / 'missing'):
            with self.subTest(target=target.name):
                self.link(self.req / f'{self.new_id()}.json', target)
                self.assertEqual(self.box.requests(), [])
                self.one_line('not a regular file')
                self.assertEqual(os.listdir(self.req), [])
        self.assertEqual(files(self.outside), before)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'this system has no FIFO')
    def test_a_fifo_gives_no_message(self):
        os.mkfifo(self.req / f'{self.new_id()}.json')
        self.assertEqual(self.box.requests(), [])
        self.one_line('not a regular file')
        self.assertEqual(os.listdir(self.req), [])

    def test_a_folder_gives_no_message_and_one_line_also_when_it_stays(self):
        (self.req / f'{self.new_id()}.json').mkdir()
        self.assertEqual(self.box.requests(), [])
        self.one_line('not a regular file')
        self.assertEqual(os.listdir(self.req), [])
        full = self.req / f'{self.new_id()}.json'
        full.mkdir()
        (full / 'file').write_text(MARK)
        self.assertEqual(self.box.requests(), [])
        self.one_line('not a regular file')
        self.ask('next')
        self.assertEqual(self.texts(), ['next'])
        self.assertEqual(self.lines, [])

    def test_one_pass_takes_50_entries_and_removes_the_other_ones_with_no_read(self):
        for n in range(outbox.MAX_ENTRIES + 1):
            self.ask(f'text {n}')
        with mock.patch.object(outbox._Folder, 'read', autospec=True,
                               side_effect=outbox._Folder.read) as read:
            texts = self.texts()
        self.assertEqual(texts, [f'text {n}' for n in range(50)])
        self.assertEqual(read.call_count, 50)
        self.one_line('takes 50 entries: removed 1 more with no read')
        self.assertEqual(len(os.listdir(self.req)), 50)

    def test_a_command_can_take_its_request_back(self):
        self.ask('gone')
        with mock.patch.object(outbox._Folder, 'read', side_effect=FileNotFoundError(2, 'gone')):
            self.assertEqual(self.box.requests(), [])
        self.assertEqual(self.lines, [])


class BadTargets(Posix):
    def test_a_linked_target_is_replaced_and_the_file_outside_stays(self):
        rid = self.ask()
        for name in (f'ans/{rid}.json', outbox.WHO_TEXT, outbox.READ_TEXT, outbox.NEW):
            self.link(self.path / name, self.outside / 'file.txt')
        self.box.answer(rid, 'the answer')
        for name in (outbox.WHO_TEXT, outbox.READ_TEXT, outbox.NEW):
            self.box.write(name, 'the digest')
        self.nothing_outside()
        for path in (self.ans / f'{rid}.json', self.path / 'who.txt', self.path / 'new'):
            self.assertTrue(stat.S_ISREG(os.lstat(path).st_mode))
        self.assertEqual((self.path / 'read.txt').read_text(), 'the digest')

    def test_the_removal_of_a_link_keeps_its_target(self):
        self.link(self.path / 'new', self.outside / 'file.txt')
        self.assertTrue(self.box.remove(outbox.NEW))
        self.assertFalse(os.path.lexists(self.path / 'new'))
        self.nothing_outside()

    def test_a_target_that_is_a_folder_is_an_error_and_no_temporary_file_stays(self):
        (self.path / 'who.txt').mkdir()
        with self.assertRaises(OSError):
            self.box.write(outbox.WHO_TEXT, 'the digest')
        self.assertEqual(files(self.path), {'req': None, 'ans': None, 'who.txt': None})

    def swap(self, name):
        """The agent puts a link to the folder outside in the place of a folder of the outbox."""
        os.rename(self.path / name, self.dir / 'old')
        self.link(self.path / name, self.outside)

    def test_a_swapped_request_folder_changes_nothing_outside(self):
        rid = self.ask()
        self.swap('req')
        for work in (self.box.requests, lambda: self.box.answer(rid, 'the answer')):
            with self.assertRaises(OSError):
                work()
        self.nothing_outside()

    def test_a_swapped_answer_folder_changes_nothing_outside_and_the_request_is_over(self):
        rid = self.ask()
        self.swap('ans')
        with self.assertRaises(OSError):
            self.box.answer(rid, 'the answer')
        with self.assertRaises(OSError):
            self.box.has_answer(rid)
        self.assertEqual(self.box.requests(), [])
        self.nothing_outside()

    def test_an_outbox_that_is_a_link_at_the_start_gets_no_folder(self):
        self.swap('')
        with self.assertRaises(OSError):
            self.make()
        self.nothing_outside()

    def test_a_swap_of_the_whole_outbox_changes_nothing_outside(self):
        self.swap('')
        if self.windows:
            with self.assertRaises(OSError):
                self.box.write(outbox.WHO_TEXT, 'the digest')
        else:  # the open folder is still the old one
            self.box.write(outbox.WHO_TEXT, 'the digest')
            self.assertEqual((self.dir / 'old' / 'who.txt').read_text(), 'the digest')
        self.nothing_outside()


class WindowsExchange(Exchange):
    windows = True

    def test_a_target_that_a_reader_holds_is_tried_again(self):
        held = [PermissionError(13, 'held')] * 2
        real = os.replace
        with mock.patch.object(outbox.os, 'replace',
                               side_effect=lambda *a, **k: self.fail_first(held, real, *a, **k)):
            self.box.write(outbox.NEW, 'text')
        self.assertEqual((self.path / 'new').read_text(), 'text')

    def test_a_target_that_stays_held_is_an_error(self):
        before = files(self.path)
        with mock.patch.object(outbox.os, 'replace', side_effect=PermissionError(13, 'held')), \
                mock.patch.object(outbox, 'time', mock.Mock()), self.assertRaises(PermissionError):
            self.box.write(outbox.NEW, 'text')
        self.assertEqual(files(self.path), before)

    @staticmethod
    def fail_first(errors, real, *args, **kwargs):
        if errors:
            raise errors.pop()
        return real(*args, **kwargs)


class WindowsBadEntries(BadEntries):
    windows = True


class WindowsBadTargets(BadTargets):
    windows = True

    def test_a_junction_is_no_real_folder(self):
        found = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        with mock.patch.object(gitpath.os, 'lstat', return_value=found):
            self.assertFalse(gitpath.real_folder(self.path))
        self.assertTrue(gitpath.real_folder(self.path))


if __name__ == '__main__':
    unittest.main()

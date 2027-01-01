"""The overlap messages of the message bus: which files count, which story was first, and when a pair
of stories gets a message. Each test has its own bus folder, and no test reads Git."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import busoverlap, busstore, common  # noqa: E402
import test_autopilot_busstore as store_tests  # noqa: E402  (no test runs twice)

CHANNEL = '/r/.git'
T = 1_798_700_000.0
HOUR = busoverlap.QUIET_S
A, B, C = 'f1/1', 'f1/2', 'f2/simple'


class Killed(BaseException):
    """The process was killed."""


class OverlapCase(store_tests.BusCase):
    def setUp(self):
        super().setUp()
        self.t = T
        clock = mock.patch.object(common, 'now', lambda: self.t)
        clock.start()
        self.addCleanup(clock.stop)
        self.sides = {}
        self.story(A, a=10)
        self.story(B, a=20)

    def story(self, address, started=1.0, **files):
        """A live story with the files `<key>.py` and the time when the driver first saw each one."""
        flow, story = address.split('/')
        side = {'address': address, 'started': started,
                'files': {f'{name}.py': t for name, t in files.items()}}
        self.sides[address] = side
        busstore.write_live({'flow': flow, 'story': story, 'channel': CHANNEL, 'started': started,
                             'files': side['files']})
        return side

    def tell(self, one=A, two=B):
        """The messages of this call, after one check of their fixed fields."""
        before = len(busstore.read()[0])
        busoverlap.tell(self.sides[one], self.sides[two], CHANNEL, None)
        messages = busstore.read()[0][before:]
        for message in messages:
            self.assertEqual((message['author'], message['kind'], message['channel']),
                             ('driver', 'overlap', CHANNEL))
        return messages

    def texts_to(self, one=A, two=B):
        """{address: the text} of this call; the text is the same for both stories."""
        messages = self.tell(one, two)
        self.assertEqual([m['to'] for m in messages], sorted([one, two]) if messages else [])
        self.assertLessEqual(len({m['text'] for m in messages}), 1)
        return messages[0]['text'] if messages else None

    def marks(self):
        path = self.bus / 'overlap.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


class Message(OverlapCase):
    def test_each_story_gets_one_message_with_the_files(self):
        one, two = self.tell()
        self.assertEqual((one['to'], two['to']), (A, B))
        self.assertEqual((one['text'], one['files'], one['more']),
                         (f'{A} and {B} change the same file: a.py. {A} was first', ['a.py'], 0))
        self.assertEqual((two['text'], two['files']), (one['text'], one['files']))
        self.assertNotEqual(one['key'], two['key'])

    def test_no_common_file_writes_nothing(self):
        self.story(B, b=5)
        self.assertEqual(self.tell(), [])
        self.assertFalse((self.bus / 'overlap.json').exists())

    def test_a_long_list_shows_ten_names_and_the_number_of_the_other_ones(self):
        files = {f'n{i:02}': 5 for i in range(13)}
        self.story(A, **files)
        self.story(B, **files)
        with mock.patch.object(busstore, 'MAX_FILES', 12):
            message = self.tell()[0]
        self.assertIn('n09.py and 3 more.', message['text'])
        self.assertNotIn('n10.py', message['text'])
        self.assertEqual((len(message['files']), message['more']), (12, 1))
        self.assertEqual(len(self.marks()[f'{A} {B}']['files']), 13)  # each one is told
        self.t += HOUR
        self.assertEqual(self.tell(), [])

    def test_a_plan_file_does_not_count(self):
        names = {'docs/plans/x.md': 1, 'docs/plans/completed/y.md': 2, 'docs/plans2/z.md': 3, 'a.py': 4}
        self.assertEqual(busoverlap.counted(names, 'docs/plans'), {'docs/plans2/z.md': 3, 'a.py': 4})
        for side in self.sides.values():
            side['files'] = busoverlap.counted({'docs/plans/x.md': 1}, 'docs/plans')
        self.assertEqual(self.tell(), [])

    def test_a_secret_file_name_is_hidden_and_the_other_names_show(self):
        (self.runner / 'config').write_text(f'notify_telegram_token = 1:{store_tests.TOKEN}\n',
                                            encoding='utf-8')
        self.sides[A]['files'] = {'a.py': 10, f'docs/{store_tests.TOKEN}.md': 11}
        self.sides[B]['files'] = {'a.py': 20, '[hidden]': 21}  # as the live board gives it
        message = self.tell()[0]
        self.assertIn('the same files: a.py, [hidden].', message['text'])
        self.assertEqual(message['files'], ['a.py', '[hidden]'])
        for path in self.bus.rglob('*.json*'):
            self.assertNotIn(store_tests.TOKEN, path.read_text(encoding='utf-8'), path)


class First(OverlapCase):
    def assert_first(self, address, one=A, two=B):
        text = self.texts_to(one, two)
        second = two if address == one else one
        self.assertTrue(text.startswith(f'{address} and {second} change '), text)
        self.assertTrue(text.endswith(f'{address} was first'), text)

    def test_the_story_that_got_a_common_file_first(self):
        self.story(A, started=1, a=30, own=2)  # a file of one story only says nothing
        self.story(B, started=9, a=20)
        self.assert_first(B)

    def test_the_story_that_started_first_for_equal_times(self):
        self.story(A, started=9, a=20)
        self.story(B, started=1, a=20)
        self.assert_first(B)

    def test_the_address_for_equal_starts_in_each_order_of_the_sides(self):
        self.story(B, a=10)
        self.story(C, a=10)
        self.assert_first(A)
        self.assert_first(B, C, B)

    def test_a_later_message_keeps_the_first_story(self):
        self.assert_first(A)
        self.t += HOUR
        self.story(A, a=40, b=40)
        self.story(B, a=20, b=20)
        self.assert_first(A)


class Noise(OverlapCase):
    def test_the_same_files_give_no_second_message(self):
        self.assertEqual(len(self.tell()), 2)
        self.t += 10 * HOUR
        self.assertEqual(self.tell(B, A), [])

    def test_a_new_common_file_waits_for_the_end_of_the_hour(self):
        self.tell()
        for address in (A, B):
            self.story(address, a=10, b=50, c=50)
        self.t += HOUR - 1
        self.assertEqual(self.tell(), [])
        self.t += 1
        text = self.texts_to()
        self.assertIn('the same files: b.py, c.py, a.py.', text)  # the new ones first
        self.t += HOUR
        self.assertEqual(self.tell(), [])

    def test_each_pair_has_its_own_hour(self):
        self.story(C, a=30)
        self.assertEqual([len(self.tell(*pair)) for pair in ((A, B), (A, C), (B, C))], [2, 2, 2])

    def test_a_story_that_starts_again_is_a_new_story(self):
        self.tell()
        self.story(B, started=2.5, a=20)
        self.assertEqual(len(self.tell()), 2)
        self.assertEqual(self.marks()[f'{A} {B}']['number'], 1)
        self.assertEqual(self.tell(), [])

    def test_a_clock_that_went_back_holds_no_message(self):
        self.tell()
        self.t -= 100 * HOUR
        for address in (A, B):
            self.story(address, a=10, b=50)
        self.assertEqual(len(self.tell()), 2)

    def test_the_mark_of_an_ended_story_goes(self):
        self.story(C, a=30)
        self.tell(A, C)
        busstore.remove_live(*C.split('/'))
        self.tell(A, B)
        self.assertEqual(list(self.marks()), [f'{A} {B}'])


class Faults(OverlapCase):
    def test_a_kill_between_the_two_posts_sends_only_the_second_one_again(self):
        real, count = busstore.post, []

        def post(*args, **options):
            if count:
                raise Killed
            count.append(1)
            return real(*args, **options)

        with mock.patch.object(busstore, 'post', post), self.assertRaises(Killed):
            self.tell()
        self.assertEqual(([m['to'] for m in busstore.read()[0]], self.marks()), ([A], {}))
        self.t += 60
        self.assertEqual([m['to'] for m in self.tell()], [B])
        self.assertEqual(self.tell(), [])

    def kill_before_the_mark(self):
        def crash(name):
            if name == 'bus.overlap':
                raise Killed

        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            self.tell()

    def test_a_kill_before_the_mark_posts_nothing_again(self):
        self.kill_before_the_mark()
        self.assertEqual((len(busstore.read()[0]), self.marks()), (2, {}))
        self.assertEqual(self.tell(), [])  # the log has the keys
        self.assertEqual(list(self.marks()), [f'{A} {B}'])

    def test_a_file_that_comes_after_a_kill_before_the_mark_gets_its_message(self):
        self.kill_before_the_mark()
        for address in (A, B):
            self.story(address, a=10, b=50)
        self.assertIn('b.py', self.texts_to())
        self.assertEqual(sorted(self.marks()[f'{A} {B}']['files']), ['a.py', 'b.py'])

    @unittest.skipIf(store_tests.ROOT_USER or not store_tests.POSIX,
                     'root and Windows can write in this folder')
    def test_a_read_only_bus_is_an_os_error_and_the_next_call_tells(self):
        os.chmod(self.bus, 0o500)
        self.addCleanup(os.chmod, self.bus, 0o700)
        with self.assertRaises(OSError):
            self.tell()
        os.chmod(self.bus, 0o700)
        self.assertEqual(len(self.tell()), 2)

    def test_a_damaged_mark_file_sends_no_message_again(self):
        self.tell()
        for text in ('not json', '[]', json.dumps({f'{A} {B}': 'x'})):
            with self.subTest(text=text):
                (self.bus / 'overlap.json').write_text(text, encoding='utf-8')
                self.assertEqual(self.tell(), [])
                self.assertEqual(self.marks()[f'{A} {B}']['files'], ['a.py'])


if __name__ == '__main__':
    unittest.main()

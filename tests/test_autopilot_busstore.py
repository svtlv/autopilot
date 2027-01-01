"""The store of the message bus: month files, the folder, the secret filter, damaged lines, the live
board, the overlap marks, the health and what `doctor` says about it."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import busstore, common, templates  # noqa: E402
import test_autopilot_gate as gate_tests  # noqa: E402  (no test runs twice)

DECEMBER = time.mktime((2026, 12, 31, 23, 0, 0, 0, 0, -1))
JANUARY = time.mktime((2027, 1, 1, 1, 0, 0, 0, 0, -1))
POSIX = not common.WINDOWS
ROOT_USER = POSIX and os.geteuid() == 0
TOKEN = 'Zx81-plain-token-value'


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class BusCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-bus-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = self.tmp / 'state'
        self.config = self.tmp / 'user' / 'config'
        self.config.parent.mkdir()
        self.runner = self.tmp / 'ralphex'
        self.runner.mkdir()
        env = mock.patch.dict(os.environ, {
            'AUTOPILOT_STATE_DIR': str(self.state), 'AUTOPILOT_CONFIG': str(self.config),
            'RALPHEX_CONFIG_DIR': str(self.runner)})
        env.start()
        self.addCleanup(env.stop)
        self.bus = self.state / 'bus'

    def message(self, text='I do this', **fields):
        return {'channel': '/r/.git', 'author': 'owner', 'kind': 'message', 'text': text, **fields}

    def fact(self, **fields):
        return self.message('the story starts', kind='fact', author='f1/1', fact='start', flow='f1',
                            story='1', **fields)

    def month(self):
        return self.bus / time.strftime('%Y-%m.jsonl')

    def texts(self):
        return [message['text'] for message in busstore.read()[0]]

    def use_dir(self, value):
        self.config.write_text(f'[bus]\ndir = {value}\n', encoding='utf-8')

    def at(self, when):
        """The clock of the driver shows the time when."""
        return mock.patch.object(common, 'now', return_value=when)


class Log(BusCase):
    def test_a_message_and_a_fact_have_their_fields(self):
        said = busstore.post(self.message(to='f1/2'))
        fact = busstore.post(self.fact(files=['a.py']), key='f1/1/1/start')
        self.assertEqual(list(said), ['id', 't', 'channel', 'author', 'kind', 'to', 'text'])
        self.assertEqual(list(fact), [
            'id', 't', 'channel', 'author', 'kind', 'to', 'text', 'fact', 'flow', 'story', 'stage',
            'result', 'branch', 'request', 'commit', 'files', 'more', 'key'])
        overlap = busstore.post(self.message(kind='overlap', files=['a.py'], more=0, stage='run'))
        self.assertEqual(list(overlap), [*said, 'files', 'more'])
        self.assertEqual(busstore.read(), ([said, fact, overlap], {}))
        self.assertNotEqual(said['id'], fact['id'])

    def test_each_month_has_its_file_and_read_gives_all_in_order(self):
        for when, text in ((DECEMBER, 'one'), (JANUARY, 'two')):
            with self.at(when):
                busstore.post(self.message(text))
        self.assertEqual(sorted(p.name for p in self.bus.iterdir()),
                         ['2026-12.jsonl', '2027-01.jsonl', 'live'])
        self.assertEqual(self.texts(), ['one', 'two'])

    def test_a_key_posts_one_time_also_after_the_month_changed(self):
        with self.at(DECEMBER):
            self.assertTrue(busstore.post(self.fact(), key='k1'))
            self.assertIsNone(busstore.post(self.fact(), key='k1'))
        with self.at(JANUARY):
            self.assertIsNone(busstore.post(self.fact(), key='k1'))
            self.assertTrue(busstore.post(self.fact(), key='k2'))
        self.assertEqual([m['key'] for m in busstore.read()[0]], ['k1', 'k2'])

    def test_a_check_sees_two_months_and_can_refuse_the_post(self):
        seen = []

        def check(messages, t):
            seen.append(([message['text'] for message in messages], t))
            if len(messages) == 3:
                raise ValueError('one too many')

        for when, text in ((DECEMBER - 40 * 86400, 'zero'), (DECEMBER, 'one'), (JANUARY, 'two')):
            with self.at(when):
                busstore.post(self.message(text))
        with self.at(JANUARY + 1):
            busstore.post(self.message('three'), check=check)
            with self.assertRaisesRegex(ValueError, 'one too many'):
                busstore.post(self.message('four'), check=check)
        self.assertEqual(seen, [(['one', 'two'], JANUARY + 1), (['one', 'two', 'three'], JANUARY + 1)])
        self.assertEqual(self.texts(), ['zero', 'one', 'two', 'three'])

    def test_a_torn_line_stays_and_the_next_lines_show(self):
        busstore.post(self.message('one'))
        with open(self.month(), 'ab') as fh:
            fh.write(b'{"id": "m-1", "text": "cut')
        torn = self.month().read_bytes()
        busstore.post(self.message('two'))
        busstore.post(self.message('three'))
        self.assertTrue(self.month().read_bytes().startswith(torn + b'\n'))
        self.assertEqual(self.texts(), ['one', 'two', 'three'])
        self.assertEqual(busstore.read()[1], {self.month().name: 1})

    def test_each_kind_of_damaged_line_is_counted_and_an_empty_one_is_not(self):
        good = busstore.post(self.message('one'))
        bad = [b'not json', b'[1]', b'{}', json.dumps({**good, 't': 'now'}).encode(),
               json.dumps({**good, 't': float('inf')}).encode(),
               json.dumps({**good, 't': -1}).encode(),
               *(json.dumps({**good, name: None}).encode()
                 for name in ('id', 'channel', 'author', 'kind')),
               json.dumps({**good, 'text': None}).encode(), b'[' * 100000]
        with open(self.month(), 'ab') as fh:
            fh.write(b'\n'.join([*bad, b'', b'  ', json.dumps(good).encode()]) + b'\n')
        messages, damaged = busstore.read()
        self.assertEqual(messages, [good, good])
        self.assertEqual(damaged, {self.month().name: len(bad)})

    def test_a_tail_goes_on_in_a_new_month_and_after_an_edit_by_hand(self):
        with self.at(DECEMBER):
            busstore.post(self.message('one'))
            busstore.post(self.message('two'))
        tail = busstore.Tail()
        self.assertEqual([m['text'] for m in tail.read()], ['one', 'two'])
        with self.at(JANUARY):
            busstore.post(self.message('three'))
        self.assertEqual([m['text'] for m in tail.read()], ['three'])
        month = self.bus / '2027-01.jsonl'
        month.write_bytes(b'')  # the owner took a message out
        self.assertEqual(tail.read(), [])
        with self.at(JANUARY):
            busstore.post(self.message('four'))
        self.assertEqual([m['text'] for m in tail.read()], ['four'])
        self.assertEqual(tail.read(), [])

    def test_a_month_path_that_is_no_regular_file(self):
        busstore.post(self.message('one'))
        (self.bus / '2020-01.jsonl').mkdir()  # an old one: the read skips it
        self.assertEqual(busstore.read(), ([mock.ANY], {}))
        self.month().unlink()
        if POSIX:
            os.mkfifo(self.month())  # an open of it would wait for a reader
        else:
            self.month().mkdir()
        with self.assertRaises(OSError):
            busstore.post(self.message('two'))
        self.assertEqual(busstore.read(), ([], {}))
        self.assertIn('not a regular file', busstore.health()['write_problem'])

    def test_a_text_that_utf8_cannot_hold_is_stored(self):
        busstore.post(self.message('a\udcffb'))
        busstore.post(self.fact(files=['x\udcff.py']))
        messages = busstore.read()[0]
        self.assertEqual((messages[0]['text'], messages[1]['files']), ('a?b', ['x?.py']))

    def test_writers_at_the_same_time(self):
        found = []

        def write(n):
            found.append(busstore.post(self.fact(), key='same'))
            busstore.post(self.message(f'text {n}'))

        threads = [threading.Thread(target=write, args=(n,)) for n in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        messages, damaged = busstore.read()
        self.assertEqual((len(messages), damaged), (7, {}))
        self.assertEqual((len(found), found.count(None)), (6, 5))
        self.assertEqual([m['t'] for m in messages], sorted(m['t'] for m in messages))

    def test_the_time_of_a_message_comes_after_the_wait_for_the_lock(self):
        real, clock = common.file_lock, [DECEMBER]

        @contextlib.contextmanager
        def lock(*args, **options):
            with real(*args, **options):
                clock[0] = JANUARY
                yield

        with mock.patch.object(common, 'file_lock', lock), \
                mock.patch.object(common, 'now', lambda: clock[0]):
            self.assertEqual(busstore.post(self.message('one'))['t'], JANUARY)
        self.assertTrue((self.bus / '2027-01.jsonl').is_file())

    def test_a_busy_lock_ends_the_post_after_a_short_time(self):
        self.assertLessEqual(busstore.LOCK_WAIT_S, 5)
        busstore.post(self.message('one'))
        with common.file_lock(self.bus / 'bus.lock'), \
                mock.patch.object(busstore, 'LOCK_WAIT_S', 0.01), \
                self.assertRaises(common.LockTimeout):
            busstore.post(self.message('two'))
        self.assertEqual(self.texts(), ['one'])


    def test_a_busy_lock_of_the_month_file_ends_the_post_too(self):
        busstore.post(self.message('one'))
        with common.file_lock(self.month().with_name(self.month().name + '.lock')), \
                mock.patch.object(busstore, 'LOCK_WAIT_S', 0.01), \
                self.assertRaises(common.LockTimeout):
            busstore.post(self.message('two'))
        self.assertEqual(self.texts(), ['one'])


class Folder(BusCase):
    def test_the_default_and_the_user_config(self):
        self.assertEqual(busstore.folder(), self.bus)
        for value in (self.tmp / 'my bus', f'"{self.tmp / "my bus"}"'):
            with self.subTest(value=value):
                self.use_dir(value)
                self.assertEqual(busstore.folder(), self.tmp / 'my bus')
        busstore.post(self.message())
        self.assertTrue((self.tmp / 'my bus' / self.month().name).is_file())
        self.assertFalse(self.bus.exists())

    def test_the_home_sign(self):
        self.use_dir('~/chat')
        self.assertEqual(busstore.folder(), Path.home() / 'chat')

    def test_a_value_that_is_not_used_is_a_problem(self):
        for value, problem in (('', None), ('some/bus', 'not an absolute path'),
                               ('~no-such-user-here/bus', 'not an absolute path')):
            with self.subTest(value=value):
                self.use_dir(value)
                health = busstore.health()
                self.assertEqual(health['folder'], str(self.bus))
                if problem:
                    self.assertIn(problem, health['dir_problem'])
                else:
                    self.assertIsNone(health['dir_problem'])
                self.assertIsNone(health['write_problem'])
        self.config.write_bytes(b'\xff\xfe')
        self.assertIn('cannot be read', busstore.health()['dir_problem'])
        self.assertEqual(busstore.folder(), self.bus)

    def test_a_repository_config_cannot_move_the_bus(self):
        repo = self.tmp / 'repo'
        (repo / '.autopilot').mkdir(parents=True)
        (repo / '.autopilot/config').write_text(f'[bus]\ndir = {self.tmp / "other"}\n',
                                                encoding='utf-8')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(repo)
        with mock.patch.object(common, 'git_root', return_value=str(repo)):
            self.assertEqual(busstore.folder(), self.bus)
            busstore.post(self.message(), repo=str(repo))
        self.assertFalse((self.tmp / 'other').exists())

    def test_the_template_names_the_key_for_the_user_file_only(self):
        parsed = templates.parse_template(templates.autopilot_template())
        self.assertNotIn('bus', parsed)  # no section that a repository can set
        self.assertIn('[bus] with the key dir', parsed['timeouts']['text'])

    @unittest.skipUnless(POSIX, 'the modes of POSIX')
    def test_the_folders_and_files_are_private(self):
        busstore.post(self.message())
        busstore.write_live({'flow': 'f1', 'story': '1', 'files': {}})
        self.assertEqual([mode(p) for p in (self.bus, self.bus / 'live')], [0o700, 0o700])
        self.assertEqual([mode(p) for p in (self.month(), self.bus / 'live/f1.1.json')],
                         [0o600, 0o600])

    @unittest.skipUnless(POSIX, 'the modes of POSIX')
    def test_the_files_are_private_in_a_folder_that_others_can_read(self):
        shared = self.tmp / 'shared'
        shared.mkdir()
        os.chmod(shared, 0o755)
        self.use_dir(shared)
        for _ in range(2):  # the second write keeps the mode
            busstore.post(self.message())
            busstore.write_live({'flow': 'f1', 'story': '1', 'files': {}})
        self.assertEqual(mode(shared), 0o755)
        self.assertEqual([mode(p) for p in (shared / self.month().name,
                                            shared / 'live/f1.1.json')], [0o600, 0o600])


class Secrets(BusCase):
    def setUp(self):
        super().setUp()
        (self.runner / 'config').write_text(f'notify_telegram_token = 1:{TOKEN}\n', encoding='utf-8')

    def test_the_classes(self):
        for text, found in (
                (f'I use {TOKEN} here', 'secret-value'),
                ('run agrouter --api-key=abc123 now', 'secret-arg'),
                ('first\n  api_key: abc123', 'secret-line'),
                ('clone https://me:pw@host/x.git', 'secret-login'),
                ('I set api_key=abc123 in it', 'secret-assign'),
                ('see https://host/x?a=1&access_token=abc123', 'secret-assign'),
                ('url: docs/x/client_secret="abc123"', 'secret-assign')):
            with self.subTest(text=text):
                self.assertEqual(busstore.secret_class(text), found)

    def test_a_text_with_no_secret_passes(self):
        for text in ('the key api_key is not set', 'I read the token: see docs', 'a = b',
                     'set api_key=<set> and --api-key=[hidden]', 'see https://host/a@b',
                     'clone https://<set>@host/x.git', 'https://host/x?page=2', ''):
            with self.subTest(text=text):
                self.assertIsNone(busstore.secret_class(text))

    def test_a_line_that_starts_with_a_secret_key_sets_it(self):
        # inside a line it is prose, but a config line looks the same as this one
        self.assertEqual(busstore.secret_class('token: see docs'), 'secret-line')

    def test_the_secrets_of_the_repository_count_too(self):
        repo = self.tmp / 'repo'
        (repo / '.ralphex').mkdir(parents=True)
        (repo / '.ralphex/config').write_text('notify_slack_token = own-repo-value\n',
                                              encoding='utf-8')
        text, repo = 'it is own-repo-value', str(repo)
        self.assertIsNone(busstore.secret_class(text))
        self.assertEqual(busstore.secret_class(text, repo), 'secret-value')
        with self.assertRaises(busstore.SecretRefused):
            busstore.post(self.message(text), repo=repo)
        self.assertEqual(busstore.post(self.fact(branch=text), repo=repo)['branch'], '[hidden]')
        busstore.write_live({'flow': 'f1', 'story': '1', 'branch': text, 'files': {}}, repo)
        self.assertEqual(busstore.live()[0]['branch'], '[hidden]')

    def test_a_refused_message_gives_the_class_only_and_writes_nothing(self):
        with self.assertRaises(busstore.SecretRefused) as raised:
            busstore.post(self.message('I set api_key=abc123 in it'))
        self.assertEqual(str(raised.exception), 'the text holds a secret (secret-assign)')
        self.assertFalse(self.bus.exists())

    def test_a_fact_hides_the_field_and_the_file_name(self):
        fact = busstore.post(self.fact(
            branch='feature/x', request=f'https://host/{TOKEN}', commit='abc',
            files=['a.py', f'docs/{TOKEN}.md', 'docs/access_token=abc123', 'b.py']))
        self.assertEqual((fact['branch'], fact['request'], fact['commit']),
                         ('feature/x', '[hidden]', 'abc'))
        self.assertEqual(fact['files'], ['a.py', '[hidden]', '[hidden]', 'b.py'])
        self.assertEqual(busstore.read()[0], [fact])
        # the text of a fact holds the title of a story
        fact = busstore.post({**self.fact(commit=TOKEN), 'text': f'the story starts ({TOKEN})'})
        self.assertEqual((fact['text'], fact['commit']), ('[hidden]', '[hidden]'))
        self.assertNotIn(TOKEN, self.month().read_text(encoding='utf-8'))

    def test_an_overlap_message_hides_them_and_is_not_refused(self):
        message = busstore.post(self.message(f'two stories change {TOKEN}.md', kind='overlap',
                                             files=['a.py', f'{TOKEN}.md']))
        self.assertEqual((message['text'], message['files']), ('[hidden]', ['a.py', '[hidden]']))

    def test_safe_names_hides_only_the_name_with_the_secret(self):
        names = {f'docs/{TOKEN}.md': 1, 'a.py': 2, 'x\udcff.py': 3}
        self.assertEqual(busstore.safe_names(names), ['[hidden]', 'a.py', 'x?.py'])
        self.assertEqual(busstore.safe_names([]), [])

    def test_a_live_record_hides_them_too(self):
        busstore.write_live({'flow': 'f1', 'story': '1', 'branch': f'x/{TOKEN}',
                             'files': {'a.py': 1, f'{TOKEN}.md': 2}})
        self.assertEqual(busstore.live(), [{'flow': 'f1', 'story': '1', 'branch': '[hidden]',
                                            'files': {'a.py': 1, '[hidden]': 2}}])


class LiveBoard(BusCase):
    def test_write_list_and_remove(self):
        self.assertEqual(busstore.live(), [])
        busstore.remove_live('f1', '1')  # nothing there: no error
        for story, stage in (('2', 'plan'), ('1', 'plan'), ('1', 'run')):
            busstore.write_live({'flow': 'f1', 'story': story, 'stage': stage, 'files': {'é.py': 1}})
        self.assertEqual([(r['story'], r['stage']) for r in busstore.live()],
                         [('1', 'run'), ('2', 'plan')])
        busstore.remove_live('f1', '1')
        self.assertEqual([r['story'] for r in busstore.live()], ['2'])

    def test_a_bus_folder_that_is_a_file_is_an_error_on_each_system(self):
        self.state.mkdir()
        self.bus.write_text('a file', encoding='utf-8')
        # Windows gives this error for a path below a file
        with mock.patch.object(os, 'listdir', side_effect=FileNotFoundError), \
                self.assertRaises(OSError):
            busstore.live()

    def test_a_damaged_record_is_left_out(self):
        busstore.write_live({'flow': 'f1', 'story': '1', 'files': {}})
        for name, text in (('f1.2.json', '[]'), ('f1.3.json', '{"flow": 1}'), ('.x.json', '{}'),
                           ('note.txt', 'x')):
            (self.bus / 'live' / name).write_text(text, encoding='utf-8')
        (self.bus / 'live/f1.4.json').mkdir()
        if POSIX:
            os.mkfifo(self.bus / 'live/f1.5.json')  # an open of it would wait for a writer
        self.assertEqual([r['story'] for r in busstore.live()], ['1'])

    def test_an_address_cannot_leave_the_folder(self):
        for flow, story in (('../x', '1'), ('f1', '../../x'), ('f1', ''), ('f1', None)):
            with self.subTest(flow=flow, story=story), self.assertRaises(ValueError):
                busstore.write_live({'flow': flow, 'story': story, 'files': {}})


class PairMarks(BusCase):
    def test_a_change_is_saved_at_the_end_of_the_block_only(self):
        with busstore.pair_marks() as marks:
            self.assertEqual(marks, {})
        path = self.bus / 'overlap.json'
        self.assertFalse(path.exists())  # no change, no file
        with busstore.pair_marks() as marks:
            marks['f1/1 f1/2'] = {'files': ['é.py']}
            self.assertFalse(path.exists())
        with self.assertRaises(OSError), busstore.pair_marks() as marks:
            marks.clear()
            raise OSError('the post failed')
        with busstore.pair_marks() as marks:
            self.assertEqual(marks, {'f1/1 f1/2': {'files': ['é.py']}})
        if POSIX:
            self.assertEqual(mode(path), 0o600)
        self.assertEqual((busstore.read(), busstore.live()), (([], {}), []))

    def test_one_process_at_a_time_holds_the_marks(self):
        with busstore.pair_marks(), mock.patch.object(busstore, 'LOCK_WAIT_S', 0.01), \
                self.assertRaises(common.LockTimeout), busstore.pair_marks():
            pass
        with busstore.pair_marks():  # a post in the block has its own lock
            busstore.post(self.message())

    @unittest.skipUnless(POSIX, 'Windows has no FIFO')
    def test_a_path_that_is_no_regular_file_is_not_read(self):
        self.bus.mkdir(parents=True)
        os.mkfifo(self.bus / 'overlap.json')  # an open of it would wait for a writer
        with busstore.pair_marks() as marks:
            self.assertEqual(marks, {})
            marks['p'] = 1
        with busstore.pair_marks() as marks:
            self.assertEqual(marks, {'p': 1})


class Health(BusCase):
    def test_before_the_first_post_it_creates_nothing(self):
        for value in (None, self.tmp / 'a/b/bus'):
            with self.subTest(dir=value):
                if value:
                    self.use_dir(value)
                before = sorted(self.tmp.rglob('*'))
                self.assertEqual(busstore.health(), {
                    'folder': str(value or self.bus), 'write_problem': None, 'dir_problem': None,
                    'damaged': {}})
                self.assertEqual(sorted(self.tmp.rglob('*')), before)

    def test_a_good_bus_and_a_damaged_line(self):
        busstore.post(self.message())
        self.assertEqual(busstore.health()['damaged'], {})
        with open(self.month(), 'ab') as fh:
            fh.write(b'x\n')
        health = busstore.health()
        self.assertEqual((health['write_problem'], health['damaged']),
                         (None, {self.month().name: 1}))

    def test_a_path_that_is_a_file(self):
        (self.tmp / 'file').write_text('x', encoding='utf-8')
        for value in (self.tmp / 'file', self.tmp / 'file/bus'):
            with self.subTest(dir=value):
                self.use_dir(value)
                self.assertIn('is not a folder', busstore.health()['write_problem'])
                with self.assertRaises(OSError):
                    busstore.post(self.message())
        self.assertEqual((self.tmp / 'file').read_text(encoding='utf-8'), 'x')

    @unittest.skipIf(ROOT_USER or not POSIX, 'root and Windows can write in this folder')
    def test_a_folder_with_no_right_to_write(self):
        self.bus.mkdir(parents=True)
        os.chmod(self.bus, 0o500)
        self.addCleanup(os.chmod, self.bus, 0o700)
        self.assertIn('no right to write', busstore.health()['write_problem'])
        with self.assertRaises(OSError):
            busstore.post(self.message())
        self.assertEqual(busstore.read(), ([], {}))

    @unittest.skipIf(ROOT_USER or not POSIX, 'root and Windows can read this file')
    def test_a_month_file_with_no_rights(self):
        busstore.post(self.message())
        os.chmod(self.month(), 0)
        self.assertIn('no right to change', busstore.health()['write_problem'])

    def test_it_never_raises(self):
        with mock.patch.object(busstore, '_place', side_effect=RuntimeError('no home')):
            self.assertIn('no home', busstore.health()['write_problem'])


class Doctor(gate_tests.DoctorCase):
    """The field `bus` of `doctor --json` and its warnings, in a repository that is ready."""

    def setUp(self):
        super().setUp()
        self.direct()
        self.write(self.repo / '.ralphex/.gitignore', '*\n')  # else a warning that is not ours
        self.config, self.bus = self.tmp / 'autopilot.config', self.tmp / 'state/bus'

    def post(self):
        return busstore.post({'channel': '/r/.git', 'author': 'owner', 'kind': 'message',
                              'text': 'I do this'})

    def assert_bus(self, warnings=(), **fields):
        """The report has these fields of `bus` and one warning with each text of warnings. The
        setup stays ready in each case."""
        report = self.report()
        self.assertEqual(report['bus'], {'folder': str(self.bus), 'write_problem': None,
                                         'dir_problem': None, 'damaged': {}, **fields})
        self.assertEqual(len(report['warnings']), len(warnings), report['warnings'])
        for line, text in zip(report['warnings'], warnings):
            self.assertTrue(line.startswith('message bus: '), line)
            self.assertIn(text, line)
        self.assertEqual((report['setup_incomplete'], report['setup_gate']['required'],
                          self.optional(report), report['setup_case']),
                         ([], [], ['notifications'], 'ready'))

    def test_a_good_folder_gives_no_warning(self):
        self.assert_bus()
        self.assertFalse(self.bus.exists(), 'doctor made the bus folder')
        self.post()
        self.assert_bus()

    def test_a_bus_section_of_the_user_config_changes_only_the_bus(self):
        self.write(self.config, '# my config\n')
        before = self.report()
        self.bus = self.tmp / 'shared'
        self.write(self.config, f'[bus]\ndir = {self.bus}\n')
        after = self.report()
        self.assertEqual(after.pop('bus')['folder'], str(self.bus))
        del before['bus']
        self.assertEqual(after, before)
        self.assert_bus()

    def test_a_folder_that_is_a_file(self):
        self.bus = self.write(self.tmp / 'file', 'x')
        self.write(self.config, f'[bus]\ndir = {self.bus}\n')
        problem = f'{self.bus} is not a folder'
        self.assert_bus([problem], write_problem=problem)

    @unittest.skipIf(ROOT_USER or not POSIX, 'root and Windows can write in this folder')
    def test_a_read_only_folder(self):
        self.post()
        os.chmod(self.bus, 0o500)
        self.addCleanup(os.chmod, self.bus, 0o700)
        problem = f'the driver has no right to write in {self.bus}'
        self.assert_bus([problem], write_problem=problem)

    def test_a_dir_that_is_not_used(self):
        self.write(self.config, '[bus]\ndir = shared/bus\n')
        problem = f'[bus] dir in {self.config} is not an absolute path, so it is not used'
        self.assert_bus([problem], dir_problem=problem)

    def test_damaged_lines_give_one_warning_and_no_text_of_a_line(self):
        self.post()
        month = next(self.bus.glob('*.jsonl')).name
        for name, text in (('2026-01.jsonl', f'{TOKEN}\n{TOKEN}\n'), (month, f'{TOKEN}\n')):
            with open(self.bus / name, 'a', encoding='utf-8') as fh:
                fh.write(text)
        self.assert_bus([f'damaged lines in {self.bus}: 2026-01.jsonl (2), {month} (1)'],
                        damaged={'2026-01.jsonl': 2, month: 1})
        self.assertNotIn(TOKEN, json.dumps(self.report()))

    def test_two_problems_give_two_warnings(self):
        self.write(self.config, '[bus]\ndir = shared/bus\n')
        self.write(self.bus, 'x')
        self.assert_bus(['is not a folder', 'is not an absolute path'],
                        write_problem=f'{self.bus} is not a folder',
                        dir_problem=f'[bus] dir in {self.config} is not an absolute path, so it is '
                                    'not used')


class DoctorHook(gate_tests.DoctorCase):
    """The field `bus_hook` of `doctor --json` and its warnings."""

    NONE = {'state': 'no run', 'session': None, 'time': None}

    def setUp(self):
        super().setUp()
        self.direct()
        self.write(self.repo / '.ralphex/.gitignore', '*\n')  # else a warning that is not ours

    def session(self, number, executor='codex', marks=(), status='done', repo=None, sid=None):
        """A saved session; marks None: one from before the hook. A higher number is newer."""
        sid = sid or f'20270101-1200{number:02d}-run-abcd'
        folder = common.state_root() / 'sessions' / sid
        self.write(folder / 'session.json', json.dumps(
            {'kind': 'run', 'executor': executor, 'repo': repo or str(self.repo),
             'created': 1000 + number, 'created_iso': f'2027-01-01T12:00:{number:02d}'}))
        state = {'status': status, **({} if marks is None else {'hook_marks': list(marks)})}
        self.write(folder / 'state.json', json.dumps(state))
        return sid

    def proof(self, state, number, sid):
        return {'state': state, 'session': sid, 'time': f'2027-01-01T12:00:{number:02d}'}

    def assert_hook(self, claude=NONE, codex=NONE):
        """The report has these proofs and one warning for each `no mark`, and the setup stays
        ready."""
        report = self.report()
        self.assertEqual(report['bus_hook'], {'claude': claude, 'codex': codex})
        missing = [proof['session'] for proof in (claude, codex) if proof['state'] == 'no mark']
        self.assertEqual(len(report['warnings']), len(missing), report['warnings'])
        for line, sid in zip(report['warnings'], missing):
            self.assertTrue(line.startswith('chat hook: '), line)
            self.assertIn(sid, line)
        self.assertEqual((report['setup_incomplete'], report['setup_case']), ([], 'ready'))
        return report['warnings']

    def test_no_session_gives_no_proof(self):
        self.assert_hook()

    def test_a_codex_run_with_no_mark(self):
        sid = self.session(1, repo=str(self.tmp / 'other'))  # also of another repository
        line, = self.assert_hook(codex=self.proof('no mark', 1, sid))
        for text in ('Codex', '/hooks', 'after each plugin update'):
            self.assertIn(text, line)

    def test_a_claude_run_with_no_mark(self):
        sid = self.session(1, 'claude')
        line, = self.assert_hook(claude=self.proof('no mark', 1, sid))
        for text in ('Claude Code', 'update the autopilot plugin', '`autopilot-bus read` works'):
            self.assertIn(text, line)

    def test_a_newer_run_with_a_mark_removes_the_line(self):
        self.session(1)
        sid = self.session(2, marks=['codex'], status='failed')
        self.assert_hook(codex=self.proof('ran', 2, sid))

    def test_a_newer_run_with_no_mark_gives_the_line_again(self):
        self.session(1, marks=['codex'])
        sid = self.session(2)
        self.assert_hook(codex=self.proof('no mark', 2, sid))

    def test_the_start_time_gives_the_newest_session_and_not_the_id(self):
        self.session(1, sid='20270101-120000-run-ffff')
        sid = self.session(2, marks=['codex'], sid='20270101-120000-plan-0000')
        self.assert_hook(codex=self.proof('ran', 2, sid))

    def test_a_mark_counts_for_a_host_that_is_not_the_executor(self):
        self.session(1, marks=['claude'])
        second = self.session(2, 'claude', marks=['codex'])
        self.assert_hook(claude=self.proof('no mark', 2, second),
                         codex=self.proof('ran', 2, second))

    def test_sessions_from_before_the_hook_and_runs_that_did_not_end_give_no_line(self):
        self.session(1, marks=None)
        self.session(2, 'claude', marks=None)
        for number, status in enumerate(('failed', 'stopped', 'running'), 3):
            self.session(number, status=status)
        self.assert_hook()

    def test_a_record_that_cannot_be_read_gives_no_line(self):
        sid = self.session(1)
        self.write(common.state_root() / 'sessions' / sid / 'state.json', '{')
        self.assert_hook()


if __name__ == '__main__':
    unittest.main()

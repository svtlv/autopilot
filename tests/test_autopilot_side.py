"""Story 3: the side record (`side`): the states of a task, the checks before a write, the result
file, `done`, `flow stop` and the lost start.

Every test makes its own temporary folder with its own Git repository and state folder. It starts
no conductor: a flow is made in-process with `flows.start_flow`.
"""
import contextlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import autopilot_route  # noqa: E402
from autopilot_driver import cli, common, flows, side  # noqa: E402
from autopilot_driver.flows import FlowError  # noqa: E402

GIT_ID = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
          'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
BRIEF = 'Read the logs of the nightly job and name the zebra-quartz error.\n'
RESULT = 'The nightly job fails at the walrus-lantern step.\n'


class Killed(BaseException):
    """A kill: no `except Exception` and no `except (FlowError, OSError)` sees it."""


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=str(cwd), check=True, capture_output=True,
                          text=True).stdout.strip()


def make_repo(path):
    path.mkdir(parents=True)
    git(path, 'init', '-q')
    git(path, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    (path / 'readme.txt').write_text('readme\n', encoding='utf-8')
    git(path, 'add', '--', 'readme.txt')
    git(path, 'commit', '-qm', 'init')
    return path


class SideCase(unittest.TestCase):
    """A state folder and a flow in repository `repo`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-side-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        autopilot_route.no_router(self)  # `start` routes the brief: no real agrouter
        self.state = self.tmp / 'state'
        env = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state), **GIT_ID})
        env.start()
        self.addCleanup(env.stop)
        self.repo = make_repo(self.tmp / 'work' / 'repo')
        self.flow = flows.start_flow('simple', 'a task', str(self.repo))['flow']
        self.folder = self.state / 'flows' / self.flow

    def start(self, brief=BRIEF, host='claude', **options):
        return side.start(self.flow, brief, host, **options)

    def result(self, sid, text=RESULT, age=60):
        """Write the result file of a task, as the subagent does, `age` seconds old."""
        path = side.result_path(self.flow, sid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))  # bytes: no CRLF on Windows
        then = time.time() - age
        os.utime(path, (then, then))
        return path

    def state_of(self, sid):
        return side.tasks_of(self.flow)[sid]['state']

    def record_text(self):
        path = self.folder / side.RECORD
        return path.read_text(encoding='utf-8') if path.is_file() else ''

    def set_flow(self, **fields):
        with flows.edit_flow(self.flow) as info:
            info.update(fields)

    def refused(self, call, *args, text, **kwargs):
        with self.assertRaises(FlowError) as caught:
            call(*args, **kwargs)
        self.assertIn(text, str(caught.exception))


class StateMachine(SideCase):
    def test_a_task_goes_from_running_to_ended_to_done(self):
        out = self.start()
        self.assertEqual((out['id'], out['state']), ('s1', 'running'))
        self.assertEqual(out['work']['kind'], 'none')
        self.assertEqual(out['route'], {'host': 'claude', 'model': None, 'effort': None, 'source': 'host-default'})
        self.assertEqual(out['result_file'], str(self.folder / 'side' / 's1' / 'result.txt'))
        self.assertTrue(Path(out['brief_file']).read_text(encoding='utf-8').startswith(BRIEF))
        self.assertIn('change no file', out['checkout'])
        self.assertEqual(self.state_of('s1'), 'running')
        self.refused(side.show, self.flow, 's1', text='no result yet')
        self.refused(side.done, self.flow, 's1', text='no result yet')
        self.result('s1')
        self.assertEqual(self.state_of('s1'), 'running')  # nothing has looked yet
        listed = side.list_tasks(self.flow)
        self.assertEqual([(t['id'], t['state']) for t in listed], [('s1', 'ended')])
        shown = side.show(self.flow, 's1')
        self.assertEqual((shown['text'], shown['cut'], shown['secret']), (RESULT, False, False))
        closed = side.done(self.flow, 's1')
        self.assertEqual((closed['state'], closed['already']), ('done', False))
        self.assertNotIn('warning', closed)
        again = side.done(self.flow, 's1')
        self.assertEqual((again['state'], again['already']), ('done', True))
        task = side.tasks_of(self.flow)['s1']
        self.assertEqual((task['result_size'], task['secret']), (len(RESULT), False))
        self.assertTrue(task['ended'] and task['done'])

    def test_ids_count_up_and_each_task_has_its_own_folder(self):
        ids = [self.start()['id'] for _ in range(3)]
        self.assertEqual(ids, ['s1', 's2', 's3'])
        for sid in ids:
            self.assertTrue(side.task_dir(self.flow, sid).joinpath('brief.md')
                            .read_text(encoding='utf-8').startswith(BRIEF))
        self.assertEqual([t['id'] for t in side.list_tasks(self.flow)], ids)

    def test_a_result_file_that_changed_a_moment_ago_keeps_the_task_running(self):
        self.start()
        path = self.result('s1', age=-30)  # still ahead of the clock: never settled, also on a slow machine
        self.assertEqual(side.refresh(self.flow), [])
        self.refused(side.show, self.flow, 's1', text='changed a moment ago')
        self.refused(side.done, self.flow, 's1', text='changed a moment ago')
        then = time.time() - side.QUIET_S - 1
        os.utime(path, (then, then))
        self.assertEqual(side.refresh(self.flow), ['s1'])
        self.assertEqual(self.state_of('s1'), 'ended')
        self.assertEqual(side.refresh(self.flow), [])

    def test_an_empty_result_file_ends_nothing(self):
        self.start()
        self.result('s1', text='')
        self.assertEqual(side.refresh(self.flow), [])
        self.assertEqual(self.state_of('s1'), 'running')

    def test_show_needs_a_result_and_reads_a_done_task_too(self):
        self.start()
        self.result('s1')
        side.done(self.flow, 's1')
        self.assertEqual(side.show(self.flow, 's1')['text'], RESULT)
        self.refused(side.show, self.flow, 's9', text='unknown side task')
        self.refused(side.show, self.flow, 'x1', text='bad side task id')

    def test_show_refuses_a_stopped_task_whose_result_file_is_empty(self):
        self.start()
        self.result('s1', text='')
        side.mark_stopped(self.flow)
        self.refused(side.show, self.flow, 's1', text='no result yet')

    def test_a_flow_that_stops_between_the_check_and_the_record_takes_no_task(self):
        real = side.check_flow
        calls = []

        def stop_after_first_check(flow, info):
            real(flow, info)
            if not calls:  # the check before the lock: `flow stop` comes right after it
                calls.append(1)
                self.set_flow(kind='simple', state='stopping')

        with mock.patch.object(side, 'check_flow', stop_after_first_check):
            self.refused(self.start, text='is stopping')
        self.assertEqual(side.tasks_of(self.flow), {})

    def test_a_bad_brief_host_or_flow_writes_nothing(self):
        self.refused(side.start, self.flow, BRIEF, 'gemini', text='bad host')
        self.assertFalse((self.folder / side.RECORD).exists())
        self.assertFalse((self.folder / 'side').exists())

    def test_a_flow_in_triage_or_stopping_or_done_takes_no_task(self):
        with flows.edit_flow(self.flow) as info:
            info['kind'] = flows.PENDING
        self.refused(self.start, text='waits for triage')
        for state in ('stopping', 'stopped', 'done'):
            self.set_flow(kind='simple', state=state)
            self.refused(self.start, text=f'is {state}')
        self.assertFalse((self.folder / side.RECORD).exists())
        self.refused(side.start, 'flow-20260101-000000-0000', BRIEF, 'claude', text='unknown flow')

    def test_options_that_do_not_fit_are_refused(self):
        free = self.tmp / 'free'
        free.mkdir()
        self.refused(self.start, worktree=True, dir_=str(free), text='exclude each other')
        self.refused(self.start, repo=str(self.repo), text='need --worktree')
        self.refused(self.start, base='main', text='need --worktree')
        self.assertFalse((self.folder / side.RECORD).exists())


class Briefs(SideCase):
    def test_a_brief_that_is_empty_long_or_unsafe_writes_nothing(self):
        for brief, text in (('  \n', 'empty'), ('x' * (side.BRIEF_CHARS + 1), 'at most'),
                            ('a\0b', 'NUL'),
                            ('run it with --api-key=sk-live-1234567890', 'secret'),
                            ('the password is in the vault', 'secret')):
            with self.subTest(text=text):
                self.refused(self.start, brief, text=text)
        self.assertFalse((self.folder / side.RECORD).exists())
        self.assertFalse((self.folder / 'side').exists())

    def test_a_brief_at_the_limit_passes_and_no_error_names_the_brief(self):
        self.assertEqual(self.start('x' * side.BRIEF_CHARS)['id'], 's1')
        with self.assertRaises(FlowError) as caught:
            self.start('use the api_key zebra-quartz')
        self.assertNotIn('zebra-quartz', str(caught.exception))

    def test_no_field_of_the_record_or_the_list_holds_the_brief_or_the_result(self):
        self.start()
        self.result('s1')
        listed = side.list_tasks(self.flow)
        side.show(self.flow, 's1')
        side.done(self.flow, 's1')
        everything = self.record_text() + repr(listed) + repr(side.list_tasks(self.flow))
        for word in ('zebra-quartz', 'walrus-lantern', 'nightly'):
            self.assertNotIn(word, everything)
        self.assertIn('zebra-quartz', side.task_dir(self.flow, 's1').joinpath('brief.md')
                      .read_text(encoding='utf-8'))
        task = side.tasks_of(self.flow)['s1']
        self.assertGreaterEqual(task['ran'], task['started'])
        self.assertEqual(set(task), {'id', 'state', 'work', 'route', 'started', 'ended', 'done',
                                     'ran', 'result_size', 'secret', 'checkout_state',
                                     'checkout_changed', 'cleaned', 'worktree_removed'})


class Results(SideCase):
    def test_a_result_with_a_secret_is_not_printed_and_sets_the_flag(self):
        self.start()
        self.result('s1', text='found it\napi_key = sk-live-1234567890\n')
        out = side.show(self.flow, 's1')
        self.assertTrue(out['secret'])
        self.assertNotIn('text', out)
        self.assertNotIn('sk-live', repr(out) + self.record_text())
        self.assertIn('read the result file', out['note'])
        self.assertIs(side.tasks_of(self.flow)['s1']['secret'], True)
        self.assertEqual(side.done(self.flow, 's1')['state'], 'done')  # a flag, not a block

    def test_the_name_of_a_secret_key_in_a_result_is_not_printed(self):
        self.start()
        self.result('s1', text='the password of the job is stored in the vault\n')
        self.assertTrue(side.show(self.flow, 's1')['secret'])

    def test_a_long_result_is_cut_at_the_limit(self):
        self.start()
        self.result('s1', text='word ' * 2000)
        out = side.show(self.flow, 's1')
        self.assertTrue(out['cut'])
        self.assertLessEqual(len(out['text']), side.SHOW_CHARS)
        self.assertGreater(len(out['text']), side.SHOW_CHARS - 20)
        self.assertTrue(out['text'].endswith(side.CUT))
        self.assertEqual(out['result_size'], 10000)
        self.result('s1', text='x' * side.SHOW_CHARS)
        self.assertFalse(side.show(self.flow, 's1')['cut'])

    def test_a_result_over_the_read_limit_shows_its_head_and_its_size(self):
        self.start()
        self.result('s1', text='a' * (side.READ_BYTES + 100))
        out = side.show(self.flow, 's1')
        self.assertEqual(out['result_size'], side.READ_BYTES + 100)
        self.assertEqual(len(out['text']), side.SHOW_CHARS)

    def test_a_result_that_is_not_utf8_is_shown_with_replacement_marks(self):
        self.start()
        path = self.result('s1')
        path.write_bytes(b'bad \xff byte\n')
        then = time.time() - 60
        os.utime(path, (then, then))
        self.assertEqual(side.show(self.flow, 's1')['text'], 'bad \ufffd byte\n')


class FinalMessage(SideCase):
    def message(self, text):
        path = self.tmp / 'final.txt'
        path.write_bytes(text.encode('utf-8'))
        return str(path)

    def test_done_with_a_result_file_writes_the_result_and_closes_the_task(self):
        self.start()
        self.refused(side.done, self.flow, 's1', text='--result-file')
        out = side.done(self.flow, 's1', self.message(RESULT))
        self.assertEqual((out['state'], out['already']), ('done', False))
        self.assertEqual(side.result_path(self.flow, 's1').read_text(encoding='utf-8'), RESULT)
        task = side.tasks_of(self.flow)['s1']
        self.assertEqual((task['result_size'], task['secret']), (len(RESULT), False))
        self.assertEqual(side.show(self.flow, 's1')['text'], RESULT)

    def test_a_final_message_with_a_secret_empty_or_missing_writes_nothing(self):
        self.start()
        self.refused(side.done, self.flow, 's1', self.message('api_key = sk-live-1234567890'),
                     text='holds a secret')
        self.refused(side.done, self.flow, 's1', self.message(' \n'), text='empty')
        self.refused(side.done, self.flow, 's1', str(self.tmp / 'nothing'), text='cannot read')
        self.assertFalse(side.result_path(self.flow, 's1').exists())
        self.assertEqual(self.state_of('s1'), 'running')

    def test_a_task_with_a_result_file_takes_no_final_message(self):
        self.start()
        self.result('s1')
        self.refused(side.done, self.flow, 's1', self.message('other'), text='its result already')
        self.assertEqual(side.result_path(self.flow, 's1').read_text(encoding='utf-8'), RESULT)

    def test_a_stopped_task_with_no_result_takes_a_final_message(self):
        self.start()
        side.mark_stopped(self.flow)
        out = side.done(self.flow, 's1', self.message(RESULT))
        self.assertEqual(out['state'], 'done')
        self.assertEqual(side.show(self.flow, 's1')['text'], RESULT)


class Stopped(SideCase):
    def test_flow_stop_marks_open_tasks_and_keeps_the_result_readable(self):
        self.start()
        self.start()
        self.start()
        self.result('s2')
        side.refresh(self.flow)  # s2 ended: the stop leaves it
        self.result('s3')  # not seen yet
        self.assertEqual(side.mark_stopped(self.flow), ['s1', 's3'])
        self.assertEqual([self.state_of(s) for s in ('s1', 's2', 's3')],
                         ['stopped', 'ended', 'stopped'])
        self.assertEqual(side.show(self.flow, 's3')['text'], RESULT)  # still readable
        self.assertEqual(side.mark_stopped(self.flow), [])
        self.assertEqual(side.refresh(self.flow), [])  # a stopped task stays stopped
        for sid in ('s1', 's2', 's3'):
            self.assertEqual(side.done(self.flow, sid)['state'], 'done')

    def test_a_flow_with_no_task_writes_no_record(self):
        self.assertEqual(side.mark_stopped(self.flow), [])
        self.assertFalse((self.folder / side.RECORD).exists())


class Stale(SideCase):
    def test_a_running_task_is_stale_after_the_limit_with_no_sign_of_life(self):
        self.start()
        task = side.tasks_of(self.flow)['s1']
        base = side.last_sign(self.flow, task)
        self.assertFalse(side.stale(self.flow, task, base + side.STALE_S - 1))
        self.assertTrue(side.stale(self.flow, task, base + side.STALE_S + 1))
        listed = side.list_tasks(self.flow)[0]
        self.assertFalse(listed['stale'])
        self.result('s1', age=0)  # a sign of life: the file changed just now
        new = side.last_sign(self.flow, task)
        self.assertGreaterEqual(new, base)
        self.assertFalse(side.stale(self.flow, task, new + side.STALE_S - 1))

    def test_only_a_running_task_is_stale(self):
        self.start()
        side.mark_stopped(self.flow)
        task = side.tasks_of(self.flow)['s1']
        self.assertFalse(side.stale(self.flow, task, time.time() + 10 * side.STALE_S))

    def test_the_limit_is_the_default_of_the_flow_wait(self):
        args = cli.build_parser().parse_args(['flow', 'next', '--flow', self.flow])
        self.assertEqual(side.STALE_S, args.timeout)


class Checkout(SideCase):
    def test_a_change_of_the_flow_checkout_gives_the_warning_and_the_flag(self):
        self.start()
        self.result('s1')
        (self.repo / 'new.txt').write_text('a file of the subagent\n', encoding='utf-8')
        out = side.done(self.flow, 's1')
        self.assertTrue(out['checkout_changed'])
        self.assertEqual(out['warning'], side.CHECKOUT_WARNING)
        self.assertIn('changed since the task started', out['warning'])
        self.assertIs(side.tasks_of(self.flow)['s1']['checkout_changed'], True)

    def test_a_checkout_that_did_not_change_gives_no_warning(self):
        self.start()
        self.result('s1')
        out = side.done(self.flow, 's1')
        self.assertIs(out['checkout_changed'], False)
        self.assertNotIn('warning', out)

    def test_the_folders_of_the_runner_and_a_file_that_is_back_do_not_count(self):
        (self.repo / 'wip.txt').write_text('before\n', encoding='utf-8')  # dirty at the start
        self.start()
        self.result('s1')
        progress = self.repo / '.ralphex' / 'progress'
        progress.mkdir(parents=True)
        (progress / 'log.txt').write_text('the runner writes\n', encoding='utf-8')
        self.assertFalse(side.done(self.flow, 's1')['checkout_changed'])

    def test_a_change_of_a_file_that_was_dirty_at_the_start_counts(self):
        (self.repo / 'wip.txt').write_text('before\n', encoding='utf-8')
        self.start()
        self.result('s1')
        (self.repo / 'wip.txt').write_text('after\n', encoding='utf-8')
        self.assertTrue(side.done(self.flow, 's1')['checkout_changed'])

    def test_a_task_in_a_worktree_has_no_checkout_line_at_start(self):
        out = self.start(worktree=True)
        self.assertNotIn('checkout', out)


class LostStart(SideCase):
    def kill_at_the_flip(self):
        def crash(name):
            if name == 'side.placed':
                raise Killed(name)
        return mock.patch.object(common, 'crash_point', crash)

    def test_a_kill_between_the_work_place_and_the_flip_leaves_a_starting_task(self):
        with self.kill_at_the_flip(), self.assertRaises(Killed):
            self.start(worktree=True)
        task = side.tasks_of(self.flow)['s1']
        self.assertEqual(task['state'], 'starting')
        branch = f'side/{self.flow}-s1'
        self.assertEqual(task['work']['branch'], branch)
        self.assertEqual(task['work']['kind'], 'worktree')
        folder = self.repo.with_name('repo-side-s1')
        self.assertTrue(folder.is_dir())
        self.assertIn(folder.as_posix(), git(self.repo, 'worktree', 'list', '--porcelain'))
        self.assertTrue((side.task_dir(self.flow, 's1') / 'brief.md').is_file())
        self.assertFalse((self.folder / 'side.lock').exists())  # the lock is free again
        # the next task counts on
        self.assertEqual(self.start()['id'], 's2')

    def test_a_starting_task_is_closed_by_flow_stop_then_done(self):
        with self.kill_at_the_flip(), self.assertRaises(Killed):
            self.start()
        self.refused(side.done, self.flow, 's1', text='flow stop')
        self.refused(side.show, self.flow, 's1', text='no result yet')
        self.assertEqual(side.refresh(self.flow), [])
        self.assertEqual(side.mark_stopped(self.flow), ['s1'])
        self.assertEqual(side.done(self.flow, 's1')['state'], 'done')

    def test_a_work_place_that_fails_rolls_the_record_back(self):
        git(self.repo, 'branch', f'side/{self.flow}-s1')  # the branch name is taken
        self.refused(self.start, worktree=True, text='exists already')
        self.assertEqual(side.tasks_of(self.flow), {})
        self.assertEqual(side.list_tasks(self.flow), [])
        self.assertFalse((self.folder / 'side' / 's1').exists())
        self.assertFalse(self.repo.with_name('repo-side-s1').exists())
        git(self.repo, 'branch', '-D', f'side/{self.flow}-s1')
        self.assertEqual(self.start(worktree=True)['id'], 's1')  # the id is free again

    def test_a_task_that_done_closed_stays_when_its_work_place_fails(self):
        def stop_done_then_fail(*args):
            side.mark_stopped(self.flow)
            side.done(self.flow, 's1')
            raise OSError(28, 'no space')
        with mock.patch.object(side.sideplace, 'make_worktree', stop_done_then_fail):
            self.refused(self.start, worktree=True, text='cannot make the side task')
        self.assertEqual(side.tasks_of(self.flow)['s1']['state'], 'done')
        self.assertEqual(self.start()['id'], 's2')  # the id of a closed task is not used again

    def test_a_rollback_keeps_the_brief_of_the_next_task_with_its_id(self):
        real_edit = side.edit
        other = []

        @contextlib.contextmanager
        def edit(flow):
            with real_edit(flow) as tasks:
                yield tasks
            if not other and 's1' not in side.tasks_of(flow):
                other.append(None)  # the lock is free: another chat starts a task now
                other[0] = self.start()

        def fail(*args):
            raise OSError(28, 'no space')
        with mock.patch.object(side, 'edit', edit), \
                mock.patch.object(side.sideplace, 'make_worktree', fail):
            self.refused(self.start, worktree=True, text='cannot make the side task')
        self.assertEqual(other[0]['id'], 's1')
        self.assertTrue(Path(other[0]['brief_file']).is_file())

    def test_done_closes_nothing_when_the_task_that_it_read_is_rolled_back(self):
        with self.kill_at_the_flip(), self.assertRaises(Killed):
            self.start()
        side.mark_stopped(self.flow)
        real_get = side.get

        def get_then_roll_back(flow, sid):
            task = real_get(flow, sid)
            side._roll_back(flow, sid)
            return task
        with mock.patch.object(side, 'get', get_then_roll_back):
            self.refused(side.done, self.flow, 's1', text='no longer the task')
        self.assertEqual(side.tasks_of(self.flow), {})

    def test_done_leaves_the_next_task_with_the_id_of_a_rolled_back_task(self):
        with self.kill_at_the_flip(), self.assertRaises(Killed):
            self.start()
        side.mark_stopped(self.flow)
        final = self.tmp / 'final.txt'
        final.write_text('the result of the old task', encoding='utf-8')
        real_get = side.get

        def get_then_reuse(flow, sid):
            task = real_get(flow, sid)
            side._roll_back(flow, sid)
            self.assertEqual(self.start()['id'], sid)
            return task
        with mock.patch.object(side, 'get', get_then_reuse):
            self.refused(side.done, self.flow, 's1', str(final), text='no longer the task')
        self.assertEqual(side.tasks_of(self.flow)['s1']['state'], 'running')
        self.assertFalse(side.result_path(self.flow, 's1').exists())

    def test_a_folder_that_cannot_be_made_is_an_error_and_a_rollback(self):
        real = common.atomic_write

        def write(path, data):
            if Path(path).name == side.BRIEF:
                raise PermissionError(13, 'denied')
            return real(path, data)
        with mock.patch.object(common, 'atomic_write', write):
            self.refused(self.start, text='cannot make the side task')
        self.assertEqual(side.tasks_of(self.flow), {})
        self.assertFalse((self.folder / 'side' / 's1').exists())

    def test_a_flow_that_stops_while_the_task_starts_keeps_the_task_stopped(self):
        real = side.sideplace.make_worktree

        def stop_then_make(*args):
            side.mark_stopped(self.flow)
            return real(*args)
        with mock.patch.object(side.sideplace, 'make_worktree', stop_then_make):
            self.refused(self.start, worktree=True, text='stopped while side task s1 started')
        task = side.tasks_of(self.flow)['s1']
        self.assertEqual(task['state'], 'stopped')
        self.assertEqual(task['work']['path'], str(self.repo.with_name('repo-side-s1')))


class WorkPlaces(SideCase):
    def test_a_worktree_task_records_its_place_and_makes_the_branch(self):
        out = self.start(worktree=True)
        place = self.repo.with_name('repo-side-s1')
        self.assertEqual(out['work'], {
            'kind': 'worktree', 'path': str(place), 'repo': str(self.repo), 'base': 'main',
            'base_sha': git(self.repo, 'rev-parse', 'main'), 'branch': f'side/{self.flow}-s1'})
        self.assertTrue(place.is_dir())
        self.assertEqual(git(place, 'branch', '--show-current'), f'side/{self.flow}-s1')
        # the team chat keeps the channel: the repository can be gone later
        self.assertEqual(side.tasks_of(self.flow)['s1']['work']['channel'],
                         str(common.git_common_dir(self.repo)))

    def test_a_task_with_no_place_makes_no_worktree_and_no_branch(self):
        before = (git(self.repo, 'worktree', 'list'), git(self.repo, 'branch', '--list'))
        self.start()
        self.assertEqual((git(self.repo, 'worktree', 'list'), git(self.repo, 'branch', '--list')),
                         before)

    def test_a_dir_task_records_the_folder_and_makes_nothing(self):
        free = self.tmp / 'free'
        free.mkdir()
        out = self.start(dir_=str(free))
        self.assertEqual((out['work']['kind'], out['work']['path']), ('dir', str(free)))
        self.assertEqual(list(free.iterdir()), [])

    def test_a_refused_place_writes_nothing(self):
        self.refused(self.start, dir_=str(self.repo), text='the checkout of flow')
        self.refused(self.start, worktree=True, base='nothing', text='not a branch or a commit')
        self.refused(self.start, worktree=True, repo=str(self.tmp / 'work'),
                     text='top folder of a Git work tree')
        self.assertFalse((self.folder / side.RECORD).exists())
        self.assertFalse((self.folder / 'side').exists())


if __name__ == '__main__':
    unittest.main()

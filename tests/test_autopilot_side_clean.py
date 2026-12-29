"""Story 3: the `side` commands, `flow stop` of side tasks and the clean-up of side worktrees
(`cleanup.remove_side`, `flowclean.clean_flow`).

Every test makes its own temporary folder with its own Git repository and state folder. It starts
no conductor: a flow is made in-process with `flows.start_flow`.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import test_autopilot_side as base  # noqa: E402
from autopilot_driver import (  # noqa: E402
    cleanup, cli, common, flowclean, flowcmd, flows, mergeproof, removal, side)
from autopilot_driver.flows import FlowError  # noqa: E402

git, Killed, BRIEF, RESULT = base.git, base.Killed, base.BRIEF, base.RESULT


def commit(folder, name='work.txt', text='work\n'):
    (Path(folder) / name).write_text(text, encoding='utf-8')
    git(folder, 'add', '--', name)
    git(folder, 'commit', '-qm', f'add {name}')
    return git(folder, 'rev-parse', 'HEAD')


class CleanCase(base.SideCase):
    def worktree_task(self, **options):
        """A `done` task with a worktree: (id, folder, branch)."""
        out = self.start(worktree=True, **options)
        self.result(out['id'])
        side.done(self.flow, out['id'])
        return out['id'], Path(out['work']['path']), out['work']['branch']

    def clean(self, sid):
        return cleanup.clean_side(self.flow, sid)

    def branches(self):
        return git(self.repo, 'branch', '--list', 'side/*').split()

    def worktrees(self):
        return git(self.repo, 'worktree', 'list', '--porcelain')

    def decisions(self):
        return [d for d in common.read_jsonl(self.folder / 'decisions.jsonl')
                if d.get('kind') == 'recovery']


class RemoveSide(CleanCase):
    def test_clean_removes_a_clean_done_worktree_and_its_branch(self):
        sid, folder, branch = self.worktree_task()
        self.assertTrue(folder.is_dir())
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch'], out['kept']),
                         (True, True, 'deleted', []))
        self.assertFalse(folder.exists())
        self.assertEqual(self.branches(), [])
        self.assertNotIn(str(folder), self.worktrees())
        task = side.tasks_of(self.flow)[sid]
        self.assertTrue(task['cleaned'])
        self.assertTrue(task['worktree_removed'])
        self.assertEqual(self.decisions(), [])
        again = self.clean(sid)
        self.assertEqual((again['already'], again['done']), (True, True))

    def test_a_task_that_is_not_done_is_refused(self):
        sid = self.start(worktree=True)['id']
        self.refused(self.clean, sid, text='side done first')
        self.result(sid)
        side.refresh(self.flow)
        self.assertEqual(self.state_of(sid), 'ended')
        self.refused(self.clean, sid, text='side done first')
        self.refused(self.clean, 's9', text='unknown side task')
        self.assertTrue(Path(side.tasks_of(self.flow)[sid]['work']['path']).is_dir())

    def test_a_changed_file_or_an_untracked_file_keeps_everything(self):
        for name, write in (('readme.txt', 'changed\n'), ('new.txt', 'new\n')):
            with self.subTest(file=name):
                sid, folder, branch = self.worktree_task()
                (folder / name).write_text(write, encoding='utf-8')
                out = self.clean(sid)
                self.assertEqual((out['removed'], out['done'], out['local_branch']),
                                 (False, False, 'kept'))
                self.assertIn(name, out['kept'][0])
                self.assertTrue(folder.is_dir())
                self.assertIn(branch, self.branches())
                self.assertIsNone(side.tasks_of(self.flow)[sid]['cleaned'])
                before = len(self.decisions())
                self.clean(sid)  # the same result adds no second line
                self.assertEqual(len(self.decisions()), before)
                self.assertIn(f'Kept the worktree {folder.as_posix()}', self.decisions()[-1]['text'])

    def test_a_config_copy_that_cannot_be_deleted_keeps_the_worktree(self):
        sid, folder, branch = self.worktree_task()
        (folder / 'copy.cfg').write_text('x\n', encoding='utf-8')
        real = Path.unlink

        def locked(path, *args, **kwargs):  # the lock files of the driver still go
            if path.name == 'copy.cfg':
                raise PermissionError(13, 'locked')
            return real(path, *args, **kwargs)
        with mock.patch.object(removal, 'folder_blockers', return_value=([], ['copy.cfg'])), \
                mock.patch.object(Path, 'unlink', locked):
            out = self.clean(sid)  # no traceback: the file is the reason to keep everything
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (False, False, 'kept'))
        self.assertIn('cannot delete copy.cfg', out['kept'][0])
        self.assertTrue(folder.is_dir())
        self.assertIn(branch, self.branches())
        self.assertIsNone(side.tasks_of(self.flow)[sid]['cleaned'])

    def test_a_branch_with_a_commit_that_no_other_branch_holds_is_kept(self):
        sid, folder, branch = self.worktree_task()
        tip = commit(folder)
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (False, False, 'kept'))
        self.assertIn('has commits that are not merged into main', out['kept'][0])
        self.assertTrue(folder.is_dir())
        self.assertEqual(git(self.repo, 'rev-parse', f'refs/heads/{branch}'), tip)

    def test_a_branch_merged_into_another_branch_is_removed(self):
        """Only a merge into a target counts: not some other branch, also not the one that the task
        started from."""
        git(self.repo, 'branch', 'scratch')
        sid, folder, branch = self.worktree_task(base='scratch')
        tip = commit(folder)
        git(self.repo, 'branch', '-f', 'scratch', branch)
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (False, False, 'kept'))
        self.assertIn('has commits that are not merged into main', out['kept'][0])
        self.assertEqual(git(self.repo, 'rev-parse', f'refs/heads/{branch}'), tip)
        git(self.repo, 'merge', '-q', '--no-edit', branch)
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (True, True, 'deleted'))
        self.assertEqual(self.branches(), [])
        self.assertTrue((self.repo / 'work.txt').is_file())

    def test_the_base_of_the_published_request_is_a_target(self):
        """A run in the checkout can publish into a branch that no other record names."""
        sid, folder, branch = self.worktree_task()
        commit(folder)
        git(self.repo, 'branch', 'release', branch)
        with flows.edit_flow(self.flow) as info:
            info['publish'] = {'branch': 'feature', 'base': 'release'}
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done']), (True, True), out)

    def test_a_live_session_in_the_folder_keeps_it(self):
        sid, folder, branch = self.worktree_task()
        sdir = self.state / 'sessions' / 'sess-1'
        common.write_json(sdir / 'session.json', {'repo': str(folder), 'flow': self.flow})
        out = self.clean(sid)
        self.assertIn('the state of a session in it cannot be read (sess-1)', out['kept'])
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': os.getpid()})
        out = self.clean(sid)
        self.assertIn('a live session works in it (sess-1)', out['kept'])
        self.assertTrue(folder.is_dir())
        self.assertIn(branch, self.branches())

    def test_the_command_inside_the_folder_keeps_it(self):
        sid, folder, branch = self.worktree_task()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        out = self.clean(sid)
        os.chdir(self.tmp)
        self.assertIn('this command runs inside it', out['kept'][0])
        self.assertTrue(folder.is_dir())

    def test_the_checkout_of_the_flow_and_a_plain_folder_are_never_removed(self):
        sid, folder, branch = self.worktree_task()
        git(folder, 'checkout', '-q', '--detach')
        git(self.repo, 'checkout', '-q', branch)  # the branch moves into the checkout of the flow
        out = self.clean(sid)
        self.assertIn(f'{branch} is checked out in {self.repo.as_posix()}', out['kept'])
        self.assertTrue(self.repo.is_dir())
        self.assertIn(branch, self.branches())
        git(self.repo, 'checkout', '-q', 'main')
        plain = self.tmp / 'plain'
        plain.mkdir()
        (plain / 'mine.txt').write_text('mine\n', encoding='utf-8')
        with flows.edit_flow(self.flow) as info:
            info['made'][0]['folder'] = str(plain)
        shutil.rmtree(folder)
        git(self.repo, 'worktree', 'prune')
        out = self.clean(sid)
        self.assertEqual(out['kept'], [f'the folder does not have {branch} checked out'])
        self.assertTrue(plain.is_dir())

    def test_a_branch_that_moved_after_the_check_stays(self):
        sid, folder, branch = self.worktree_task()
        real, moved = mergeproof.prove, []

        def prove_then_commit(*args, **kwargs):
            proof = real(*args, **kwargs)
            moved.append(commit(folder, 'late.txt'))
            return proof
        with mock.patch.object(mergeproof, 'prove', prove_then_commit):
            out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (False, False, 'kept'))
        self.assertEqual(out['kept'], [f'the branch {branch} moved since the check'])
        self.assertEqual(git(self.repo, 'rev-parse', f'refs/heads/{branch}'), moved[0])
        self.assertTrue(folder.is_dir())

    def test_a_branch_that_moves_during_the_removal_stays(self):
        sid, folder, branch = self.worktree_task()
        later = git(self.repo, 'commit-tree', '-m', 'late', '-p', branch, f'{branch}^{{tree}}')

        def move(name):
            if name == 'cleanup.pushed':  # after the worktree, before the branch
                git(self.repo, 'update-ref', f'refs/heads/{branch}', later)
        with mock.patch.object(common, 'crash_point', move):
            out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (True, False, 'kept'))
        self.assertIn('moved since the check', out['kept'][0])
        self.assertEqual(git(self.repo, 'rev-parse', f'refs/heads/{branch}'), later)
        self.assertFalse(folder.exists())
        task = side.tasks_of(self.flow)[sid]
        self.assertTrue(task['worktree_removed'])
        self.assertIsNone(task['cleaned'])
        out = self.clean(sid)  # the commit is on the branch: it stays
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (True, False, 'kept'))
        self.assertIn('has commits that are not merged into main', out['kept'][0])
        self.assertTrue(any('Kept the branch' in d['text'] for d in self.decisions()))

    def test_a_failed_worktree_remove_keeps_the_task_uncleaned(self):
        sid, folder, branch = self.worktree_task()
        real = removal.git

        def fail_remove(repo, *args, **kwargs):
            if args[:2] == ('worktree', 'remove'):
                return 1, 'fatal: cannot remove'
            return real(repo, *args, **kwargs)
        with mock.patch.object(removal, 'git', fail_remove):
            out = self.clean(sid)
        self.assertEqual((out['removed'], out['done']), (False, False))
        self.assertIn('git worktree remove failed', out['kept'][0])
        self.assertTrue(folder.is_dir())
        self.assertIn(branch, self.branches())  # `+` marks a branch of a worktree
        task = side.tasks_of(self.flow)[sid]
        self.assertIsNone(task.get('cleaned'))
        self.assertFalse(task.get('worktree_removed'))

    def test_a_folder_deleted_by_hand_is_pruned_and_its_branch_removed(self):
        sid, folder, branch = self.worktree_task()
        shutil.rmtree(folder)
        self.assertIn(folder.as_posix(), self.worktrees())  # Git still lists it
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch'], out['kept']),
                         (True, True, 'deleted', []))
        self.assertNotIn(str(folder), self.worktrees())
        self.assertEqual(self.branches(), [])

    def test_a_folder_deleted_by_hand_keeps_a_branch_with_a_commit(self):
        sid, folder, branch = self.worktree_task()
        tip = commit(folder)
        shutil.rmtree(folder)
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (True, False, 'kept'))
        self.assertIn('has commits that are not merged', out['kept'][0])
        self.assertNotIn(str(folder), self.worktrees())
        self.assertEqual(git(self.repo, 'rev-parse', f'refs/heads/{branch}'), tip)

    def test_a_kill_after_the_worktree_removal_is_finished_by_a_second_clean(self):
        sid, folder, branch = self.worktree_task()

        def crash(name):
            if name == 'cleanup.removed':
                raise Killed(name)
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            self.clean(sid)
        self.assertFalse(folder.exists())
        self.assertIn(branch, self.branches())
        self.assertFalse((self.folder / 'git.lock').exists())  # the lock is free again
        out = self.clean(sid)
        self.assertEqual((out['removed'], out['done'], out['local_branch']),
                         (True, True, 'deleted'))
        self.assertEqual(self.branches(), [])
        self.assertTrue(side.tasks_of(self.flow)[sid]['cleaned'])

    def test_a_task_that_a_kill_left_starting_is_closed_and_cleaned(self):
        def crash(name):
            if name == 'side.placed':
                raise Killed(name)
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            self.start(worktree=True)
        folder = self.repo.with_name('repo-side-s1')
        self.assertTrue(folder.is_dir())
        self.assertIsNone(side.tasks_of(self.flow)['s1']['work']['path'])  # the flip did not run
        self.assertEqual(side.mark_stopped(self.flow), ['s1'])
        side.done(self.flow, 's1')
        out = self.clean('s1')
        self.assertEqual((out['removed'], out['done']), (True, True))
        self.assertFalse(folder.exists())
        self.assertEqual(self.branches(), [])

    def test_a_task_with_no_worktree_of_the_driver_is_never_touched(self):
        free = self.tmp / 'free'
        free.mkdir()
        marker = free / 'marker.txt'
        marker.write_text('mine\n', encoding='utf-8')
        for options in ({}, {'dir_': str(free)}):
            sid = self.start(**options)['id']
            self.result(sid)
            side.done(self.flow, sid)
            out = self.clean(sid)
            self.assertEqual((out['removed'], out['done'], out['kept']), (False, True, []))
            self.assertIn('nothing to remove', out['note'])
        self.assertEqual(flowclean.clean(self.flow)['results'], [])
        self.assertEqual(marker.read_text(encoding='utf-8'), 'mine\n')
        self.assertEqual(self.repo.joinpath('readme.txt').read_text(encoding='utf-8'), 'readme\n')


class CleanFlow(CleanCase):
    def test_flow_cleanup_with_no_run_still_cleans_the_side_worktrees(self):
        sid, folder, branch = self.worktree_task()
        out = flowclean.clean_flow(self.flow)
        self.assertIn('has no run worktree', out['run_error'])
        self.assertEqual([(r['id'], r['done']) for r in out['side']], [(sid, True)])
        self.assertFalse(folder.exists())
        self.assertEqual(self.branches(), [])
        again = flowclean.clean_flow(self.flow)  # nothing is left to try
        self.assertEqual(again['side'], [])

    def test_a_flow_with_no_side_task_gets_the_error_as_before(self):
        with self.assertRaises(FlowError) as caught:
            flowclean.clean_flow(self.flow)
        self.assertIn('has no run worktree', str(caught.exception))

    def test_a_dirty_worktree_and_an_unmerged_branch_survive_flow_cleanup(self):
        dirty, dirty_folder, _ = self.worktree_task()
        (dirty_folder / 'wip.txt').write_text('wip\n', encoding='utf-8')
        ahead, ahead_folder, ahead_branch = self.worktree_task()
        commit(ahead_folder)
        clean, clean_folder, _ = self.worktree_task()
        out = flowclean.clean_flow(self.flow)
        found = {r['id']: r for r in out['side']}
        self.assertEqual({k: v['done'] for k, v in found.items()},
                         {dirty: False, ahead: False, clean: True})
        self.assertTrue(dirty_folder.is_dir() and ahead_folder.is_dir())
        self.assertFalse(clean_folder.exists())
        self.assertIn(ahead_branch, self.branches())

    def test_tasks_that_are_not_done_are_left_alone(self):
        sid = self.start(worktree=True)['id']
        folder = Path(side.tasks_of(self.flow)[sid]['work']['path'])
        out = flowclean.clean_flow(self.flow)
        self.assertEqual(out['side'], [])
        self.assertTrue(folder.is_dir())

    def test_a_none_task_and_a_dir_task_survive_flow_cleanup(self):
        free = self.tmp / 'free'
        free.mkdir()
        (free / 'marker.txt').write_text('mine\n', encoding='utf-8')
        for options in ({}, {'dir_': str(free)}):
            sid = self.start(**options)['id']
            self.result(sid)
            side.done(self.flow, sid)
        out = flowclean.clean_flow(self.flow)
        self.assertEqual(out['side'], [])
        self.assertEqual((free / 'marker.txt').read_text(encoding='utf-8'), 'mine\n')


class FlowStop(CleanCase):
    def test_flow_stop_marks_the_open_tasks_stopped(self):
        running = self.start()['id']
        ended = self.start()['id']
        self.result(ended)
        side.refresh(self.flow)
        done = self.start()['id']
        self.result(done)
        side.done(self.flow, done)
        self.result(running, text='partial\n')  # written late: still readable after the stop
        out = flowcmd.stop_flow(self.flow)
        self.assertEqual(out['state'], 'stopped')
        states = {t['id']: t['state'] for t in side.list_tasks(self.flow)}
        self.assertEqual(states, {running: 'stopped', ended: 'ended', done: 'done'})
        self.assertEqual(side.show(self.flow, running)['text'], 'partial\n')
        self.assertEqual(side.done(self.flow, running)['state'], 'done')

    def test_flow_stop_after_the_task_marks_them_too(self):
        sid = self.start(worktree=True)['id']
        flowcmd.stop_flow(self.flow, after_task=True)
        self.assertEqual(self.state_of(sid), 'stopped')
        self.refused(self.start, text='takes no new side task')

    def test_a_stopped_task_with_a_worktree_is_cleaned_after_done(self):
        out = self.start(worktree=True)
        flowcmd.stop_flow(self.flow)
        side.done(self.flow, out['id'])
        self.assertTrue(self.clean(out['id'])['done'])
        self.assertFalse(Path(out['work']['path']).exists())


class Commands(CleanCase):
    def run_cli(self, *argv):
        """(exit code, the JSON lines printed, the text) of one command of the driver."""
        out, code = io.StringIO(), 0
        with contextlib.redirect_stdout(out):
            try:
                cli.main(list(argv))
            except SystemExit as exc:
                code = exc.code
        text = out.getvalue()
        return code, [json.loads(line) for line in text.splitlines() if line.strip()], text

    def brief_file(self, text=BRIEF, name='brief.txt'):
        path = self.tmp / name
        path.write_bytes(text.encode('utf-8'))
        return str(path)

    def side(self, *argv):
        return self.run_cli('side', *argv)

    def test_the_commands_run_one_task_from_start_to_clean(self):
        code, lines, _ = self.side('start', '--flow', self.flow, '--brief-file', self.brief_file(),
                                   '--host', 'codex', '--worktree')
        self.assertEqual((code, len(lines)), (0, 1))
        started = lines[0]
        self.assertEqual((started['id'], started['state'], started['route']),
                         ('s1', 'running', {'host': 'codex', 'model': None, 'effort': None, 'source': 'host-default'}))
        self.assertEqual(started['work']['kind'], 'worktree')
        self.assertTrue(Path(started['work']['path']).is_dir())
        listed = self.side('list', '--flow', self.flow)[1][0]
        self.assertEqual([(t['id'], t['state']) for t in listed['tasks']], [('s1', 'running')])
        self.result('s1')
        listed = self.side('list', '--flow', self.flow)
        self.assertEqual(listed[1][0]['tasks'][0]['state'], 'ended')
        self.assertNotIn('walrus-lantern', listed[2])  # list prints no text
        shown = self.side('show', '--flow', self.flow, '--id', 's1')[1][0]
        self.assertEqual(shown['text'], RESULT)
        closed = self.side('done', '--flow', self.flow, '--id', 's1')[1][0]
        self.assertEqual((closed['state'], closed['already']), ('done', False))
        cleaned = self.side('clean', '--flow', self.flow, '--id', 's1')[1][0]
        self.assertEqual((cleaned['removed'], cleaned['done'], cleaned['local_branch']),
                         (True, True, 'deleted'))
        self.assertFalse(Path(started['work']['path']).exists())

    def test_done_takes_the_final_message_of_a_subagent_that_wrote_no_file(self):
        self.side('start', '--flow', self.flow, '--brief-file', self.brief_file(), '--host',
                  'claude')
        final = self.tmp / 'final.txt'
        final.write_bytes(RESULT.encode('utf-8'))
        closed = self.side('done', '--flow', self.flow, '--id', 's1', '--result-file', str(final))
        self.assertEqual((closed[0], closed[1][0]['state']), (0, 'done'))
        self.assertEqual(side.result_path(self.flow, 's1').read_text(encoding='utf-8'), RESULT)

    def test_a_wrong_call_writes_nothing_and_prints_one_error_line(self):
        free = self.tmp / 'free'
        free.mkdir()
        empty = self.brief_file('', 'empty.txt')
        secret = self.brief_file('use the api_key zebra-quartz', 'secret.txt')
        calls = (
            ('--brief-file', str(self.tmp / 'missing.txt'), '--host', 'claude'),
            ('--brief-file', empty, '--host', 'claude'),
            ('--brief-file', secret, '--host', 'claude'),
            ('--brief-file', self.brief_file(), '--host', 'claude', '--worktree', '--dir',
             str(free)),
            ('--brief-file', self.brief_file(), '--host', 'claude', '--dir', 'relative/path'),
            ('--brief-file', self.brief_file(), '--host', 'claude', '--base', 'main'),
            ('--brief-file', self.brief_file(), '--host', 'claude', '--worktree', '--base',
             'no-such-ref'),
        )
        for call in calls:
            with self.subTest(call=call):
                code, lines, text = self.side('start', '--flow', self.flow, *call)
                self.assertEqual((code, len(lines)), (1, 1))
                self.assertIn('error', lines[0])
                self.assertNotIn('zebra-quartz', text)
        self.assertFalse((self.folder / side.RECORD).exists())
        self.assertFalse((self.folder / 'side').exists())
        self.assertEqual(self.branches(), [])
        self.assertEqual(self.side('show', '--flow', self.flow, '--id', 's1')[0], 1)
        self.assertEqual(self.side('clean', '--flow', self.flow, '--id', 'x')[0], 1)
        self.assertEqual(self.side('list', '--flow', 'flow-20260101-000000-0000')[0], 1)

    def test_a_host_that_is_not_known_is_refused_by_the_parser(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code = self.side('start', '--flow', self.flow, '--brief-file', self.brief_file(),
                             '--host', 'gemini')[0]
        self.assertEqual(code, 2)
        self.assertFalse((self.folder / side.RECORD).exists())

    def test_flow_cleanup_prints_the_side_result_with_exit_code_0(self):
        sid, folder, branch = self.worktree_task()
        code, lines, _ = self.run_cli('flow', 'cleanup', '--flow', self.flow)
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertIn('has no run worktree', lines[0]['run_error'])
        self.assertEqual(lines[0]['side'][0]['id'], sid)
        self.assertFalse(folder.exists())

    def test_the_top_help_has_no_line_for_the_group(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(['--help'])
        self.assertNotIn('side work of the user', out.getvalue())


if __name__ == '__main__':
    unittest.main()

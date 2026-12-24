"""openmerge: an open merge stays, or its work is saved, verified, aborted and put back.

The repository, its bare remote, the epic worktree and the story worktrees are real (the fixtures
SyncCase and EpicRepo). A model is a few Git commands of the test: it resolves one conflict file,
leaves the other one open, and stages more changes. No real model and no gh check runs.

It makes a real Git repository with a bare remote for each test, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductend, conductepic, conductfix, conductpush, conductrec, decide, epicmerge,
    epicsync, flows, journal, mirror, openmerge, retry, steps)
from test_autopilot_epic_sync import SyncCase  # noqa: E402
from test_autopilot_flows import git  # noqa: E402
from test_autopilot_steps import EPIC, Interrupted  # noqa: E402

FILES = {'shared.txt': 'start\n', 'also.txt': 'start\n', 'keep me.txt': 'start\n',
         'old.txt': 'start\n', 'tool.sh': 'start\n', 'new.txt': 'start\n'}
WORK = ['also.txt', 'keep me.txt', 'old.txt', 'shared.txt', 'tool.sh']  # what `model_works` changes
MERGE = conductfix.MERGE


class OpenCase(SyncCase):
    """An epic whose worktree has the FILES of the base."""

    def start(self, *args):
        self.move_base(FILES, 'the files')  # before the epic branch starts
        return super().start(*args)

    # Git -----------------------------------------------------------------------------------------

    def try_merge(self, wt, *args):
        """`git merge` that can stop on a conflict."""
        subprocess.run(['git', 'merge', '--no-ff', *args], cwd=wt, capture_output=True, check=False)
        self.assertTrue(openmerge.merge_head(wt))

    def base_merge(self):
        """The merge of the base into the epic branch stops on two conflicts."""
        self.work(self.wt, {'shared.txt': 'epic\n', 'also.txt': 'epic\n'}, 'epic work')
        self.move_base({'shared.txt': 'base\n', 'also.txt': 'base\n', 'new.txt': 'base\n'})
        self.assertEqual(self.sync()['result'], epicsync.CONFLICT)

    def model_works(self, wt):
        """A model resolves shared.txt, stages a change, a deletion and a mode of files with no
        conflict, and stops: also.txt is half done, and one staged file has one more edit."""
        for name, text in (('shared.txt', 'both\n'), ('keep me.txt', 'staged\n')):
            (wt / name).write_text(text, encoding='utf-8')
            git(wt, 'add', '--', name)
        git(wt, 'rm', '-q', 'old.txt')
        os.chmod(wt / 'tool.sh', 0o755)
        git(wt, 'add', '--chmod=+x', 'tool.sh')
        (wt / 'keep me.txt').write_text('edited\n', encoding='utf-8')
        (wt / 'also.txt').write_text('half\n', encoding='utf-8')

    def snapshot(self, wt):
        """The index with its conflicts, the open merge and the text of each file."""
        return {'index': git(wt, 'ls-files', '-s', '--', *FILES), 'head': openmerge.merge_head(wt),
                'undo': git(wt, 'ls-files', '--resolve-undo'),
                'files': {name: (wt / name).read_text(encoding='utf-8')
                          for name in FILES if (wt / name).exists()}}

    def is_clean(self, wt):
        self.assertIsNone(openmerge.merge_head(wt))
        self.assertEqual(git(wt, 'status', '--porcelain', '--untracked-files=no'), '')

    # the flow ------------------------------------------------------------------------------------

    def saved(self, owner='epic'):
        return openmerge.saves(self.flow, owner)

    def conductor(self, **entry):
        """A conductor with work, and the `merge-conflict` cycle of its epic."""
        conductrec.update(self.flow, state='running', stage='stories', step='stories')
        conductfix.save(self.flow, 'epic', MERGE, **entry)

    def attempt(self, call, *args):
        """The event text of the fix attempt that the call starts. No model runs."""
        with mock.patch.dict(os.environ), mock.patch.object(
                decide, 'start', return_value={'ref': f'{self.flow}.d1'}) as start:
            os.environ.pop(conductend.SWITCH, None)
            self.assertIsNone(call(SimpleNamespace(flow=self.flow), *args))
        return start.call_args.args[2]


class StoryWorktree(OpenCase):

    def test_an_open_merge_of_the_epic_branch_stays_with_its_staged_changes(self):
        wt = Path(steps.open_step(self.flow, '1')['worktree'])
        self.work(wt, {'shared.txt': 'story\n', 'also.txt': 'story\n'})
        tip = self.work(self.wt, {'shared.txt': 'epic\n', 'also.txt': 'epic\n'})
        self.try_merge(wt, EPIC)
        self.model_works(wt)
        before = self.snapshot(wt)
        kept = openmerge.settle_worktree(self.flow, '1', wt)
        self.assertEqual(kept['conflicts'], ['also.txt', 'shared.txt'])
        work = openmerge.story_work(self.flow, '1')  # before the next fix attempt
        self.assertEqual((work['open'], work['files']), (tip, ['also.txt']))
        self.assertEqual(self.snapshot(wt), before)
        self.assertEqual(self.saved('1'), [])

    def test_two_stories_with_one_merge_head_keep_two_saves_and_an_attempt_restores_its_own(self):
        git(self.repo, 'checkout', '-q', '-b', 'other')
        tip = self.move_base({'new.txt': 'other\n'})  # on the branch `other`
        folders, before = {}, {}
        for sid in ('1', '2'):
            folders[sid] = wt = Path(steps.open_step(self.flow, sid)['worktree'])
            self.try_merge(wt, '--no-commit', 'other')
            (wt / 'shared.txt').write_text(f'story {sid}\n', encoding='utf-8')
            git(wt, 'add', 'shared.txt')
            before[sid] = self.snapshot(wt)
            self.assertEqual(openmerge.settle_worktree(self.flow, sid, wt), {})
            self.is_clean(wt)
        [(first, rec)], [(second, _)] = self.saved('1'), self.saved('2')
        self.assertEqual((rec['kind'], rec['head'], rec['worktree']),
                         (openmerge.OTHER, tip, str(folders['1'])))
        self.assertEqual(first.name.split('-', 1)[1], second.name.split('-', 1)[1])

        text = self.attempt(conductend.fix, '1', conductrec.story({}, '1'), conductend.CI,
                            {'session': 's', 'pr': 'https://github.com/o/r/pull/1'}, None)
        self.assertEqual(self.snapshot(folders['1']), before['1'])
        self.assertIn('(1 files):\n- shared.txt', text)  # new.txt came with the merge
        self.assertIn(f'- {first}', text)
        self.assertNotIn(str(second), text)
        self.assertEqual([bool(rec['restored']) for sid in ('1', '2')
                          for _, rec in self.saved(sid)], [True, False])
        self.is_clean(folders['2'])
        git(folders['1'], 'commit', '-qm', 'merge')
        self.assertEqual(openmerge.story_work(self.flow, '1')['folders'], [])
        self.is_clean(folders['1'])


class EpicWorktree(OpenCase):

    def test_the_staged_work_survives_a_save_an_abort_and_a_restore(self):
        """A resolved and an open conflict, a change, a mode and a deletion of a file with no
        conflict, and an edit of a staged file. `git merge --abort` alone refuses that edit."""
        self.base_merge()
        self.model_works(self.wt)
        before = self.snapshot(self.wt)
        folder = openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.is_clean(self.wt)
        [(found, rec)] = self.saved()
        self.assertEqual((found, rec['kind'], rec['restored']), (folder, openmerge.BASE, None))
        self.assertEqual(sorted(rec['files']), sorted([*WORK, 'new.txt']))
        for file in (folder / 'files').iterdir():  # a lost state folder loses no save
            self.assertEqual(mirror._locate(file)[0], 'flows')

        self.conductor()
        with mock.patch.object(openmerge, 'base_first', return_value=True):
            text = self.attempt(conductepic.base_cycle, self.info())
        self.assertEqual(self.snapshot(self.wt), before)
        self.assertIn('(5 files):\n' + '\n'.join(f'- {name}' for name in WORK), text)
        self.assertIn('Its files with an open conflict (1):\n- also.txt', text)
        self.assertIn(f'- {folder}', text)
        self.assertEqual(self.saved()[0][1]['restored']['files'], WORK)
        git(self.wt, 'reset', '-q', '--hard')
        self.assertIsNone(openmerge.epic_work(self.flow)['open'])  # it comes back only once

    def test_a_base_merge_makes_a_story_merge_wait_until_no_attempt_is_left(self):
        self.story(self.flow, '1', {'story.txt': 'story\n'})
        self.base_merge()
        self.model_works(self.wt)
        before = self.snapshot(self.wt)
        self.conductor()
        self.assertEqual(conductpush.merge_story(self.flow, '1'), ({'waits': True}, None))
        self.assertEqual((self.snapshot(self.wt), self.saved()), (before, []))
        self.assertEqual(self.info()['steps']['1']['state'], 'running')
        self.conductor(refs=[f'{self.flow}.d1'], exhausted=True)
        out, problem = conductpush.merge_story(self.flow, '1')
        self.assertEqual((out.get('state'), problem), ('done', None))
        self.is_clean(self.wt)
        self.assertEqual([rec['kind'] for _, rec in self.saved()], [openmerge.BASE])
        # the gate merges the base again: the saved work is in this merge
        self.assertEqual(self.sync()['files'], ['also.txt'])
        self.assertEqual(self.snapshot(self.wt), before)

    def test_a_story_merge_waits_for_a_committed_base_fix_that_did_not_end(self):
        self.story(self.flow, '1', {'story.txt': 'story\n'})
        self.conductor(refs=[f'{self.flow}.d1'])
        self.assertIsNone(openmerge.merge_head(self.wt))
        with self.assertRaisesRegex(openmerge.MergeWaits, 'waits for it'):  # also for a model
            epicmerge.merge_step(self.flow, '1')
        self.conductor(refs=[f'{self.flow}.d1'], base=1)  # the cycle ended
        self.assertEqual(epicmerge.merge_step(self.flow, '1')['state'], 'done')

    def test_a_killed_story_merge_is_saved_and_its_journal_runs_it_again(self):
        self.story(self.flow, '1', {'shared.txt': 'one\n'})
        self.story(self.flow, '2', {'shared.txt': 'two\n'})
        epicmerge.merge_step(self.flow, '1')
        real = openmerge.save_and_abort

        def killed(flow, info, owner, wt, fresh=False):
            if fresh:
                raise Interrupted
            return real(flow, info, owner, wt)

        with mock.patch.object(openmerge, 'save_and_abort', killed):
            self.assertRaises(Interrupted, epicmerge.merge_step, self.flow, '2')
        (self.wt / 'shared.txt').write_text('both\n', encoding='utf-8')  # partly resolved
        git(self.wt, 'add', 'shared.txt')
        out = epicmerge.merge_step(self.flow, '2')
        self.assertEqual((out['state'], out['conflicts'], out['resumed']),
                         ('blocked', ['shared.txt'], True))
        self.is_clean(self.wt)
        self.assertEqual(list(journal.open_ops(journal.ops_dir(flow=self.flow), 'merge')), [])
        [(folder, rec)] = self.saved()  # the conflict of the new merge has no work: not listed
        self.assertEqual(rec['kind'], openmerge.STORY)
        self.assertEqual((folder / rec['files']['shared.txt']['staged']).read_text(), 'both\n')
        step = self.info()['steps']['2']
        text = self.attempt(conductend.fix, '2', conductrec.story({}, '2'), MERGE, {
            'session': 's', 'branch': EPIC, 'worktree': str(self.wt),
            'conflicts': step['conflicts']}, None)
        self.assertIn(f'- {folder}', text)

    def test_a_failed_save_aborts_nothing_and_names_the_files(self):
        self.story(self.flow, '1', {'story.txt': 'story\n'})
        self.base_merge()
        self.model_works(self.wt)
        before = self.snapshot(self.wt)
        with mock.patch.object(openmerge, 'verified', return_value=False):  # a damaged copy
            out, problem = conductpush.merge_story(self.flow, '1')
        self.assertEqual((out, self.snapshot(self.wt)), ({}, before))
        self.assertIn('also.txt, keep me.txt', problem)
        [note] = retry.problems(self.flow).values()
        self.assertEqual((note['state'], note['names']),
                         (retry.OPEN, sorted([*WORK, 'new.txt'])))
        with mock.patch.object(common, 'atomic_write', side_effect=OSError('no space left')), \
                self.assertRaisesRegex(openmerge.SaveFailed, 'no space left'):
            openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.assertEqual(self.snapshot(self.wt), before)
        self.assertEqual(conductpush.merge_story(self.flow, '1')[0]['state'], 'done')
        self.assertEqual([p['state'] for p in retry.problems(self.flow).values()],
                         [retry.SOLVED])

    def test_a_file_with_other_entries_now_is_named_and_does_not_come_back(self):
        self.base_merge()
        self.model_works(self.wt)
        openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.move_base({'shared.txt': 'newer\n', 'keep me.txt': 'newer\n'})
        self.assertEqual(self.sync()['files'], ['also.txt', 'shared.txt'])
        [(folder, rec)] = self.saved()
        self.assertEqual((rec['restored']['files'], rec['restored']['left']),
                         (['also.txt', 'old.txt', 'tool.sh'], ['keep me.txt', 'shared.txt']))
        self.assertEqual((self.wt / 'keep me.txt').read_text(encoding='utf-8'), 'newer\n')
        self.assertIn('<<<<<<<', (self.wt / 'shared.txt').read_text(encoding='utf-8'))
        work = openmerge.epic_work(self.flow)
        self.assertEqual((work['left'], work['folders']),
                         (['keep me.txt', 'shared.txt'], [str(folder)]))

    def test_the_same_work_is_saved_once_and_other_work_never_replaces_it(self):
        self.base_merge()
        head = openmerge.merge_head(self.wt)
        first, _ = openmerge.save(self.flow, 'epic', self.wt, head, openmerge.BASE)
        # a kill came before the abort: the same work again
        self.assertEqual(openmerge.save(self.flow, 'epic', self.wt, head, openmerge.BASE)[0], first)
        self.model_works(self.wt)
        second, _ = openmerge.save(self.flow, 'epic', self.wt, head, openmerge.BASE)
        self.assertEqual(second.name, f'{first.name}-2')
        self.assertEqual([folder for folder, _ in self.saved()], [second, first])

    def test_a_kill_or_a_refused_abort_after_the_clean_up_loses_no_edit(self):
        """The save is complete, the worktree has the staged texts again, and the merge is open."""
        self.base_merge()
        self.model_works(self.wt)
        (self.wt / 'plan.txt').write_text('planned\n', encoding='utf-8')
        git(self.wt, 'add', '-N', 'plan.txt')  # Git refuses to abort over it
        before, real = self.snapshot(self.wt), steps.git

        def no_abort(wt, *args, **kwargs):
            return (128, 'refused') if args[:2] == ('merge', '--abort') else real(wt, *args, **kwargs)

        with mock.patch.object(Path, 'unlink', side_effect=Interrupted), \
                self.assertRaises(Interrupted):  # plan.txt left the index, and the file is there
            openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        with mock.patch.object(steps, 'git', no_abort), \
                self.assertRaisesRegex(flows.FlowError, 'the work of the merge is saved in'):
            openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.assertNotEqual(self.snapshot(self.wt), before)
        folder = openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.is_clean(self.wt)
        self.assertFalse((self.wt / 'plan.txt').exists())
        self.assertEqual([found for found, _ in self.saved()], [folder])  # one save for all of it
        self.assertEqual(self.sync()['files'], ['also.txt'])
        self.assertEqual(self.snapshot(self.wt), before)
        self.assertEqual((self.wt / 'plan.txt').read_text(encoding='utf-8'), 'planned\n')

    def test_a_link_a_folder_and_a_name_that_is_no_text_survive(self):
        """The conflict file has a byte in its name that is no UTF-8 text."""
        try:
            odd = os.fsdecode(b'caf\xe9.txt')  # Windows refuses the byte here
            (self.wt / odd).write_text('x', encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            self.skipTest('the file system refuses the name')
        (self.wt / odd).unlink()
        self.work(self.wt, {odd: 'epic\n'}, 'epic work')
        self.move_base({odd: 'base\n'})
        self.assertEqual(self.sync()['result'], epicsync.CONFLICT)
        (self.wt / odd).write_text('half\n', encoding='utf-8')
        (self.wt / 'sub').mkdir()
        (self.wt / 'sub' / 'new.txt').write_text('new\n', encoding='utf-8')
        os.symlink('shared.txt', self.wt / 'link')
        git(self.wt, 'add', 'sub/new.txt', 'link')
        folder = openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.is_clean(self.wt)
        self.assertFalse((self.wt / 'link').is_symlink())
        work = openmerge.epic_work(self.flow)
        self.assertEqual((work['files'], work['left']), (['caf\ufffd.txt'], []))
        self.assertEqual(work['back'], ['caf\ufffd.txt', 'link', 'sub/new.txt'])
        '\n'.join(work['back'] + work['files']).encode('utf-8')  # the job of the model is UTF-8
        self.assertEqual((self.wt / odd).read_text(encoding='utf-8'), 'half\n')
        self.assertEqual((self.wt / 'sub' / 'new.txt').read_text(encoding='utf-8'), 'new\n')
        self.assertEqual(os.readlink(self.wt / 'link'), 'shared.txt')
        self.assertEqual(openmerge.saves(self.flow, 'epic')[0][0], folder)

    def test_a_folder_that_became_a_link_deletes_no_file_behind_the_link(self):
        """The staged deletion of dir/one.txt has no file, but dir/ links to a folder that has one."""
        self.work(self.wt, {'dir/one.txt': 'one\n', 'other/one.txt': 'other\n'})
        self.base_merge()
        git(self.wt, 'rm', '-rq', 'dir')
        os.symlink('other', self.wt / 'dir')
        git(self.wt, 'add', 'dir')
        openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.is_clean(self.wt)
        self.assertEqual((self.wt / 'dir' / 'one.txt').read_text(encoding='utf-8'), 'one\n')
        self.assertEqual(openmerge.epic_work(self.flow)['left'], [])
        self.assertEqual(os.readlink(self.wt / 'dir'), 'other')
        self.assertEqual((self.wt / 'other' / 'one.txt').read_text(encoding='utf-8'), 'other\n')

    def test_a_staged_file_that_is_a_folder_again_is_saved(self):
        self.work(self.wt, {'dir/one.txt': 'one\n'})
        self.base_merge()
        git(self.wt, 'rm', '-rq', 'dir')
        (self.wt / 'dir').write_text('file\n', encoding='utf-8')
        git(self.wt, 'add', 'dir')
        (self.wt / 'dir').unlink()
        (self.wt / 'dir').mkdir()
        (self.wt / 'dir' / 'one.txt').write_text('edited\n', encoding='utf-8')
        openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.is_clean(self.wt)
        self.assertEqual((self.wt / 'dir' / 'one.txt').read_text(encoding='utf-8'), 'one\n')
        self.assertEqual(openmerge.epic_work(self.flow)['left'], [])
        self.assertEqual((self.wt / 'dir' / 'one.txt').read_text(encoding='utf-8'), 'edited\n')
        self.assertIn('AD dir\n', git(self.wt, 'status', '--porcelain'))

    def test_an_untracked_file_in_the_way_stops_the_abort(self):
        """A file in place of a folder with staged work, and a file below a file staged as deleted."""
        self.work(self.wt, {'dir/one.txt': 'one\n', 'gone': 'gone\n'})
        self.base_merge()
        (self.wt / 'dir' / 'one.txt').write_text('staged\n', encoding='utf-8')
        git(self.wt, 'add', 'dir/one.txt')
        (self.wt / 'dir' / 'one.txt').unlink()
        (self.wt / 'dir').rmdir()
        (self.wt / 'dir').write_text('mine\n', encoding='utf-8')
        git(self.wt, 'rm', '-q', 'gone')
        (self.wt / 'gone').mkdir()
        (self.wt / 'gone' / 'new.txt').write_text('mine\n', encoding='utf-8')
        with self.assertRaisesRegex(openmerge.SaveFailed, 'delete them: dir, gone/new.txt'):
            openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.assertTrue(openmerge.merge_head(self.wt))
        self.assertEqual(self.saved(), [])
        for path in (self.wt / 'dir', self.wt / 'gone' / 'new.txt'):
            self.assertEqual(path.read_text(encoding='utf-8'), 'mine\n')
            path.unlink()
        (self.wt / 'gone').rmdir()
        self.assertTrue(openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt))
        self.is_clean(self.wt)

    def test_a_damaged_and_a_lost_copy_are_named_and_the_other_files_come_back(self):
        self.base_merge()
        self.model_works(self.wt)
        folder = openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        files = self.saved()[0][1]['files']
        (folder / files['also.txt']['work']['copy']).unlink()
        (folder / files['tool.sh']['staged']).write_text('damaged\n', encoding='utf-8')
        work = openmerge.epic_work(self.flow)
        self.assertEqual((work['back'], work['left']),
                         (['keep me.txt', 'old.txt', 'shared.txt'], ['also.txt', 'tool.sh']))
        self.assertEqual((self.wt / 'tool.sh').read_text(encoding='utf-8'), 'start\n')
        self.assertTrue(self.saved()[0][1]['restored'])

    def test_a_file_that_changes_during_the_save_stops_the_abort(self):
        self.base_merge()
        self.model_works(self.wt)
        real = openmerge.write_record

        def changes(folder, record):
            real(folder, record)
            (self.wt / 'also.txt').write_text('more\n', encoding='utf-8')

        with mock.patch.object(openmerge, 'write_record', changes), \
                self.assertRaisesRegex(openmerge.SaveFailed, 'changed during the save'):
            openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.assertTrue(openmerge.merge_head(self.wt))
        self.assertEqual((self.wt / 'also.txt').read_text(encoding='utf-8'), 'more\n')

    def test_a_conductor_that_ended_holds_no_story_merge(self):
        """Nobody goes on with the merge of the base, so `design merge` by hand saves it."""
        self.story(self.flow, '1', {'story.txt': 'story\n'})
        self.base_merge()
        for fields in ({'state': 'done'}, {'state': 'stopped'},
                       {'state': 'running', 'refused': 'no progress'}):
            self.conductor()
            self.assertTrue(openmerge.base_first(self.flow))
            conductrec.update(self.flow, **fields)
            self.assertFalse(openmerge.base_first(self.flow), fields)
        self.assertEqual(epicmerge.merge_step(self.flow, '1')['state'], 'done')
        self.assertEqual([rec['kind'] for _, rec in self.saved()], [openmerge.BASE])

    def test_a_remote_that_is_ahead_changes_nothing_under_an_open_base_merge(self):
        self.story(self.flow, '1', {'story.txt': 'story\n'})
        ahead = self.work(self.wt, {'host.txt': 'host\n'}, 'pressed on the host')
        git(self.wt, 'push', '-q', 'origin', EPIC)
        git(self.wt, 'reset', '-q', '--hard', 'HEAD~1')
        self.move_base({'new.txt': 'base\n'})
        git(self.wt, 'fetch', '-q', 'origin', self.branch)
        self.try_merge(self.wt, '--no-commit', 'FETCH_HEAD')
        before = self.snapshot(self.wt)
        self.conductor()
        self.assertEqual(conductpush.merge_story(self.flow, '1'), ({'waits': True}, None))
        self.assertEqual((self.snapshot(self.wt), self.saved()), (before, []))
        self.conductor(refs=[f'{self.flow}.d1'], exhausted=True)
        self.assertEqual(epicmerge.merge_step(self.flow, '1')['state'], 'done')
        self.assertTrue(steps.is_ancestor(self.wt, ahead, EPIC))
        self.assertEqual(len(self.saved()), 1)

    def test_a_killed_merge_of_another_story_waits_for_the_base_with_no_error(self):
        for sid in ('1', '2'):
            self.story(self.flow, sid, {f'{sid}.txt': 'story\n'})
        with mock.patch.object(epicmerge, 'merge_commit', side_effect=Interrupted):
            self.assertRaises(Interrupted, epicmerge.merge_step, self.flow, '1')
        self.base_merge()
        self.conductor()
        self.assertEqual(conductpush.merge_story(self.flow, '2'), ({'waits': True}, None))
        log = self.state / 'flows' / self.flow / 'decisions.jsonl'
        self.assertNotIn('cannot finish', log.read_text(encoding='utf-8') if log.exists() else '')
        self.assertEqual(self.info()['steps']['1']['state'], 'merging')  # its journal goes on later
        self.conductor(refs=[f'{self.flow}.d1'], exhausted=True)
        self.assertEqual(epicmerge.merge_step(self.flow, '2')['settled'],
                         [{'step': '1', 'state': 'done'}])

    def test_a_merge_that_a_model_made_with_fetch_head_is_a_base_merge(self):
        self.work(self.wt, {'shared.txt': 'epic\n'}, 'epic work')
        self.move_base({'shared.txt': 'base\n'})
        git(self.wt, 'fetch', '-q', 'origin', self.branch)
        self.try_merge(self.wt, 'FETCH_HEAD')
        head = openmerge.merge_head(self.wt)
        self.assertEqual(openmerge.kind_of(self.info(), 'epic', self.wt, head), openmerge.BASE)
        git(self.repo, 'update-ref', '-d', f'refs/remotes/origin/{self.branch}')
        git(self.repo, 'reset', '-q', '--hard', 'HEAD~1')  # only the message names the base now
        self.assertEqual(openmerge.kind_of(self.info(), 'epic', self.wt, head), openmerge.BASE)
        # the new merge names the commit in its markers: the file has no work, so it gets no name
        openmerge.save_and_abort(self.flow, self.info(), 'epic', self.wt)
        self.assertEqual(self.sync()['files'], ['shared.txt'])
        restored = self.saved()[0][1]['restored']
        self.assertEqual((restored['files'], restored['left']), ([], []))


if __name__ == '__main__':
    unittest.main()

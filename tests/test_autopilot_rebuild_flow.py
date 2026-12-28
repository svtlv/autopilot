"""A rebuilt flow in the conductor, with real Git: `flow rebuild` writes the record from the
branches, and the conductor continues each story with no plan session.

The repository, the fake runner, the fake gh and the fake model CLIs are those of
test_autopilot_conductor_end_git. The state folder of the test is removed before the rebuild, so
the branches are all that is left. It starts real processes, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    changecheck, common, conductheal, conductlaunch, conductrec, conductstory, flows, questions,
    rebuild, report, runcmd, sessions, steps)
from test_autopilot_conductor_end_git import CHAIN, PARALLEL, EndGitCase  # noqa: E402
from test_autopilot_flows import git  # noqa: E402

THREE = PARALLEL.replace('## 5.', '''### Story 3 — Digest report
**Depends on:** none

- **Done when:** the report holds every setup.

## 5.''')


def plan(sid, *tasks):
    """The text of the plan of story sid: one section for each (boxes are ticked, file)."""
    return f'# Plan: Story {sid}\n\n' + '\n'.join(
        f"### Task {n}: Write {name}\n\n- [{'x' if ticked else ' '}] write {name}\n"
        for n, (ticked, name) in enumerate(tasks, 1))


def plan_path(sid, folder='docs/plans'):
    return f'{folder}/20261201-story-{sid}.md'


class RebuiltFlow(EndGitCase):

    def lost_flow(self, work, epic):
        """A flow after `design start`; work: what the runner writes for each story."""
        self.work_file.write_text(json.dumps(work), encoding='utf-8')
        self.flow, _ = self.start(epic)
        self.conductor = None

    def story_wt(self, sid):
        return Path(steps.open_step(self.flow, sid)['worktree'])

    def rebuild(self, base=None):
        """Lose the state folder of this test, `flow rebuild` with a fake start, then the
        conductor of this process."""
        self.assertIn(Path(self.tmp.name).resolve(), self.state.resolve().parents)
        shutil.rmtree(self.state)
        base = base or git(self.repo, 'branch', '--show-current')  # no request names it here
        with mock.patch.object(conductlaunch, 'start', return_value={'method': 'popen'}):
            out = rebuild.rebuild_flow(self.flow, base=base, cwd=str(self.repo))
        self.epic = self.epic_wt(self.flow)
        conductrec.update(self.flow, pid=os.getpid(), token=common.own_token())
        self.new_conductor()
        return out

    def metas(self):
        return [common.read_json(d / 'session.json')
                for d in sorted((self.state / 'sessions').glob('*'))]

    def assert_no_plan_session(self):
        self.assertEqual({m['kind'] for m in self.metas()} - {'run'}, set())

    def refusals(self):
        """The reason of each refused run start of story 1, oldest first."""
        return [e['reason']
                for e in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
                if e.get('text') == 'the conductor could not start the run of story 1']

    def open_questions(self):
        return [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]

    def asked(self, not_qid=None):
        """Make passes until one driver question other than not_qid is open; the question."""
        self.assertIsNone(self.passes(
            lambda: any(q['qid'] != not_qid for q in self.open_questions())))
        [q] = self.open_questions()
        return q

    def try_again(self, q):
        questions.answer(q['qid'], choice=q['options'].index('Try again') + 1)

    def test_each_story_goes_to_its_merge_with_no_plan_session(self):
        """Story 1 has open tasks, story 2 a complete and archived plan, and story 3 has a
        usable plan, no ticked box and no worktree."""
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'},
                        '2': {'src/reviewed.py': 'REVIEWED = True\n'},
                        '3': {'src/report.py': 'REPORT = []\n'}}, THREE)
        self.work(self.story_wt('1'), {
            'src/first.py': 'FIRST = 1\n',
            plan_path(1): plan(1, (True, 'src/first.py'), (False, 'src/catalog.py'))}, 'task 1')
        self.work(self.story_wt('2'), {
            'src/setups.py': 'SETUPS = []\n',
            plan_path(2, 'docs/plans/completed'): plan(2, (True, 'src/setups.py'))}, 'all tasks')
        third = self.story_wt('3')
        self.work(third, {plan_path(3): plan(3, (False, 'src/report.py'))}, 'plan')
        git(self.repo, 'worktree', 'remove', str(third))

        out = self.rebuild()
        self.assertEqual(out['steps'], {'1': 'running', '2': 'running', '3': 'planning'})
        self.passes(lambda: all(
            self.step_info(sid)['state'] == 'done' for sid in '123'))
        self.assert_no_plan_session()
        self.assertEqual({m['step']: '--review' in m['argv'] for m in self.metas()},
                         {'1': False, '2': True, '3': False})
        for name in ('first', 'catalog', 'setups', 'reviewed', 'report'):
            self.assertTrue((self.epic / f'src/{name}.py').is_file(), name)

    def test_ticked_work_with_no_commit_starts_no_run(self):
        self.lost_flow({}, CHAIN)  # story 2 waits for story 1
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        (wt / plan_path(1)).write_text(plan(1, (True, 'src/catalog.py')), encoding='utf-8')
        out = self.rebuild()
        self.assertEqual(out['steps'], {'1': 'running', '2': 'queued'})
        self.asked()
        [note] = [e for e in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
                  if e.get('text') == 'the conductor could not start the run of story 1']
        self.assertIn('has all its boxes ticked but no commit', note['reason'])
        self.assertIn('Then answer Try again.', note['reason'])
        self.assertNotIn('AP resume', note['reason'])
        self.assertNotIn('exact resume lost', note['reason'])
        self.assertEqual(self.metas(), [])

    def test_a_lost_plan_asks_once_and_try_again_reads_the_branch_again(self):
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {'src/first.py': 'FIRST = 1\n',
                       plan_path(1): plan(1, (True, 'src/first.py'))}, 'task 1')
        self.rebuild()
        git(wt, 'rm', '-q', plan_path(1))
        git(wt, 'commit', '-qm', 'the plan is gone')

        first = self.asked()
        for _ in range(3):
            self.conductor.step()
        self.assertEqual([q['qid'] for q in self.open_questions()], [first['qid']])
        self.try_again(first)
        second = self.asked(first['qid'])
        self.assertEqual(second['question'], first['question'])
        self.assertEqual(self.metas(), [])
        self.assertIn('has no plan of the story', self.refusals()[-1])

        other = 'docs/plans/20261202-story-1.md'
        self.work(wt, {other: '# Plan: Story 1\n'}, 'a plan with no task')
        self.try_again(second)
        third = self.asked(second['qid'])
        self.assertIn(f'the plan {other} is not usable', self.refusals()[-1])

        self.work(wt, {other: plan(1, (True, 'src/first.py'), (False, 'src/catalog.py'))},
                  'the plan again')
        self.try_again(third)
        self.assertIsNone(self.passes(lambda: self.metas() != []))
        self.assert_no_plan_session()
        self.assertEqual(self.story_record('1')['plan_file'], other)

    def test_several_plans_start_no_run_until_one_is_left(self):
        """The complete plan of an earlier run must not hide the open tasks of the current one."""
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        wt = self.story_wt('1')
        old = plan_path(1, 'docs/plans/completed')
        current = 'docs/plans/20261202-story-1.md'
        self.work(wt, {'src/first.py': 'FIRST = 1\n', old: plan(1, (True, 'src/first.py')),
                       current: plan(1, (False, 'src/catalog.py'))}, 'two plans')
        self.assertEqual(self.rebuild()['steps']['1'], 'running')
        q = self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('has several plans of the story', self.refusals()[-1])
        self.assertIn(old, self.refusals()[-1])
        (wt / old).unlink()  # a removal with no commit counts too
        self.try_again(q)
        self.assertIsNone(self.passes(lambda: self.metas() != []))
        self.assertEqual(self.story_record('1')['plan_file'], current)
        self.assertNotIn('--review', self.metas()[0]['argv'])

    def test_a_second_plan_that_comes_later_stops_the_retry(self):
        """The saved plan is usable, but it is not the only plan of the branch any more."""
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        (wt / plan_path(1)).write_text(plan(1, (True, 'src/catalog.py')), encoding='utf-8')
        self.rebuild()
        q = self.asked()
        second = 'docs/plans/20261202-story-1.md'
        self.work(wt, {plan_path(1): plan(1, (True, 'src/catalog.py')),
                       'src/catalog.py': 'CHANNELS = []\n',
                       second: plan(1, (False, 'src/more.py'))}, 'a second plan')
        self.try_again(q)
        self.asked(q['qid'])
        self.assertEqual(self.metas(), [])
        self.assertIn('has several plans of the story', self.refusals()[-1])

    def test_the_one_plan_of_the_branch_wins_over_the_saved_one(self):
        """The saved plan is usable and complete, but it is not work of the branch any more."""
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        saved, current = plan_path(1), 'docs/plans/20261202-story-1.md'
        self.work(self.epic_wt(self.flow), {saved: plan(1, (True, 'src/first.py'))}, 'old plan')
        wt = self.story_wt('1')
        self.work(wt, {saved: plan(1, (True, 'src/first.py'), (True, 'src/old.py')),
                       'src/first.py': 'FIRST = 1\n'}, 'all tasks')
        self.rebuild()
        self.work(wt, {saved: plan(1, (True, 'src/first.py')),
                       current: plan(1, (False, 'src/catalog.py'))}, 'a new plan')
        self.assertIsNone(self.passes(lambda: self.metas() != []))
        self.assertEqual(self.story_record('1')['plan_file'], current)
        self.assertNotIn('--review', self.metas()[0]['argv'])

    def test_a_plan_back_at_its_old_text_starts_no_review(self):
        """The saved file is complete, but the branch does not change it: it is no plan of the
        story."""
        self.lost_flow({}, CHAIN)
        saved, old = plan_path(1), plan(1, (True, 'src/old.py'))
        self.work(self.epic_wt(self.flow), {saved: old}, 'old plan')
        wt = self.story_wt('1')
        self.work(wt, {saved: plan(1, (True, 'src/old.py'), (True, 'src/first.py')),
                       'src/first.py': 'FIRST = 1\n'}, 'all tasks')
        self.rebuild()
        self.work(wt, {saved: old}, 'the old text again')
        self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('has no plan of the story', self.refusals()[-1])

    def test_a_ticked_plan_that_is_gone_starts_no_new_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {'src/first.py': 'FIRST = 1\n',
                       plan_path(1): plan(1, (True, 'src/first.py'), (False, 'src/catalog.py'))},
                  'task 1')
        (wt / plan_path(1)).unlink()
        self.assertEqual(self.rebuild()['steps']['1'], 'running')
        self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('has no plan of the story', self.refusals()[-1])

    def test_an_edit_that_empties_the_plan_starts_no_new_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {'src/first.py': 'FIRST = 1\n',
                       plan_path(1): plan(1, (True, 'src/first.py'), (False, 'src/catalog.py'))},
                  'task 1')
        (wt / plan_path(1)).write_text('', encoding='utf-8')
        self.assertEqual(self.rebuild()['steps']['1'], 'running')
        self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('is not usable', self.refusals()[-1])

    def test_an_edit_that_drops_the_ticked_boxes_starts_no_new_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {'src/first.py': 'FIRST = 1\n',
                       plan_path(1): plan(1, (True, 'src/first.py'), (False, 'src/catalog.py'))},
                  'task 1')
        partial = plan(1, (True, 'src/first.py'), (False, 'src/catalog.py'))
        (wt / plan_path(1)).write_text(partial.replace('- [x] write src/first.py\n', ''),
                                       encoding='utf-8')
        self.assertEqual(self.rebuild()['steps']['1'], 'running')
        self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('is not usable', self.refusals()[-1])

    def restored_plan_runs(self, chosen):
        """The owner restores the plan after the rebuild; chosen: after the stage `plan` too."""
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): '# Plan: Story 1\n'}, 'a plan with no task')
        self.rebuild()
        if chosen:
            self.conductor.step()
            self.assertEqual(self.story_record('1')['stage'], 'plan')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'the plan')
        self.assertIsNone(self.passes(lambda: self.metas() != []))
        self.assert_no_plan_session()

    def test_a_plan_restored_before_the_conductor_starts_no_plan_session(self):
        self.restored_plan_runs(chosen=False)

    def test_a_plan_restored_at_the_plan_stage_starts_no_plan_session(self):
        self.restored_plan_runs(chosen=True)

    def test_another_branch_at_the_plan_stage_starts_no_plan_session(self):
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): '# Plan: Story 1\n'}, 'a plan with no task')
        self.rebuild()
        self.conductor.step()
        self.assertEqual(self.story_record('1')['stage'], 'plan')
        git(wt, 'checkout', '-qb', 'other')
        self.asked()
        self.assertEqual(self.metas(), [])

    def test_the_start_note_and_the_report_keep_no_secret_of_a_plan_name(self):
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        secret = 'docs/plans/api_key=sk-test-1234567890.md'
        self.work(self.story_wt('1'), {secret: plan(1, (False, 'src/catalog.py'))}, 'plan')
        self.rebuild()
        self.assertIsNone(self.passes(lambda: self.metas() != []))
        log = (common.flow_dir(self.flow) / 'decisions.jsonl').read_text(encoding='utf-8')
        self.assertIn('the conductor started the run', log)
        self.assertNotIn('sk-test', log)
        info = flows.load_flow(self.flow)
        meta, entry = report.session_report(next((self.state / 'sessions').glob('*')))
        parts = report.flow_parts(self.flow, info, [dict(entry, step=meta.get('step'))])
        self.assertNotIn('sk-test', str(entry['target']) + str(entry['plan_file'])
                         + str(parts['steps']))

    def test_a_plan_name_with_no_value_stays(self):
        for name in ('docs/plans/password-reset.md', 'docs/plans/20261201-token-cache.md'):
            self.assertEqual(changecheck.shown_text(name, str(self.repo)), name)

    def test_a_failed_git_status_hides_no_plan(self):
        self.lost_flow({}, CHAIN)
        self.work(self.story_wt('1'), {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        failed = subprocess.TimeoutExpired(['git', 'status'], 15)
        with mock.patch.object(rebuild, 'porcelain_paths', side_effect=failed), \
                self.assertRaisesRegex(flows.FlowError, 'git status failed'):
            self.rebuild()
        self.assertFalse(flows.flow_file(self.flow).exists())

    def test_a_staged_case_rename_of_the_plan_is_one_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        renamed = plan_path(1).replace('story', 'Story')
        git(wt, 'mv', '-f', plan_path(1), renamed)
        out = self.rebuild()
        self.assertEqual(self.step_info('1')['plan'], renamed)
        self.assertNotIn('several plans', str(out['notes']))

    def test_a_staged_move_of_the_plan_is_one_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (True, 'src/first.py')),
                       'src/first.py': 'FIRST = 1\n'}, 'all tasks')
        moved = plan_path(1, 'docs/plans/completed')
        (wt / moved).parent.mkdir(parents=True, exist_ok=True)
        git(wt, 'mv', plan_path(1), moved)
        out = self.rebuild()
        self.assertEqual(self.step_info('1')['plan'], moved)
        self.assertNotIn('several plans', str(out['notes']))

    def test_a_staged_move_out_of_the_plans_folder_starts_no_new_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (True, 'src/first.py')),
                       'src/first.py': 'FIRST = 1\n'}, 'all tasks')
        (wt / 'notes').mkdir()
        git(wt, 'mv', plan_path(1), 'notes/story-1.md')
        self.assertEqual(self.rebuild()['steps']['1'], 'running')
        self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('has no plan of the story', self.refusals()[-1])

    def test_a_staged_rename_with_the_new_name_gone_starts_no_new_plan(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (True, 'src/first.py')),
                       'src/first.py': 'FIRST = 1\n'}, 'all tasks')
        moved = 'docs/plans/20261202-story-1.md'
        git(wt, 'mv', plan_path(1), moved)
        (wt / moved).unlink()
        self.assertEqual(self.rebuild()['steps']['1'], 'running')
        self.asked()
        self.assertEqual(self.metas(), [])
        self.assertIn('has no plan of the story', self.refusals()[-1])

    def test_a_refused_run_start_keeps_no_secret_of_a_plan_name(self):
        self.lost_flow({}, CHAIN)
        self.work(self.story_wt('1'), {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        self.rebuild()
        conductrec.update_story(self.flow, '1', plan_session='p1', plan_file=plan_path(1))
        story = conductrec.story(conductrec.read(self.flow), '1')

        # a die prints JSON, so a quote of the name is escaped there
        for name in ('access_token=sk-test-1234567890', 'access_token="sk-test-1234567890"',
                     '"access_token"="sk-test-1234567890"', '"access_token"=sk-test-1234567890'):
            def refuse(*_, name=name):
                common.die(f'git ignores the plan docs/plans/{name}.md')

            with mock.patch.object(runcmd, 'start_run', side_effect=refuse), \
                    mock.patch('sys.stdout', new_callable=io.StringIO) as printed:
                conductstory.start_run(self.conductor, '1', self.step_info('1'), story,
                                       flows.load_flow(self.flow))
            self.assertNotIn('sk-test', printed.getvalue())
            self.assertNotIn('sk-test', self.refusals()[-1])

    def test_another_branch_after_the_plan_session_starts_no_run(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        self.rebuild()
        conductrec.update_story(self.flow, '1', plan_session='p1', plan_file=plan_path(1))
        story = conductrec.story(conductrec.read(self.flow), '1')
        git(wt, 'checkout', '-qb', 'other')  # it has the plan too
        with mock.patch.object(runcmd, 'start_run') as start:
            conductstory.start_run(self.conductor, '1', self.step_info('1'), story,
                                   flows.load_flow(self.flow))
        start.assert_not_called()
        self.assertIn('is not the worktree of the branch', self.refusals()[-1])

    def test_another_branch_starts_no_supervisor_for_a_session_that_has_none(self):
        """A kill left a session with no supervisor, then the owner switched the branch."""
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        branch = self.step_info('1')['branch']
        self.rebuild()
        folder = self.state / 'sessions' / 's1'
        common.make_dirs(folder)
        common.write_json(folder / 'session.json', {
            'flow': self.flow, 'kind': 'run', 'step': '1', 'repo': str(wt), 'cli_args': []})
        common.write_json(folder / 'state.json', {'status': 'starting'})
        git(wt, 'checkout', '-qb', 'other')
        story = conductrec.story(conductrec.read(self.flow), '1')
        opened = {'params': {'plan': plan_path(1)},
                  'done': {'reserve': {'data': {'session': 's1'}}}}
        with mock.patch.object(sessions, 'launch_reserved') as launch:
            self.assertIn('is not the worktree of the branch',
                          conductheal.finish_launch(self.flow, str(wt), 's1', []))
            self.assertFalse(conductheal.launched(self.flow, 's1'))
            with mock.patch.object(runcmd, 'start_run') as start:
                self.assertIsNone(conductstory.recover_run(
                    self.conductor, '1', self.step_info('1'), story, flows.load_flow(self.flow),
                    opened, None))
            start.assert_not_called()
            launch.assert_not_called()
            self.assertIn('is not the worktree of the branch', self.refusals()[-1])
            git(wt, 'checkout', '-q', branch)
            self.assertTrue(conductheal.launched(self.flow, 's1'))
        launch.assert_called_once()

    def test_a_committed_plan_that_git_cannot_read_stops_the_recovery(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (True, 'src/first.py')),
                       'src/first.py': 'FIRST = 1\n'}, 'all tasks')
        (wt / plan_path(1)).unlink()
        real = rebuild.committed_bytes

        def timed_out(repo, rel, ref='HEAD'):  # `git cat-file -e` of a plan gives no answer
            return None if rel.startswith('docs/plans/') else real(repo, rel, ref)

        with mock.patch.object(rebuild, 'committed_bytes', side_effect=timed_out), \
                self.assertRaisesRegex(flows.FlowError, 'git cannot read'):
            self.rebuild()
        self.assertFalse(flows.flow_file(self.flow).exists())
        branch = git(wt, 'branch', '--show-current')
        with mock.patch.object(rebuild, 'committed_bytes', return_value=None), \
                self.assertRaises(flows.FlowError) as raised:
            rebuild.listed_bytes(str(self.repo), 'docs/plans/access_token=sk-test-12.md', branch)
        self.assertIn('access_token=<set>', str(raised.exception))
        self.assertNotIn('sk-test', str(raised.exception))

    def test_two_notes_files_are_no_plans(self):
        self.lost_flow({}, CHAIN)
        self.work(self.story_wt('1'), {'docs/plans/notes.md': '# Notes\n',
                                       'docs/plans/more-notes.md': '# More\n'}, 'notes')
        out = self.rebuild()
        self.assertEqual(out['steps']['1'], 'planning')
        self.assertNotIn('plan', self.step_info('1'))
        self.assertNotIn('several plans', str(out['notes']))

    def test_a_reason_keeps_no_secret_after_a_word_with_a_colon(self):
        why = 'story: docs/plans/access_token=sk-test-1234567890.md, https://h/p?token=abc12345'
        shown = changecheck.safe_reason(why, str(self.repo))
        self.assertEqual(shown, 'story: docs/plans/access_token=<set>, https://h/p?token=<set>')

    def test_the_recovery_note_keeps_no_secret_of_a_plan_name(self):
        self.lost_flow({}, CHAIN)
        secret = 'docs/plans/access_token=sk-test-1234567890.md'
        self.work(self.story_wt('1'), {plan_path(1): plan(1, (False, 'src/catalog.py')),
                                       secret: plan(1, (False, 'src/more.py'))}, 'two plans')
        out = self.rebuild()
        log = (common.flow_dir(self.flow) / 'decisions.jsonl').read_text(encoding='utf-8')
        self.assertNotIn('sk-test', str(out) + log)
        self.assertIn('story 1 has several plans', str(out['notes']))

    def test_another_branch_in_the_story_folder_starts_no_run(self):
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        branch = self.step_info('1')['branch']
        self.rebuild()
        git(wt, 'checkout', '-qb', 'other')  # it has the plan too
        q = self.asked()
        self.assertEqual(self.metas(), [])
        git(wt, 'checkout', '-q', branch)
        self.try_again(q)
        self.assertIsNone(self.passes(lambda: self.metas() != []))

    def test_the_flow_log_keeps_no_secret_of_a_task_heading(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        name = 'api_key=sk-test-1234567890'
        self.work(wt, {plan_path(1): plan(1, (False, name))}, 'plan')
        (wt / plan_path(1)).write_text(plan(1, (True, name)), encoding='utf-8')
        self.rebuild()
        self.asked()
        self.assertEqual(self.refusals(), [changecheck.HIDDEN])

    def test_a_planning_story_with_no_usable_plan_gets_a_plan_session(self):
        self.lost_flow({'1': {'src/catalog.py': 'CHANNELS = []\n'}}, CHAIN)
        self.work(self.story_wt('1'), {plan_path(1): '# Plan: Story 1\n'}, 'a plan with no task')
        self.assertEqual(self.rebuild()['steps']['1'], 'planning')
        self.assertIsNone(self.passes(lambda: self.metas() != []))
        self.assertEqual([m['kind'] for m in self.metas()], ['plan'])

    def test_a_resume_of_a_review_run_does_the_tasks_that_the_plan_got(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        done = plan(1, (True, 'src/first.py'))
        self.work(wt, {'src/first.py': 'FIRST = 1\n', plan_path(1): done}, 'task 1')
        self.rebuild()
        story = conductrec.story(conductrec.read(self.flow), '1')
        with mock.patch.object(runcmd, 'start_run', return_value={'session': 's1'}):
            conductstory.start_run(self.conductor, '1', self.step_info('1'), story,
                                   flows.load_flow(self.flow))
        old = {'kind': 'run', 'flow': self.flow, 'step': '1', 'target': plan_path(1)}
        argv, flags = ['--review', '--wait=1'], ['--review']
        self.assertEqual(sessions.tasks_again(old, argv, flags, str(wt))[:2], (argv, flags))
        (wt / plan_path(1)).write_text(plan(1, (True, 'src/first.py'), (False, 'src/more.py')),
                                       encoding='utf-8')
        self.assertEqual(sessions.tasks_again(old, argv, flags, str(wt))[:2], (['--wait=1'], []))
        other = wt / 'docs/plans/2026-12-01-story-1.md'  # the plan under its other date form
        (wt / plan_path(1)).rename(other)
        self.assertEqual(sessions.tasks_again(old, argv, flags, str(wt))[:2], (['--wait=1'], []))
        conductrec.update_story(self.flow, '1', review_only=False)  # a flag of the user stays
        self.assertEqual(sessions.tasks_again(old, argv, flags, str(wt))[:2], (argv, flags))

    def test_a_git_that_gives_no_answer_starts_no_run(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        (wt / plan_path(1)).write_text(plan(1, (True, 'src/catalog.py')), encoding='utf-8')
        self.rebuild()
        real = common.run_quiet
        for command in ('rev-parse', 'show', 'status'):

            def timed_out(argv, *args, command=command, **kwargs):
                slow = argv[0] == 'git' and command in argv \
                    and (command != 'rev-parse' or '--show-toplevel' in argv)
                return (None, common.TIMED_OUT) if slow else real(argv, *args, **kwargs)

            with self.subTest(command), mock.patch.object(common, 'run_quiet', timed_out):
                story = conductrec.story(conductrec.read(self.flow), '1')
                with mock.patch.object(runcmd, 'start_run') as start:
                    conductstory.start_run(self.conductor, '1', self.step_info('1'), story,
                                           flows.load_flow(self.flow))
                start.assert_not_called()
                self.assertIn('git cannot check the commit', self.refusals()[-1])
                self.assertIn('Then answer Try again.', self.refusals()[-1])

    def test_a_review_run_with_no_supervisor_does_the_tasks_that_the_plan_got(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {'src/first.py': 'FIRST = 1\n',
                       plan_path(1): plan(1, (True, 'src/first.py'))}, 'task 1')
        self.rebuild()
        conductrec.update_story(self.flow, '1', review_only=True)
        folder = self.state / 'sessions' / 's1'
        common.make_dirs(folder)
        meta = {'flow': self.flow, 'kind': 'run', 'step': '1', 'repo': str(wt),
                'target': plan_path(1), 'argv': ['ralphex', '--review', '--wait=1'],
                'cli_args': ['--review']}
        common.write_json(folder / 'session.json', meta)
        common.write_json(folder / 'state.json', {'status': 'starting'})
        (wt / plan_path(1)).write_text(
            plan(1, (True, 'src/first.py'), (False, 'src/more.py')), encoding='utf-8')
        started = []
        with mock.patch.object(sessions, 'launch_supervisor',
                               lambda sdir, *_: started.append(
                                   common.read_json(sdir / 'session.json'))), \
                mock.patch.object(sessions, 'session_result', return_value={}):
            sessions.finish_launch(folder, meta, self.flow)
        [used] = started
        self.assertEqual((used['argv'], used['cli_args']), (['ralphex', '--wait=1'], []))

    def test_a_story_branch_in_the_main_checkout_refuses_the_rebuild(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        branch = self.step_info('1')['branch']
        git(self.repo, 'worktree', 'remove', str(wt))
        base = git(self.repo, 'branch', '--show-current')
        git(self.repo, 'switch', '-qf', branch)  # over the untracked design file
        with self.assertRaisesRegex(flows.FlowError, 'checked out in the main checkout'):
            self.rebuild(base)
        self.assertFalse(flows.flow_file(self.flow).exists())
        git(self.repo, 'switch', '-q', base)

    def test_a_story_with_no_worktree_takes_no_folder_that_is_in_use(self):
        self.lost_flow({}, CHAIN)
        wt = self.story_wt('1')
        self.work(wt, {plan_path(1): plan(1, (False, 'src/catalog.py'))}, 'plan')
        git(wt, 'switch', '-q', '-c', 'other-work')
        self.rebuild()
        self.assertEqual(self.step_info('1')['worktree'], f'{wt}-2')

    def test_a_merge_by_hand_that_did_not_end_gets_the_merge_stage(self):
        self.lost_flow({}, CHAIN)
        self.rebuild()
        for state, fields in (('merging', {}), ('blocked', {'conflicts': ['a.py']})):
            with self.subTest(state):
                conductrec.path(self.flow).unlink()
                info = flows.load_flow(self.flow)
                info['steps']['1'].update(state=state, session='r1', **fields)
                rebuild.write_record(self.flow, info)
                story = conductrec.story(conductrec.read(self.flow), '1')
                self.assertEqual((story['stage'], story['run_session']), ('merge', 'r1'))

    def test_a_new_start_of_a_rebuilt_run_with_no_open_box_keeps_the_review_flag(self):
        self.lost_flow({}, CHAIN)
        self.work(self.story_wt('1'), {'src/first.py': 'FIRST = 1\n',
                                       plan_path(1): plan(1, (True, 'src/first.py'))}, 'task 1')
        self.rebuild()
        story = conductrec.story(conductrec.read(self.flow), '1')
        with mock.patch.object(runcmd, 'start_run', return_value={'session': 's1'}) as start:
            conductstory.start_run(self.conductor, '1', self.step_info('1'), story,
                                   flows.load_flow(self.flow), [sessions.NO_REVIEW])
        args = start.call_args[0][3]
        self.assertIn('--review', args)
        self.assertIn(sessions.NO_REVIEW, args)


if __name__ == '__main__':
    unittest.main()

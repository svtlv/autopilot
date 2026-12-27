"""A rebuilt flow in the conductor, with real Git: `flow rebuild` writes the record from the
branches, and the conductor continues each story with no plan session.

The repository, the fake runner, the fake gh and the fake model CLIs are those of
test_autopilot_conductor_end_git. The state folder of the test is removed before the rebuild, so
the branches are all that is left. It starts real processes, so the file is in INTEGRATION of
scripts/run_tests.py.
"""
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductlaunch, conductrec, conductstory, flows, questions, rebuild, runcmd, sessions,
    steps)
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
        conductrec.update_story(self.flow, '1', review_only=False)  # a flag of the user stays
        self.assertEqual(sessions.tasks_again(old, argv, flags, str(wt))[:2], (argv, flags))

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

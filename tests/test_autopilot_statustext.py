"""The status of one flow as Markdown text (`statustext.render`).

Each test writes the records that the driver saves into its own temporary state folder. No test
starts a runner, a conductor or a model.
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
from autopilot_driver import common, conductrec, simplestory, statustext, timing  # noqa: E402
from autopilot_driver.flows import FlowError  # noqa: E402

FLOW = 'flow-20260101-000000-abcd'
PR = 'https://github.com/o/r/pull/{}'
MR = 'https://gitlab.com/g/r/-/merge_requests/{}'


def step(state='queued', depends_on=(), title=None, **fields):
    return {'state': state, 'depends_on': None if depends_on is None else list(depends_on),
            'title': title, **fields}


def task_start(index, count=8):
    return {'kind': 'task-start', 'task': index, 'tasks': count}


def phase_start(phase, section):
    return {'kind': 'phase-start', 'phase': phase, 'section': section}


class StatusCase(unittest.TestCase):
    """A temporary state folder with the records of the flow FLOW."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-status-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state = self.tmp / 'state'
        env = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)})
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.tmp / 'repo'
        self.repo.mkdir()
        self.folder = self.state / 'flows' / FLOW
        self.limit(3)

    def limit(self, value):
        patch = mock.patch.object(timing, 'max_active', return_value=value)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        common.write_json(path, data)

    def flow(self, steps=None, **fields):
        self.write(self.folder / 'flow.json', {
            'flow': FLOW, 'kind': 'complex', 'state': 'active', 'stage': 'run',
            'task': 'add caching', 'repo': str(self.repo),
            'steps': {str(sid): {**s, 'title': s['title'] or f'Story number {sid}'}
                      for sid, s in (steps or {}).items()}, **fields})

    def conductor(self, **stories):
        """conductor.json with the story records: `s3={...}` is story 3."""
        self.write(self.folder / conductrec.RECORD, {'stories': {
            key[1:] if key.startswith('s') and key[1:].isdigit() else key: value
            for key, value in stories.items()}})

    def session(self, sid, events=(), decisions=(), **meta):
        sdir = self.state / 'sessions' / sid
        self.write(sdir / 'session.json', {'flow': FLOW, 'created': 1, **meta})
        events = [{'seq': n, 't': '00:00:00', **event} for n, event in enumerate(events, 1)]
        for event in events:
            common.append_jsonl(sdir / 'events.jsonl', event)
        for decision in decisions:
            common.append_jsonl(sdir / 'decisions.jsonl', decision)
        self.write(sdir / 'state.json', {'status': 'running', 'events': events[-40:],
                                         'seq': len(events)})

    def question(self, seq, state='open'):
        self.write(self.folder / 'questions' / f'q{seq}.json',
                   {'qid': f'{FLOW}.q{seq}', 'flow': FLOW, 'seq': seq, 'state': state})

    def render(self):
        return statustext.render(FLOW)

    def rows(self, text=None):
        """{story: [title, state, now]} of the table. An escaped pipe stays in its cell."""
        out = {}
        for line in (text or self.render()).splitlines():
            if line.startswith('| ') and not line.startswith('| # '):
                cells = [c.strip().replace('\0', '\\|')
                         for c in line.strip('|').replace('\\|', '\0').split('|')]
                out[cells[0]] = cells[1:]
        return out

    def now(self, sid):
        return self.rows()[str(sid)][2]


class Layout(StatusCase):
    def test_the_whole_text_of_an_epic(self):
        self.limit(2)
        self.flow({1: step('done', pr=PR.format(5), title='Add the user table'),
                   2: step('done', pr=PR.format(6), title='Add the login page'),
                   3: step('running', title='Send the welcome mail'),
                   4: step('running', pr=PR.format(8), title='Show the profile'),
                   5: step(title='Export the data'),
                   6: step(depends_on=['3', '4', '5'], title='Release')})
        self.conductor(s3={'stage': 'run', 'run_session': 'r3'}, s4={'stage': 'ci'})
        self.session('r3', [task_start(2), task_start(3)])
        self.assertEqual(self.render(), '''\
2 of the 6 stories are done, and 2 are running. There are no open questions.

| # | Story | State | Now |
|---|---|---|---|
| 1 | Add the user table | ✅ done | PR #5 |
| 2 | Add the login page | ✅ done | PR #6 |
| 3 | Send the welcome mail | ▶ running | Task 3/8 |
| 4 | Show the profile | ▶ running | PR #8, waits for CI |
| 5 | Export the data | 🟢 ready | starts when a place opens |
| 6 | Release | ⏳ waiting | needs 3, 4, 5 |

```
3, 4, 5 ──▶ 6
```

**Note:** Each arrow points to a story that waits for the stories before it. Story 3 is the main \
blocker. Story 5 starts when a place opens.
''')

    def test_each_state_and_its_words_in_number_order(self):
        self.limit(5)
        self.flow({10: step(), 2: step('planning'), 3: step('merging', pr=MR.format(4)),
                   4: step(depends_on=['2']), 5: step('blocked'), 6: step('failed'),
                   1: step('done', pr=MR.format(3)), 7: step('done', pr_skipped='no-tool'),
                   8: step('done'), 9: step(depends_on=None)})
        rows = self.rows()
        self.assertEqual(list(rows), [str(n) for n in range(1, 11)])
        self.assertEqual({sid: row[1:] for sid, row in rows.items()}, {
            '1': ['✅ done', 'MR !3'],
            '2': ['▶ running', 'plan'],
            '3': ['▶ running', 'MR !4, merge'],
            '4': ['⏳ waiting', 'needs 2'],
            '5': ['⛔ blocked', 'stopped: see the report'],
            '6': ['❌ failed', 'failed: see the report'],
            '7': ['✅ done', 'merged, no PR'],
            '8': ['✅ done', 'done, no PR'],
            '9': ['⏳ waiting', 'its dependencies are not known'],
            '10': ['🟢 ready', 'starts next']})

    def test_the_first_line_counts_the_stories_and_the_open_questions(self):
        self.flow({1: step('done'), 2: step('running')})
        self.question(1)
        self.question(2, 'answered')
        self.assertEqual(self.render().splitlines()[0],
                         '1 of the 2 stories is done, and 1 is running. There is 1 open question.')
        self.question(3)
        self.assertIn('There are 2 open questions.', self.render())

    def test_a_held_or_done_flow_says_so(self):
        for state, sentence in (('pausing', 'pausing'), ('paused', 'paused'),
                                ('stopping', 'stopping'), ('stopped', 'stopped'),
                                ('done', 'done')):
            with self.subTest(state=state):
                self.flow({1: step('done')}, state=state)
                self.assertTrue(self.render().splitlines()[0].endswith(f'The flow is {sentence}.'))

    def test_a_flow_with_no_story_has_no_table(self):
        self.flow(kind='pending', stage='triage')
        self.assertEqual(self.render(), 'The flow has no story yet. Its stage is triage. '
                                        'There are no open questions.\n')

    def test_an_unknown_flow_is_an_error(self):
        with self.assertRaises(FlowError):
            self.render()

    def test_render_writes_no_record(self):
        self.flow({1: step('running'), 2: step(depends_on=['1'])})
        self.conductor(s1={'stage': 'run', 'run_session': 'r1'})
        self.session('r1', [task_start(1)])
        self.question(1)

        def files():
            return {p: p.read_bytes() for p in self.state.rglob('*') if p.is_file()}
        before = files()
        self.render()
        self.assertEqual(files(), before)


class Now(StatusCase):
    def running(self, stage, events=(), **fields):
        self.flow({1: step('running', pr=fields.pop('pr', None))})
        self.conductor(s1={'stage': stage, **fields})
        if events:
            self.session(fields.get('run_session') or fields.get('plan_session'), events)
        return self.now(1)

    def test_the_stage_of_the_conductor(self):
        for stage, words in (('worktree', 'worktree'), ('ran', 'publish'), ('ci', 'waits for CI'),
                             ('merge', 'merge')):
            with self.subTest(stage=stage):
                self.assertEqual(self.running(stage), words)
        self.assertEqual(self.running('merge', pr=PR.format(8)), 'PR #8, merge')

    def test_no_record_or_an_ended_story_uses_the_state_of_the_step(self):
        self.flow({1: step('running'), 2: step('merging'), 3: step('running')})
        self.conductor(s3={'stage': 'ended'})
        self.assertEqual([self.now(sid) for sid in (1, 2, 3)], ['run', 'merge', 'run'])

    def test_a_plan_shows_its_review_round(self):
        events = [phase_start('planning', 'plan iteration 1')]
        self.assertEqual(self.running('plan', events, plan_session='p1'), 'plan')
        events += [phase_start('plan review', 'plan review round 1'),
                   phase_start('plan review', 'plan review round 2')]
        self.assertEqual(self.running('plan', events, plan_session='p2'), 'plan review round 2')

    def test_a_run_shows_the_last_task_or_the_later_phase(self):
        cases = (([task_start(1), task_start(2)], 'Task 2/8'),
                 ([task_start(8), phase_start('code review', 'claude review 0: all findings')],
                  'code review'),
                 ([phase_start('code review', 'claude review 1: critical')], 'code review round 1'),
                 ([phase_start('external review', 'codex iteration 3')],
                  'external review round 3'),
                 ([phase_start('finalizing', 'finalize step')], 'finalizing'),
                 ([{'kind': 'task-start', 'task': None, 'tasks': 0}], 'implementing tasks'),
                 ([{'kind': 'commit'}], 'run'))
        for number, (events, words) in enumerate(cases):
            with self.subTest(words=words):
                self.assertEqual(self.running('run', events, run_session=f'r{number}'), words)

    def test_a_task_start_older_than_the_saved_events_still_counts(self):
        events = [task_start(3)] + [{'kind': 'commit'}] * 60
        self.assertEqual(self.running('run', events, run_session='r1'), 'Task 3/8')

    def test_a_resumed_session_is_followed(self):
        self.flow({1: step('running')})
        self.conductor(s1={'stage': 'run', 'run_session': 'old'})
        self.session('old', [task_start(1)])
        self.session('new', [task_start(5)], restore_from='old', created=2)
        self.assertEqual(self.now(1), 'Task 5/8')

    def test_a_missing_session_record_gives_the_plain_word(self):
        self.assertEqual(self.running('run', run_session='gone'), 'run')
        self.assertEqual(self.running('plan', plan_session='gone'), 'plan')
        self.assertEqual(self.running('run'), 'run')


class Diagram(StatusCase):
    def test_stories_with_the_same_dependencies_share_a_line(self):
        self.flow({1: step('done'), 2: step(), 3: step(depends_on=['1', '2']),
                   4: step(depends_on=['2']), 5: step(depends_on=['4'])})
        text = self.render()
        self.assertIn('```\n2 ──▶ 3, 4\n4 ──▶ 5\n```', text)
        self.assertIn('Story 2 is the main blocker. Story 2 starts next.', text)

    def test_the_main_blocker_counts_the_stories_behind_a_story_too(self):
        self.flow({1: step(), 2: step(), 3: step(depends_on=['1']), 4: step(depends_on=['1']),
                   5: step(depends_on=['2']), 6: step(depends_on=['5']),
                   7: step(depends_on=['6'])})
        self.assertIn('Story 2 is the main blocker. Stories 1, 2 start next.', self.render())

    def test_no_arrow_gives_a_note_and_no_diagram(self):
        self.flow({1: step('running'), 2: step('blocked')})
        text = self.render()
        self.assertNotIn('```', text)
        self.assertIn('**Note:** No story waits for another story. No story is ready to start.',
                      text)

    def test_one_story_left_has_no_diagram_and_no_note(self):
        self.flow({1: step('done'), 2: step(depends_on=['1'])})
        text = self.render()
        self.assertNotIn('```', text)
        self.assertNotIn('Note', text)


class Values(StatusCase):
    def test_a_title_cannot_control_the_terminal_or_the_table(self):
        self.flow({1: step('running', title='a\x1b[31m|b\n[c](<d>) `e` \\|f‮')})
        title = self.rows()['1'][0]
        self.assertNotIn('\x1b', title)
        self.assertNotIn('‮', title)
        self.assertEqual(title, 'a \\[31m\\|b \\[c\\](\\<d>) \\`e\\` \\\\\\|f')

    def test_a_long_title_is_cut(self):
        self.flow({1: step(title='word ' * 40)})
        title = self.rows()['1'][0]
        self.assertLessEqual(len(title), statustext.TITLE_LIMIT)
        self.assertTrue(title.endswith('...'))

    def test_side_tasks_show_id_state_and_work_place_only(self):
        self.flow({1: step('running')})
        self.write(self.folder / 'side.json', {'tasks': {
            's2': {'state': 'done', 'work': {'kind': 'none'}, 'brief': 'SECRET-BRIEF'},
            's1': {'state': 'running', 'work': {'kind': 'worktree', 'branch': 'side/x'},
                   'result': 'SECRET-RESULT'}}})
        text = self.render()
        self.assertIn('|\n\ns1 · running · worktree\n\ns2 · done · none\n', text)
        self.assertNotIn('SECRET', text)


class Simple(StatusCase):
    def simple(self, story=None, **fields):
        self.flow(kind='simple', task='fix the bug', **fields)
        if story is not None:
            self.conductor(simple=story)

    def row(self):
        rows = self.rows()
        self.assertEqual(list(rows), ['1'])
        return rows['1']

    def test_each_state_of_the_one_story(self):
        self.simple()
        self.assertEqual(self.row(), ['fix the bug', '🟢 ready', 'starts next'])
        self.simple({'title': 'Fix it', 'stage': 'explain'})
        self.assertEqual(self.row(), ['Fix it', '▶ running', 'explanation'])
        self.simple({'title': 'Fix it', 'stage': 'run', 'run_session': 'r1'})
        self.session('r1', [task_start(2, 4)])
        self.assertEqual(self.row(), ['Fix it', '▶ running', 'Task 2/4'])
        self.assertEqual(self.render().splitlines()[0],
                         '0 of 1 story is done, and 1 is running. There are no open questions.')

    def test_a_done_flow_names_its_request_or_its_push(self):
        story = {'title': 'Fix it', 'stage': 'ended', 'run_session': 'r1'}
        self.simple(story, state='done', publish={'pr': PR.format(7)})
        self.assertEqual(self.row(), ['Fix it', '✅ done', 'PR #7'])
        self.simple(story, state='done')
        self.session('r1')
        self.assertEqual(self.row()[2], 'done, no PR')
        published = {'pr': None, 'pushed': True, 'skipped': None}
        self.session('r1', decisions=[{'by': 'autopilot', 'text': 'Pushed b to origin',
                                       'published': published}])
        self.assertEqual(self.row()[2], 'pushed, no PR')

    @unittest.skipIf(os.name == 'nt', 'POSIX modes')
    def test_the_row_needs_no_worktree(self):
        worktree = self.tmp / 'worktree'
        worktree.mkdir()
        worktree.chmod(0)
        self.addCleanup(worktree.chmod, 0o700)
        self.simple({'title': 'Fix it', 'stage': 'worktree', 'plan_file': 'docs/plans/p.md'},
                    run={'path': str(worktree)})
        with mock.patch.object(simplestory, 'plan_path', side_effect=AssertionError('searched')):
            self.assertEqual(self.row(), ['Fix it', '▶ running', 'worktree'])


if __name__ == '__main__':
    unittest.main()

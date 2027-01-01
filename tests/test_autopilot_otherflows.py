"""The files of another open flow stay in the checkout when a flow moves its own files.

`Records`, `Changes` and `Lines` start no process: the test writes the records of the flows by hand.
`Moves` has a real Git repository: two flows of one checkout, and a move of one of them with
`run --new-worktree` or `design start`. Only the launch of the run session is a fake.
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    backlog, common, conductrec, designstart, flows, otherflows, patterns, runcmd, sessions,
    simpledecide, supervisor, worktree)
from test_autopilot_flows import DESIGN, git  # noqa: E402
from test_autopilot_steps import EpicRepo, PLAN, SMALL  # noqa: E402

MINE, OTHER = 'flow-mine', 'flow-other'
PLAN_REL = 'docs/plans/20261210-cache.md'
MY_ITEM, ITEM = ('docs/backlog/20261210-mine.md', 'docs/backlog/20261210-other.md')
NAV = backlog.NAV


class Killed(BaseException):
    """The process was killed."""


class RecordCase(unittest.TestCase):
    """The records of flows, sessions and backlog items, written by hand."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.repo, self.elsewhere, self.state = (base / n for n in ('repo', 'elsewhere', 'state'))
        for path in (self.repo, self.elsewhere, self.state):
            path.mkdir()
        env = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.state)})
        env.start()
        self.addCleanup(env.stop)

    def flow(self, flow, **fields):
        info = {'flow': flow, 'kind': 'simple', 'state': 'active', 'repo': str(self.repo), 'steps': {},
                'baseline': {}, **fields}
        common.write_json(self.state / 'flows' / flow / 'flow.json', info)

    def story_plan(self, flow, plan):
        common.write_json(self.state / 'flows' / flow / 'conductor.json',
                          {'stories': {'simple': {'plan_file': plan}}})

    def session(self, flow, repo=None, **state):
        folder = self.state / 'sessions' / f'20261210-100000-plan-{flow}'
        common.write_json(folder / 'session.json', {'flow': flow, 'kind': 'plan',
                                                    'repo': str(repo or self.repo)})
        common.write_json(folder / 'state.json', state)

    def item(self, flow, name, folder=None, written=True):
        """A backlog item of the flow in the checkout folder, with its line in the README there."""
        folder, title = Path(folder or self.repo), f'Title of {Path(name).stem}'
        entry = {'file': name, 'title': title, 'worth': 'yes', 'priority': 'P2', 'step': None,
                 'state': 'written', 'worktree': str(folder), 'branch': None,
                 'text': f'---\nfinding_key: {name}\n---\n# {title}\n'}
        common.write_json(backlog.record_path(flow), {'items': {name: entry}})
        if written:
            common.write_text_atomic(folder / name, entry['text'])
            backlog.readme_add(folder, 'yes', title, Path(name).name, 'P2')


class Records(RecordCase):
    def left(self, flow=MINE, **more):
        return otherflows.left(flow, self.repo, **more)

    def test_each_record_of_an_open_flow_names_its_file(self):
        plan, epic = 'docs/plans/x.md', 'docs/designs/x.md'
        renamed = self.repo / 'docs/plans/2026-12-10-cache.md'
        common.write_text_atomic(renamed, PLAN)
        cases = {
            'input plan': lambda: self.flow(OTHER, plan=str(self.repo / plan)),
            'plan of the story': lambda: self.story_plan(OTHER, plan),
            'plan of a session': lambda: self.session(OTHER, plan_file=plan),
            'plan in review': lambda: self.session(OTHER, review_file=plan),
            'plan after its review': lambda: self.session(OTHER, review_file='a.md', plan_file=plan),
            'plan with its full path': lambda: self.session(OTHER, plan_file=str(self.repo / plan)),
            'epic of a session': lambda: self.session(OTHER, epic_file=epic),
            'design': lambda: self.flow(OTHER, kind='complex', design={'path': epic}),
            'epic': lambda: self.flow(OTHER, kind='complex', epic={'path': epic}),
            'accepted design': lambda: self.flow(OTHER, accepted_design={'path': epic})}
        self.flow(MINE)
        for name, write in cases.items():
            with self.subTest(record=name):
                self.flow(OTHER)
                self.story_plan(OTHER, None)
                self.session(OTHER)
                self.assertEqual(self.left(), {})
                write()
                self.assertEqual(self.left(), {(epic if 'plan' not in name else plan): OTHER})
        self.flow(OTHER)
        self.session(OTHER)
        self.story_plan(OTHER, PLAN_REL)  # a model gave the plan the other date form
        self.assertEqual(self.left(), {PLAN_REL: OTHER, 'docs/plans/2026-12-10-cache.md': OTHER})

    def test_the_review_question_records_the_plan_that_the_runner_did_not_name_yet(self):
        theirs, third = 'docs/plans/20261210-theirs.md', 'docs/plans/20261210-third.md'
        self.flow(MINE)
        self.flow(OTHER)
        self.flow('flow-third', plan=str(self.repo / third))
        self.session(OTHER)
        for age, name in ((0, third), (5, theirs)):  # the newest plan is the one of the third flow
            common.write_text_atomic(self.repo / name, PLAN)
            written = common.now() - age
            os.utime(self.repo / name, (written, written))
        [folder] = (self.state / 'sessions').iterdir()
        common.write_json(folder / 'session.json', {
            'flow': OTHER, 'kind': 'plan', 'repo': str(self.repo), 'target': 'add it', 'argv': ['ralphex'],
            'created': common.now() - 60, 'policy': {}})
        sup = supervisor.Supervisor(folder)
        self.addCleanup(sup.log.close)
        self.assertEqual(self.left(), {third: 'flow-third'})
        ask = {'kind': 'question', 'question': patterns.REVIEW_PICK_Q, 'free_text': True,
               'options': [patterns.REVIEW_SAME, patterns.REVIEW_SKIP]}
        sup.handle_prompt(dict(ask))
        self.assertEqual(sup.state['waiting']['review']['plan_file'], theirs)
        self.assertEqual(self.left(), {theirs: OTHER, third: 'flow-third'})
        # the next round keeps the plan, also when somebody writes a newer file
        common.write_text_atomic(self.repo / 'docs/plans/20261210-newer.md', PLAN)
        sup.state['waiting'] = None
        sup.handle_prompt(dict(ask))
        self.assertEqual(sup.state['waiting']['review']['plan_file'], theirs)

    def test_a_backlog_item_keeps_the_readme_too(self):
        self.flow(MINE)
        self.flow(OTHER)
        self.item(OTHER, ITEM, written=False)
        self.assertEqual(self.left(), {})  # its file is gone
        self.item(OTHER, ITEM)
        self.assertEqual(self.left(), {ITEM: OTHER, NAV: OTHER})

    def test_an_own_record_and_the_document_of_the_move_go(self):
        self.flow(MINE)
        self.session(MINE, plan_file=PLAN_REL)
        self.flow(OTHER, plan=str(self.repo / PLAN_REL))
        self.session(OTHER, plan_file='docs/plans/b.md', epic_file='docs/designs/c.md')
        self.assertEqual(self.left(), {'docs/plans/b.md': OTHER, 'docs/designs/c.md': OTHER})
        self.assertEqual(self.left(goes='docs/plans/b.md'), {'docs/designs/c.md': OTHER})
        self.assertEqual(self.left(goes=self.repo / 'docs/designs/c.md'), {'docs/plans/b.md': OTHER})
        self.assertEqual(self.left(flow=None), {})

    def test_a_flow_that_is_over_leaves_its_files_to_the_others(self):
        self.flow(MINE)
        for fields, kept in (({'state': 'stopped'}, True), ({'state': 'paused'}, True),
                             ({'state': 'done'}, False), ({'taken_over': 'flow-3'}, False)):
            with self.subTest(**fields):
                self.flow(OTHER, plan=str(self.repo / PLAN_REL), **fields)
                self.assertEqual(self.left(), {PLAN_REL: OTHER} if kept else {})

    def test_the_records_of_another_checkout_name_no_file_here(self):
        self.flow(MINE)
        self.flow(OTHER, repo=str(self.elsewhere), plan=str(self.elsewhere / PLAN_REL),
                  design={'path': DESIGN})
        self.story_plan(OTHER, PLAN_REL)
        self.session(OTHER, repo=self.elsewhere, plan_file=PLAN_REL)
        common.write_text_atomic(self.repo / ITEM, 'the file of somebody else')
        self.item(OTHER, ITEM, folder=self.elsewhere)
        self.assertEqual(self.left(), {})
        # a session and an item of that flow in this checkout count
        self.session(OTHER, plan_file=PLAN_REL)
        self.item(OTHER, ITEM)
        self.assertEqual(self.left(), {PLAN_REL: OTHER, ITEM: OTHER, NAV: OTHER})

    def test_a_lost_record_comes_back_before_the_read(self):
        self.flow(MINE)
        self.flow(OTHER)
        self.story_plan(OTHER, 'docs/plans/a.md')
        self.session(OTHER, plan_file='docs/plans/b.md')
        self.item(OTHER, ITEM)
        expected = {name: OTHER for name in ('docs/plans/a.md', 'docs/plans/b.md', ITEM, NAV)}
        self.assertEqual(self.left(), expected)
        mirror = {}
        for name in ('conductor.json', 'backlog.json', 'state.json'):
            [path] = self.state.rglob(name)
            mirror[path] = path.read_bytes()
            path.unlink()
        with mock.patch.object(common, 'on_lost', lambda path: path.write_bytes(mirror[path])
                               if path in mirror else None):
            self.assertEqual(self.left(), expected)

    def test_a_record_that_nobody_can_read_stops_nothing(self):
        self.flow(MINE)
        (self.state / 'flows' / OTHER).mkdir(parents=True)
        (self.state / 'flows' / OTHER / 'flow.json').write_text('{', encoding='utf-8')
        self.assertEqual(self.left(), {})

    def test_a_later_run_with_the_same_parameters_gets_its_own_line_in_the_log(self):
        self.flow(MINE)
        moved = {'moved': ['a.py'], 'kept_here': [], 'branch': 'feature/cache'}
        for started in (1, 1, 2):
            journal = mock.Mock(op_id='op-1', record={'started': started})
            runcmd.log_moves(MINE, journal, moved, {})
        notes = common.read_jsonl(common.flow_dir(MINE) / 'decisions.jsonl')
        self.assertEqual([note['op_started'] for note in notes], [1, 2])


class Changes(unittest.TestCase):
    def test_a_file_of_another_flow_is_in_no_list_of_the_move(self):
        now = {'new.py': 'a', 'theirs.md': 'b', 'before.md': 'c', 'their-before.md': 'd', 'same.md': 'e'}
        baseline = {'before.md': '1', 'their-before.md': '2', 'same.md': 'e'}
        leave = {'theirs.md': OTHER, 'their-before.md': OTHER, 'same.md': OTHER, 'clean.md': OTHER}
        with mock.patch.object(worktree, 'dirty_snapshot', return_value=now):
            self.assertEqual(worktree.session_changes('.', baseline, leave), {
                'move': ['new.py'], 'keep': ['before.md'], 'state': now,
                'left': {'theirs.md': OTHER, 'their-before.md': OTHER}})
            self.assertEqual(worktree.session_changes('.', baseline)['left'], {})


class Lines(RecordCase):
    def test_the_removal_gives_back_the_text_before_the_line(self):
        empty, line = backlog.readme_template(), '- [First](first.md) (P1).\n'
        filled = empty.replace('(`worth: later`)\n', f'(`worth: later`)\n\n{line}')
        for name, raw in (('empty', empty), ('filled', filled), ('crlf', filled.replace('\n', '\r\n'))):
            for worth in backlog.WORTH:
                with self.subTest(readme=name, worth=worth):
                    text = backlog.readme_text(raw, worth, 'Mine', 'mine.md', 'P2')
                    self.assertEqual(backlog.without_lines(text, ['mine.md']), raw)

    def test_only_the_line_of_the_item_and_its_text_go(self):
        raw = ('# Backlog\n\nSee [mine](mine.md).\n\n- [A](a.md) (P1).\n- [Mine](mine.md) (P2).\n'
               '  Its reason.\n- [B](b.md) (P3).\n  Like [mine](mine.md).\n'
               '- [C \\[x\\]](c.md) (P3). Needs [mine](mine.md).\n')
        self.assertEqual(backlog.without_lines(raw, ['mine.md']),
                         raw.replace('- [Mine](mine.md) (P2).\n  Its reason.\n', ''))

    def test_an_item_that_is_still_here_keeps_its_line(self):
        self.item(MINE, MY_ITEM)
        self.item(OTHER, ITEM)
        readme = self.repo / NAV
        before = readme.read_text(encoding='utf-8')
        backlog.drop_lines(self.repo, [MY_ITEM])
        self.assertEqual(readme.read_text(encoding='utf-8'), before)
        (self.repo / MY_ITEM).unlink()
        for _ in range(2):  # safe to run again
            backlog.drop_lines(self.repo, [MY_ITEM])
            text = readme.read_text(encoding='utf-8')
            self.assertEqual((Path(MY_ITEM).name in text, Path(ITEM).name in text), (False, True))


class Moves(EpicRepo):
    """Two flows of one checkout: an epic that waits for its start and a SIMPLE flow with a plan."""

    item = RecordCase.item

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        self.epic = flows.start_flow('complex', 'build the digest', str(self.repo))['flow']
        self.simple = flows.start_flow('simple', 'add the cache', str(self.repo))['flow']
        self.write(DESIGN, SMALL)
        self.approve(self.epic)
        self.write(PLAN_REL, PLAN)
        conductrec.update_story(self.simple, 'simple', plan_file=PLAN_REL)
        self.write('notes.md', 'nobody recorded it\n')
        self.mine = dict(zip((self.epic, self.simple), (MY_ITEM, ITEM)))
        for flow, name in self.mine.items():
            self.item(flow, name)

    @contextlib.contextmanager
    def killed(self, point):
        def crash(name):
            if name == point:
                raise Killed(name)
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            yield

    def run_plan(self):
        """`run --new-worktree` of the SIMPLE flow, with no real session."""
        os.chdir(self.repo)
        args = argparse.Namespace(plan=PLAN_REL, flow=self.simple, step=None, worktree_path=None,
                                  max_restarts=None, force=False)
        with mock.patch.object(sessions, 'require_setup'), \
                mock.patch.object(sessions, 'require_tools'), \
                mock.patch.object(sessions, 'launch_reserved', return_value={'session': 's'}), \
                contextlib.redirect_stdout(io.StringIO()):
            runcmd.run_in_new_worktree(args, [])

    def moves(self):
        """The files that move, as the implement question and as `AP place` give them."""
        os.chdir(self.repo)
        story = conductrec.story(conductrec.read(self.simple), 'simple')
        asked = simpledecide.find_place(self.simple, story, flows.load_flow(self.simple))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            runcmd.cmd_place(argparse.Namespace(plan=PLAN_REL, flow=self.simple, branch=None,
                                                summary=None))
        found = [next(o['moves'] for o in place['options'] if o['option'] == 'worktree')
                 for place in (asked, json.loads(out.getvalue()))]
        self.assertEqual(found[0], found[1])
        return found[0]

    def dirty(self):
        return sorted(worktree.dirty_snapshot(self.repo))

    def linked(self, folder):
        """The items that the README of folder links."""
        text = (Path(folder) / NAV).read_text(encoding='utf-8')
        return [name for name in self.mine.values() if f']({Path(name).name})' in text]

    def notes(self, flow):
        return [d for d in common.read_jsonl(common.flow_dir(flow) / 'decisions.jsonl')
                if 'stayed' in d]

    def check(self, flow, folder, document):
        """The commit in folder has the files of flow only. The checkout has the ones of the other
        flow, as they were. The flow log has one line with both."""
        other = next(f for f in self.mine if f != flow)
        stays = sorted([self.mine[other], NAV, {DESIGN, PLAN_REL}.difference([document]).pop()])
        self.assertEqual(self.dirty(), stays)
        self.assertEqual(self.linked(self.repo), [self.mine[other]])
        commit = git(folder, 'show', '--no-show-signature', '--name-only', '--format=', 'HEAD')
        self.assertEqual(sorted(commit.splitlines()),
                         sorted([self.mine[flow], NAV, document, 'notes.md']))
        self.assertEqual(self.linked(folder), [self.mine[flow]])
        [note] = self.notes(flow)
        self.assertEqual((note['moved'], note['stayed'], note['left']),
                         (sorted([self.mine[flow], document, 'notes.md']), stays,
                          dict.fromkeys(stays, other)))
        self.assertIn('notes.md', note['text'])  # nobody recorded it: the log names it
        self.assertIn(f'{stays[0]} ({other})', note['text'])
        [entry] = backlog.load_record(flow)['items'].values()
        self.assertTrue(os.path.samefile(entry['worktree'], folder))

    def test_a_run_in_a_new_worktree_leaves_the_files_of_the_epic(self):
        self.assertEqual(self.moves(), sorted([ITEM, PLAN_REL, 'notes.md']))
        # the plan of the run goes also when only the other flow recorded it
        conductrec.update_story(self.simple, 'simple', plan_file=None)
        with flows.edit_flow(self.epic) as info:
            info['plan'] = str(self.repo / PLAN_REL)
        with self.killed('new-worktree.restore.before'):
            self.run_plan()
        self.assertIn(PLAN_REL, self.dirty())
        with self.killed('new-worktree.reserve.before'):  # the log has its line now
            self.run_plan()
        self.run_plan()
        self.check(self.simple, flows.load_flow(self.simple)['run']['path'], PLAN_REL)

    def test_a_journal_of_an_older_cli_goes_on(self):
        with self.killed('new-worktree.worktree.before'):
            self.run_plan()
        [path] = [path for path in self.state.rglob('new-worktree*.json')
                  if 'left' in common.read_dict(path).get('data', {})]
        record = common.read_dict(path)
        del record['data']['left']
        common.write_json(path, record)
        with self.killed('new-worktree.worktree.before'):  # it comes to the same step again
            self.run_plan()

    def test_design_start_leaves_the_plan_of_the_simple_flow(self):
        with self.killed('design-start.restore.before'):
            designstart.start_epic(self.epic, self.repo / DESIGN)
        self.assertIn(DESIGN, self.dirty())
        out = designstart.start_epic(self.epic, self.repo / DESIGN)
        self.assertEqual((out['resumed'], out['stayed']), (True, sorted([ITEM, NAV, PLAN_REL])))
        self.check(self.epic, out['worktree'], DESIGN)


if __name__ == '__main__':
    unittest.main()

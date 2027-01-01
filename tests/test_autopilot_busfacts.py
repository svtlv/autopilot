"""The facts of the driver on the message bus: the start, the stages and the end of each story, the
live record, the compare of the changed files (also while a session works), and the flows that a command
posts for.

Each test has its own state folder. `Records` reads no Git; the classes with a real repository have
few tests, because each Git command is a process.
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    busfacts, busgit, busoverlap, busstore, cli, common, conductor, conductrec, epicstory,
    flowdone, flowreopen, flows, side, supervisor, worktree)
from autopilot_driver.supervisor import core, decision, progress  # noqa: E402
from test_autopilot_guard import own_sleep  # noqa: E402

FLOW = 'flow-bus'
OTHER = 'flow-other'
CHANNEL = str(Path('/r/.git'))  # the driver stores str(Path), so `\\` on Windows
PR = 'https://github.com/o/r/pull/1'
SHA = 'a' * 40
START_T = 1_798_700_000.0


class Killed(BaseException):
    """The process was killed at a crash point."""


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-facts-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.t = self.tmp / 'repo', START_T
        self.repo.mkdir()
        self.state = self.tmp / 'state'
        for patcher in (
                mock.patch.dict(os.environ, {
                    'AUTOPILOT_STATE_DIR': str(self.state),
                    'AUTOPILOT_CONFIG': str(self.tmp / 'config'),
                    'RALPHEX_CONFIG_DIR': str(self.tmp / 'ralphex')}),
                mock.patch.object(common, 'now', lambda: self.t)):
            patcher.start()
            self.addCleanup(patcher.stop)

    # the records

    def flow(self, kind='complex', steps=None, **fields):
        info = {'flow': FLOW, 'repo': str(self.repo), 'git_dir': CHANNEL, 'kind': kind,
                'state': 'active', 'steps': steps or {}, **fields}
        common.write_json(common.flow_dir(FLOW, create=True) / 'flow.json', info)

    def change(self, **fields):
        with flows.edit_flow(FLOW) as info:
            info.update(fields)

    def step(self, sid, **fields):
        with flows.edit_flow(FLOW) as info:
            info['steps'].setdefault(sid, {}).update(fields)

    def stages(self, sid, *stages, **fields):
        for stage in stages:
            conductrec.update_story(FLOW, sid, stage=stage, **fields)

    def epic(self):
        """An epic with the live story 1 in the stage `plan`, and its start in the log."""
        self.flow(steps={'1': {'state': 'running', 'title': 'Add the store', 'branch': 'story-1',
                               'worktree': str(self.tmp / 'gone')}})
        self.stages('1', 'plan')
        self.sync()

    def simple(self, stage='plan', **fields):
        self.flow(kind='simple', **fields)
        self.stages('simple', stage)

    def task(self, sid='s1', **fields):
        """Write the side task sid into the side record: a running worktree task of the repository
        of the flow, then the fields. `work` replaces keys of its work place."""
        with side.edit(FLOW) as tasks:
            found = tasks.setdefault(sid, {'id': sid, 'state': 'running', 'started': START_T, 'work': {
                'kind': 'worktree', 'path': str(self.repo), 'repo': str(self.repo),
                'branch': f'side/{sid}', 'base_sha': SHA}})
            found['work'].update(fields.pop('work', {}))
            found.update(fields)

    # the bus

    def sync(self):
        """sync, with nothing on stdout; what it said on stderr."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            busfacts.sync(FLOW)
        self.assertEqual(out.getvalue(), '')
        return err.getvalue()

    def facts(self):
        return busstore.read()[0]

    def keys(self):
        """The key of each fact, without the flow."""
        found = [fact['key'] for fact in self.facts()]
        self.assertEqual(len(found), len(set(found)))
        return [key[len(FLOW) + 1:] for key in found]

    def new_keys(self):
        """The keys of the facts that this sync posts, with no word on stderr."""
        before = self.keys()
        self.assertEqual(self.sync(), '')
        return self.keys()[len(before):]

    def live(self):
        return {record['story']: record for record in busstore.live()}

    def overlaps(self):
        """The address of each overlap message in the log."""
        return [message['to'] for message in self.facts() if message['kind'] == busstore.OVERLAP]


class Records(Case):
    """The facts that the records give: Git says nothing."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(busgit, 'read', return_value=None)
        self.git = patcher.start()
        self.addCleanup(patcher.stop)


class Trail(Records):
    def test_the_trail_has_each_new_stage_of_a_story_and_none_of_the_epic(self):
        self.flow()
        self.stages('1', 'plan', 'plan', 'run')
        conductrec.update_story(FLOW, '1', run_session='run-1')
        conductrec.update_story(FLOW, epicstory.EPIC_ID, stage='ended')
        self.assertEqual(conductrec.read(FLOW)['trail'], {'1': ['plan', 'run']})

    def test_one_write_with_a_changed_stage_adds_it(self):
        self.flow()
        self.stages('1', 'plan')
        with conductrec.edit(FLOW) as rec:
            rec['stories']['1']['stage'] = 'run'
            rec['stories']['2'] = {'stage': 'plan'}
        self.assertEqual(conductrec.read(FLOW)['trail'], {'1': ['plan', 'run'], '2': ['plan']})


class EpicStory(Records):
    def test_from_the_start_to_the_merge(self):
        self.flow(steps={'1': {'state': 'queued', 'title': 'Add the store'}})
        self.assertEqual(self.new_keys(), [])
        self.step('1', state='running', worktree=str(self.tmp / 'gone'), branch='story-1')
        self.stages('1', 'plan')
        self.assertEqual(self.new_keys(), ['1/1/start'])
        self.assertEqual(self.live()['1']['stage'], 'plan')
        self.stages('1', 'run')
        self.assertEqual(self.new_keys(), ['1/1/1/run'])
        self.assertEqual(self.live()['1']['stage'], 'run')
        # three stages between two looks: none is lost, and they keep their order
        self.step('1', pr=PR, published_sha=SHA)
        self.stages('1', 'publish', 'ci', 'merge')
        self.assertEqual(self.new_keys(), ['1/1/2/publish', '1/1/3/ci', '1/1/4/merge'])
        self.assertEqual((self.live()['1']['stage'], self.live()['1']['request']), ('merge', PR))
        self.step('1', state='done')
        self.stages('1', 'ended')
        self.assertEqual(self.new_keys(), ['1/1/end'])
        self.assertEqual((self.new_keys(), self.live()), ([], {}))
        start, end = self.facts()[0], self.facts()[-1]
        self.assertEqual(
            (start['channel'], start['author'], start['kind'], start['fact'], start['stage']),
            (CHANNEL, f'{FLOW}/1', 'fact', 'start', 'plan'))
        self.assertIn('Add the store', start['text'])
        self.assertEqual((end['fact'], end['result'], end['branch'], end['request'], end['commit']),
                         ('end', 'merged', 'story-1', PR, SHA))
        self.assertEqual([fact['stage'] for fact in self.facts()],
                         ['plan', 'run', 'publish', 'ci', 'merge', 'merge'])

    def test_a_story_with_a_worktree_and_no_record_starts(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        self.assertEqual(self.new_keys(), ['1/1/start'])
        self.stages('1', 'plan')
        self.assertEqual(self.new_keys(), ['1/1/0/plan'])

    def test_a_story_that_never_started_gives_nothing(self):
        self.flow(steps={'1': {'state': 'queued'},
                         '2': {'state': 'blocked', 'depends_on': ['1'], 'blocked_by': ['1']}})
        self.stages('2', 'ended')  # `conductover.mark_ended`
        self.assertEqual((self.new_keys(), self.live()), ([], {}))
        self.assertFalse(busstore.folder().exists())

    def test_the_virtual_story_of_the_epic_gives_nothing(self):
        self.flow()
        conductrec.update_story(FLOW, epicstory.EPIC_ID, stage='ended')
        self.assertEqual(self.new_keys(), [])

    def test_a_failed_story(self):
        self.epic()
        self.step('1', state='failed')
        self.stages('1', 'ended')
        self.assertEqual(self.new_keys(), ['1/1/end'])
        self.assertEqual(self.facts()[-1]['result'], 'failed')

    def test_a_blocked_story_that_merges_later_gets_a_second_end(self):
        self.epic()
        self.step('1', state='blocked')
        self.stages('1', 'ended')
        self.assertEqual(self.new_keys(), ['1/1/end'])
        self.stages('1', 'merge')  # the last look at the checks of its commit
        self.assertEqual((self.new_keys(), self.live()), ([], {}))
        self.step('1', state='done')
        self.stages('1', 'ended')
        self.assertEqual(self.new_keys(), ['1/1/end/merged'])
        self.assertEqual([fact['result'] for fact in self.facts()], [None, 'blocked', 'merged'])
        self.assertEqual(self.new_keys(), [])

    def test_a_decision_on_a_merge_conflict_keeps_the_story_live(self):
        self.epic()
        self.step('1', state='blocked', conflicts=['a.py'])
        self.assertEqual((self.new_keys(), list(self.live())), ([], ['1']))
        conductrec.update(FLOW, state='done')
        self.assertEqual((self.new_keys(), self.live()), (['1/1/end'], {}))
        self.assertEqual(self.facts()[-1]['result'], 'blocked')

    def test_an_end_and_a_new_start_between_two_looks(self):
        self.epic()
        self.stages('1', 'ended', 'plan', 'run')
        self.assertEqual(self.new_keys(), ['1/1/end', '1/2/start', '1/2/3/run'])
        self.assertEqual((self.new_keys(), self.live()['1']['stage']), ([], 'run'))

    def test_a_stage_after_the_end_of_a_blocked_story_is_no_new_start(self):
        self.epic()
        self.step('1', state='blocked')
        self.stages('1', 'ended')
        self.sync()
        self.stages('1', 'ci')
        self.assertEqual((self.new_keys(), self.live()), ([], {}))

    def test_a_requeued_story_gets_a_second_cycle(self):
        self.epic()
        self.step('1', state='failed')
        self.stages('1', 'ended')
        conductrec.update(FLOW, state='done')
        self.change(state='done')
        self.sync()
        first = self.keys()
        with mock.patch.object(epicstory, 'head_of', return_value=None):
            flowreopen.reopen(FLOW, '1')
        self.step('1', worktree=None)
        self.assertEqual((self.new_keys(), self.live()), ([], {}))  # it waits: no work started
        self.step('1', state='running')
        self.stages('1', 'plan', 'run')
        self.assertEqual(self.new_keys(), ['1/2/start', '1/2/3/run'])
        self.assertEqual(self.live()['1']['stage'], 'run')
        self.step('1', state='done')
        self.stages('1', 'ended')
        self.assertEqual(self.new_keys(), ['1/2/end'])
        self.assertFalse(set(first) & set(self.keys()[len(first):]))


class Results(unittest.TestCase):
    """`result_of` for the states of the flow, of the conductor record and of the step."""

    def test_a_story_of_an_epic(self):
        for state, conductor, stage, step, result in (
                ('active', 'running', 'run', 'running', None),
                ('paused', 'waiting', 'run', 'running', None),
                ('active', 'running', 'ended', 'running', 'ended'),
                ('active', 'done', 'run', 'running', 'ended'),  # `flowdone.reopen`
                ('done', 'running', 'run', 'running', 'ended'),
                ('active', 'stopped', 'run', 'running', 'stopped'),
                ('stopped', 'running', 'run', 'running', 'stopped'),
                ('active', None, 'run', 'blocked', 'blocked'),
                ('stopped', 'stopped', 'ended', 'done', 'merged'),
                ('stopped', 'stopped', 'ended', 'failed', 'failed')):
            with self.subTest(state=state, conductor=conductor, stage=stage, step=step):
                info = {'kind': 'complex', 'state': state, 'steps': {'1': {
                    'state': step, 'conflicts': ['a.py'] if conductor is None else None}}}
                record = conductor and {'state': conductor, 'stories': {'1': {'stage': stage}}}
                self.assertEqual(busfacts.result_of(info, record, '1'), result)

    def test_a_simple_flow(self):
        for state, conductor, end, result in (
                ('active', 'running', None, None), ('pausing', 'running', None, None),
                ('done', 'running', 'complete', 'done'), ('active', 'done', None, 'done'),
                ('done', 'done', 'incomplete', 'incomplete'),
                ('active', 'stopped', None, 'stopped'), ('stopped', 'running', None, 'stopped')):
            with self.subTest(state=state, conductor=conductor, end=end):
                info = {'kind': 'simple', 'state': state, 'result': end}
                self.assertEqual(
                    busfacts.result_of(info, {'state': conductor, 'stories': {}}, 'simple'), result)


class StopAndPause(Records):
    def setUp(self):
        super().setUp()
        self.epic()

    def test_a_stop_ends_the_story_and_a_resume_starts_it_again(self):
        self.change(state='stopping', stop={'after_task': True})
        self.assertEqual((self.new_keys(), list(self.live())), ([], ['1']))  # its task goes on
        self.change(state='stopping', stop={'after_task': False})
        self.assertEqual((self.new_keys(), self.live()), (['1/1/end'], {}))
        self.assertEqual(self.facts()[-1]['result'], 'stopped')
        self.change(state='stopped')
        self.assertEqual(self.new_keys(), [])
        self.change(state='active')  # a resume: the story keeps its stage
        self.assertEqual((self.new_keys(), list(self.live())), (['1/2/start'], ['1']))

    def test_a_pause_keeps_the_story_live(self):
        for state in ('pausing', 'paused', 'active'):
            self.change(state=state)
            self.assertEqual((self.new_keys(), list(self.live())), ([], ['1']), state)

    def test_a_takeover_of_a_paused_flow_ends_the_story(self):
        self.change(state='paused')
        self.assertEqual(self.new_keys(), [])
        self.change(taken_over='flow-new')  # `rebuild.mark_taken`: the state stays `paused`
        self.assertEqual((self.new_keys(), self.live()), (['1/1/end'], {}))
        self.assertEqual(self.facts()[-1]['result'], 'stopped')
        self.assertEqual(busfacts.ending(FLOW, '1')['result'], 'stopped')
        self.assertEqual(self.new_keys(), [])


class LostReads(Records):
    """A story whose Git reads gave the values one time, and give them no more."""

    def setUp(self):
        super().setUp()
        self.answers = {'diff': 'done.py\0', 'ls-files': 'new.py\0', 'rev-parse': SHA,
                        'symbolic-ref': 'story-1'}
        self.git.side_effect = lambda _folder, name, *_, **_env: self.answers.get(name)
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.repo), 'base': 'main'}})
        self.stages('1', 'plan')
        self.sync()

    def test_the_live_record_keeps_its_values(self):
        def values():
            return {name: self.live()['1'][name] for name in ('branch', 'commit', 'files')}
        first, good = values(), self.answers
        self.assertEqual(first, {'branch': 'story-1', 'commit': SHA,
                                 'files': {'done.py': START_T, 'new.py': START_T}})
        for stage, lost in (('run', ['diff']), ('ran', ['ls-files']), ('ci', list(good))):
            with self.subTest(lost):
                self.answers = {name: out for name, out in good.items() if name not in lost}
                self.stages('1', stage)
                self.sync()
                self.assertEqual((self.live()['1']['stage'], values()), (stage, first))

    def assert_end(self):
        self.step('1', state='done')
        self.sync()
        end = self.facts()[-1]
        self.assertEqual((end['result'], end['branch'], end['commit'], end['files']),
                         ('merged', 'story-1', SHA, ['done.py', 'new.py']))

    def test_the_end_fact_keeps_them_after_the_clean_up(self):
        self.step('1', worktree=str(self.tmp / 'gone'))
        self.answers = {}
        self.assert_end()

    def test_the_end_fact_keeps_the_files_that_the_folder_shows_no_more(self):
        self.answers = {'diff': '', 'ls-files': ''}
        self.assert_end()


class TwoStories(Records):
    """The story 1 of this flow, and one of another flow. Git gives the names in `files`."""

    def setUp(self):
        super().setUp()
        self.files = {'diff': 'docs/plans/p.md\0a.py\0', 'ls-files': ''}
        self.git.side_effect = lambda _folder, name, *_, **_env: self.files.get(name)
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.repo), 'base': 'main'}})
        self.place = self.tmp / 'other'
        self.place.mkdir()

    def other(self, name='a.py', channel=CHANNEL, place=None, **fields):
        """The records of the other flow, and the live record of its story 2 with one file."""
        busstore.write_live({'flow': OTHER, 'story': '2', 'channel': channel, 'started': START_T - 9,
                             'files': {name: START_T - 5}})
        common.write_json(common.flow_dir(OTHER, create=True) / 'flow.json', {
            'flow': OTHER, 'repo': str(self.repo), 'git_dir': channel, 'kind': 'complex',
            'state': 'active', **fields,
            'steps': {'2': {'state': 'running', 'worktree': str(place or self.place)}}})


class Overlap(TwoStories):
    """The compare after a read of the files at a stage change."""

    def told(self):
        """The addresses that get an overlap message at the next stage change."""
        before, story = len(self.overlaps()), conductrec.story(conductrec.read(FLOW), '1')
        self.stages('1', 'plan' if story['stage'] == 'run' else 'run')
        self.assertEqual(self.sync(), '')
        return self.overlaps()[before:]

    def test_only_a_live_story_of_the_repository_in_another_folder_counts(self):
        for other in ({'state': 'stopped'}, {'state': 'done'}, {'taken_over': 'flow-new'},
                      {'channel': '/q/.git'}, {'place': self.repo}, {'name': 'docs/plans/p.md'}):
            with self.subTest(other):
                self.other(**other)
                self.assertEqual(self.told(), [])
        shutil.rmtree(common.flow_dir(OTHER))
        self.assertEqual(self.told(), [])  # a record with no flow in this state folder
        self.other()
        self.assertEqual(self.told(), [f'{FLOW}/1', f'{OTHER}/2'])
        message = self.facts()[-1]
        self.assertEqual((message['author'], message['channel'], message['files']),
                         ('driver', CHANNEL, ['a.py']))
        self.assertIn(f'{OTHER}/2 was first', message['text'])
        self.assertEqual(self.told(), [])

    def test_the_plans_folder_of_the_runner_config_does_not_count(self):
        (self.repo / '.ralphex').mkdir()
        (self.repo / '.ralphex' / 'config').write_text('plans_dir = my/plans\n', encoding='utf-8')
        self.files['diff'] = 'my/plans/p.md\0'
        self.other(name='my/plans/p.md')
        self.assertEqual(self.told(), [])

    def test_the_config_copies_of_the_driver_are_no_work_of_a_story(self):
        place, configs = self.tmp / 'story', ['.ralphex/config', '.ralphex/scripts/codex.sh']
        for folder in (self.repo, place):
            (folder / '.ralphex' / 'scripts').mkdir(parents=True)
            for name in configs:
                (folder / name).write_text('# text\n', encoding='utf-8')
        self.step('1', worktree=str(place))
        self.other(name=configs[0])
        names = ''.join(f'{name}\0' for name in configs)
        for files in ({'diff': '', 'ls-files': names},  # the copies of `design worktree`
                      {'diff': names, 'ls-files': ''}):  # a commit has them: a SIMPLE run worktree
            with self.subTest(files):
                self.files = files
                self.assertEqual((self.told(), self.live()['1']['files']), ([], {}))
        (place / configs[0]).write_text('# a change of the story\n', encoding='utf-8')
        self.assertEqual(self.told(), [f'{FLOW}/1', f'{OTHER}/2'])
        self.assertEqual(list(self.live()['1']['files']), configs[:1])

    def test_a_failed_git_read_compares_nothing(self):
        self.assertEqual(self.told(), [])  # the live record has the file now
        self.other()
        good, self.files = self.files, {}
        self.assertEqual(self.told(), [])
        self.assertIn('a.py', self.live()['1']['files'])
        self.files = good
        self.assertEqual(self.told(), [f'{FLOW}/1', f'{OTHER}/2'])

    def test_a_story_that_ends_compares_nothing(self):
        self.assertEqual(self.told(), [])
        self.other()
        self.step('1', state='done')
        self.assertEqual((self.told(), list(self.live())), ([], ['2']))

    def test_a_fault_of_the_compare_raises_nothing_and_loses_no_fact(self):
        self.other()
        self.stages('1', 'plan')

        def tell(*_):
            with common.file_lock(common.flow_dir(FLOW) / busfacts.LOCK, wait=0):  # it is free
                raise common.LockTimeout('busy')

        with mock.patch.object(busoverlap, 'tell', tell):
            self.assertIn('LockTimeout: busy', self.sync())
        self.assertEqual((self.keys(), list(self.live())), (['1/1/start'], ['1', '2']))
        self.t += 60
        self.assertEqual(self.told(), [f'{FLOW}/1', f'{OTHER}/2'])


class WorkingSession(TwoStories):
    """The check of the supervisor while a session of the story 1 works."""

    def setUp(self):
        super().setUp()
        self.files = {'diff': '', 'ls-files': ''}
        for patcher in (mock.patch.object(progress, 'now', lambda: self.t),
                        mock.patch.object(common, 'run_quiet', return_value=(1, ''))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.stages('1', 'run')
        self.assertEqual(self.sync(), '')
        self.other()

    def session(self, **meta):
        """The supervisor of a session of this flow. Its process ends at the second look."""
        folder = self.state / 'sessions' / 'work-1'
        common.make_dirs(folder / 'inbox')
        common.write_json(folder / 'session.json', {
            'kind': 'run', 'target': 'p.md', 'repo': str(self.repo), 'flow': FLOW, **meta})
        sup = supervisor.Supervisor(folder)
        self.addCleanup(sup.log.close)
        looks = iter([None])
        sup.proc = mock.Mock(pid=os.getpid(), returncode=0)
        sup.proc.poll.side_effect = lambda: next(looks, 0)
        return sup

    def assert_told(self, addresses):
        self.assertEqual(self.overlaps(), addresses)
        self.assertEqual(self.keys()[0], '1/1/start')
        self.assertEqual(len(self.facts()), 1 + len(addresses))  # no stage change

    def test_a_file_that_appears_gives_the_message_with_no_stage_change(self):
        sup = self.session(step='1')
        sup.track_progress()
        self.assert_told([])
        self.files['diff'] = 'a.py\0'
        self.t += progress.OVERLAP_S - 1
        sup.track_progress()  # too early: no read
        self.assertEqual(self.live()['1']['files'], {})
        self.t += 1
        sup.track_progress()
        self.assertEqual(self.live()['1']['files'], {'a.py': self.t})
        self.assert_told([f'{FLOW}/1', f'{OTHER}/2'])
        self.t += progress.OVERLAP_S
        sup.track_progress()
        self.assertEqual(self.live()['1']['t'], self.t)
        self.assertEqual(self.live()['1']['files'], {'a.py': self.t - progress.OVERLAP_S})
        self.assert_told([f'{FLOW}/1', f'{OTHER}/2'])

    def test_the_end_of_an_attempt_reads_the_last_files_one_time(self):
        sup = self.session(step='1')
        sup.check_overlap()
        self.files['diff'] = 'a.py\0'
        with mock.patch.object(sup, 'spawn'), own_sleep(core, lambda _seconds: None), \
                mock.patch.object(busfacts, 'refresh', side_effect=busfacts.refresh) as refresh:
            self.assertEqual(sup.attempt(), 0)
        refresh.assert_called_once_with(FLOW, '1')
        self.assert_told([f'{FLOW}/1', f'{OTHER}/2'])

    def test_a_fix_model_of_an_epic_story(self):
        sup = self.session(kind='decide', story='1', decision=f'{FLOW}.d1')  # no `step`
        self.files['diff'] = 'a.py\0'

        def sleep(_seconds):  # the model runs: the message is there, and the model goes on
            self.assert_told([f'{FLOW}/1', f'{OTHER}/2'])
            self.files['ls-files'] = 'last.py\0'
        with mock.patch.object(sup, 'start_decision', return_value=True), own_sleep(decision, sleep):
            sup.run()
        self.assertEqual(sup.state['status'], 'done')
        self.assertEqual(list(self.live()['1']['files']), ['a.py', 'last.py'])

    def test_the_story_of_a_session(self):
        sup = self.session()
        epic, simple = {'kind': 'complex'}, {'kind': 'simple'}
        for info, meta, story in (
                (epic, {'kind': 'run', 'step': '1'}, '1'), (epic, {'kind': 'design'}, None),
                (epic, {'kind': 'decide', 'story': '1'}, '1'), (epic, {'kind': 'decide'}, None),
                (epic, {'kind': 'decide', 'story': None, 'budget_story': '1'}, '1'),
                (simple, {'kind': 'plan'}, 'simple'), (simple, {'kind': 'report'}, None),
                (epic, {'kind': 'decide', 'story': '1', 'flow': None}, None)):
            with self.subTest(info=info, meta=meta), mock.patch.object(busfacts, 'refresh') as refresh:
                self.change(**info)
                sup.meta = {'flow': FLOW, **meta}
                sup.check_overlap(force=True)
                self.assertEqual(refresh.call_args_list, [mock.call(FLOW, story)] if story else [])

    def refresh(self, sid='1'):
        """refresh of a story of this flow; what it said on stderr."""
        with contextlib.redirect_stderr(io.StringIO()) as err:
            busfacts.refresh(FLOW, sid)
        return err.getvalue()

    def test_a_story_that_is_not_live_gets_no_live_record(self):
        self.files['diff'] = 'a.py\0'
        self.step('3', state='queued')
        for sid in ('3', epicstory.EPIC_ID, 'unknown'):
            self.assertEqual(self.refresh(sid), '')
        self.assertEqual(self.live()['1']['files'], {})  # only the files of its own story
        self.step('1', state='failed')
        self.assertEqual((self.refresh(), list(self.live())), ('', ['2']))
        self.assertEqual((self.keys(), self.overlaps()), (['1/1/start', '1/1/end'], []))

    def test_a_story_that_ends_before_the_write_stays_ended(self):
        real = common.file_lock

        def lock(path, **options):
            """Another process ends the story just before `refresh` gets the lock of the facts."""
            if Path(path).name == busfacts.LOCK:
                with mock.patch.object(common, 'file_lock', real):
                    self.step('1', state='failed')
                    self.sync()
            return real(path, **options)

        with mock.patch.object(common, 'file_lock', lock):
            self.assertEqual(self.refresh(), '')
        self.assertEqual((self.keys(), list(self.live())), (['1/1/start', '1/1/end'], ['2']))

    def test_a_fault_of_the_bus_raises_nothing_and_waits(self):
        with mock.patch.object(busstore, 'write_live', side_effect=OSError('no space')) as write:
            self.assertIn('no space', self.refresh())
            self.assertEqual((self.refresh(), write.call_count), ('', 1))
        self.t += 60
        with mock.patch.object(busstore, 'LOCK_WAIT_S', 0.1), \
                common.file_lock(common.flow_dir(FLOW) / busfacts.LOCK):
            self.assertEqual((self.refresh(), self.live()['1']['t']), ('', START_T))
        self.assertEqual((self.refresh(), self.live()['1']['t']), ('', self.t))

    def test_a_hidden_file_keeps_its_first_time(self):
        self.files['diff'] = 'api_key=sk-0123456789abcdef.txt\0'
        for _ in range(2):
            self.assertEqual(self.refresh(), '')
            self.assertEqual(self.live()['1']['files'], {'[hidden]': START_T})
            self.t += 60


class SimpleFlow(Records):
    def test_from_the_start_to_the_end(self):
        self.simple()
        self.stages('simple', 'run', 'publish')
        self.assertEqual(self.new_keys(),
                         ['simple/1/start', 'simple/1/1/run', 'simple/1/2/publish'])
        self.change(state='done', result='complete', publish={'pr': PR, 'proof': {'head': SHA}})
        self.assertEqual((self.new_keys(), self.live()), (['simple/1/end'], {}))
        end = self.facts()[-1]
        self.assertEqual((end['result'], end['request'], end['commit']), ('done', PR, SHA))

    def test_an_incomplete_flow(self):
        self.simple()
        self.change(state='done', result='incomplete')
        self.sync()
        self.assertEqual(self.facts()[-1]['result'], 'incomplete')

    def test_a_new_question_in_an_ended_flow_is_no_new_start(self):
        self.simple()
        conductrec.update(FLOW, state='done')
        self.change(state='done', result='complete')
        self.sync()
        flowdone.reopen(FLOW)
        self.assertEqual(flows.load_flow(FLOW)['state'], 'active')
        self.assertEqual((self.new_keys(), self.live()), ([], {}))
        self.assertEqual(len(self.facts()), 2)

    def test_a_new_run_of_an_ended_flow_gets_a_second_cycle(self):
        self.simple('run')
        conductrec.update(FLOW, state='done')
        self.change(state='done', result='complete')
        self.sync()
        first = self.keys()

        def crash(name):
            if name == 'reopen.record':
                raise Killed
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            flowreopen.reopen(FLOW, run='run-2')
        flowreopen.reopen(FLOW, run='run-2')  # after the kill, the same call again
        self.assertEqual(conductrec.read(FLOW)['trail'], {'simple': ['run'] * 3})
        self.assertEqual(self.new_keys(), ['simple/2/start'])
        self.assertEqual(self.live()['simple']['stage'], 'run')
        self.stages('simple', 'publish')
        self.change(state='done', result='complete')
        self.assertEqual(self.new_keys(), ['simple/2/3/publish', 'simple/2/end'])
        self.assertFalse(set(first) & set(self.keys()[len(first):]))


class SideTasks(TwoStories):
    """A side task is the story `s<N>` of its flow. The story 1 of the flow is live too."""

    def setUp(self):
        super().setUp()
        self.stages('1', 'plan')
        self.sync()

    def test_the_start_and_the_end_one_time_each(self):
        self.task(state='starting')
        self.assertEqual((self.new_keys(), list(self.live())), ([], ['1']))
        self.task(state='running')
        self.assertEqual(self.new_keys(), ['s1/1/start'])
        record = self.live()['s1']
        self.assertEqual(
            (record['stage'], record['channel'], record['branch'], list(record['files'])),
            ('working', CHANNEL, 'side/s1', ['docs/plans/p.md', 'a.py']))
        self.task(state='ended')  # its work is open until `side done`
        self.assertEqual((self.new_keys(), 's1' in self.live()), ([], True))
        self.task(state='done')
        self.assertEqual((self.new_keys(), 's1' in self.live()), (['s1/1/end'], False))
        self.assertEqual(self.new_keys(), [])
        start, end = [fact for fact in self.facts() if fact.get('story') == 's1']
        self.assertEqual(
            (start['author'], start['text'], start['stage'], end['text'], end['result']),
            (f'{FLOW}/s1', 'the side task starts', 'working', 'the side task ended: done', 'done'))

    def test_a_flow_stop_ends_a_running_task(self):
        self.task()
        self.sync()
        self.change(state='stopping', stop={'after_task': False})
        self.assertEqual(side.mark_stopped(FLOW), ['s1'])
        self.change(state='stopped')
        self.assertEqual((self.new_keys(), self.live()), (['1/1/end', 's1/1/end'], {}))
        self.assertEqual(self.facts()[-1]['result'], 'stopped')
        self.assertEqual(self.new_keys(), [])

    def test_a_task_that_stops_before_it_started_gives_nothing(self):
        self.task(state='starting')
        self.task(state='stopped')
        self.assertEqual((self.new_keys(), list(self.live())), ([], ['1']))

    def test_an_ended_task_of_a_flow_with_no_more_work_ends_and_compares_nothing(self):
        self.task(state='ended', work={'path': str(self.place)})
        self.sync()
        for state in ('stopped', 'done'):
            with self.subTest(state):
                self.change(state=state)
                self.sync()
                self.assertNotIn('s1', self.live())
                end = [fact for fact in self.facts() if fact.get('story') == 's1'][-1]
                self.assertEqual((end['fact'], end['result']), ('end', state))
                self.assertIsNone(busfacts._at_work({'flow': FLOW, 'story': 's1'}))
                self.change(state='active')  # a resume: the task is live again
                self.sync()
                self.assertIn('s1', self.live())

    def test_a_task_and_a_story_with_one_file_get_one_overlap_message_each(self):
        self.task(work={'path': str(self.place)})
        self.sync()
        self.assertEqual(sorted(self.overlaps()), [f'{FLOW}/1', f'{FLOW}/s1'])
        self.stages('1', 'run')
        self.sync()
        self.assertEqual(len(self.overlaps()), 2)

    def test_a_task_with_no_worktree_has_no_file(self):
        self.task('s1', work={'kind': 'dir', 'path': str(self.place), 'repo': None, 'branch': None,
                              'base_sha': None})
        self.task('s2', work={'kind': 'none', 'path': None, 'repo': None, 'branch': None,
                              'base_sha': None})
        self.sync()
        for sid in ('s1', 's2'):
            record = self.live()[sid]
            self.assertEqual(
                (record['files'], record['branch'], record['commit'], record['channel']),
                ({}, None, None, CHANNEL), sid)
        self.assertEqual(self.overlaps(), [])

    def test_a_task_of_another_repository_has_its_own_channel(self):
        other = self.tmp / 'lib'
        other.mkdir()
        self.task(work={'path': str(self.place), 'repo': str(other)})
        with mock.patch.object(common, 'git_common_dir', return_value=other / '.git'):
            self.sync()
        self.assertEqual((self.live()['s1']['channel'], self.live()['1']['channel']),
                         (str(other / '.git'), CHANNEL))
        self.assertEqual(self.overlaps(), [])
        # a repository that is gone keeps the channel of the record
        self.task(state='done')
        with mock.patch.object(common, 'git_common_dir', return_value=None):
            self.assertEqual(busfacts.side_place(FLOW, 's1'), (str(other), str(other / '.git')))
            self.sync()
        self.assertEqual(self.facts()[-1]['channel'], str(other / '.git'))

    def test_a_task_of_a_gone_repository_never_gets_the_channel_of_the_flow(self):
        self.flow()
        lib = str(self.tmp / 'lib')
        self.task(state='done', work={'repo': lib, 'channel': f'{lib}/.git'})
        self.task('s2', state='done', work={'repo': lib})  # a record with no channel
        info = flows.load_flow(FLOW)
        with mock.patch.object(common, 'git_common_dir', return_value=None):
            found = [busfacts.target_channel(info, part) for part in ('s1', 's2', '1')]
        self.assertEqual(found, [f'{lib}/.git', '', CHANNEL])

    def test_the_config_copy_and_the_plans_folder_of_another_repository(self):
        lib, places = self.tmp / 'lib', (self.tmp / 'lib-s1', self.tmp / 'lib-s2')
        for folder in (lib, self.repo, *places):
            (folder / '.ralphex').mkdir(parents=True)
        for folder in (lib, *places):
            (folder / '.ralphex/config').write_text('plans_dir = their/plans\n', encoding='utf-8')
        (self.repo / '.ralphex/config').write_text('# the flow repository\n', encoding='utf-8')
        # a commit has the copy of the config, as in a worktree that a run made
        self.files['diff'] = 'their/plans/p.md\0.ralphex/config\0'
        for sid, place in zip(('s1', 's2'), places):
            self.task(sid, work={'path': str(place), 'repo': str(lib)})
        with mock.patch.object(common, 'git_common_dir', return_value=lib / '.git'):
            self.sync()
        for sid in ('s1', 's2'):  # the copy of the config of its own repository is no work
            self.assertEqual(list(self.live()[sid]['files']), ['their/plans/p.md'], sid)
        self.assertEqual(self.overlaps(), [])  # a plan file of that repository

    def test_the_work_of_a_task_is_its_folder_its_base_and_its_repository(self):
        lib = self.tmp / 'lib'
        lib.mkdir()
        self.files['rev-parse'] = SHA
        self.task(work={'path': str(self.place), 'repo': str(lib), 'base_sha': 'b' * 40})
        with mock.patch.object(common, 'git_common_dir', return_value=lib / '.git'), \
                mock.patch.object(busgit, 'own_files', return_value=['done.py']) as own:
            self.sync()
            self.task(state='done')
            self.sync()
        self.assertIn(mock.call(str(self.place), 'merge-base', 'HEAD', 'b' * 40),
                      self.git.call_args_list)
        own.assert_called_with(str(lib), ['b' * 40], SHA)
        end = self.facts()[-1]
        self.assertEqual((end['branch'], end['commit'], end['request']), ('side/s1', SHA, None))
        self.assertEqual(end['files'], ['done.py', 'docs/plans/p.md', 'a.py'])

    def test_the_baseline_of_a_simple_flow_does_not_apply(self):
        before = worktree.file_state(self.repo / 'a.py')
        self.simple(baseline={'a.py': before}, base_branch='main')
        self.task()
        self.sync()
        self.assertIn('a.py', self.live()['s1']['files'])
        self.assertNotIn('a.py', self.live()['simple']['files'])

    def test_the_configs_of_a_side_worktree_and_of_its_repository(self):
        lib, place = self.tmp / 'lib', self.tmp / 'lib-side-s1'
        self.task(work={'path': str(place), 'repo': str(lib)})
        paths = busfacts.config_files(FLOW, flows.load_flow(FLOW))
        for folder in (lib, place):
            self.assertIn(folder / '.ralphex/config', paths)


class Faults(Records):
    def killed(self, nth):
        """A sync that is killed after its nth post, also after one that the log refused."""
        count = 0

        def crash(name):
            nonlocal count
            count += name == 'bus.posted'
            if count == nth:
                raise Killed
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            self.sync()

    def test_a_kill_after_each_post_posts_nothing_again(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        self.stages('1', 'plan', 'run')
        self.killed(1)
        self.assertEqual(self.keys(), ['1/1/start'])
        self.killed(1)  # the same fact again: the log refuses it
        self.assertEqual(self.keys(), ['1/1/start'])
        self.killed(2)
        self.assertEqual(self.keys(), ['1/1/start', '1/1/1/run'])
        self.step('1', state='done')
        self.stages('1', 'ended')
        self.killed(2)
        self.assertEqual(list(self.live()), ['1'])  # the kill came before its removal
        self.assertEqual((self.new_keys(), self.live()), ([], {}))
        self.assertEqual(self.keys(), ['1/1/start', '1/1/1/run', '1/1/end'])

    def test_a_bus_fault_gives_one_line_and_waits(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        self.stages('1', 'plan')
        with mock.patch.object(busstore, 'post', side_effect=OSError('no space')) as post:
            self.assertEqual(self.sync().count('\n'), 1)
            self.t += 59
            self.assertEqual((self.sync(), post.call_count), ('', 1))
            self.t += 1
            self.assertEqual((self.sync(), post.call_count), ('', 2))  # the same problem
            self.t += 60
            post.side_effect = OSError('no right')
            self.assertIn('no right', self.sync())
        self.t += 60
        self.assertEqual(self.new_keys(), ['1/1/start'])
        self.assertNotIn('fault', common.read_dict(common.flow_dir(FLOW) / 'bus.json'))

    def test_a_bus_folder_that_cannot_be_made_raises_nothing(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        (self.state / 'bus').write_text('a file', encoding='utf-8')
        self.assertIn('message bus', self.sync())

    def test_each_kind_of_error_stays_in_the_bus(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        for exc in (ValueError('bad value'), SystemExit(3)):
            with self.subTest(exc), mock.patch.object(busfacts, '_due', side_effect=exc):
                self.assertIn(type(exc).__name__, self.sync())
            self.t += 60
        with mock.patch.object(busfacts, '_session', side_effect=OSError('no right')):
            busfacts.after(argparse.Namespace(cmd='stop', session='run-1'))

    def test_the_marks_that_another_process_wrote_before_the_lock_count(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        real, post = common.file_lock, busstore.post

        def lock(path, **options):
            if Path(path).name == busfacts.LOCK:
                with mock.patch.object(common, 'file_lock', real):
                    busfacts.sync(FLOW)
            return real(path, **options)

        with mock.patch.object(common, 'file_lock', lock), \
                mock.patch.object(busstore, 'post', side_effect=post) as posts:
            self.assertEqual(self.new_keys(), ['1/1/start'])
        self.assertEqual(posts.call_count, 1)

    def test_another_process_that_posts_is_no_problem(self):
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.tmp / 'gone')}})
        with mock.patch.object(busstore, 'LOCK_WAIT_S', 0.1), \
                common.file_lock(common.flow_dir(FLOW) / busfacts.LOCK):
            self.assertEqual((self.new_keys(), self.live()), ([], {}))
        self.assertEqual(self.new_keys(), ['1/1/start'])

    def test_a_side_task_that_ends_while_the_post_of_its_start_waits_gets_both_facts(self):
        self.flow()
        self.task(ran=START_T)
        with mock.patch.object(busstore, 'post', side_effect=OSError('no space')):
            self.sync()
        self.task(state='done')
        self.task('s2', state='done')  # a record of an older CLI has no `ran`: it is no news
        self.assertEqual(self.new_keys(), [])
        self.t += 60
        self.assertEqual(self.new_keys(), ['s1/1/start', 's1/1/end'])
        self.assertEqual((self.new_keys(), self.live()), ([], {}))

    def test_an_unknown_flow_makes_no_folder(self):
        self.assertEqual((self.sync(), self.state.exists()), ('', False))
        busfacts.refresh(FLOW, '1')
        self.assertFalse(self.state.exists())


def git(folder, *argv):
    return subprocess.run(
        ['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'gc.auto=0', *argv],
        cwd=folder, check=True, capture_output=True, text=True, encoding='utf-8').stdout.strip()


class Work(Case):
    """The files, the branch and the commit, from a real repository: each test gets a copy of one with
    a first commit."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.first = Path(tempfile.mkdtemp(prefix='ap-facts-')).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.first, True)
        git(cls.first, 'init', '-q', '-b', 'main')
        (cls.first / 'base.py').write_text('text\n', encoding='utf-8')
        git(cls.first, 'add', '--', 'base.py')
        git(cls.first, 'commit', '-qm', 'work')
        cls.base = git(cls.first, 'rev-parse', 'HEAD')

    def setUp(self):
        super().setUp()
        shutil.copytree(self.first, self.repo, dirs_exist_ok=True)

    def write(self, *names):
        for name in names:
            (self.repo / name).write_text('text\n', encoding='utf-8')

    def commit(self, *names):
        self.write(*names)
        git(self.repo, 'add', '--', *names)
        git(self.repo, 'commit', '-qm', 'work')

    def files(self, sid):
        return self.live()[sid]['files']

    def test_the_files_of_an_epic_story(self):
        git(self.repo, 'switch', '-qc', 'story-1')
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.repo), 'branch': 'story-1',
                               'base': 'main', 'forked_from': self.base}})
        self.commit('done.py')
        self.write('größe.py')
        (self.repo / '.ralphex' / 'progress').mkdir(parents=True)
        self.write('.ralphex/progress/run.txt')  # a file of the runner
        self.stages('1', 'plan')
        self.sync()
        self.assertEqual(self.files('1'), {'done.py': START_T, 'größe.py': START_T})
        self.assertEqual(self.live()['1']['commit'], git(self.repo, 'rev-parse', 'HEAD'))
        # a file keeps its first time, and a file that is no change now goes
        (self.repo / 'größe.py').unlink()
        self.write('later.py')
        self.t += 100
        self.stages('1', 'run')
        self.sync()
        self.assertEqual(self.files('1'), {'done.py': START_T, 'later.py': START_T + 100})
        self.assertEqual(self.live()['1']['started'], START_T)
        # the base moved into the branch: its files are no work of the story, also in an open merge
        git(self.repo, 'switch', '-q', 'main')
        self.commit('other.py')
        git(self.repo, 'switch', '-q', 'story-1')
        git(self.repo, 'merge', '-q', '--no-commit', '--no-ff', 'main')
        self.assertIsNone(busgit.changed(self.repo, ['main']))  # a failed read: `LostReads`
        git(self.repo, 'commit', '-q', '--no-edit')
        self.commit('naïve.py')
        head = git(self.repo, 'rev-parse', 'HEAD')
        # the merge into the base, then the clean-up: no worktree and no branch
        git(self.repo, 'switch', '-q', 'main')
        git(self.repo, 'merge', '-q', '--no-ff', '--no-edit', 'story-1')
        git(self.repo, 'branch', '-qD', 'story-1')
        self.step('1', state='done', worktree=None, published_sha=head)
        self.stages('1', 'ended')
        self.sync()
        end = self.facts()[-1]
        self.assertEqual((end['result'], end['branch'], end['commit'], end['more']),
                         ('merged', 'story-1', head, 0))
        self.assertEqual(sorted(end['files']), ['done.py', 'later.py', 'naïve.py'])

    def test_the_live_board_after_each_stage_change(self):
        git(self.repo, 'switch', '-qc', 'story-1')
        self.flow(steps={'1': {'state': 'running', 'worktree': str(self.repo), 'branch': 'story-1',
                               'base': 'main', 'forked_from': self.base}})
        names = []
        for stage in ('plan', 'run', 'ran', 'ci', 'merge'):  # each stage of an epic story
            names.append(f'{stage}.py')
            self.write(names[-1])
            self.stages('1', stage)
            self.sync()
            record = self.live()['1']
            self.assertEqual((record['stage'], record['branch'], sorted(record['files'])),
                             (stage, 'story-1', sorted(names)))

    def test_two_stories_with_one_common_file_get_one_overlap_message_each(self):
        places = {sid: self.tmp / f'story-{sid}' for sid in '12'}
        for sid, place in places.items():
            git(self.repo, 'worktree', 'add', '-q', '-b', f'story-{sid}', str(place))
            (place / f'own-{sid}.py').write_text('text\n', encoding='utf-8')
        self.flow(steps={sid: {'state': 'running', 'worktree': str(place), 'base': 'main',
                               'branch': f'story-{sid}'} for sid, place in places.items()})

        def told(sid, stage):
            """The addresses that get a message after a change of the common file and a new stage."""
            before = len(self.overlaps())
            (places[sid] / 'base.py').write_text(f'{stage} {sid}\n', encoding='utf-8')
            self.t += 1
            self.stages(sid, stage)
            self.assertEqual(self.sync(), '')
            return self.overlaps()[before:]

        self.assertEqual(told('1', 'plan'), [])
        self.assertEqual(told('2', 'plan'), [f'{FLOW}/1', f'{FLOW}/2'])
        self.assertEqual(told('1', 'run'), [])
        message = next(m for m in self.facts() if m['kind'] == busstore.OVERLAP)
        self.assertEqual(message['text'], f'{FLOW}/1 and {FLOW}/2 change the same file: base.py. '
                                          f'{FLOW}/1 was first')
        # an open merge in a linked worktree: Git says where its mark is
        mark = places['1'] / git(places['1'], 'rev-parse', '--git-path', 'MERGE_HEAD')
        mark.write_text(f'{self.base}\n', encoding='utf-8')
        self.assertEqual([busgit._in_merge(places[sid]) for sid in '12'], [True, False])

    def test_an_end_fact_holds_500_names_and_the_count_of_the_rest(self):
        names = [f'f{i:03}.py' for i in range(503)]
        with mock.patch.object(busgit, 'own_files', return_value=names):
            fields = busfacts._end_fields(
                {'kind': 'complex'}, {'repo': None, 'commit': SHA, 'since': [self.base]},
                {'files': {}, 'commit': None}, {})
        self.assertEqual((len(fields['files']), fields['more']), (500, 3))

    def run_session(self, sid, **fields):
        folder = self.state / 'sessions' / sid
        folder.mkdir(parents=True)
        common.write_json(folder / 'session.json', {
            'kind': 'run', 'flow': FLOW, 'repo': str(self.repo), 'start_branch': 'main',
            'target': str(self.repo / 'docs' / 'plans' / '20261231-add-a-page.md'), **fields})

    def test_a_simple_flow_in_the_checkout_of_the_user(self):
        self.write('mine.py', 'both.py')  # they were there before the flow
        before = {name: worktree.file_state(self.repo / name) for name in ('mine.py', 'both.py')}
        self.simple(baseline=before, base_branch='main')
        (self.repo / 'both.py').write_text('a change of the flow\n', encoding='utf-8')
        self.sync()
        self.assertEqual((list(self.files('simple')), self.live()['simple']['branch']),
                         (['both.py'], 'main'))
        # the run makes its own branch in the checkout: `run_work` reads it from the session
        self.run_session('run-1')
        git(self.repo, 'switch', '-qc', 'add-a-page')
        self.commit('page.py')
        self.stages('simple', 'run', run_session='run-1')
        self.sync()
        self.assertEqual(self.live()['simple']['branch'], 'add-a-page')
        self.assertEqual(sorted(self.files('simple')), ['both.py', 'page.py'])
        head = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'switch', '-q', 'main')
        # a publish with no proof: the commit is the tip of the branch
        self.change(state='done', result='complete', publish={'pr': PR, 'session': 'run-1'})
        self.sync()
        end = self.facts()[-1]
        self.assertEqual((end['branch'], end['commit'], end['request'], end['result']),
                         ('add-a-page', head, PR, 'done'))
        self.assertIn('page.py', end['files'])
        self.assertNotIn('mine.py', end['files'])

    def test_the_commits_before_the_flow_are_no_work_of_it(self):
        git(self.repo, 'switch', '-qc', 'feature')
        self.commit('old.py')
        start = git(self.repo, 'rev-parse', 'HEAD')
        info = flows.start_flow('simple', 'add a page', str(self.repo), flow=FLOW)
        self.assertEqual(info['start_commit'], start)
        self.run_session('run-1', start_branch='feature')
        self.stages('simple', 'run', run_session='run-1')
        self.sync()
        self.assertEqual((self.live()['simple']['branch'], self.files('simple')), ('feature', {}))
        self.commit('page.py')
        self.change(state='done', result='complete')
        self.sync()
        self.assertEqual(self.facts()[-1]['files'], ['page.py'])

    def test_a_base_that_moved_or_that_only_the_remote_has(self):
        self.commit('pulled.py')  # the base got it after the start of the flow
        git(self.repo, 'switch', '-qc', 'work')
        self.commit('page.py')
        for bases, files in ((['main', self.base], ['page.py']),
                             (['gone', self.base], ['page.py', 'pulled.py'])):
            with self.subTest(bases):
                self.assertEqual(sorted(busgit.changed(self.repo, bases)), files)
                self.assertEqual(sorted(busgit.own_files(self.repo, bases, 'work')), files)

    def test_the_read_leaves_the_index_to_the_agent(self):
        folder = self.tmp / 'linked'
        git(self.repo, 'worktree', 'add', '-q', '-b', 'story-1', str(folder))
        self.assertTrue((folder / '.git').is_file())
        (folder / 'staged.py').write_text('text\n', encoding='utf-8')
        git(folder, 'add', '--', 'staged.py')
        os.utime(folder / 'base.py', (1, 1))  # a new time, the same text: Git would note it
        index = self.repo / '.git' / 'worktrees' / 'linked' / 'index'
        before = index.read_bytes(), index.stat().st_mtime_ns
        self.assertEqual(busgit.changed(folder, []), ['staged.py'])
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)

    def test_a_push_only_run_has_no_request(self):
        git(self.repo, 'switch', '-qc', 'pushed')
        self.commit('page.py')
        head = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'switch', '-q', 'main')
        self.simple('run', run={'path': str(self.tmp / 'gone'), 'branch': 'work', 'base': 'main'})
        self.sync()
        self.assertEqual((self.live()['simple']['branch'], self.files('simple')), ('work', {}))
        with flows.edit_flow(FLOW) as info:  # a flow whose only record of its branch is the push
            info.update(state='done', result='complete', base_branch='main',
                        no_request={'branch': 'pushed', 'mode': 'push'})
            info.pop('run')
        self.sync()
        end = self.facts()[-1]
        self.assertEqual((end['branch'], end['commit'], end['request'], end['files']),
                         ('pushed', head, None, ['page.py']))

    def test_a_new_work_place_gives_a_new_live_record_and_no_fact(self):
        self.simple('run', base_branch='main')
        self.sync()
        place = self.tmp / 'run'
        git(self.repo, 'worktree', 'add', '-q', '-b', 'work', str(place))
        (place / 'new.py').write_text('text\n', encoding='utf-8')
        self.change(run={'path': str(place), 'branch': 'work', 'base': 'main'})
        self.assertEqual(self.new_keys(), [])
        self.assertEqual((self.live()['simple']['branch'], list(self.files('simple'))),
                         ('work', ['new.py']))
        with mock.patch.object(busgit, 'read') as asked:  # nothing changed: no Git read
            self.sync()
        asked.assert_not_called()


class Callers(Case):
    def found(self, **args):
        """The flows that `after` syncs for the arguments of a command."""
        with mock.patch.object(busfacts, 'sync') as sync:
            busfacts.after(argparse.Namespace(**args))
        return [call.args[0] for call in sync.call_args_list]

    def session(self, sid, **meta):
        folder = self.state / 'sessions' / sid
        folder.mkdir(parents=True)
        (folder / 'session.json').write_text(json.dumps(meta), encoding='utf-8')
        return folder

    def test_the_flows_of_a_command(self):
        folder = self.session('run-1', flow='f1')
        self.session('run-2')
        for args, flows_of in (
                ({'cmd': 'flow', 'flow': 'f2'}, ['f2']),
                ({'cmd': 'publish', 'session': 'run-1'}, ['f1']),
                ({'cmd': 'stop', 'session': str(folder)}, ['f1']),
                ({'cmd': 'status', 'session': None, 'flow': ['f1', 'f2', 'f1']}, ['f1', 'f2']),
                ({'cmd': 'run', 'flow': 'f1', 'session': 'run-1'}, ['f1']),
                ({'cmd': 'stop', 'session': 'run-2'}, []),
                ({'cmd': 'stop', 'session': 'unknown'}, []),
                ({'cmd': 'stop', 'session': '../run-9'}, []),
                ({'cmd': 'doctor'}, []),
                ({'cmd': 'hook', 'flow': 'f1'}, []),
                ({'cmd': '_supervise', 'session': 'run-1'}, [])):
            with self.subTest(args):
                self.assertEqual(self.found(**args), flows_of)

    def test_each_command_posts_at_its_end_also_after_an_error(self):
        out = io.StringIO()
        with mock.patch.object(busfacts, 'after') as after, contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit):
            cli.main(['stop', 'unknown'])
        self.assertEqual(after.call_args.args[0].session, 'unknown')
        self.assertIn('unknown session', json.loads(out.getvalue())['error'])

    def test_the_conductor_posts_after_each_pass_also_after_the_last_one(self):
        self.flow()
        seen = []
        with mock.patch.object(conductor.Conductor, 'step', side_effect=[None, {'over': True}]), \
                mock.patch.object(conductor, 'POLL_S', 0), \
                mock.patch.object(busfacts, 'sync', side_effect=seen.append):
            self.assertEqual(conductor.Conductor(FLOW).run(), {'over': True})
        self.assertEqual(seen, [FLOW, FLOW])


if __name__ == '__main__':
    unittest.main()

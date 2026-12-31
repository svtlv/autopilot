"""flowreopen: the one function that opens an ended flow again, and its callers (a requeue,
`flow conduct`, `flow recover`, the watchdog and a runner launch).

Each test has its own state folder. The host is a fake read of `cihost`: no test starts a process, a
CI job or a request.
"""
import argparse
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    cihost, common, conductend, conductentry, conductlaunch, conductor, conductover, conductrec,
    conductstop, conductwatch, epicstory, flowcmd, flowdone, flowreopen, flows, questions, recover,
    reportmodel, retry, runcmd, sessionlaunch, sessions, watchdogjob)

FLOW = 'flow-reopen'
PR = 'https://github.com/o/r/pull/9'
STORY_PR = 'https://github.com/o/r/pull/1'
SHA, HEAD, OTHER = 'a' * 40, 'e' * 40, 'b' * 40
POINTS = ('reopen.story', 'reopen.retry', 'reopen.record', 'reopen.flow')


class Killed(BaseException):
    """The process was killed at a crash point."""


class OnePass(BaseException):
    """The end of a conductor after one pass, with the result of the pass."""


def cycle(*refs, exhausted=True):
    return {'refs': list(refs), 'base': 0, 'exhausted': exhausted, 'answered': True,
            'answer': ['q', 'a'], 'taken': None, 'grant': ['q', 'user', 1]}


def story_record(sid):
    return {'stage': 'ended', 'run_session': f'run-{sid}', 'allowance': {'ci-failed': 'q1'},
            'fix': {'ci-failed': cycle(f'{sid}:d1', f'{sid}:d2')}}


class Case(unittest.TestCase):
    """A done epic flow: story 1 failed and holds stories 2 and 3, story 4 failed on its own, and
    story 5 is done."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.now = tmp.name, 1_000_000.0
        self.seen = cihost.Read('open')
        for patcher in (
                mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(Path(tmp.name) / 'state')}),
                mock.patch.object(common, 'now', lambda: self.now),
                mock.patch.object(common, 'LOCK_WAIT_S', 0.2),  # a lock taken two times fails
                mock.patch.object(cihost, 'read', lambda url, folder=None: self.seen),
                mock.patch.object(epicstory, 'head_of', lambda info: HEAD)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.folder = common.flow_dir(FLOW, create=True)

    def epic(self, state='done', record='done'):
        steps = {'1': {'state': 'failed', 'depends_on': [], 'published_sha': SHA, 'pr': STORY_PR,
                       'branch': 'story-1'},
                 '2': {'state': 'blocked', 'depends_on': ['1'], 'blocked_by': ['1']},
                 '3': {'state': 'blocked', 'depends_on': ['1'], 'blocked_by': ['1']},
                 '4': {'state': 'failed', 'depends_on': []},
                 '5': {'state': 'done', 'depends_on': []}}
        self.write_flow(kind='complex', state=state, steps=steps, epic={'pr': PR},
                        reported=1.0, result='incomplete')
        if record:
            commit = {'url': STORY_PR, 't': 5.0, 'strict': True, 'result': 'failed', 'jobs': {}}
            conductrec.update(
                FLOW, state=record, stage='stories', step='done', refused='no progress',
                restarts=3, restart_mark='mark',
                stories={**{sid: story_record(sid) for sid in ('1', '2', '4')},
                         'epic': {'stage': 'ended', 'allowance': {'ci-failed': 'q2'}, 'fix': {
                             'ci-failed': cycle('e:d1'),
                             'merge-conflict': cycle('e:d2', exhausted=False)}}},
                commits={SHA: commit, HEAD: dict(commit, url=PR), OTHER: commit},
                epic={'pr': PR, 'ask': {'qid': 'q3', 'why': 'ci-failed'}, 'base_since': OTHER},
                taken={'1': ['run'], '4': ['run'], 'epic': ['epic-publish'], 'design': ['start']},
                given_up={'subject': 'epic', 'reason': 'no reply', 'cause': 'q3', 'action': None})
        for sid in ('1', '2', '4', 'epic'):
            retry.start(FLOW, 'fix', sid, 'ci-failed:0', 'd1')

    def write_flow(self, **fields):
        common.write_json(self.folder / 'flow.json',
                          {'flow': FLOW, 'repo': self.repo, **fields})

    def info(self):
        return flows.load_flow(FLOW)

    def rec(self):
        return conductrec.read(FLOW)

    def states(self):
        return {sid: step['state'] for sid, step in self.info()['steps'].items()}

    def subjects(self):
        data = common.read_json(self.folder / retry.TRIES_FILE)
        return sorted(entry['subject'] for entry in data['entries'].values())

    def files(self):
        """Each file of the flow with its bytes: a refusal and a completed request change none."""
        return {str(p.relative_to(self.folder)): p.read_bytes()
                for p in sorted(self.folder.rglob('*')) if p.is_file()}

    def kill_at(self, point, sid=None):
        def crash(name):
            if name == point:
                raise Killed
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            flowreopen.reopen(FLOW, sid)


class Problem(Case):
    """An active flow with a conductor, and its problem records."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(flows, 'now', lambda: self.now)  # the times of the history
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(os.chdir, os.getcwd())
        self.write_flow(kind='complex', state='active', steps={
            '1': {'state': 'running', 'depends_on': []},
            '2': {'state': 'queued', 'depends_on': ['1']}})
        conductrec.update(FLOW, state='running', stage='stories', step='stories')

    def problems(self, cls='story'):
        return {pid: note for pid, note in retry.problems(FLOW).items() if note['class'] == cls}

    def notes(self):
        log = self.folder / 'decisions.jsonl'
        return [d['problem']['id'] for d in common.read_jsonl(log) if d.get('problem')]

    def block(self, qid=None):
        """Story 1 is blocked by the answer to the question qid, then its stages end."""
        conductstop.stop_story(mock.Mock(flow=FLOW), '1', 'the plan failed',
                               {'qid': qid} if qid else None, by='auto')
        self.end()

    def end(self):
        step = self.info()['steps']['1']
        conductover.mark_ended(FLOW, '1', conductrec.story(self.rec(), '1'), step)

    def requeue(self):
        self.now += 10
        flows.set_step(FLOW, '1', 'queued')
        conductrec.update_story(FLOW, '1', stage='worktree')
        self.now += 10


class StoryProblems(Problem):

    def test_a_blocked_story_has_one_problem_with_the_question_of_its_block(self):
        self.block('q7')
        self.assertEqual(self.info()['steps']['1']['block_cause'], 'q7')
        note = self.problems()['story:1:q7']
        self.assertEqual((note['names'], note['state']), (['2'], retry.OPEN))
        self.assertIn('the plan failed', note['what'])
        self.assertEqual(note['action'], flows.requeue_command(FLOW, '1'))
        self.end()  # a second pass, and the end of the conductor after a restart
        with mock.patch.object(conductover, 'changes_open', return_value=False):
            conductover.finish(mock.Mock(flow=FLOW), self.info())
        self.assertEqual(self.notes(), ['story:1:q7'])  # story 2 waits for story 1: none

    def test_the_next_change_of_a_step_removes_the_question_of_its_block(self):
        self.block('q7')
        self.requeue()
        self.assertNotIn('block_cause', self.info()['steps']['1'])

    def test_two_blocks_with_no_run_session_give_two_records(self):
        self.block()
        self.requeue()
        self.block()
        first, second = sorted(self.problems())
        self.assertNotEqual(first, second)
        self.assertEqual(len(self.notes()), 2)

    def test_the_cause_is_the_first_fact_of_the_block(self):
        story = conductrec.story(None, '1')
        step = {'history': [{'to': 'blocked', 't': 5.0}]}
        for field, value, cause in (
                ('plan_session', 'plan-1', 'plan-1'), ('run_session', 'run-1', 'run-1'),
                ('decision', f'{FLOW}.d3', 'd3'), ('ask', {'qid': 'q4'}, 'q4')):
            story[field] = value
            self.assertEqual(flowdone.cause_of(story, step), cause)
        self.assertEqual(flowdone.cause_of(story, dict(step, block_cause='q9')), 'q9')

    def test_an_open_problem_of_another_path_after_the_requeue_takes_its_place(self):
        retry.problem(FLOW, 'ci', '1', SHA, 'no proof', action='correct the checks')
        self.block('q1')
        self.assertEqual(self.problems(), {})
        self.requeue()  # the old problem stays open, but it is of the older work
        self.block('q2')
        self.assertEqual(list(self.problems()), ['story:1:q2'])

    def test_a_problem_with_no_action_gets_the_command_of_the_story(self):
        retry.problem(FLOW, 'decision', '1', 'd3', 'the decision model gave no result')
        self.block('q1')
        self.assertEqual(self.problems(), {})  # one problem of the story, not two
        self.assertEqual(self.problems('decision')['decision:1:d3']['action'],
                         flows.requeue_command(FLOW, '1'))

    def test_the_end_records_a_story_with_no_record_and_a_merge_solves_it(self):
        steps = {'1': {'state': 'failed', 'depends_on': [], 'reason': 'it broke'},
                 '2': {'state': 'done', 'depends_on': []}}
        self.write_flow(kind='complex', state='active', steps=steps)
        with mock.patch.object(conductover, 'changes_open', return_value=False):
            conductover.finish(mock.Mock(flow=FLOW), self.info())
        note, = self.problems().values()
        self.assertEqual((note['subject'], note['state']), ('1', retry.OPEN))
        conductover.solve_stories(FLOW, ('1',))
        self.assertEqual(self.problems()[note['id']]['state'], retry.SOLVED)

    def test_the_end_of_a_merged_story_and_the_last_look_solve_its_problem(self):
        def merged(flow):
            with flows.edit_flow(flow) as info:
                info['steps']['1'] = {'state': 'done', 'depends_on': []}

        def end_of_story():
            conductrec.update_story(FLOW, '1', stage='worktree')
            self.end()

        def last_look():
            with mock.patch.object(conductend, 'enabled', return_value=True):
                conductend.last_look(mock.Mock(flow=FLOW), self.info())
        for name, path in (('end', end_of_story), ('last look', last_look)):
            with self.subTest(name):
                self.setUp()
                self.block('q1')
                merged(FLOW)
                path()
                self.assertEqual(self.problems()['story:1:q1']['state'], retry.SOLVED)


class ConductorProblem(Problem):

    def setUp(self):
        super().setUp()
        autopilot_fence.limits(self, conductor_retries=1)

    def test_a_kill_before_the_refusal_loses_no_problem_and_the_end_solves_it(self):
        self.assertTrue(conductrec.count_restart(FLOW))

        def crash(name):
            if name == 'conductor.refused':
                raise Killed
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            conductrec.count_restart(FLOW)
        self.assertIsNone(self.rec()['refused'])
        for _ in range(2):  # the next passes of the watchdog
            self.assertFalse(conductrec.count_restart(FLOW))
        note, = self.problems('conductor').values()
        self.assertEqual(len(self.notes()), 1)
        self.assertTrue(note['id'].startswith('conductor:flow:'))
        self.assertEqual(note['action'], f'AP flow conduct --flow {FLOW}')
        conductrec.solve_restarts(FLOW)  # the conductor did not end
        self.assertEqual(self.problems('conductor')[note['id']]['state'], retry.OPEN)
        self.write_flow(kind='complex', state='active',
                        steps={'1': {'state': 'failed', 'depends_on': []}})
        conductrec.update(FLOW, state='done', refused=None)
        self.assertEqual(conductentry.conduct(FLOW)['conductor'], 'idle')
        self.assertEqual(self.problems('conductor')[note['id']]['state'], retry.SOLVED)


class ConductorSolved(Problem):

    def open_problem(self):
        retry.problem(FLOW, 'conductor', 'flow', 'mark', 'the conductor made no progress')

    def state(self):
        note, = self.problems('conductor').values()
        return note['state']

    def test_a_conductor_that_ends_its_run_solves_it(self):
        self.open_problem()

        def run(conductor_):
            conductrec.update(FLOW, state='done', step='done')
            return {'flow': FLOW, 'conductor': 'done'}
        with mock.patch.object(conductor.Conductor, 'run', run):
            conductentry.conduct(FLOW)
        self.assertEqual(self.state(), retry.SOLVED)

    def test_the_end_of_the_record_of_a_done_flow_solves_it(self):
        self.write_flow(kind='simple', state='done', steps={})
        self.open_problem()
        self.assertTrue(flowdone.end_record(FLOW))
        self.assertEqual(self.state(), retry.SOLVED)


class Refusals(Case):
    def refused(self, sid, text, locked=True):
        before = self.files()
        self.assertIn(text, flowreopen.blocker(FLOW, sid))
        if locked:  # the records give this reason again under the locks
            with self.assertRaisesRegex(flows.FlowError, 'flow|step'):
                flowreopen.reopen(FLOW, sid)
        self.assertEqual(self.files(), before)

    def test_a_stopping_and_a_stopped_flow(self):
        for state in flows.STOP_STATES:
            with self.subTest(state):
                self.epic(state=state)
                self.refused('1', f'is {state}')

    def test_a_stopped_record_counts_as_stopped(self):
        self.epic(state='active', record='stopped')
        self.refused('1', 'is stopped')

    def test_a_dependency_that_is_failed_or_blocked(self):
        self.epic()
        self.refused('2', 'design step 1 --flow flow-reopen --state queued')
        with flows.edit_flow(FLOW) as info:
            info['steps']['1']['state'] = 'blocked'
        self.refused('2', 'which is blocked')

    def test_a_story_that_cannot_go_to_queued(self):
        self.epic()
        self.refused('5', 'cannot go from done to queued')
        self.refused('9', 'has no step 9')

    def test_a_merged_request_and_a_failed_read(self):
        self.epic()
        for seen, text in ((cihost.Read('merged'), 'is merged'), (None, 'cannot read')):
            with self.subTest(text):
                self.seen = seen
                self.refused('1', text, locked=False)

    def test_the_request_of_a_simple_flow(self):
        self.write_flow(kind='simple', state='done', steps={}, publish={'pr': PR})
        self.seen = cihost.Read('merged')
        self.refused(None, 'is merged', locked=False)


class Reopen(Case):
    def check_open(self):
        info = self.info()
        self.assertEqual((info['state'], info['reopened']), ('active', self.now))
        for key in (flowreopen.MARK, 'reported', 'result'):
            self.assertNotIn(key, info)
        self.assertEqual(self.states(),
                         {'1': 'queued', '2': 'queued', '3': 'queued', '4': 'failed', '5': 'done'})
        self.assertEqual(info['steps']['1']['branch'], 'story-1')
        rec = self.rec()
        self.assertEqual((rec['state'], rec['stage'], rec['step']),
                         ('running', 'stories', 'stories'))
        self.assertEqual((rec['refused'], rec['restarts'], rec['restart_mark']), (None, 0, None))
        self.assertEqual(rec['epic'], {'pr': PR, 'ask': None, 'base_since': HEAD})
        self.assertEqual((rec['taken'], rec['given_up']),  # a timer can take an option again
                         ({'4': ['run'], 'design': ['start']}, None))
        one = rec['stories']['1']
        self.assertEqual(one['allowance'], {})
        self.assertEqual((one['fix']['ci-failed']['base'], one['fix']['ci-failed']['exhausted']),
                         (2, False))
        self.assertIsNone(one['fix']['ci-failed']['grant'])
        self.assertEqual(one['run_session'], 'run-1')
        for sid in ('2', '4'):  # each other story keeps its counts
            self.assertEqual(rec['stories'][sid]['allowance'], {'ci-failed': 'q1'})
            self.assertEqual(rec['stories'][sid]['fix']['ci-failed']['base'], 0)
        epic = rec['stories']['epic']
        self.assertEqual(epic['allowance'], {})
        self.assertEqual(epic['fix']['ci-failed']['base'], 1)
        self.assertEqual(epic['fix']['merge-conflict'], cycle('e:d2', exhausted=False))
        for sha in (SHA, HEAD):
            entry = conductrec.commit(rec, sha)
            self.assertEqual((entry['t'], entry['result'], entry['strict']),
                             (self.now, None, True))
        self.assertEqual(conductrec.commit(rec, OTHER)['result'], 'failed')
        self.assertEqual(self.subjects(), ['2', '4'])

    def test_a_done_flow_opens(self):
        self.epic()
        self.assertIsNone(flowreopen.blocker(FLOW, '1'))
        change = flowreopen.reopen(FLOW, '1')
        self.assertEqual((change['from'], change['state'], change['unblocked']),
                         ('failed', 'queued', ['2', '3']))
        self.check_open()
        self.assertIn('story 1 is queued again',
                      (self.folder / 'decisions.jsonl').read_text(encoding='utf-8'))

    def test_an_active_flow_with_a_done_record_opens(self):
        self.epic(state='active')
        flowreopen.reopen(FLOW, 'Story 1')
        self.check_open()

    def test_an_exhausted_merge_cycle_of_the_epic_starts_again(self):
        self.epic()
        with conductrec.edit(FLOW) as rec:
            rec['stories']['epic']['fix']['merge-conflict'] = cycle('e:d2')
        flowreopen.reopen(FLOW, '1')
        self.assertEqual(self.rec()['stories']['epic']['fix']['merge-conflict']['base'], 1)

    def test_the_held_flow_lock_is_not_taken_two_times(self):
        self.epic()
        with common.file_lock(self.folder / 'flow.lock') as held:
            flowreopen.reopen(FLOW, '1', held=held)
        self.check_open()

    def test_a_simple_flow_gets_its_conductor_back(self):
        self.write_flow(kind='simple', state='done', steps={}, publish={'pr': PR})
        conductrec.update(FLOW, state='done', step='done')
        flowreopen.reopen(FLOW, run='s1')
        rec = self.rec()
        self.assertEqual((rec['state'], rec['stage'], rec['step']), ('running', 'stories', None))
        self.assertEqual(self.info()['state'], 'active')
        self.assertNotIn(flowreopen.RUN, self.info())

    def test_a_complex_flow_with_nothing_queued_keeps_its_done_record(self):
        self.epic()
        flowreopen.reopen(FLOW)
        self.assertEqual((self.info()['state'], self.rec()['state']), ('active', 'done'))
        self.assertEqual(self.states()['1'], 'failed')

    def test_a_flow_with_no_record_gets_none(self):
        self.epic(record=None)
        flowreopen.reopen(FLOW, '1')
        self.assertIsNone(self.rec())
        self.assertEqual(self.info()['state'], 'active')

    def test_a_published_flow_with_a_queued_story_is_not_finished(self):
        info = {'kind': 'complex', 'state': 'active', 'epic': {'pr': PR},
                'steps': {'1': {'state': 'done'}, '2': {'state': 'queued'}}}
        self.assertFalse(flowdone.flow_finished(info))


class Kills(Case):
    def test_the_same_call_completes_a_reopening_that_a_kill_stopped(self):
        for point in POINTS:
            with self.subTest(point):
                self.epic()
                self.kill_at(point, '1')
                if point != 'reopen.flow':  # the last write did not come: the flow is closed
                    self.assertEqual((self.info()['state'], self.info()[flowreopen.MARK]),
                                     ('done', ['1']))
                self.assertIsNone(flowreopen.blocker(FLOW, '1'))
                flowreopen.reopen(FLOW, '1')
                info, rec = self.info(), self.rec()
                self.assertEqual((info['state'], rec['state']), ('active', 'running'))
                self.assertNotIn(flowreopen.MARK, info)
                self.assertEqual(rec['stories']['1']['allowance'], {})
                self.assertEqual(self.subjects(), ['2', '4'])

    def test_the_counts_come_from_the_mark_not_from_the_queued_stories(self):
        self.epic()
        self.kill_at('reopen.story', '1')
        self.assertEqual([self.states()[sid] for sid in ('2', '3')], ['queued', 'queued'])
        unrelated = self.info()['steps']['4'], self.rec()['stories']['4']
        flowreopen.reopen(FLOW, '1')
        rec = self.rec()
        self.assertEqual(rec['stories']['1']['allowance'], {})
        self.assertEqual(rec['stories']['2']['allowance'], {'ci-failed': 'q1'})
        self.assertEqual(self.subjects(), ['2', '4'])
        self.assertEqual([self.states()[sid] for sid in ('2', '3')], ['queued', 'queued'])
        self.assertEqual((self.info()['steps']['4'], rec['stories']['4']), unrelated)

    def test_a_second_requeue_adds_its_story_to_the_mark(self):
        self.epic()
        self.kill_at('reopen.story', '1')
        flowreopen.reopen(FLOW, '4')
        rec = self.rec()
        self.assertEqual([rec['stories'][sid]['allowance'] for sid in ('1', '4')], [{}, {}])
        self.assertEqual(self.subjects(), ['2'])

    def test_a_reopening_with_no_story_has_its_mark_too(self):
        self.write_flow(kind='simple', state='done', steps={})
        self.kill_at('reopen.story')
        self.assertEqual(self.info()[flowreopen.MARK], [])
        self.assertFalse(flowreopen.completed(self.info(), None))

    def test_a_second_call_after_a_completed_reopening_writes_nothing(self):
        self.epic()
        flowreopen.reopen(FLOW, '1')
        retry.start(FLOW, 'fix', '1', 'ci-failed:2', 'd3')  # work of the new attempt
        self.now += 600
        before = self.files()
        change = flowreopen.reopen(FLOW, '1')
        self.assertEqual((change['state'], change['from']), ('queued', 'queued'))
        self.assertEqual(self.files(), before)


class CommandCase(Case):
    """`design step --state queued` of a flow with a conductor; the start of a conductor is a
    fake that records who asked for it."""

    def setUp(self):
        super().setUp()
        self.starts = []
        patcher = mock.patch.object(conductlaunch, 'start', self.fake_start)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_start(self, flow, by):
        self.starts.append(by)
        return {'flow': flow, 'by': by, 'method': 'popen', 'pid': 1, 'log': 'log'}

    def requeue(self, sid='1', **fields):
        return flowcmd.requeue(FLOW, sid, **fields)

    def lock(self):
        """The process lock of a conductor, held as a live process holds it."""
        return common.file_lock(self.folder / conductrec.PROCESS_LOCK)

    def ask_epic(self):
        """An open question of the epic step, in the record of a flow that is not done."""
        q = questions.add(FLOW, 'driver', 'Try the final checks again?', 'they failed',
                          'recovery', options=['Stop the flow', 'Try again'], kind='choice',
                          recommend=2)
        with conductrec.edit(FLOW) as rec:
            rec['epic'] = {'pr': PR, 'ask': {'qid': q['qid'], 'why': 'ci-failed'}}
        return q['qid']

    def state_of(self, qid):
        return next(q['state'] for q in flows.flow_questions(FLOW) if q['qid'] == qid)


    def passes(self, *ends):
        """Patch the run of the conductor: each call does the next of ends and returns it."""
        ran, todo = [], list(ends)

        def run(conductor_):
            ran.append(conductor_.by)
            return todo.pop(0)()
        patcher = mock.patch.object(conductor.Conductor, 'run', run)
        patcher.start()
        self.addCleanup(patcher.stop)
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        return ran

    def done(self):
        conductrec.update(FLOW, state='done', step='done')
        return {'flow': FLOW, 'conductor': 'done'}


class Command(CommandCase):
    def test_a_requeue_after_the_end_opens_the_flow_and_starts_a_conductor(self):
        self.epic()
        others = [self.info()['steps'][sid] for sid in ('4', '5')]
        out = self.requeue()
        self.assertEqual((out['state'], out['conductor'], self.starts),
                         ('queued', 'started', [conductlaunch.REQUEUE]))
        self.assertEqual([self.info()['steps'][sid] for sid in ('4', '5')], others)
        self.assertEqual((self.info()['state'], self.rec()['state']), ('active', 'running'))

    def test_a_record_that_was_done_starts_one_also_while_the_old_process_ends(self):
        self.epic()
        with self.lock():
            self.assertEqual(self.requeue()['conductor'], 'started')
        self.assertEqual(self.starts, [conductlaunch.REQUEUE])

    def test_a_live_conductor_goes_on_and_no_second_one_starts(self):
        self.epic(state='active', record='running')
        with self.lock():
            self.assertEqual(self.requeue()['conductor'], 'running')
        self.assertEqual(self.starts, [])

    def test_a_lost_conductor_starts_again(self):
        self.epic(state='active', record='running')
        self.assertEqual(self.requeue()['conductor'], 'started')

    def test_a_requeue_cancels_the_question_of_the_epic_step(self):
        self.epic(state='active', record='running')
        qid = self.ask_epic()
        self.requeue()
        self.assertEqual(self.state_of(qid), 'cancelled')
        self.assertIsNone(self.rec()['epic']['ask'])

    def test_a_refused_requeue_writes_nothing_and_keeps_the_question(self):
        self.epic(state='active', record='running')
        qid = self.ask_epic()
        for sid, seen, text in (('2', cihost.Read('open'), 'queue that one first'),
                                ('1', cihost.Read('merged'), 'is merged')):
            with self.subTest(text):
                self.seen = seen
                before = self.files()
                with self.assertRaisesRegex(flows.FlowError, text):
                    self.requeue(sid)
                self.assertEqual(self.files(), before)
                self.assertEqual(self.state_of(qid), 'open')
        self.assertEqual(self.starts, [])

    def test_a_stopped_flow_starts_no_conductor(self):
        self.epic(state='stopped', record='stopped')
        with self.assertRaisesRegex(flows.FlowError, 'does not open again'):
            self.requeue()
        self.assertEqual(self.starts, [])

    def test_a_repeated_requeue_resets_no_count_and_keeps_the_question(self):
        self.epic()
        self.requeue()
        retry.start(FLOW, 'fix', '1', 'ci-failed:2', 'd3')  # work of the new attempt
        qid = self.ask_epic()
        counts = self.rec()['stories'], self.subjects()
        with self.lock():
            self.assertEqual(self.requeue()['conductor'], 'running')
        self.assertEqual((self.rec()['stories'], self.subjects()), counts)
        self.assertEqual(self.state_of(qid), 'open')

    def test_the_fields_of_the_step_are_recorded(self):
        self.epic()
        self.requeue(reason='the owner fixed the token')
        self.assertEqual(self.info()['steps']['1']['reason'], 'the owner fixed the token')
        with self.lock():
            self.requeue(plan='docs/plans/new.md')  # a completed request records them too
        self.assertEqual(self.info()['steps']['1']['plan'], 'docs/plans/new.md')

    def test_a_failed_start_is_reported(self):
        self.epic()
        with mock.patch.object(conductlaunch, 'start', side_effect=OSError('no job manager')):
            out = self.requeue()
        self.assertEqual(out['conductor'], 'not started')
        self.assertIn('no job manager', out['error'])

    def test_the_command_of_a_requeue_opens_the_flow_and_starts_a_conductor(self):
        args = mock.Mock(flow=FLOW, step='1', state='queued', reason=None, plan=None,
                         session=None, pr=None)
        self.epic()
        with mock.patch.object(flows, 'emit'):
            flowcmd.cmd_design_step(args)
        self.assertEqual((self.info()['state'], self.starts), ('active', [conductlaunch.REQUEUE]))

    def test_a_requeue_of_a_stopped_reopening_starts_a_conductor_also_with_the_lock_held(self):
        self.epic(state='active', record='running')
        self.kill_at('reopen.story', '1')
        with self.lock():
            self.assertEqual(self.requeue()['conductor'], 'started')

    def test_only_a_requeue_of_a_flow_with_a_record_goes_this_way(self):
        args = mock.Mock(flow=FLOW, step='1', state='queued', reason=None, plan=None,
                         session=None, pr=None)
        self.epic(record=None)
        with mock.patch.object(flows, 'emit'), \
                mock.patch.object(flowcmd, 'requeue') as requeue:
            flowcmd.cmd_design_step(args)
            requeue.assert_not_called()
        self.assertEqual((self.info()['state'], self.states()['1']), ('done', 'queued'))
        self.assertEqual(self.starts, [])


class EndOfTheConductor(CommandCase):
    """A requeue at the end of a conductor is not lost."""

    def test_a_requeue_between_the_last_pass_and_the_write_of_done(self):
        self.epic(state='active', record='running')
        self.requeue()
        fake = mock.Mock(flow=FLOW)
        with mock.patch.object(conductover, 'changes_open', return_value=False):
            self.assertIsNone(conductover.finish(fake, self.info()))
        self.assertEqual(self.rec()['state'], 'running')
        fake.leases.end_all.assert_not_called()

    def test_the_write_of_done_waits_for_the_lock_of_a_requeue(self):
        self.epic(state='active', record='running')
        out = []

        def finish():
            with mock.patch.object(conductover, 'changes_open', return_value=False):
                out.append(conductover.finish(mock.Mock(flow=FLOW), self.info()))
        with mock.patch.object(common, 'LOCK_WAIT_S', 30):
            with common.file_lock(self.folder / 'flow.lock'):
                thread = threading.Thread(target=finish)
                thread.start()
                time.sleep(0.3)
                flows.set_step(FLOW, '4', 'queued', held=(info := self.info()))
                common.write_json(self.folder / 'flow.json', info)
            thread.join(30)
        self.assertEqual((out, self.rec()['state']), ([None], 'running'))

    def test_the_process_runs_again_when_a_requeue_came_at_its_end(self):
        self.epic(state='active', record='running')

        def requeued_at_the_end():
            out = self.done()
            self.requeue()
            return out
        ran = self.passes(requeued_at_the_end, self.done)
        self.assertEqual(conductentry.conduct(FLOW)['conductor'], 'done')
        self.assertEqual((ran, self.rec()['state']), (['user', 'user'], 'done'))

    def test_a_normal_end_runs_one_time(self):
        self.epic(state='active', record='running')
        ran = self.passes(self.done)
        conductentry.conduct(FLOW)
        self.assertEqual(ran, ['user'])

    def test_only_a_requeue_waits_for_the_lock_of_the_old_conductor(self):
        # the old conductor is after its last check: it holds the lock and runs no more
        self.epic(state='active', record='running')
        ran, out = self.passes(self.done), []
        with self.lock():
            for by in ('user', 'watchdog'):
                self.assertEqual(conductentry.conduct(FLOW, by)['conductor'], 'busy')
            thread = threading.Thread(target=lambda: out.append(
                conductentry.conduct(FLOW, conductlaunch.REQUEUE)))
            with mock.patch.object(common, 'LOCK_WAIT_S', 30):
                thread.start()
                time.sleep(0.3)
                self.assertEqual((ran, thread.is_alive()), ([], True))
        thread.join(30)
        self.assertEqual((ran, out), ([conductlaunch.REQUEUE], [self.done()]))

    def test_a_requeue_is_a_start_reason_of_the_command(self):
        self.assertIn(conductlaunch.REQUEUE, conductlaunch.BY)


class Due(Case):
    """When a conductor, or a runner launch, must open the flow first."""

    def due(self):
        return flowreopen.due(FLOW, self.info())

    def test_the_mark_or_a_queued_story_of_an_ended_flow(self):
        self.epic()
        self.assertFalse(self.due())  # done, and no story is queued
        with flows.edit_flow(FLOW) as info:
            info['steps']['4']['state'] = 'queued'
        self.assertTrue(self.due())
        conductrec.update(FLOW, state='running')
        self.assertTrue(self.due())  # the flow is done
        with flows.edit_flow(FLOW) as info:
            info['state'] = 'active'
        self.assertFalse(self.due())  # a conductor has its work
        with flows.edit_flow(FLOW) as info:
            info[flowreopen.MARK] = []
        self.assertTrue(self.due())

    def test_never_for_a_stopped_flow_or_record_or_a_flow_with_no_record(self):
        for state, record in (('stopped', 'done'), ('stopping', 'done'), ('done', 'stopped'),
                              ('done', None)):
            with self.subTest(state=state, record=record):
                (self.folder / 'conductor.json').unlink(missing_ok=True)
                self.epic(state=state, record=record)
                with flows.edit_flow(FLOW) as info:
                    info[flowreopen.MARK] = ['1']
                self.assertFalse(self.due())

    def test_an_ended_flow_is_finished_or_has_a_done_record(self):
        self.assertFalse(flowreopen.ended('flow-unknown'))
        self.epic()
        self.assertTrue(flowreopen.ended(FLOW))
        self.epic(state='active')
        conductrec.update(FLOW, state='running')
        self.assertTrue(flowreopen.ended(FLOW))  # an older flow with its pull request
        with flows.edit_flow(FLOW) as info:
            info['reopened'] = self.now
        self.assertFalse(flowreopen.ended(FLOW))
        conductrec.update(FLOW, state='done')
        self.assertTrue(flowreopen.ended(FLOW))  # the record is done


class Conduct(CommandCase):
    """`flow conduct` of a flow that is due."""

    def kill(self, sid='1'):
        self.epic()
        self.kill_at('reopen.story', sid)

    def running(self):
        return {'flow': FLOW, 'conductor': 'done'}

    def notes(self, text):
        return (self.folder / 'decisions.jsonl').read_text(encoding='utf-8').count(text)

    def test_it_finishes_a_killed_reopening_and_runs(self):
        self.kill()
        qid = self.ask_epic()
        ran = self.passes(self.done)
        self.assertEqual(conductentry.conduct(FLOW)['conductor'], 'done')
        self.assertEqual(ran, ['user'])
        self.assertNotIn(flowreopen.MARK, self.info())
        self.assertEqual(self.rec()['stories']['1']['allowance'], {})
        self.assertEqual(self.state_of(qid), 'cancelled')

    def test_a_refusal_gives_idle_and_keeps_the_question_and_the_mark(self):
        self.kill()
        qid = self.ask_epic()
        self.seen = None  # the host does not answer now
        ran = self.passes()
        out = conductentry.conduct(FLOW)
        self.assertEqual((out['conductor'], ran), ('idle', []))
        self.assertIn('cannot read', out['reason'])
        self.assertEqual((self.state_of(qid), self.info()[flowreopen.MARK]), ('open', ['1']))

    def test_a_merged_request_removes_the_mark_with_one_note(self):
        self.kill()
        self.seen = cihost.Read('merged')
        self.passes()
        for _ in range(2):
            out = conductentry.conduct(FLOW)
            self.assertEqual(out['conductor'], 'idle')
            self.assertIn('is merged', out['reason'])
        self.assertNotIn(flowreopen.MARK, self.info())
        self.assertEqual(self.info()['state'], 'done')
        self.assertEqual(self.notes('the flow does not open again'), 1)
        self.assertEqual(conductwatch.work_left(FLOW)[1], None)

    def test_a_merged_request_ends_a_record_that_the_reopening_wrote(self):
        self.epic()
        self.kill_at('reopen.record', '1')
        self.assertEqual(self.rec()['state'], 'running')
        self.seen = cihost.Read('merged')
        ran = self.passes()

        def crash(point):
            if point == 'reopen.dropped':
                raise Killed()
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            conductentry.conduct(FLOW)
        self.assertIn(flowreopen.MARK, self.info())  # a kill between the two writes: once more
        self.assertEqual(conductentry.conduct(FLOW)['conductor'], 'idle')
        self.assertEqual((self.rec()['state'], self.info()['state'], ran), ('done', 'done', []))
        self.assertNotIn(flowreopen.MARK, self.info())

    def test_a_reopening_that_another_process_completes_keeps_its_record(self):
        """The mark goes while `drop_mark` waits for the flow lock: the flow is open."""
        self.epic()
        self.kill_at('reopen.record', '1')
        real = flows.load_flow

        def completed(flow):
            info = real(flow)
            with mock.patch.object(flows, 'load_flow', real):
                flowreopen.reopen(flow)
            return info
        with mock.patch.object(flows, 'load_flow', completed):
            flowreopen.drop_mark(FLOW, 'x')
        self.assertEqual((self.rec()['state'], self.info()['state']), ('running', 'active'))
        self.assertEqual(self.notes('the flow does not open again'), 0)

    def test_a_stop_between_the_check_and_the_reopening_gives_idle(self):
        self.kill()
        ran = self.passes()
        with mock.patch.object(flowreopen, 'reopen', side_effect=flows.FlowError('a stop came')):
            out = conductentry.conduct(FLOW)
        self.assertEqual((out['conductor'], out['reason'], ran), ('idle', 'a stop came', []))

    def test_a_stopped_flow_does_not_open(self):
        self.epic(state='stopped', record='stopped')
        with flows.edit_flow(FLOW) as info:
            info[flowreopen.MARK] = ['1']
        before = self.files()
        ran = self.passes()
        self.assertEqual(conductentry.conduct(FLOW)['reason'], 'the flow is stopped')
        self.assertEqual((ran, self.files()), ([], before))
        self.assertIsNone(conductwatch.work_left(FLOW)[1])


class Watchdog(CommandCase):
    """A kill after the record write and before the last write: `flow recover` and the watchdog
    find the reopening."""

    def test_it_finishes_the_reopening_of_a_done_and_of_an_active_flow(self):
        for state in ('done', 'active'):
            with self.subTest(state=state):
                self.starts.clear()
                self.epic(state=state)
                self.kill_at('reopen.record', '1')
                self.assertEqual((self.info()['state'], self.info()[flowreopen.MARK]),
                                 (state, ['1']))
                items = recover.plan(FLOW)['items']
                self.assertEqual([(i['action'], i['step'], i['command']) for i in items],
                                 [('continue', None, f'AP flow conduct --flow {FLOW}')])
                out = conductwatch.watch_pass()[conductwatch.key(FLOW)]
                self.assertEqual((out[0], self.starts),
                                 (conductwatch.RESTARTED, ['watchdog']))
                self.passes(self.done)
                conductentry.conduct(FLOW, 'watchdog')
                self.assertNotIn(flowreopen.MARK, self.info())
                self.assertEqual(self.info()['state'], 'active')

    def test_a_done_record_with_the_mark_has_work_and_a_refused_one_has_none(self):
        self.epic()
        self.kill_at('reopen.story', '1')  # the record still is `done` and `refused`
        self.assertIsNone(conductwatch.work_left(FLOW)[1])
        conductrec.update(FLOW, refused=None)
        self.assertEqual(conductwatch.work_left(FLOW)[1]['state'], 'done')
        self.assertTrue(conductwatch.has_work())


class Launch(Case):
    """A new run or a resume: `launch_supervisor` opens an ended flow first. No process starts."""

    def setUp(self):
        super().setUp()
        job = mock.Mock(method='popen', attempts=[], pid=1)
        for name, new in (('start_job', lambda *a, **kw: job),
                          ('wait_for_registration', lambda *a: (False, {'status': 'running'}))):
            patcher = mock.patch.object(sessionlaunch, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(watchdogjob, 'session_start')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sdir = common.state_root() / 'sessions' / '20261224-100000-run-aaaa'

    def launch(self, kind='run', **meta):
        common.write_json(self.sdir / 'session.json', {'kind': kind, 'flow': FLOW, **meta})
        sessionlaunch.launch_supervisor(self.sdir, self.repo, FLOW)

    def refused(self, text):
        before = self.files()
        for kind in ('run', 'plan'):
            out = io.StringIO()
            with self.subTest(kind=kind), contextlib.redirect_stdout(out), \
                    mock.patch.object(sessionlaunch, 'start_job') as start, \
                    self.assertRaises(SystemExit):
                self.launch(kind)
            start.assert_not_called()
            self.assertIn(text, out.getvalue())
            self.assertFalse(self.sdir.exists())
        self.assertEqual(self.files(), before)

    def simple(self, **record):
        self.write_flow(kind='simple', state='done', steps={}, publish={'pr': PR})
        conductrec.update(FLOW, state='done', step='done', **record)

    def check_run(self):
        rec = self.rec()
        self.assertEqual((self.info()['state'], rec['state']), ('active', 'running'))
        story = rec['stories']['simple']
        self.assertEqual((story['stage'], story['run_session'], story['published'], story['ask']),
                         ('run', self.sdir.name, None, None))

    def test_a_simple_run_after_the_end_gets_its_conductor_back(self):
        self.simple(stories={'simple': {'stage': 'publish', 'run_session': 'old',
                                        'plan_file': 'docs/plans/p.md',
                                        'published': {'pr': PR}, 'ask': {'qid': 'q1'}}})
        self.launch()
        self.check_run()
        self.assertEqual(self.rec()['stories']['simple']['plan_file'], 'docs/plans/p.md')
        self.assertEqual(conductwatch.work_left(FLOW)[1]['state'], 'running')

    def test_a_run_of_another_plan_gives_the_story_that_plan(self):
        self.simple(stories={'simple': {'stage': 'publish', 'run_session': 'old',
                                        'plan_file': 'docs/plans/old.md', 'title': 'Old',
                                        'goal': 'Old goal.', 'published': {'pr': PR}}})
        plan = Path(self.repo) / 'docs' / 'plans' / 'new.md'
        plan.parent.mkdir(parents=True)
        plan.write_text('# Plan: New work\n', encoding='utf-8')
        self.launch(repo=self.repo, target=str(plan))
        story = self.rec()['stories']['simple']
        self.assertEqual((story['plan_file'], story['title'], story['goal']),
                         ('docs/plans/new.md', 'New work', None))

    def test_a_plan_session_after_the_end_gives_the_conductor_no_work(self):
        self.simple(stories={'simple': {'stage': 'publish', 'run_session': 'old',
                                        'published': {'pr': PR}}})
        self.launch('plan')
        story = self.rec()['stories']['simple']
        self.assertEqual((self.info()['state'], self.rec()['state']), ('active', 'done'))
        self.assertEqual((story['stage'], story['run_session']), ('publish', 'old'))
        # a lost plan session: no conductor closes the flow while its plan is not complete
        self.assertIsNone(conductwatch.work_left(FLOW)[1])

    def test_the_call_that_ends_a_killed_reopening_has_the_new_run(self):
        self.simple(stories={'simple': {'stage': 'publish', 'run_session': 'old',
                                        'published': {'pr': PR}}})

        def crash(point):
            if point == 'reopen.story':
                raise Killed()

        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            self.launch()
        flowreopen.reopen(FLOW)  # as `flow conduct` calls it: no run
        self.check_run()
        self.assertNotIn(flowreopen.RUN, self.info())

    def test_a_stop_between_the_check_and_the_reopening_starts_no_runner(self):
        self.epic()
        out = io.StringIO()
        with mock.patch.object(flowreopen, 'reopen', side_effect=flows.FlowError('a stop came')), \
                mock.patch.object(sessionlaunch, 'start_job') as start, \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            self.launch()
        start.assert_not_called()
        self.assertIn('a stop came', out.getvalue())
        self.assertFalse(self.sdir.exists())

    def test_a_new_worktree_run_of_a_merged_flow_moves_no_plan(self):
        self.epic()
        self.seen = cihost.Read('merged')
        plan = Path(self.repo) / 'plan.md'
        plan.write_text('# Plan: x\n', encoding='utf-8')
        args = argparse.Namespace(plan=str(plan), flow=FLOW, step=None, worktree_path=None,
                                  max_restarts=None, force=False)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        out = io.StringIO()
        with mock.patch.object(common, 'git_root', return_value=self.repo), \
                mock.patch.object(sessions, 'require_setup'), \
                mock.patch.object(runcmd, 'move_to_worktree') as move, \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            runcmd.run_in_new_worktree(args, [])
        move.assert_not_called()
        self.assertIn('is merged', out.getvalue())
        self.assertTrue(plan.exists())

    def test_a_record_with_no_simple_story_gets_one_in_the_stage_run(self):
        self.simple()
        self.launch()
        self.check_run()

    def test_a_complex_run_queues_nothing_and_keeps_the_done_record(self):
        self.epic()
        states, stories = self.states(), self.rec()['stories']['1']
        self.launch()
        self.assertEqual((self.info()['state'], self.rec()['state']), ('active', 'done'))
        self.assertEqual((self.states(), self.rec()['stories']['1']), (states, stories))
        self.assertNotIn(flowreopen.MARK, self.info())

    def test_a_merged_request_starts_no_runner_and_the_flow_stays_done(self):
        self.epic()
        self.seen = cihost.Read('merged')
        self.refused('is merged')
        self.assertEqual(self.info()['state'], 'done')

    def test_a_stopped_flow_and_a_stopped_record_start_no_runner(self):
        self.epic(state='stopped')
        self.refused('is stopped')
        self.epic(record='stopped')
        self.refused('is stopped')

    def test_a_flow_that_is_not_ended_reads_no_request(self):
        self.epic(state='active', record='running')
        with flows.edit_flow(FLOW) as info:
            info['steps']['4']['state'] = 'queued'  # work is left
        self.seen = None
        self.launch()
        self.assertNotIn('reopened', self.info())


class LateLaunch(Case):
    """`launch_supervisor` waits for the flow lock while another launch of the session holds it."""

    def launch_after(self, state):
        """What a launch does that finds this state after its wait; (result, output, starts)."""
        self.write_flow(kind='simple', state='active', steps={}, reopened=self.now)
        sdir = common.state_root() / 'sessions' / '20261224-100000-run-aaaa'
        common.write_json(sdir / 'session.json', {'kind': 'run', 'flow': FLOW})
        common.write_json(sdir / 'state.json', {'status': 'starting'})
        out, got = io.StringIO(), []

        def launch():
            try:
                got.append(sessionlaunch.launch_supervisor(sdir, self.repo, FLOW))
            except SystemExit:
                got.append('refused')
        with mock.patch.object(common, 'LOCK_WAIT_S', 30), contextlib.redirect_stdout(out), \
                mock.patch.object(sessionlaunch, 'start_job') as start:
            with common.file_lock(self.folder / 'flow.lock'):
                thread = threading.Thread(target=launch)
                thread.start()
                time.sleep(0.3)
                self.assertEqual(got, [])
                common.write_json(sdir / 'state.json', state)
            thread.join(30)
        self.assertTrue((sdir / 'session.json').is_file())
        return got[0], out.getvalue(), start.call_count

    def test_a_supervisor_that_registered_gets_no_second_one(self):
        self.assertEqual(self.launch_after({'status': 'running', 'pid': os.getpid()}),
                         (None, '', 0))

    def test_a_launch_that_failed_in_the_meantime_gives_its_reason(self):
        got, out, starts = self.launch_after({'status': 'failed', 'last_error': 'no job manager'})
        self.assertEqual((got, starts), ('refused', 0))
        self.assertIn('no job manager', out)


class Unstarted(CommandCase):
    """A run of an ended SIMPLE flow: a kill after the record names it and before its supervisor
    starts. One pass of a new conductor follows. The job of the supervisor is a fake."""

    RUN = '20261224-100000-run-aaaa'

    def setUp(self):
        super().setUp()
        self.repo = os.path.realpath(self.repo)
        self.jobs, self.job_fails = [], False
        for target, name, new in (
                (sessionlaunch, 'start_job', self.start_job),
                (watchdogjob, 'session_start', mock.Mock()),
                (sessions, 'require_tools', mock.Mock(return_value='/fake/ralphex')),
                (common, 'git_root', lambda: self.repo),
                (conductor.Conductor, 'run', lambda conductor_: self.one_pass(conductor_))):
            patcher = mock.patch.object(target, name, new)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(os.chdir, os.getcwd())
        self.sdir = common.state_root() / 'sessions' / self.RUN

    def start_job(self, sdir, repo, force=None):
        """The supervisor registers, or it exits first."""
        self.jobs.append(sdir.name)
        if not self.job_fails:
            common.write_json(sdir / 'state.json', {
                'status': 'running', 'pid': os.getpid(), 'pid_token': common.own_token()})
        return mock.Mock(method='popen', attempts=[], pid=1,
                         poll=lambda: 1 if self.job_fails else None)

    def one_pass(self, conductor_):
        self.addCleanup(conductor_.leases.close)
        raise OnePass(conductor_.step())

    def conduct(self):
        """`flow conduct` with one pass: its result, or None when the conductor goes on."""
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return conductentry.conduct(FLOW, 'watchdog')
        except OnePass as end:
            return end.args[0]

    def killed_launch(self, point):
        """The user starts a new run of the ended flow; a kill comes at the crash point."""
        self.write_flow(kind='simple', state='done', steps={}, task='x', publish_choice='pr',
                        publish={'pr': PR, 'session': 'old', 'done': True})
        conductrec.update(FLOW, state='done', step='done', stories={'simple': {
            'stage': 'publish', 'run_session': 'old', 'plan_file': 'docs/plans/p.md',
            'published': {'pr': PR}}})
        common.write_json(self.sdir / 'session.json', {
            'kind': 'run', 'flow': FLOW, 'repo': self.repo, 'target': 'docs/plans/p.md',
            'argv': ['ralphex'], 'cli_args': [], 'created': self.now})
        common.write_json(self.sdir / 'state.json', {'status': 'starting', 'seq': 0, 'events': []})

        def crash(name):
            if name == point:
                raise Killed()
        with mock.patch.object(common, 'crash_point', crash), self.assertRaises(Killed):
            sessionlaunch.launch_supervisor(self.sdir, self.repo, FLOW)
        self.assertEqual((self.jobs, self.rec()['stories']['simple']['run_session']),
                         ([], self.RUN))

    def status(self):
        return common.read_json(self.sdir / 'state.json')['status']

    def asked(self):
        return [q for q in flows.flow_questions(FLOW) if q['state'] == 'open']

    def test_the_runner_starts_one_time(self):
        for point in ('reopen.record', 'reopen.flow'):
            with self.subTest(point=point):
                self.jobs.clear()
                self.killed_launch(point)
                for _ in range(3):
                    self.assertIsNone(self.conduct())
                self.assertEqual((self.jobs, self.status()), ([self.RUN], 'running'))
                self.assertEqual((self.info()['state'], self.rec()['state'], self.asked()),
                                 ('active', 'waiting', []))

    def test_nothing_starts_when_the_final_request_is_merged(self):
        self.seen = cihost.Read('open')
        for point in ('reopen.record', 'reopen.flow'):
            with self.subTest(point=point):
                self.killed_launch(point)
                self.seen = cihost.Read('merged')
                with mock.patch.object(reportmodel, 'begin') as model:
                    for _ in range(2):
                        self.assertIn(self.conduct()['conductor'], ('done', 'idle'))
                model.assert_not_called()  # and no report model: this end has no new work
                self.assertEqual((self.jobs, self.asked()), ([], []))
                self.assertEqual((self.info()['state'], self.rec()['state']), ('done', 'done'))
                self.assertNotIn(flowreopen.MARK, self.info())
                self.assertIsNone(conductwatch.work_left(FLOW)[1])
                self.seen = cihost.Read('open')

    def test_nothing_starts_after_a_published_run_whose_request_is_merged(self):
        """A kill came at the start of a newer run, before the record named it."""
        self.seen = cihost.Read('open')
        self.killed_launch('reopen.flow')
        old = self.sdir.with_name('old')
        common.write_json(old / 'session.json', {'kind': 'run', 'flow': FLOW, 'repo': self.repo,
                                                 'target': 'docs/plans/p.md', 'created': self.now - 9})
        common.write_json(old / 'state.json', {'status': 'done', 'pid': 99_999_999})
        self.write_flow(kind='simple', state='active', steps={}, task='x', publish_choice='pr',
                        reopened=self.now, publish={'pr': PR, 'session': 'old', 'done': True})
        conductrec.update_story(FLOW, 'simple', stage='publish', run_session='old',
                                published={'pr': PR})
        self.seen = cihost.Read('merged')
        for _ in range(2):
            self.assertIn(self.conduct()['conductor'], ('done', 'idle'))
        self.assertEqual((self.jobs, self.asked(), self.info()['state']), ([], [], 'done'))

    def test_a_late_supervisor_of_a_merged_flow_finds_the_end_of_its_session(self):
        self.killed_launch('reopen.flow')
        self.seen = cihost.Read('merged')
        self.conduct()
        self.assertEqual(self.status(), 'stopped')  # `SupervisorCore.register` leaves it alone

    def test_a_supervisor_that_registers_first_keeps_the_flow_open(self):
        self.killed_launch('reopen.flow')
        self.seen = cihost.Read('merged')
        real = flowdone.close_run

        def close_run(flow, why, unless):
            self.start_job(self.sdir, self.repo)
            return real(flow, why, unless=unless)
        with mock.patch.object(flowdone, 'close_run', close_run):
            self.assertIsNone(self.conduct())
        self.assertIsNone(self.conduct())
        self.assertEqual((self.info()['state'], self.status(), len(self.jobs)),
                         ('active', 'running', 1))

    def test_a_start_that_fails_asks_and_try_again_starts_it(self):
        self.killed_launch('reopen.flow')
        self.job_fails = True
        for _ in range(2):
            self.assertIsNone(self.conduct())
        [q] = self.asked()
        self.assertIn('could not start the run', q['question'])
        self.assertEqual((self.jobs, self.status()), ([self.RUN], 'failed'))
        self.job_fails = False
        questions.answer(q['qid'], choice=q['options'].index('Try again') + 1)
        for _ in range(2):
            self.assertIsNone(self.conduct())
        self.assertEqual((self.jobs, self.status(), self.asked()),
                         ([self.RUN] * 2, 'running', []))

    def test_a_request_that_cannot_be_read_asks_and_starts_nothing(self):
        self.killed_launch('reopen.flow')
        self.seen = None
        self.assertIsNone(self.conduct())
        self.assertEqual((len(self.asked()), self.jobs, self.info()['state']), (1, [], 'active'))


if __name__ == '__main__':
    unittest.main()

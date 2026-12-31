"""conductstory: the story stages of the conductor (Story 11).

The classes start no process. They call `conductstory.advance` in this process over the fixture of
test_autopilot_conductor: a complex flow, a conductor object and `design start` as a fake that
queues the stories of the epic. The epic has three stories: A (1), B (2, needs A) and C (3).
`steps.open_step`, `plancmd.start_plan` and `runcmd.start_run` are fakes that write the session
folders by hand, as the real ones do through the supervisor. A plan session that shows a prompt is
a `Supervisor` object with a fake runner. `wake.deliver` refuses each call. `Scenario` is the
scenario of "Done when" of Story 11 from end to end.
"""
import contextlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    askdeadline, changeapply, changes, common, conductlaunch, conductprompt, conductrec,
    conductstart, conductstop, conductstory, control, decidebudget, flowcmd, flowresume, flows,
    journal, plancmd, procinfo, questions, runcmd, sessionlaunch, steps, timing)
import test_autopilot_conductor as conductor_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import Killed, timer_answer  # noqa: E402
from test_autopilot_design import COMPLETE  # noqa: E402

EPIC = conductor_tests.EPIC
DAY = 24 * 3600
# A (1) and C (3) have no dependency; B (2) needs A
STORIES = re.sub(r'### Story 1 .*?(?=## 5\.)', '''### Story 1 — Crawler catalog
**Depends on:** none

- **Done when:** the crawler reads its channels from the database.

### Story 2 — Digest setups
**Depends on:** 1

- **Done when:** the seeded setup holds every current source.

### Story 3 — User service
**Depends on:** none

- **Done when:** one login gives one user.

''', COMPLETE, flags=re.S)
PLAN_REL = 'docs/plans/20261210-story.md'
PLAN_TEXT = '# Plan: Catalog\n\n### Task 1: one\n\n- [ ] a\n\n### Task 2: two\n\n- [ ] b\n'
NO_TASKS = '# Notes\n\nno tasks here\n'


class StoryCase(conductor_tests.ConductCase):
    """The flow after `design start`: three queued stories, fake starts of the story stages."""

    def setUp(self):
        super().setUp()
        self.opens, self.plans, self.runs, self.stops = [], [], [], []
        self.open_error = None
        self.sups = {}
        # a fake session has the pid of this process: a real stop would kill the test
        for target, name, value in ((steps, 'open_step', self.fake_open),
                                    (plancmd, 'start_plan', self.fake_plan),
                                    (runcmd, 'start_run', self.fake_run),
                                    (control, 'stop_session', self.fake_stop)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.epic(STORIES)
        self.fake_start(self.flow, EPIC, str(self.repo))
        self.started.clear()
        self.count = 0

    # the fakes of the starts --------------------------------------------------------------------

    def new_id(self, kind, sid):
        self.count += 1
        return f'20261210-12{self.count:02d}00-{kind}-s{sid}n{self.count}'

    def session(self, name, kind, sid, repo, **meta):
        sdir = self.state / 'sessions' / name
        (sdir / 'inbox').mkdir(parents=True)
        common.write_json(sdir / 'session.json', {
            'kind': kind, 'target': f'story {sid}', 'repo': str(repo), 'argv': ['ralphex'],
            'flow': self.flow, 'step': sid, 'queue_prompts': True,
            'policy': timing.load_policy(), 'created': common.now(), **meta})
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': os.getpid(),
                                                'seq': 0, 'events': []})
        return name

    def fake_open(self, flow, sid):
        """`design worktree`: the story goes to planning and gets a worktree folder."""
        self.opens.append(sid)
        if self.open_error:
            raise self.open_error
        wt = Path(self.tmp.name) / 'wt' / sid
        wt.mkdir(parents=True, exist_ok=True)
        flows.set_step(flow, sid, 'planning', reason='design worktree: the story starts')
        flows.record_step(flow, sid, worktree=str(wt), branch=f'story/{sid}')
        return {'flow': flow, 'step': sid, 'worktree': str(wt), 'reused': False}

    def fake_plan(self, flow, sid, cli_args=(), max_restarts=2, report=False, desc=None,
                  no_context=False, block=''):
        """`plancmd.start_plan`: a plan session of the story in the folder of the call."""
        self.assertFalse(report)
        name = self.session(self.new_id('plan', sid), 'plan', sid, os.getcwd())
        self.plans.append((sid, name, Path.cwd().resolve()))
        return name

    def fake_run(self, flow, sid, plan, cli_args=(), max_restarts=5):
        """`runcmd.start_run`: a run session, and the story `running` with it."""
        name = self.session(self.new_id('run', sid), 'run', sid, os.getcwd(), target=plan)
        self.runs.append((sid, plan, Path.cwd().resolve()))
        flows.set_step(flow, sid, 'running', plan=plan, session=name)
        return {'session': name, 'step': sid}

    def fake_stop(self, sdir, after_task=False, cancel=False, by='user', reason=None):
        """`control.stop_session`: the session ends `stopped`; the call is recorded."""
        self.stops.append(Path(sdir).name)
        st = common.read_json(Path(sdir) / 'state.json')
        # the real stop kills the runner child that it reads
        common.write_json(Path(sdir) / 'state.json',
                          dict(st, status='stopped', child_pid=None, child_token=None))
        return {'ok': True, 'session': Path(sdir).name, 'status': 'stopped'}

    # helpers ------------------------------------------------------------------------------------

    def advance(self):
        info = flows.load_flow(self.flow)
        return conductstory.advance(self.conductor, self.record(), info)

    def story(self, sid):
        return conductrec.story(self.record(), sid)

    def states(self):
        return {sid: s.get('state') for sid, s in flows.load_flow(self.flow)['steps'].items()}

    def worktree(self, sid):
        return Path(flows.load_flow(self.flow)['steps'][sid]['worktree'])

    def end(self, name, status='done', **fields):
        sdir = self.state / 'sessions' / name
        st = common.read_json(sdir / 'state.json')
        st.update(status=status, waiting=None, **fields)
        common.write_json(sdir / 'state.json', st)

    def end_plan(self, sid, text=PLAN_TEXT, rel=PLAN_REL):
        """The plan session of story sid writes its plan file and ends done."""
        path = self.worktree(sid) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        self.end(self.story(sid)['plan_session'], plan_file=rel)

    def resume(self, old, kind):
        """`AP resume` of old: a new session with `restore_from`."""
        meta = common.read_json(self.state / 'sessions' / old / 'session.json')
        name = self.new_id(kind, meta['step'])
        self.session(name, kind, meta['step'], meta['repo'], restore_from=old)
        return name

    def to_run(self, sid='1'):
        """Advance story sid (and the others) to the start of its run."""
        self.advance()  # the worktrees
        self.advance()  # the plan sessions
        self.end_plan(sid)
        self.advance()  # the plan check
        self.advance()  # the run
        return self.story(sid)['run_session']

    def story_asks(self):
        return [q for q in flows.flow_questions(self.flow) if q.get('from') == 'driver'
                and q.get('decision') == conductstory.ASK_KEY and ' story ' in q['question']]

    def answer(self, q, option):
        questions.answer(q['qid'], choice=q['options'].index(option) + 1)

    def flow_resume(self):
        """`flow resume`, with no resume of a session (test_autopilot_flow_resume has it)."""
        done = {'resumed': [], 'refused': []}
        with mock.patch.object(flowresume, 'finish', return_value=done), \
                mock.patch.object(conductlaunch, 'start', return_value={'method': 'popen'}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(flowresume.resume_flow(self.flow)['state'], 'active')


class AfterResume(StoryCase):
    """An epic that `flow stop` held, after `flow resume`."""

    def test_a_queued_story_starts_when_its_dependency_is_done(self):
        run = self.to_run('1')  # story 3 plans, story 2 needs story 1
        plan = self.story('3')['plan_session']
        with mock.patch.object(flowcmd, 'stop_session', self.fake_stop), \
                contextlib.redirect_stdout(io.StringIO()):
            flowcmd.stop_flow(self.flow)
        self.assertEqual(flows.load_flow(self.flow)['state'], 'stopped')
        self.flow_resume()
        self.resume(run, 'run')  # as `flowresume.finish` does
        self.resume(plan, 'plan')
        self.assertIsNone(self.advance())
        self.assertEqual(self.states(), {'1': 'running', '2': 'queued', '3': 'planning'})
        with flows.edit_flow(self.flow) as info:  # what `design merge` writes
            info['steps']['1']['state'] = 'done'
        self.advance()
        self.assertEqual(self.states()['2'], 'planning')
        self.assertEqual([self.opens.count(sid) for sid in '123'], [1, 1, 1])


class Restarts(StoryCase):
    """A kill between a start and the record write starts nothing twice."""

    def test_an_open_run_journal_is_finished_before_the_run_is_adopted(self):
        run = self.to_run('1')
        conductrec.update_story(self.flow, '1', run_session=None)  # a kill before the record
        path = journal.ops_dir(flow=self.flow) / 'run-step-1.json'
        common.write_json(path, {'kind': 'run-step', 'key': '1', 'started': 1, 'done': {}})
        calls = []

        def finish(flow, sid, plan, cli_args=(), max_restarts=5):
            calls.append(sid)
            path.unlink()  # `run --step` finishes its journal and names the same run
            return {'session': run, 'step': sid, 'resumed': True}
        with mock.patch.object(runcmd, 'start_run', finish):
            self.advance()
        self.assertEqual((calls, path.exists(), self.story('1')['run_session']),
                         (['1'], False, run))

    def requeue_old_plan(self, state, **meta):
        """Story 1 is queued again while its old plan session has this state.json."""
        self.advance()  # the worktrees
        self.advance()  # the plan sessions
        old = self.story('1')['plan_session']
        sdir = self.state / 'sessions' / old
        common.write_json(sdir / 'state.json', dict(state, seq=0, events=[]))
        if meta:
            common.write_json(sdir / 'session.json',
                              dict(common.read_json(sdir / 'session.json'), **meta))
        flows.set_step(self.flow, '1', 'queued', reason='a retry of the user')
        return old, sdir

    def test_a_stopped_session_whose_runner_was_never_recorded_is_not_superseded(self):
        dead = subprocess.Popen([sys.executable, '-c', 'pass'])
        dead.wait()
        # an earlier stop ended the session and kept `spawning`: `unfinished` skips it
        old, _ = self.requeue_old_plan({'status': 'stopped', 'pid': dead.pid, 'spawning': True,
                                        'child_pid': None})
        with mock.patch.object(control, 'refuse_unrecorded_runner',
                               side_effect=flows.FlowError('a runner runs')) as refuse:
            self.advance()
        refuse.assert_called_once()
        self.assertEqual((self.stops, self.story('1')['plan_session']), ([], old))
        self.advance()  # no such runner now
        self.assertIsNone(self.story('1')['plan_session'])

    def test_a_session_whose_state_is_lost_holds_the_story_only_while_it_can_run(self):
        for name in ('missing', 'damaged'):
            with self.subTest(name):
                old, sdir = self.requeue_old_plan(
                    {'status': 'running'}, created=common.now() - sessionlaunch.REGISTER_WAIT_S - 1)
                (sdir / 'state.json').unlink()
                if name == 'damaged':
                    (sdir / 'state.json').write_bytes(b'')
                supervisor = [(7, f'python3 autopilot.py _supervise {sdir}')]
                with mock.patch.object(procinfo, 'process_list', return_value=supervisor):
                    self.advance()
                self.assertEqual(self.story('1')['plan_session'], old)
                with mock.patch.object(procinfo, 'process_list', return_value=[(1, 'init')]):
                    self.advance()
                self.assertNotEqual(self.story('1')['plan_session'], old)
                self.assertIn(old, self.story('1')['superseded'])


class Requeue(StoryCase):
    """A story that the user queues again: its done run goes on, and other work starts again."""

    def queue_again(self, status='done'):
        """The run of story 1 ended with this status, the story ended, and the user queues it again.
        The story record before that."""
        run = self.to_run('1')
        self.end(run, status=status)
        flows.set_step(self.flow, '1', 'failed', reason='by hand')
        self.advance()
        self.assertEqual(self.story('1')['stage'], 'ended')
        before = self.story('1')
        flows.set_step(self.flow, '1', 'queued')
        return before

    def starts(self):
        """The plans and the runs of story 1 so far."""
        return [sum(sid == '1' for sid, *_ in found) for found in (self.plans, self.runs)]

    def assert_resumed(self, before):
        after = self.story('1')
        self.assertEqual((after['stage'], after['resume'], self.states()['1']),
                         ('ran', False, 'running'))
        for key in ('plan_session', 'plan_file', 'run_session', 'superseded'):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual((self.starts(), self.stops), ([1, 1], []))

    def assert_new_plan(self, before):
        self.advance()
        after = self.story('1')
        self.assertEqual((after['stage'], after['run_session'], self.starts()), ('plan', None, [2, 1]))
        self.assertNotEqual(after['plan_session'], before['plan_session'])
        self.assertIn(before['plan_session'], after['superseded'])

    def test_a_done_run_goes_on_with_no_new_plan_and_no_new_run(self):
        before = self.queue_again()
        self.advance()
        self.assert_resumed(before)
        for state in ('blocked', 'queued'):  # again, with no pass between the two
            flows.set_step(self.flow, '1', state, reason='by hand')
        self.advance()
        self.assert_resumed(before)

    def test_a_resume_waits_for_its_slot(self):
        before = self.queue_again()
        conductrec.update_story(self.flow, '1', stage='run')  # queued again with no pass between
        with mock.patch.object(flows, 'ready_steps', return_value=[]):
            self.advance()
            self.advance()
        self.assertEqual((self.story('1')['stage'], self.story('1')['resume'], self.states()['1']),
                         ('worktree', True, 'queued'))
        self.advance()
        self.assert_resumed(before)

    def test_a_kill_at_each_write_of_the_resume_gives_one_resume(self):
        real_open, real_set = steps.open_step, flows.set_step

        def opened(*args):
            real_open(*args)
            raise Killed('the worktree is open')

        def running(flow, sid, state, **fields):
            real_set(flow, sid, state, **fields)
            if state == 'running':
                raise Killed('the story runs')
        before = self.queue_again()
        for target, name, value, state in ((steps, 'open_step', opened, 'planning'),
                                           (flows, 'set_step', running, 'running')):
            with mock.patch.object(target, name, value), self.assertRaises(Killed):
                self.advance()
            self.assertEqual((self.story('1')['stage'], self.story('1')['resume'],
                              self.states()['1']), ('worktree', True, state))
        self.advance()
        self.assert_resumed(before)
        self.assertEqual(self.opens.count('1'), 2)  # the first start, and one time for the resume

    def test_a_failed_run_gets_a_new_plan(self):
        before = self.queue_again('failed')
        self.advance()
        self.assertFalse(self.story('1')['resume'])
        self.assert_new_plan(before)

    def test_a_plan_after_the_run_shows_new_work(self):
        run = self.queue_again('failed')['run_session']
        self.advance()
        self.advance()  # the new plan session
        self.end(run)
        flows.set_step(self.flow, '1', 'blocked', reason='by hand')
        flows.set_step(self.flow, '1', 'queued')
        self.advance()  # the old run is done now, but the newer plan replaced it
        story = self.story('1')
        self.assertEqual((story['stage'], story['resume'], len(story['superseded'])),
                         ('plan', False, 2))
        flows.set_step(self.flow, '1', 'blocked', reason='by hand')  # before its plan session
        self.advance()
        flows.set_step(self.flow, '1', 'queued')
        self.advance()
        self.assertEqual((self.story('1')['stage'], self.story('1')['resume']), ('plan', False))

    def test_a_run_whose_worktree_and_branch_are_gone_gets_a_new_plan(self):
        before = self.queue_again()
        self.worktree('1').rename(Path(self.tmp.name) / 'moved')
        self.advance()
        self.assert_new_plan(before)

    def change(self):
        return changes.add(self.flow, '1', 'Add a column to the list')['id']

    def route(self):
        """The part of a pass before the stories: the open changes."""
        changeapply.route(self.conductor, self.record(), flows.load_flow(self.flow))

    def test_a_change_request_gets_a_new_plan_that_has_it(self):
        run = self.to_run('1')
        self.end(run)
        flows.set_step(self.flow, '1', 'blocked', reason='by hand')
        self.advance()
        before, cid = self.story('1'), self.change()
        self.route()
        self.assertEqual(changes.view(self.flow, cid)['state'], 'recorded')  # the story is blocked
        flows.set_step(self.flow, '1', 'queued')
        for _ in range(2):
            self.route()
            self.advance()
        self.assertEqual(changes.view(self.flow, cid)['state'], 'applied')
        self.assertIn('Add a column', changes.story_block(self.flow, '1'))
        self.assertNotEqual(self.story('1')['plan_session'], before['plan_session'])
        self.assertEqual(self.starts(), [2, 1])

    def test_a_change_request_during_the_wait_for_a_slot_ends_the_resume(self):
        before = self.queue_again()
        conductrec.update_story(self.flow, '1', stage='run')
        with mock.patch.object(flows, 'ready_steps', return_value=[]):
            self.advance()
            self.assertTrue(self.story('1')['resume'])
            cid = self.change()
            for _ in range(2):
                self.route()
                self.advance()
        story = self.story('1')
        self.assertEqual((story['stage'], story['resume'], story['run_session']),
                         ('worktree', False, None))
        self.assertEqual(changes.view(self.flow, cid)['state'], 'applied')
        self.advance()
        self.assert_new_plan(before)


class Slots(StoryCase):
    def setUp(self):
        super().setUp()
        self.config = Path(self.tmp.name) / 'active.config'  # the fixture reads no config file
        patcher = mock.patch.object(timing, 'autopilot_config_paths',
                                    lambda repo=None: [self.config])
        patcher.start()
        self.addCleanup(patcher.stop)

    def limit(self, value):
        self.config.write_text(f'[epic]\nmax_active_stories = {value}\n', encoding='utf-8')

    def open_worktree(self, step, ready):
        return conductstart.worktree(self.flow, '3', step, self.story('3'), ready,
                                     lambda: self.fail('a full slot is no failed start'))

    def test_a_slot_taken_after_the_ready_list_makes_the_story_wait(self):
        ready = flows.ready_steps(flows.load_flow(self.flow))
        self.assertEqual(ready, ['1', '3'])
        self.limit(1)
        flows.set_step(self.flow, '1', 'planning')
        step = flows.load_flow(self.flow)['steps']['3']
        self.assertIsNone(self.open_worktree(step, ready))
        self.assertEqual((self.opens, self.states()['3'], self.story_asks()),
                         (['3'], 'queued', []))
        self.limit(2)  # a later pass tries again
        self.assertIsNone(self.open_worktree(step, ready))
        self.assertEqual((self.states()['3'], self.story('3')['stage']), ('planning', 'plan'))


class Questions(StoryCase):
    """A refused start or a plan that the runner cannot use: one driver question of the story."""

    def test_a_resume_with_no_answer_cancels_the_question_of_a_failed_plan_session(self):
        self.advance()
        self.advance()
        old = self.story('1')['plan_session']
        self.end(old, status='failed')
        self.advance()
        [q] = self.story_asks()
        new = self.resume(old, 'plan')
        self.advance()
        [q] = self.story_asks()
        self.assertEqual(q['state'], 'cancelled')
        self.advance()
        story = self.story('1')
        self.assertEqual((story['plan_session'], story['ask']), (new, None))
        self.assertEqual([sid for sid, _, _ in self.plans], ['1', '3'])  # no second plan

    def test_a_plan_session_that_ended_on_a_usage_limit_asks_and_its_timer_blocks_one_story(self):
        self.advance()
        self.advance()
        self.end(self.story('1')['plan_session'], status='failed', limit={'handled_by': 'agent'})
        self.assertIsNone(self.advance())
        [q] = self.story_asks()
        self.assertEqual((self.story('1')['ask']['why'], q['options'], q['recommend']['summary']),
                         ('plan', ['Stop the flow', 'Plan again'], 'Stop the flow'))
        timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.advance())
        self.advance()
        self.assertEqual((self.states()['1'], flows.load_flow(self.flow)['state']),
                         ('blocked', 'active'))
        self.assertEqual([sid for sid, _, _ in self.plans], ['1', '3'])  # no new plan

    def test_stop_the_flow_runs_the_stop_path(self):
        self.open_error = flows.FlowError('the epic branch epic/digest is gone')
        self.advance()
        [q, _] = self.story_asks()
        self.answer(q, 'Stop the flow')
        out = self.advance()
        self.assertEqual(out['conductor'], 'stopped')
        self.assertEqual(self.record()['state'], 'stopped')
        self.assertIn(flows.load_flow(self.flow)['state'], flows.STOP_STATES)

    def test_a_refused_plan_start_asks_once(self):
        self.advance()

        def refuse(*args, **kwargs):
            common.die('the flow is stopping')
        with mock.patch.object(plancmd, 'start_plan', refuse), \
                contextlib.redirect_stdout(io.StringIO()):
            self.advance()
            self.advance()
        texts = sorted(q['question'] for q in self.story_asks())
        self.assertEqual(texts, [
            f'The conductor of flow {self.flow} could not start the plan session of story '
            f'{sid}. Stop the flow, or try again?' for sid in ('1', '3')])
        [entry] = self.flow_entries(
            kind='note', text='the conductor could not start the plan session of story 1')
        self.assertEqual(entry['reason'], 'the flow is stopping')


class StoppedRun(StoryCase):
    """A run that `AP stop` ended: its question has no end, and only the owner pauses the flow."""

    def stop_run(self):
        """The run of story 1 is stopped, and story 3 plans: the run and the question about it."""
        run = self.to_run('1')
        self.end(run, status='stopped')
        self.assertIsNone(self.advance())
        [q] = [q for q in self.story_asks() if flows.unanswered(q)]
        return run, q

    def state_of_flow(self):
        return flows.load_flow(self.flow)['state']

    def later(self):
        """The clock of the driver is 30 days later."""
        return mock.patch.object(common, 'now', lambda: time.time() + 30 * DAY)

    def assert_new_question(self, old):
        self.assertIsNone(self.advance())
        asked = self.story('1')['ask']
        self.assertEqual(asked['why'], conductstory.RUN_STOPPED)
        self.assertNotEqual(asked['qid'], old['qid'])

    def test_the_question_stays_open_and_the_other_story_goes_on(self):
        _, q = self.stop_run()
        self.assertEqual(q['options'], [conductstory.STOP_FLOW, conductstory.RESUMED,
                                        conductstory.KEEP_PAUSED])
        self.assertEqual((q['recommend'], q['never']), (None, True))
        self.assertIn(f'continue later with AP flow resume --flow {self.flow}.', q['question'])
        self.assertIn(self.story('1')['run_session'], q['context']['happened'])
        self.assertNotIn(conductstop.BLOCKS_ONLY, q['reason'])
        self.assertNotIn(decidebudget.NO_REPLY, q['reason'])
        questions.shown(q['qid'])
        questions.answer_reply(q['qid'], 'wait')  # more time of the owner gives it no end
        with self.later():
            self.assertEqual(askdeadline.expire(self.flow), [])
        self.end_plan('3')
        self.advance()  # the plan check of story 3
        self.advance()  # its run
        self.assertEqual(self.states(), {'1': 'running', '2': 'queued', '3': 'running'})
        self.assertEqual((self.state_of_flow(), self.story('1')['ask']['qid']),
                         ('active', q['qid']))

    def test_the_answer_of_the_owner_pauses_the_whole_flow(self):
        run, q = self.stop_run()
        plan = self.story('3')['plan_session']
        self.answer(q, conductstory.KEEP_PAUSED)
        out = self.advance()
        self.assertEqual((out['conductor'], self.state_of_flow()), ('quiet', 'paused'))
        self.assertIsNone(self.story('1')['ask'])
        halt = flows.load_flow(self.flow)['halt']
        self.assertEqual((halt['kind'], halt['by']), ('pause', 'user'))
        self.assertIn(plan, halt['sessions'])  # also the runner of the other story
        self.assertNotIn(run, halt['sessions'])
        status = common.read_json(self.state / 'sessions' / plan / 'state.json')['status']
        self.assertEqual(status, 'stopped')

    def test_only_the_owner_pauses_and_another_sender_gets_the_question_again(self):
        _, q = self.stop_run()
        questions.answer(q['qid'], choice=3, by='agent')
        self.assertIsNone(self.advance())
        self.assertEqual((self.state_of_flow(), self.story('1')['ask']), ('active', None))
        self.assert_new_question(q)

    def test_a_refused_pause_asks_again(self):
        _, q = self.stop_run()
        self.answer(q, conductstory.KEEP_PAUSED)
        with mock.patch.object(flowcmd, 'pause_flow', side_effect=common.LockTimeout('busy')):
            self.assertIsNone(self.advance())
        self.assertEqual(self.state_of_flow(), 'active')
        self.assert_new_question(q)

    def test_a_resume_asks_a_new_question_for_the_stopped_run(self):
        _, q = self.stop_run()
        self.answer(q, conductstory.KEEP_PAUSED)
        self.advance()
        self.flow_resume()
        self.assert_new_question(q)
        self.assertEqual(self.state_of_flow(), 'active')

    def test_an_old_pause_answer_does_not_pause_the_resumed_flow(self):
        _, q = self.stop_run()
        self.answer(q, conductstory.KEEP_PAUSED)
        with contextlib.redirect_stdout(io.StringIO()):
            flowcmd.pause_flow(self.flow)  # a pause came before the conductor read the answer
        self.flow_resume()
        self.assert_new_question(q)
        self.assertEqual(self.state_of_flow(), 'active')

    def test_a_kill_right_after_the_question_leaves_it_without_an_end(self):
        run = self.to_run('1')
        self.end(run, status='stopped')
        with mock.patch.object(conductprompt, 'note', side_effect=Killed('asked')), \
                self.assertRaises(Killed):
            self.advance()
        [q] = [q for q in self.story_asks() if flows.unanswered(q)]
        self.assertIsNone(self.story('1')['ask'])
        with self.later():
            self.assertEqual(askdeadline.expire(self.flow), [])
        self.assertIsNone(self.advance())
        self.assertEqual(self.story('1')['ask']['qid'], q['qid'])  # the same question


if __name__ == '__main__':
    unittest.main()

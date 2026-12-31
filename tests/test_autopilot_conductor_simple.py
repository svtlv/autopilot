"""conductsimple: the passes of the conductor over a SIMPLE flow (Story 15): the stage `plan`, and the
end of a flow that nobody can go on with (`NoReply`, and `FailedRun` and `LaterEnd` with the real
publish).
The stages `explain` and `decide` are in test_autopilot_simple_decide, and the change requests of
the user are in test_autopilot_simple_changes.

The classes start no process but Git and the fakes of `ssh` and `gh` (`FailedCase`). They call
`Conductor.step` in this process over a SIMPLE flow. `plancmd.start_plan` is a fake that writes the
session folder by hand, as the supervisor does. A plan session is a `Supervisor` object with a fake
runner (`FakeProc`), so a test makes its prompts.
The decision model is the fake launch of test_autopilot_decision. `wake.deliver` refuses each call.
The real conductor process is in test_autopilot_conductor_simple_proc (INTEGRATION of
scripts/run_tests.py).
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductasks, conductend, conductgiveup, conductor, conductprompt, conductrec, conductsimple,
    conductstop, conductstory, control, finalpr, flowcmd, flowdone, flowreopen, flows, plancmd,
    prhost, publish, questions, remotes, retry, sessions, simplestory, supervisor, timing, wake)
from autopilot_driver.patterns import (  # noqa: E402
    REVIEW_EXTERNAL, REVIEW_PICK_Q, REVIEW_SAME, REVIEW_SKIP)
import test_autopilot_conductor_prompt as prompt_tests  # noqa: E402  (no test runs twice)
import test_autopilot_steps as step_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import FakeProc, Killed, SID, timer_answer  # noqa: E402
from test_autopilot_flows import git  # noqa: E402
from test_autopilot_questions import default_policy  # noqa: E402

TASK = 'add caching'  # the task of the flow that DecideCase makes
SID2 = '20261210-110000-plan-e2e2'
PLAN_REL = 'docs/plans/20261210-cache.md'
PLAN_TEXT = ('# Plan: Add the cache\n\n## Overview\nThe reader gets a cache. It is fast. More text.'
             '\n\n### Task 1: one\n\n- [ ] add the cache\n- [ ] write tests\n')
NO_TASKS = '# Notes\n\nno tasks here\n'


def refuse(name):
    def call(*args, **kwargs):
        raise AssertionError(f'{name} must not run')
    return call


class SimpleCase(prompt_tests.PromptCase):
    """A SIMPLE flow with no session yet, and a conductor object of this process."""

    META, KIND = {'executor': 'claude'}, conductprompt.PLAN

    def setUp(self):
        # the flow of DecideCase is a simple one: no complex flow and no design session
        super(prompt_tests.PromptCase, self).setUp()
        default_policy(self)
        self.ids, self.plans, self.blocks = [SID, SID2], [], []
        for target, name, value in (
                (plancmd, 'start_plan', self.fake_plan),
                (flowcmd, 'stop_session', self.fake_stop),
                (control, 'stop_session', self.fake_stop),  # `conductgiveup`
                (wake, 'deliver', refuse('wake.deliver'))):  # no line for the owner chat
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # no process starts here. This is for a start that a fake misses: never a real user job
        env = mock.patch.dict(os.environ, {'AUTOPILOT_LAUNCH_METHOD': 'popen'})
        env.start()
        self.addCleanup(env.stop)
        conductrec.update(self.flow, pid=os.getpid(), token=common.own_token(), state='running')
        self.new_conductor()

    def new_conductor(self):
        self.conductor = conductor.Conductor(self.flow, 'test')
        self.addCleanup(self.conductor.leases.close)

    # the fakes ----------------------------------------------------------------------------------

    def fake_plan(self, flow, sid, cli_args=(), max_restarts=2, report=False, desc=None,
                  no_context=False, block=''):
        """`plancmd.start_plan` with no story: a plan session of the flow with no `step`."""
        self.assertEqual((flow, sid, report), (self.flow, None, False))
        self.plans.append({'desc': desc, 'cli_args': list(cli_args), 'cwd': Path.cwd().resolve()})
        self.blocks.append(block)  # the change requests of the user
        return self.plan_session(self.ids.pop(0), target=desc)

    def plan_session(self, name, **meta):
        """The folder of a plan session and its `Supervisor` object (self.sup, self.sdir)."""
        self.sdir = self.state / 'sessions' / name
        (self.sdir / 'inbox').mkdir(parents=True)
        common.write_json(self.sdir / 'session.json', {
            'kind': 'plan', **self.META, 'repo': str(self.repo), 'argv': ['ralphex'],
            'flow': self.flow, 'queue_prompts': True, 'policy': timing.load_policy(),
            'created': common.now(), **meta})
        self.sup = supervisor.Supervisor(self.sdir)
        self.addCleanup(self.sup.log.close)
        self.sup.proc = FakeProc()
        self.sup.state['plan_file'] = PLAN_REL  # the reviewer pick reads it
        self.sup.save()
        return name

    @staticmethod
    def fake_stop(sdir, after_task=False, by='user', reason=None):
        st = common.read_json(Path(sdir) / 'state.json', {}) or {}
        common.write_json(Path(sdir) / 'state.json', dict(st, status='stopped'))
        return {'session': Path(sdir).name, 'stopped': True}

    # helpers ------------------------------------------------------------------------------------

    def step(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.conductor.step()

    def story(self):
        return conductrec.story(self.record(), simplestory.SIMPLE_ID)

    def write_plan(self, text=PLAN_TEXT, path=None):
        path = path or self.repo / PLAN_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def end_session(self, status='done', sdir=None, **fields):
        sdir = sdir or self.sdir
        st = common.read_json(sdir / 'state.json')
        common.write_json(sdir / 'state.json', dict(st, status=status, waiting=None, **fields))

    def given(self, text=PLAN_TEXT, path=None):
        """The flow started with a plan file: `flow start --plan <file>`."""
        path = self.write_plan(text, path)
        self.edit_flow_json(self.flow, plan=str(path.resolve()))
        return path

    def asks(self):
        return [q for q in flows.flow_questions(self.flow) if q.get('from') == conductrec.LABEL
                and q.get('decision') == conductstory.ASK_KEY]

    def answer(self, q, option):
        questions.answer(q['qid'], choice=q['options'].index(option) + 1)

    def kill_on(self, field):
        """update_story raises Killed once, when it writes field."""
        real, killed = conductrec.update_story, []

        def update(flow, sid, **fields):
            if field in fields and not killed:
                killed.append(field)
                raise Killed(field)
            return real(flow, sid, **fields)
        patcher = mock.patch.object(conductrec, 'update_story', update)
        patcher.start()
        self.addCleanup(patcher.stop)


class Prompts(SimpleCase):
    """Each prompt of the plan session goes to conductprompt with the kind PLAN."""

    PICK = {'kind': 'choice', 'question': REVIEW_PICK_Q,
            'options': [REVIEW_EXTERNAL, REVIEW_SAME, REVIEW_SKIP], 'free_text': False}

    def setUp(self):
        super().setUp()
        self.step()  # the plan session

    def test_a_rule_of_the_user_answers_the_review_pick(self):
        common.log_decision(common.flow_dir(self.flow), kind='decision', by='user',
                            text='rule: skip-plan-review')
        self.ask(self.PICK)
        self.assertIsNone(self.step())
        [message] = self.inbox()
        self.assertEqual((message['summary'], message['by']), (REVIEW_SKIP, 'autopilot'))
        self.assertEqual((self.launch.calls, self.asks()), ([], []))  # no model, no question


class NoReply(SimpleCase):
    """No other story can go on in a SIMPLE flow, so a question recommends the option that goes on, and
    a timer takes it one time. Then the flow ends. Only the user stops it."""

    ALL = {**conductstory.ASKS, **conductsimple.ASKS}
    GOES_ON = {**dict.fromkeys(('plan-start', 'run-start', 'no-place', 'publish', 'run-failed',
                                'worktree', 'branch-gone'), conductstory.TRY_AGAIN),
               **dict.fromkeys(('plan', 'plan-file', 'plan-revise'), conductstory.PLAN_AGAIN)}
    NONE = ('run-budget', 'run-stopped')  # only the owner resumes such a run

    def failed_plan(self):
        self.step()  # the plan session
        self.end_session('failed')
        self.step()
        [q] = self.asks()
        return q

    def recommended(self, why):
        """The recommended option of the question `why`, or None. The question ends then."""
        self.assertIsNone(conductstory.ask(self.conductor, simplestory.SIMPLE_ID, why, asks=self.ALL))
        q = conductprompt.find_question(self.flow, self.story()['ask']['qid'])
        questions.cancel(self.flow, 'the test ends it', qid=q['qid'])
        self.assertEqual(q['options'][0], conductstory.STOP_FLOW)
        self.assertNotIn(conductstop.BLOCKS_ONLY, q['reason'])
        return q['recommend'] and q['recommend']['summary']

    def test_each_question_recommends_the_option_that_goes_on(self):
        self.assertEqual({*self.GOES_ON, *self.NONE}, {*self.ALL})
        for why in self.GOES_ON:
            with self.subTest(why=why):
                self.assertEqual(self.recommended(why), self.GOES_ON[why])
        for why in self.NONE:
            with self.subTest(why=why):
                self.assertIsNone(self.recommended(why))
        self.edit_flow_json(self.flow, task=None)  # a new plan session needs the task
        for why in self.GOES_ON:
            with self.subTest(why=why, task=None):
                option = self.GOES_ON[why]
                self.assertEqual(self.recommended(why),
                                 option if option == conductstory.TRY_AGAIN else None)

    def test_no_question_comes_again_after_the_timer_took_its_option(self):
        for why in self.GOES_ON:
            with self.subTest(why=why):
                conductrec.update_story(self.flow, simplestory.SIMPLE_ID, ask=None,
                                        taken=(why, 'auto'))
                self.assertIsNone(conductstory.ask(self.conductor, simplestory.SIMPLE_ID, why,
                                                   asks=self.ALL))
                self.assertEqual((self.record()['given_up']['cause'], self.asks()), (why, []))
                conductrec.update(self.flow, given_up=None)

    def test_the_timer_takes_one_new_plan_session_and_a_second_failure_ends_the_flow(self):
        q = self.failed_plan()
        self.assertEqual(q['recommend']['summary'], conductstory.PLAN_AGAIN)
        timer_answer(self.flow, q['qid'])
        for _ in range(2):
            self.assertIsNone(self.step())
        self.assertEqual((len(self.plans), self.story()['plan_session']), (2, SID2))
        self.end_session('failed')
        self.assertIsNone(self.step())
        self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual(len(self.asks()), 1)  # no second question
        self.assert_incomplete('plan', 'start a new flow for the task')

    def test_the_owner_pauses_the_flow_from_the_question_of_a_stopped_run(self):
        conductrec.update_story(self.flow, simplestory.SIMPLE_ID, stage='run', run_session='r1')
        self.assertIsNone(conductstory.ask(self.conductor, simplestory.SIMPLE_ID,
                                           conductstory.RUN_STOPPED, asks=self.ALL))
        [q] = self.asks()
        self.assertEqual((q['recommend'], q['never']), (None, True))
        self.assertIn(f'AP flow resume --flow {self.flow}.', q['question'])
        self.answer(q, conductstory.KEEP_PAUSED)
        self.assertEqual(self.step()['conductor'], 'quiet')
        self.assertEqual((flows.load_flow(self.flow)['state'], self.story()['ask']),
                         ('paused', None))

    def assert_incomplete(self, cause, action):
        """The flow is `done` with no result, and one problem says what the owner does."""
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], info['result'], self.record()['state']),
                         ('done', 'incomplete', 'done'))
        [found] = retry.problems(self.flow).values()
        self.assertEqual((found['class'], found['subject'], found['cause']),
                         ('question', simplestory.SIMPLE_ID, cause))
        self.assertIn(action, found['action'])

    def test_a_free_reply_is_try_again_and_the_stop_answer_of_the_user_stops_the_flow(self):
        q = self.failed_plan()
        questions.answer(q['qid'], text='the checkout is fine now')
        self.assertIsNone(self.step())  # `Try again`: the plan session is still failed
        self.assertIsNone(self.step())
        [old, new] = self.asks()
        self.assertEqual((old['state'], new['recommend']['summary']),
                         ('answered', conductstory.PLAN_AGAIN))
        self.answer(new, conductstory.STOP_FLOW)
        self.assertEqual(self.step()['conductor'], 'stopped')

    def test_an_old_question_that_the_timer_answered_ends_the_flow_with_no_result(self):
        self.step()
        self.end_session('failed')
        old = questions.add(self.flow, conductrec.LABEL,
                            conductasks.stage_text('plan', self.flow, simplestory.SIMPLE_ID,
                                                  self.sdir.name),
                            'the plan session ended with no plan', conductstory.ASK_KEY,
                            options=[conductstory.STOP_FLOW, conductstory.PLAN_AGAIN],
                            kind='choice', recommend=1)  # a question of an older version
        self.step()  # it finds the open question with the same text
        self.assertEqual(self.story()['ask']['qid'], old['qid'])
        timer_answer(self.flow, old['qid'])
        self.assertIsNone(self.step())  # the stop of the timer is no stop of the flow
        self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual(len(self.asks()), 1)  # no second question
        self.assert_incomplete(old['qid'], 'start a new flow for the task')


class FailedCase(SimpleCase, step_tests.EpicRepo):
    """A flow with a run that ended, and the real publish: a bare remote and the fake `gh` of
    test_autopilot_steps, which keeps its requests."""

    RUN, NEWER = '20261210-120000-run-r1r1', '20261210-130000-run-r2r2'
    REPORT = '20261210-140000-report-r3r3'
    BRANCH = 'feature/cache'

    def setUp(self):
        super().setUp()
        os.environ.pop(conductend.SWITCH, None)  # the publish is on. The fence puts it back
        autopilot_fence.limits(self, publish_retry_delay='0s')
        self.prs = Path(self.tmp.name) / 'prs.json'
        env = mock.patch.dict(os.environ, {'FAKE_PR_STATE': str(self.prs)})
        env.start()
        self.addCleanup(env.stop)
        self.env['FAKE_PR_STATE'] = str(self.prs)  # of a driver command

    def run_session(self, status='failed', choice=None, commit=True):
        """The run RUN on its branch in the flow repository, after its end."""
        if choice:
            flowcmd.set_publish_choice(self.flow, choice)
        git(self.repo, 'checkout', '-qb', self.BRANCH)
        if commit:
            self.work(self.repo, {'src/cache.py': 'cache = {}\n'})
        self.new_run(self.RUN, status)
        conductrec.update_story(self.flow, simplestory.SIMPLE_ID, stage='run', plan_file=PLAN_REL,
                                run_session=self.RUN, title='Add the cache')

    def new_run(self, name, status):
        self.plan_session(name, kind='run', target=PLAN_REL, start_branch=self.branch,
                          argv=['ralphex', '--branch', self.BRANCH, PLAN_REL], cli_args=[])
        self.end_session(status, pid=os.getpid())

    @staticmethod
    def set_kind(sdir, kind):
        path = sdir / 'session.json'
        common.write_json(path, dict(common.read_json(path), kind=kind))

    def ask_run(self, why='run-failed'):
        """The driver question about the run; its id."""
        self.assertIsNone(conductstory.ask(self.conductor, simplestory.SIMPLE_ID, why, self.RUN))
        return self.story()['ask']['qid']

    def fails_again(self):
        """The timer took `Try again`, and the run failed again."""
        timer_answer(self.flow, self.ask_run())
        self.assertIsNone(self.step())
        self.assertIsNone(conductstory.ask(self.conductor, simplestory.SIMPLE_ID, 'run-failed',
                                           self.RUN))
        self.assertTrue(self.record()['given_up'])

    def creates(self):
        return [call for call in self.gh() if call[:2] == ['pr', 'create']]

    def writes(self):
        """The calls that wrote the text or the draft state of a request."""
        return [call for call in self.gh() if call[0] == 'api' or call[:2] == ['pr', 'ready']]

    def request(self):
        [found] = json.loads(self.prs.read_text(encoding='utf-8'))
        return found

    def assert_draft(self, *texts):
        """The request is a draft, and its text starts with one marked part that has these texts."""
        found = self.request()
        self.assertTrue(found['draft'])
        self.assertTrue(found['body'].startswith(f'{finalpr.START}\n**{finalpr.WARNING}.**'))
        self.assertEqual(found['body'].count(finalpr.START), 1)
        marked, _, rest = found['body'].partition(finalpr.END)
        for text in texts:
            self.assertIn(text, marked)
        self.assertIn('Add the cache', rest)

    def problems(self):
        return {found['class']: found for found in retry.problems(self.flow).values()}

    def assert_ended(self, pushed, *classes):
        """The flow is `done`, `incomplete`, with one open problem of each class; the branch of the
        run is on the remote when pushed."""
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], info['result'], self.record()['state']),
                         ('done', 'incomplete', 'done'))
        self.assertEqual({found['class']: found['state']
                          for found in retry.problems(self.flow).values()},
                         dict.fromkeys(classes, retry.OPEN))
        self.assertEqual(len(retry.problems(self.flow)), len(classes))
        self.assertEqual(self.remote_sha(self.BRANCH),
                         git(self.repo, 'rev-parse', self.BRANCH) if pushed else None)

    def killed_at(self, point):
        """A kill at a crash point, or before the write of the story field `published`."""
        def kill(name):
            if name == point:
                raise Killed(name)
        real = conductrec.update_story

        def update(flow, sid, **fields):
            if fields.get(point):
                raise Killed(point)
            return real(flow, sid, **fields)
        return mock.patch.object(common, 'crash_point', kill) if '.' in point \
            else mock.patch.object(conductrec, 'update_story', update)


class FailedRun(FailedCase):
    """The end of a flow whose run did not end `done`."""

    def test_the_choice_pr_opens_a_draft(self):
        self.run_session(choice='pr')
        self.fails_again()
        self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(True, 'question')
        [create] = self.creates()
        self.assertIn('--draft', create)
        url = flows.load_flow(self.flow)['publish']['pr']
        published = self.story()['published']
        self.assertEqual((published['pr'], published['pushed']), (url, True))
        [line] = [e for e in common.read_jsonl(self.sdir / 'decisions.jsonl') if url in e['text']]
        self.assertIn(publish.NOT_ENDED, line['text'])
        self.assertIn(f'AP resume {self.RUN}', self.problems()['question']['action'])
        self.assertEqual(flows.load_flow(self.flow)['publish_choice'], {'mode': 'pr', 'draft': False})
        self.assert_draft('**the flow**: `the flow ended with no result', f'AP resume {self.RUN}')
        self.assertNotIn('Draft because', self.request()['body'])  # it would stay in the text

    def test_the_choice_push_pushes_the_branch_with_no_request(self):
        self.run_session(choice='push')
        self.fails_again()
        self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(True, 'question')
        self.assertEqual((self.creates(), self.story()['published']['pushed']), ([], True))
        self.assertEqual(self.writes(), [])

    def test_the_choice_off_publishes_nothing(self):
        self.run_session(choice='off')
        self.fails_again()
        self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(False, 'question')
        self.assertEqual(self.creates(), [])

    def test_a_run_with_no_commit_has_nothing_to_publish(self):
        self.run_session(commit=False)
        self.fails_again()
        self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(False, 'question')
        self.assertEqual(self.creates(), [])

    def stopped_run(self, by=None):
        """A run that ended `stopped`, and the end of the flow with no reply. by: who asked for the
        stop after the task; None: a stop at once, which has no line in the log."""
        self.run_session('stopped')
        if by:
            self.end_session('stopped', stopped_after=True)
            common.log_decision(self.sdir, kind='decision', by=by, reason=None,
                                text='stop after the current task')
        questions.cancel(self.flow, 'no reply', qid=self.ask_run('run-stopped'))
        self.assertIsNone(self.step())
        self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual(self.problems()['question']['action'], f'AP resume {self.RUN}')

    def test_a_run_that_the_owner_stopped_gets_no_publish(self):
        self.stopped_run()
        self.assert_ended(False, 'question')
        self.assertEqual((self.creates(), self.story()['published']), ([], None))

    def test_a_run_that_the_owner_stopped_after_its_task_gets_no_publish(self):
        self.stopped_run('user')
        self.assert_ended(False, 'question')
        self.assertEqual(self.creates(), [])

    def test_a_run_that_a_change_request_stopped_gets_a_draft(self):
        """The resume of the batch failed, so the stop is not the one of the owner."""
        self.stopped_run('autopilot')
        self.assert_ended(True, 'question')
        self.assertIn('--draft', self.creates()[0])

    def test_a_text_prompt_with_no_reply_ends_the_run_and_publishes_its_work(self):
        ready = mock.patch.object(publish, 'draft_reasons', return_value=[])
        ready.start()
        self.addCleanup(ready.stop)
        self.run_session('running')
        self.sup.state.update(status='running', pid=os.getpid())
        self.ask({'kind': 'text', 'question': 'Which name does the cache get?'})
        self.assertIsNone(self.step())
        [q] = flows.flow_questions(self.flow)
        self.assertEqual((q['kind'], q['recommend']), ('text', None))
        questions.cancel(self.flow, 'no reply', qid=q['qid'])
        with mock.patch.object(conductgiveup.conductheal, 'stop_old',
                               wraps=conductgiveup.conductheal.stop_old) as stop:
            self.assertIsNone(self.step())
            self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual([call.args[2] for call in stop.call_args_list], [self.RUN])
        self.assertEqual(common.read_json(self.sdir / 'state.json')['status'], 'stopped')
        self.assert_ended(True, 'question')
        self.assertIn('--draft', self.creates()[0])  # also when the plan has no open box
        action = self.problems()['question']['action']
        self.assertTrue(action.startswith(f'AP resume {self.RUN}'), action)
        self.assertIn('Which name does the cache get?', action)

    def test_a_report_model_goes_on_and_only_the_end_pass_stops_it(self):
        self.run_session('running')
        run = self.sdir
        self.new_run(self.REPORT, 'running')
        self.set_kind(self.sdir, 'report')

        def stop():
            stopped = conductgiveup.stop_sessions(self.flow, simplestory.SIMPLE_ID, 'the end')
            return [stopped, *(common.read_json(sdir / 'state.json')['status']
                               for sdir in (run, self.sdir))]
        conductgiveup.give_up(self.conductor, simplestory.SIMPLE_ID, 'the run failed', 'run-failed')
        self.assertEqual(stop(), [True, 'stopped', 'running'])
        self.assertIsNone(self.step())  # the flow waits for the model
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')
        # the end pass finds the end that the conductor began, so `given_up` does not name it
        conductrec.update(self.flow, refused='it made no progress')
        self.assertEqual(stop(), [True, 'stopped', 'stopped'])

    def test_a_publish_with_no_try_left_keeps_its_problem_and_the_flow_ends(self):
        self.run_session()
        self.fails_again()
        with mock.patch.dict(os.environ, {'FAKE_GH_CREATE_FAILS': '1'}):
            self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(True, 'question', 'publish')
        action = self.problems()['publish']['action']
        self.assertIn(f'AP publish {self.RUN}', action)
        self.assertIn(self.BRANCH, action)

    def test_a_problem_that_says_nothing_about_the_end_never_hides_it(self):
        self.run_session('done')
        self.new_run(self.NEWER, 'failed')
        conductrec.update_story(self.flow, simplestory.SIMPLE_ID, run_session=self.NEWER)
        for cls, cause in (('publish', self.RUN), (flowdone.CHANGE, 'q1'), ('network', 'publish'),
                           ('publish', f'{flowdone.REQUEST}0')):
            retry.problem(self.flow, cls, simplestory.SIMPLE_ID, cause, 'an older problem')
        conductgiveup.give_up(self.conductor, simplestory.SIMPLE_ID, 'the run failed', 'run-failed')
        self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual(flows.load_flow(self.flow)['result'], 'incomplete')
        self.assert_draft('**the flow**: `the flow ended with no result', f'AP resume {self.NEWER}')

    def test_a_temporary_error_holds_the_end_until_the_next_try(self):
        self.run_session()
        self.fails_again()
        with mock.patch.dict(os.environ, {'FAKE_PR_CREATE_ERRORS': '1',
                                          'FAKE_PR_CREATE_ERROR': 'HTTP 502: Bad Gateway'}):
            self.assertIsNone(self.step())
            self.assertEqual(flows.load_flow(self.flow)['state'], 'active')
            self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(True, 'question')
        self.assertEqual(len(self.creates()), 2)

    def test_a_kill_around_the_publish_publishes_one_time(self):
        self.run_session()
        self.fails_again()
        for point, creates in (('giveup.stopped', 0), ('published', 1), ('finalpr.text', 1),
                               ('finalpr.draft', 1), ('giveup.published', 1), ('giveup.closed', 1)):
            with self.subTest(point=point), self.killed_at(point), self.assertRaises(Killed):
                self.step()
            self.assertEqual(len(self.creates()), creates)
            self.new_conductor()
        self.step()
        self.assert_ended(True, 'question')
        self.assertEqual((len(self.creates()), len(self.writes())), (1, 1))
        self.assert_draft('What to do')

    def test_a_run_that_the_owner_starts_before_the_end_goes_on(self):
        self.run_session()
        self.fails_again()
        self.new_run(self.NEWER, 'running')
        self.assertIsNone(self.step())
        story = self.story()
        self.assertEqual((self.record()['given_up'], self.record()['taken'], story['stage'],
                          story['run_session']), (None, {}, 'run', self.NEWER))
        self.assertEqual((flows.load_flow(self.flow)['state'], self.creates()), ('active', []))
        self.assertEqual(common.read_json(self.sdir / 'state.json')['status'], 'running')


class DoneRunProof(FailedCase):
    """A done run ends its flow only with a proof of its request (`conductsimple.publish_run`)."""

    def publish_until_the_question(self, view):
        """Passes while each read of the one request shows view; the question of the publish, and
        the tries of its problem."""
        with mock.patch.dict(os.environ, {'FAKE_PR_VIEW': view}):
            for _ in range(8):
                if self.story()['ask']:
                    break
                self.assertIsNone(self.step())
        ask = self.story()['ask']
        [q] = [q for q in flows.flow_questions(self.flow) if q['qid'] == ask['qid']]
        info = flows.load_flow(self.flow)
        self.assertEqual((ask['why'], info['state'], info['publish']['proof'], len(self.creates())),
                         ('publish', 'active', {}, 1))
        return q, len(self.problems()['publish']['tries'])

    def is_proven(self, q):
        self.answer(q, conductasks.TRY_AGAIN)
        for _ in range(4):
            if self.step():
                break
        info = flows.load_flow(self.flow)
        self.assertEqual((info['state'], info['publish']['proof']['url'], len(self.creates())),
                         ('done', info['publish']['pr'], 1))

    def test_a_failed_read_gets_new_tries_and_then_the_question(self):
        self.run_session('done')
        q, tries = self.publish_until_the_question('fail')
        self.assertGreater(tries, 1)
        self.is_proven(q)

    def test_a_wrong_proof_asks_with_no_new_try(self):
        self.run_session('done')
        q, tries = self.publish_until_the_question(json.dumps({'baseRefName': 'release'}))
        self.assertEqual(tries, 1)
        self.is_proven(q)


class LaterEnd(FailedCase):
    """The request of a flow that ended with a failed run, at each later end."""

    def setUp(self):
        super().setUp()
        self.run_session()
        self.fails_again()

    def ends(self):
        """The passes to the end of the flow; its result."""
        for _ in range(6):
            out = self.step()
            if out is not None:
                self.assertEqual((out['conductor'], self.record()['state']), ('done', 'done'))
                return flows.load_flow(self.flow)['result']
        raise AssertionError(f'the flow does not end: {self.story()}')

    def runs_again(self, status):
        """The owner starts a new run, which opens the flow and ends with the status."""
        self.new_run(self.NEWER, status)
        self.assertIsNone(flowreopen.blocker(self.flow))
        flowreopen.reopen(self.flow, run=self.NEWER)

    def refused_publish(self, **fields):
        """The request of the failed run changes on the host, then the publish of a done run: the
        URL of the request and the action in the problem."""
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')  # first: a merged final request lets no flow open again
        found = self.request()
        self.prs.write_text(json.dumps([{**found, **fields}]), encoding='utf-8')
        for _ in range(3):
            self.assertIsNone(self.step())  # the question of the publish waits
        self.assertEqual(len(self.creates()), 1)
        return found['url'], self.problems()['publish']['action']

    def test_a_closed_request_gives_the_step_of_the_owner(self):
        url, action = self.refused_publish(state='closed')
        self.assertEqual(action, f'{prhost.REOPEN}: {url}')  # no publish by hand

    def test_a_merged_request_gives_the_step_of_the_owner(self):
        # it was merged at an older commit, which does not have the commit of the run
        url, action = self.refused_publish(state='merged', oid='0' * 40)
        self.assertEqual(action, f'open a new request of {self.BRANCH} into {self.branch} on the '
                                 f'host, then run the publish command again: {url}')

    def test_a_done_run_removes_the_list_and_makes_the_request_ready(self):
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')
        self.assertEqual(self.ends(), 'complete')
        found = self.request()
        self.assertEqual((found['draft'], len(self.creates())), (False, 1))
        self.assertNotIn(finalpr.START, found['body'])
        self.assertNotIn(finalpr.FIELD, flows.load_flow(self.flow))
        self.assertIn('Add the cache', found['body'])

    def test_a_second_failed_run_replaces_the_problem_of_the_first_end(self):
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('failed')
        conductgiveup.give_up(self.conductor, simplestory.SIMPLE_ID, 'the run failed', 'run-failed')
        self.assertEqual(self.ends(), 'incomplete')
        self.assertIn(f'AP resume {self.NEWER}', self.problems()['question']['action'])
        self.assert_draft(f'AP resume {self.NEWER}')
        self.assertNotIn(f'AP resume {self.RUN}', self.request()['body'])
        self.assertEqual(self.request()['body'].count('- **the flow**'), 1)

    def test_a_temporary_error_holds_the_close_until_the_request_is_ready(self):
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')
        errors, real = ['HTTP 502: Bad Gateway'], prhost.set_draft
        with mock.patch.object(prhost, 'set_draft', side_effect=lambda *args:
                               errors.pop() if errors else real(*args)):
            self.assertEqual(self.ends(), 'complete')
        self.assertEqual((self.request()['draft'], errors), (False, []))

    def test_the_draft_that_the_user_chose_stays_a_draft(self):
        flowcmd.set_publish_choice(self.flow, 'pr', draft=True)
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')
        self.assertEqual(self.ends(), 'complete')
        found = self.request()
        self.assertTrue(found['draft'])
        self.assertNotIn(finalpr.START, found['body'])

    def test_a_done_run_with_a_problem_that_stays_open_keeps_the_draft(self):
        self.assertEqual(self.ends(), 'incomplete')
        retry.problem(self.flow, flowdone.CHANGE, simplestory.SIMPLE_ID, 'q1', 'no change was made')
        self.runs_again('done')
        self.assertEqual(self.ends(), 'incomplete')
        self.assert_draft('no change was made')
        self.assertNotIn(f'AP resume {self.RUN}', self.request()['body'])  # its problem is solved

    def test_a_kill_after_the_publish_of_the_done_run_loses_no_change_of_the_request(self):
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')
        for point in ('published', 'finalpr.ready', 'finalpr.cleared'):
            with self.subTest(point=point), self.killed_at(point), self.assertRaises(Killed):
                self.ends()
            self.assertEqual(flows.load_flow(self.flow)['state'], 'active')
            self.new_conductor()
        self.assertEqual(self.ends(), 'complete')
        found = self.request()
        self.assertEqual((found['draft'], finalpr.START in found['body']), (False, False))

    def test_a_publish_by_hand_also_removes_the_list(self):
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')
        self.publish(self.NEWER, self.repo)
        self.assertEqual(flows.load_flow(self.flow)['state'], 'done')
        self.assertEqual(self.ends(), 'complete')
        found = self.request()
        self.assertEqual((found['draft'], finalpr.START in found['body']), (False, False))

    def test_a_publish_by_hand_and_a_host_that_refuses_the_change_end_the_conductor(self):
        self.assertEqual(self.ends(), 'incomplete')
        self.runs_again('done')
        self.publish(self.NEWER, self.repo)
        with mock.patch.dict(os.environ, {'FAKE_GH_READY_FAILS': '1'}):
            self.assertEqual(self.ends(), 'complete')
        self.assertTrue(self.request()['draft'])
        self.assertTrue(flowdone.about_request(self.problems()['publish']))

    def test_a_host_with_no_drafts_gets_a_normal_request_with_the_list(self):
        with mock.patch.dict(os.environ, {'FAKE_NO_DRAFTS': '1'}):
            self.assertEqual(self.ends(), 'incomplete')
        found = self.request()
        self.assertEqual((found['draft'], len(self.creates())), (False, 2))
        self.assertTrue(found['body'].startswith(finalpr.START))
        self.assertNotIn('Draft because', found['body'])
        self.assertEqual(flows.load_flow(self.flow)[finalpr.FIELD],
                         {'url': found['url'], 'state': finalpr.NO_DRAFTS})
        self.assertEqual(list(self.problems()), ['question'])


class LostNetwork(SimpleCase):
    """The publish of the run has no network: a wait with one end, then the question."""

    def test_the_wait_ends_with_a_problem_and_the_question(self):
        autopilot_fence.limits(self, network_wait='1h')
        run, start = '20261210-120000-run-r1r1', common.now()
        self.plan_session(run, kind='run', target=PLAN_REL)
        conductrec.update_story(self.flow, simplestory.SIMPLE_ID, stage='publish', run_session=run)
        with mock.patch.dict(os.environ, {'AUTOPILOT_NET_CHECK': 'off'}), \
                mock.patch.object(remotes, 'git_remote',
                                  return_value=('origin', 'https://github.com/o/r.git')), \
                mock.patch.object(remotes, 'remote_sha', return_value=None):
            for minute, asks in ((0, 0), (30, 0), (59, 0), (60, 1)):
                with mock.patch.object(common, 'now', return_value=start + minute * 60):
                    self.assertIsNone(conductsimple.refused(self.conductor, run, 'push failed'))
                self.assertEqual(len(self.asks()), asks)
        note = retry.problems(self.flow)['network:simple:publish']
        self.assertEqual((note['state'], note['tries'], note['action']),
                         ('open', [start], f'AP publish {run}'))
        given = {'pr': None, 'pushed': True, 'skipped': None}  # a later publish works
        with mock.patch.object(conductend, 'enabled', return_value=True), \
                mock.patch.object(conductsimple, 'publish_run', return_value=(given, None)), \
                mock.patch.object(conductsimple, 'close', return_value=None):
            conductsimple.publish_stage(self.conductor, self.story(),
                                        flows.load_flow(self.flow))
        self.assertEqual(retry.problems(self.flow)['network:simple:publish']['state'], 'solved')
        tries = common.read_json(common.flow_dir(self.flow) / retry.TRIES_FILE)
        self.assertNotIn('network', [entry['step'] for entry in tries['entries'].values()])


class Restarts(SimpleCase):
    """A kill between a start and the record write starts no second plan session."""

    def test_a_session_that_no_supervisor_registered_gets_its_supervisor(self):
        self.kill_on('plan_session')
        with self.assertRaises(Killed):
            self.step()
        common.write_json(self.sdir / 'state.json', {'status': 'starting', 'seq': 0,
                                                     'events': []})
        launched = mock.Mock(return_value={'session': SID})
        with mock.patch.object(sessions, 'launch_reserved', launched):
            self.step()
        self.assertEqual(launched.call_args[0][:3], (SID, 'plan', TASK))
        self.assertEqual((len(self.plans), self.story()['plan_session']), (1, SID))


if __name__ == '__main__':
    unittest.main()

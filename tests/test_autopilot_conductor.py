"""conductor: `flow conduct`, the conductor of a flow (Story 4; a simple flow: Story 15).

The classes start no process. They call `Conductor.step` in this process over the fixture of
test_autopilot_conductor_prompt: a design session as a `Supervisor` object with a fake runner, and
the fake decision launch with a fake `claude` on the program lookup. `designstart.start_epic` is a
fake that queues the stories of the epic (the real one pushes to a remote). They run alone too:
`python3 -m unittest tests.test_autopilot_conductor.<Class>`. The real conductor processes are in
test_autopilot_conductor_kill (INTEGRATION of scripts/run_tests.py).
"""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    common, conductentry, conductlaunch, conductor, conductprompt, conductrec, control, decide,
    decidebudget, designsession, designstart, flowcmd, flowdone, flows, gate, qcontext, questions, retry,
    wake)
import test_autopilot_conductor_prompt as prompt_tests  # noqa: E402  (no test runs twice)
from test_autopilot_conductor_prompt import Killed, SID  # noqa: E402
from test_autopilot_design import COMPLETE  # noqa: E402
from test_autopilot_flows import FlowRepo  # noqa: E402

EPIC = 'docs/designs/20261210-digest.md'
SID2 = '20261210-110000-plan-e2e2'
NOT_READY = COMPLETE.replace('## 2. Today', '## 2. Background')


def refuse(name):
    def call(*args, **kwargs):
        raise AssertionError(f'{name} must not run')
    return call


class ConductCase(prompt_tests.PromptCase):
    """A complex flow with its design session, and a conductor object of this process."""

    DRAFT = prompt_tests.Drafts.DRAFT
    draft_prompt = prompt_tests.Drafts.draft_prompt

    def setUp(self):
        super().setUp()
        self.started, self.creates = [], []
        for target, name, value in (
                (designstart, 'start_epic', self.fake_start),
                (designsession, 'start_create', self.fake_create),
                (flowcmd, 'stop_session', self.fake_stop_session),
                (control, 'stop_session', self.fake_stop_session),  # `conductgiveup`
                (wake, 'deliver', refuse('wake.deliver'))):  # no line for the owner chat
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        conductrec.update(self.flow, pid=os.getpid(), token=common.own_token(), state='running')
        self.conductor = conductor.Conductor(self.flow, 'test')
        self.addCleanup(self.conductor.leases.close)

    def fake_start(self, flow, design_file, cwd=None):
        """`design start`: it queues the stories of the epic, as the record step does."""
        self.started.append(design_file)
        flows.set_design(flow, Path(cwd) / design_file, cwd)
        return {'flow': flow}

    @staticmethod
    def fake_stop_session(sdir, after_task=False, by='user', reason=None):
        """`flow stop` stops the fake design session at once (no supervisor to wait for)."""
        st = common.read_json(Path(sdir) / 'state.json', {}) or {}
        common.write_json(Path(sdir) / 'state.json', dict(st, status='stopped'))
        return {'session': Path(sdir).name, 'stopped': True}

    def fake_create(self, flow, desc, cli_args=(), max_restarts=2, no_context=False,
                    report=False):
        """`designsession.start_create`: the next id of self.creates, a design session folder
        of the flow (a callable raises or prints first)."""
        nxt = self.creates.pop(0)
        self.restarts = max_restarts
        if callable(nxt):
            return nxt()
        sdir = self.state / 'sessions' / nxt
        (sdir / 'inbox').mkdir(parents=True)
        common.write_json(sdir / 'session.json', {
            'kind': 'plan', 'mode': 'design', 'target': desc, 'repo': str(self.repo),
            'argv': ['ralphex'], 'flow': flow, 'queue_prompts': True, 'created': common.now()})
        common.write_json(sdir / 'state.json', {'status': 'running', 'pid': os.getpid(),
                                                'seq': 0, 'events': []})
        return nxt

    def step(self):
        return self.conductor.step()

    def restart(self):
        self.conductor.leases.close()
        self.conductor = conductor.Conductor(self.flow, 'test')
        self.addCleanup(self.conductor.leases.close)

    def problems(self):
        return [found for found in retry.problems(self.flow).values()
                if found['state'] == retry.OPEN]

    def flow_end(self):
        info = flows.load_flow(self.flow)
        return info['state'], info.get('result'), self.record()['state']

    def epic(self, text=COMPLETE, rel=EPIC):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def finish(self, rel=EPIC, result=True, status='done', sdir=None):
        """The design session ends; with result, its result line names rel."""
        sdir = sdir or self.sdir
        st = common.read_json(sdir / 'state.json', {}) or {}
        st.update(status=status, waiting=None, epic_file=rel)
        common.write_json(sdir / 'state.json', st)
        if result:
            common.append_jsonl(sdir / 'events.jsonl', {'seq': 900, 'kind': 'design-written',
                                                        'path': rel})

    def driver_asks(self):
        found = [q for q in flows.flow_questions(self.flow) if q.get('from') == conductor.LABEL
                 and q.get('decision') == conductor.ASK_KEY
                 and q['question'].startswith(('The conductor', 'The design session'))]
        for q in found:
            self.assertIn(q['context']['happened'], [t.happened for t in qcontext.DESIGN.values()])
        return found

    def reviews(self):
        return [q for q in flows.flow_questions(self.flow) if q.get('design_review')]

    def to_review(self):
        """Run the steps from a written epic to the open design-review question."""
        self.epic()
        self.finish()
        for _ in range(4):
            self.assertIsNone(self.step())
        [q] = self.reviews()
        return q

    def claim(self):
        return (flows.load_flow(self.flow).get('workers') or {}).get(conductor.LABEL) or {}


class StartFailure(ConductCase):
    """A SystemExit of start_create gives one driver question, not a crash loop."""

    def setUp(self):
        super().setUp()
        conductrec.update(self.flow, superseded=[SID])  # no design session to find

    def fail(self):
        print(json.dumps({'error': 'runner not found: ralphex'}))
        raise SystemExit(1)

    def test_try_again_starts_the_session_again(self):
        self.creates += [self.fail, SID2]
        with contextlib.redirect_stdout(io.StringIO()):
            self.step()
        self.assertIsNone(self.restarts)  # `design_retries` of the config, not a fixed number
        [q] = self.driver_asks()
        questions.answer(q['qid'], choice=2)
        self.assertIsNone(self.step())
        self.assertIsNone(self.record()['ask'])
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['design_session'], SID2)


class FailedSession(ConductCase):
    """A design session that failed gets the `recovery` question, also after a usage limit."""

    def test_a_design_session_that_ended_on_a_usage_limit_asks(self):
        self.finish(rel=None, result=False, status='failed')
        st = common.read_json(self.sdir / 'state.json')
        common.write_json(self.sdir / 'state.json', dict(st, limit={'handled_by': 'agent'}))
        self.assertIsNone(self.step())
        [q] = self.driver_asks()
        self.assertEqual((q['question'], q['options'], q['recommend']),
                         (conductor.ask_text('recovery', self.flow, SID),
                          [conductor.STOP_FLOW, conductor.DESIGN_AGAIN], q['recommend']))
        self.assertEqual(q['recommend']['summary'], conductor.DESIGN_AGAIN)
        self.creates.append(SID2)
        questions.answer(q['qid'], choice=2)
        self.step()
        self.step()
        self.assertEqual(self.record()['design_session'], SID2)

    def resume(self, old, new):
        """`AP resume` of the design session old: a new session with `restore_from`."""
        meta = common.read_json(self.state / 'sessions' / old / 'session.json')
        self.creates.append(new)
        self.fake_create(self.flow, meta['target'])
        sdir = self.state / 'sessions' / new
        meta = common.read_json(sdir / 'session.json')
        common.write_json(sdir / 'session.json', dict(meta, restore_from=old))
        return sdir

    def question_state(self, q):
        return conductprompt.find_question(self.flow, q['qid'])['state']

    def test_a_resume_of_the_user_cancels_the_question_and_the_conductor_follows_it(self):
        # the owner action of the problem record is `AP resume <session>`
        self.finish(rel=None, result=False, status='failed')
        self.step()
        [q] = self.driver_asks()
        self.step()
        self.assertEqual(self.question_state(q), 'open')  # no resume: it waits
        resumed = self.resume(SID, SID2)
        for _ in range(3):
            self.assertIsNone(self.step())
        self.assertEqual((self.question_state(q), self.record()['ask'], self.record()['state']),
                         ('cancelled', None, 'running'))
        self.epic()
        self.finish(sdir=resumed)
        for _ in range(4):
            self.assertIsNone(self.step())
        self.assertEqual(len(self.reviews()), 1)  # the epic of the resumed session goes on

    def test_a_resume_wins_over_a_timer_that_takes_the_option(self):
        self.finish(rel=None, result=False, status='failed')
        self.step()
        self.resume(SID, SID2)
        prompt_tests.timer_answer(self.flow, self.driver_asks()[0]['qid'])
        for _ in range(2):  # no new design session: `creates` is empty
            self.assertIsNone(self.step())
        rec = self.record()
        self.assertEqual((rec['ask'], rec['superseded'], rec['design_session'], rec['taken']),
                         (None, [], SID, {}))

    def test_a_resume_that_failed_too_gets_one_question_that_stays(self):
        self.finish(rel=None, result=False, status='failed')
        self.finish(rel=None, result=False, status='failed', sdir=self.resume(SID, SID2))
        for _ in range(4):
            self.assertIsNone(self.step())
        [q] = self.driver_asks()
        self.assertEqual((self.question_state(q), self.record()['ask']['qid']), ('open', q['qid']))


class Recommended(ConductCase):
    """The driver questions of the design stage (Story 8 of the retry epic). A timer takes the option
    that goes on one time. The next failure ends the flow, and only an answer of the user stops it.
    The fixture of the refused start: the session SID of the fixture is live."""

    refused = StartFailure.fail

    def setUp(self):
        super().setUp()
        conductrec.update(self.flow, superseded=[SID])  # no design session to find

    def step(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return super().step()

    def asked(self):
        self.creates += [self.refused]
        self.assertIsNone(self.step())
        return self.driver_asks()[-1]

    def fails_again(self):
        """The timer takes `Try again`, and the start fails again: the marks of the end are there."""
        q = self.asked()
        self.creates += [self.refused]
        prompt_tests.timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.step())  # the answer
        self.assertIsNone(self.step())  # the second start
        return q

    def assert_ended(self, cause='start'):
        """The flow ended with one problem, one question and no third start."""
        self.assertEqual(self.flow_end(), ('done', 'incomplete', 'done'))
        [found] = self.problems()
        self.assertEqual((found['class'], found['subject'], found['cause']),
                         ('question', 'design', cause))
        self.assertIn('start a new flow for the task', found['action'])
        self.assertEqual((len(self.driver_asks()), self.creates), (1, []))
        self.assertEqual(flowdone.live_sessions(self.flow), [])  # SID was live
        self.assertNotEqual(self.claim().get('state'), 'active')

    def test_the_question_recommends_to_go_on_and_takes_a_free_reply(self):
        q = self.asked()
        self.assertEqual((q['kind'], q['recommend']['summary'], q['options']),
                         ('question', conductor.TRY_AGAIN,
                          [conductor.STOP_FLOW, conductor.TRY_AGAIN]))
        self.assertIsNone(self.step())
        self.assertEqual((self.driver_asks()[0]['state'], self.record()['state']),
                         ('open', 'waiting'))
        questions.answer(q['qid'], text='I installed ralphex')
        self.creates.append(SID2)
        self.assertIsNone(self.step())
        self.assertIsNone(self.step())
        self.assertEqual((self.record()['ask'], self.record()['design_session']), (None, SID2))

    def test_only_the_stop_answer_of_the_user_stops_the_flow(self):
        q = self.asked()
        questions.answer(q['qid'], choice=1)
        self.assertEqual(self.step()['conductor'], 'stopped')
        self.assertIsNone(self.record()['given_up'])

    def test_the_option_of_the_timer_that_helps_keeps_the_result_complete(self):
        q = self.asked()
        self.creates.append(SID2)
        prompt_tests.timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['taken'], {'design': ['start']})
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['design_session'], SID2)
        for sid in (SID, SID2):
            self.finish(sdir=self.state / 'sessions' / sid)
        with flows.edit_flow(self.flow) as info:
            self.assertIsNone(flowdone.close(info, 'the test ends it'))
        self.assertEqual((self.flow_end()[1], retry.problems(self.flow)), ('complete', {}))

    def test_a_second_failure_asks_nothing_and_ends_the_flow_with_one_problem(self):
        self.fails_again()
        self.assertEqual(self.step(), {'flow': self.flow, 'conductor': 'done'})
        self.assert_ended()
        self.assertEqual(self.step()['conductor'], 'quiet')

    def test_a_kill_in_the_end_does_the_rest_in_the_next_pass(self):
        self.fails_again()
        for point in ('giveup.problem', 'giveup.stopped', 'giveup.closed'):
            def kill(name, at=point):
                if name == at:
                    raise Killed(name)
            with mock.patch.object(common, 'crash_point', kill), self.assertRaises(Killed):
                self.step()
            self.restart()
        self.step()
        self.assert_ended()
        self.assertEqual(self.problems()[0]['number'], 1)

    def test_a_session_that_cannot_be_stopped_holds_the_end(self):
        self.fails_again()
        with mock.patch.object(control, 'stop_session', side_effect=flows.FlowError('busy')):
            for _ in range(2):
                self.assertIsNone(self.step())
        self.assertEqual(self.flow_end()[0], 'active')
        self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended()

    def test_a_question_that_ends_with_no_option_ends_the_flow(self):
        """The stop answer that a timer gave to a question of an older version, or a cancel."""
        options = [conductor.STOP_FLOW, conductor.TRY_AGAIN]
        old = questions.add(self.flow, conductor.LABEL, conductor.ask_text('start', self.flow),
                            'the design session did not start', conductor.ASK_KEY, options=options,
                            kind='choice', recommend=1, context=qcontext.of_driver(
                                self.flow, 'start', None, None, options, 1))
        self.assertEqual(self.asked()['qid'], old['qid'])  # the open question with the same text
        prompt_tests.timer_answer(self.flow, old['qid'])
        self.assertIsNone(self.step())
        self.assertEqual(self.step()['conductor'], 'done')
        self.assert_ended(old['qid'])

    def test_an_answer_of_the_user_gives_the_timer_its_try_back(self):
        q = self.asked()
        self.creates.append(SID2)
        prompt_tests.timer_answer(self.flow, q['qid'])
        self.assertIsNone(self.step())
        self.assertIsNone(self.step())
        self.finish(rel=None, result=False, status='failed', sdir=self.state / 'sessions' / SID2)
        self.assertIsNone(self.step())
        questions.answer(self.driver_asks()[-1]['qid'], choice=2)  # `Start the design again`
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['taken'], {})
        new = self.asked()  # the start fails again: the owner was here, so the question comes
        self.assertEqual((len(self.driver_asks()), flows.unanswered(new)), (3, True))


class TextPrompt(ConductCase):
    """A text prompt of the design session with no decision start: it has no safe answer."""

    def test_no_reply_stops_the_session_and_ends_the_flow(self):
        self.assertIsNone(self.step())
        self.ask({'kind': 'text', 'prompt': 'Which owner? password=hunter2'})
        with mock.patch.object(decidebudget, 'starts_left', return_value=False):
            self.assertIsNone(self.step())
            [q] = [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]
            self.assertEqual((q['kind'], q['recommend']), ('text', None))
            self.assertIsNone(self.step())  # it waits for the owner
            questions.cancel(self.flow, 'no reply', qid=q['qid'])
            self.assertIsNone(self.step())
            self.assertEqual(self.step()['conductor'], 'done')
        self.assertEqual(self.flow_end(), ('done', 'incomplete', 'done'))
        self.assertEqual(common.read_json(self.sdir / 'state.json')['status'], 'stopped')
        [found] = self.problems()
        self.assertEqual((found['subject'], found['cause']), ('design', q['qid']))
        self.assertIn('The runner asked: ', found['action'])
        self.assertIn('Which owner?', found['action'])
        self.assertNotIn('hunter2', str(found) + str(self.record()))


class Format(ConductCase):
    """A not-ready epic goes to a `design-format` decision model."""

    def to_decision(self, text=NOT_READY):
        self.epic(text)
        self.finish()
        self.assertIsNone(self.step())  # the result line: the step check
        self.assertIsNone(self.step())  # design check: not ready, a decision starts
        ref = self.record()['check']['decision']
        view = self.decision(ref)
        self.assertEqual((view['event'], view['subject']),
                         ('design-format', {'file': EPIC, 'session': SID}))
        return ref

    def test_an_epic_with_no_part_for_the_owner_goes_to_a_decision_before_the_review(self):
        ref = self.to_decision(COMPLETE.replace('## 7. Risks and owner actions', '## 7. Notes'))
        job = Path(decide.read_record(*decide.parse_ref(ref))['job']).read_text(encoding='utf-8')
        self.assertIn('- missing section: Risks and owner actions', job)
        self.assertEqual(self.reviews(), [])
        self.epic()
        self.end(self.decision(ref), result={'outcome': 'fixed', 'summary': 'added the section'})
        for _ in range(4):
            self.assertIsNone(self.step())
        self.assertEqual(len(self.reviews()), 1)

    def test_try_again_names_the_missing_part_for_the_owner_again(self):
        ref = self.to_decision(COMPLETE.replace('## 7. Risks and owner actions', '## 7. Notes'))
        questions.answer(self.model_gives_up(ref), choice=2)
        self.assertIsNone(self.step())
        new = self.record()['check']['decision']
        self.assertNotEqual(new, ref)
        job = Path(decide.read_record(*decide.parse_ref(new))['job']).read_text(encoding='utf-8')
        self.assertIn('- missing section: Risks and owner actions', job)

    def test_a_gave_up_decision_waits_and_try_again_starts_one_more(self):
        ref = self.to_decision()
        qid = self.model_gives_up(ref)
        self.assertIsNone(self.step())  # it waits for the driver question
        questions.answer(qid, choice=2)
        self.assertIsNone(self.step())
        new = self.record()['check']['decision']
        self.assertNotEqual(new, ref)
        self.assertEqual(self.decision(new)['event'], 'design-format')
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['check']['decision'], new)  # no third decision

    def test_the_answer_to_the_model_question_goes_into_the_next_decision(self):
        """An answer that is not by the user is not in the user rules of the job: the event
        text of the next decision carries it."""
        ref = self.to_decision()
        q = questions.add(self.flow, f'decision-{ref}', 'Merge stories 2 and 3?',
                          'a change of the story list', 'recovery', kind='choice',
                          options=['Merge them', 'Keep them'], recommend=1)
        self.end(self.decision(ref), result={'outcome': 'asked', 'qid': q['qid'],
                                             'summary': 'a design-level problem'})
        self.assertIsNone(self.step())  # the question waits
        self.assertEqual(self.record()['check']['decision'], ref)
        questions.answer(q['qid'], choice=1, by='agent')
        self.assertIsNone(self.step())
        new = self.record()['check']['decision']
        self.assertNotEqual(new, ref)
        job = Path(decide.read_record(*decide.parse_ref(new))['job']).read_text(encoding='utf-8')
        self.assertIn('The last decision asked: Merge stories 2 and 3?', job)
        self.assertIn('The answer: Merge them', job)


class DesignStartFailure(ConductCase):
    """A failed `design start` gives one driver question; an epic that changed after the yes
    gets a new design-review question instead."""

    def accepted(self):
        q = self.to_review()
        questions.answer(q['qid'], choice=1)
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['step'], 'start')
        return q

    def failing(self):
        def fail(flow, design_file, cwd=None):
            print(json.dumps({'error': 'push refused'}))
            raise SystemExit(1)
        return mock.patch.object(designstart, 'start_epic', fail)

    def design_start_asks(self):
        return [q for q in self.driver_asks() if 'could not run design start' in q['question']]

    def fail_once(self):
        self.accepted()
        with self.failing(), contextlib.redirect_stdout(io.StringIO()):
            self.assertIsNone(self.step())
        [q] = self.design_start_asks()
        self.assertIn('push refused', q['context']['error'])
        return q

    def test_an_epic_that_changed_after_the_yes_gets_a_new_start_question(self):
        first = self.accepted()
        self.epic(COMPLETE.replace('## 7. Risks', 'One more line.\n\n## 7. Risks'))
        with self.failing(), contextlib.redirect_stdout(io.StringIO()):
            for _ in range(3):  # the failure, the check, the question
                self.assertIsNone(self.step())
        self.assertEqual(self.design_start_asks(), [])
        second = self.reviews()[-1]
        self.assertNotEqual(second['design_review']['blob'], first['design_review']['blob'])
        self.assertTrue(flows.unanswered(second))

    def test_try_again_runs_design_start_once_more(self):
        q = self.fail_once()
        questions.answer(q['qid'], choice=2)
        self.assertIsNone(self.step())
        self.assertIsNone(self.record()['ask'])
        self.assertIsNone(self.step())
        self.assertEqual(self.record()['step'], 'stories')
        self.assertEqual(self.started, [EPIC])


class StopOrder(ConductCase):
    """The stop path: the record `stopped`, the claim released, then `flow stop`."""

    def test_a_stop_after_the_task_gives_a_held_prompt_its_deadline_again(self):
        """`flow stop --after-task` keeps the design session alive, and the conductor exits:
        the prompt that it held for a decision must not wait for ever."""
        self.assertIsNone(self.step())
        w = self.ask()
        self.assertIsNone(self.step())  # a decision starts and holds the prompt
        self.sup.process_inbox()
        self.assertIsNone(self.waiting()['deadline'])
        with mock.patch.object(flowcmd, 'stop_session',
                               lambda sdir, **kw: {'session': Path(sdir).name}):
            flowcmd.stop_flow(self.flow, after_task=True, by='user')
        self.assertEqual(self.step()['conductor'], 'quiet')
        self.assertEqual([m for m in self.inbox() if 'extend' in m],
                         [{'extend': conductprompt.UNHOLD_S, 'prompt_id': w['id'],
                           'by': 'autopilot'}])
        self.sup.process_inbox()
        self.assertIsNotNone(self.waiting()['deadline'])
        self.assertEqual(len(self.flow_entries(kind='note', prompt=w['id'])), 1)
        self.assertEqual(self.step()['conductor'], 'quiet')  # the deadline is there: no more
        self.assertFalse([m for m in self.inbox() if 'extend' in m])


class GateCase(FlowRepo):
    """A repository as the current folder, and a start of the conductor that starts no process."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        self.launched = []
        patcher = mock.patch.object(conductlaunch, 'start',
                                    lambda flow, by: self.launched.append((flow, by))
                                    or {'flow': flow, 'by': by, 'method': 'popen', 'pid': 1})
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(gate, 'epic_refusal', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def pending(self):
        return flows.start_flow(None, 'add a design step', str(self.repo))['flow']


class Gate(GateCase):
    """When a conductor starts, and when it exits with no work."""

    def test_a_failed_launch_leaves_a_record_for_the_watchdog(self):
        flow = self.pending()
        with mock.patch.object(conductlaunch, 'start', side_effect=OSError('no systemd-run')):
            out = flowcmd.set_kind(flow, 'complex')
        self.assertEqual((out['kind'], out['conductor']['error']),
                         ('complex', 'OSError: no systemd-run'))
        rec = conductrec.read(flow)
        self.assertEqual((rec['state'], rec['pid']), ('running', None))
        self.assertTrue(conductrec.restart_due(flow, False))
        [entry] = [e for e in common.read_jsonl(common.flow_dir(flow) / 'decisions.jsonl')
                   if e.get('text', '').startswith('the conductor did not start')]
        self.assertEqual(entry['reason'], 'OSError: no systemd-run')


class SimpleFlow(GateCase):
    """A SIMPLE flow (Story 15): the conductor gives each pass to `conductsimple`."""

    def setUp(self):
        super().setUp()
        self.flow = flows.start_flow('simple', 'add caching', str(self.repo))['flow']
        self.passes = []

    def passed(self, conductor_, rec, info):
        self.passes.append((conductor_.flow, rec['state'], info['kind']))

    def step(self):
        return conductor.Conductor(self.flow, 'test').step()


class ManagerStart(unittest.TestCase):
    """`flow conduct --env-file`: the start of a service manager loads the clean environment."""

    FLOW = 'flow-20261210-000000-abcd'

    def args(self):
        return types.SimpleNamespace(flow=self.FLOW, by='watchdog', env_file='/x/env',
                                     launch_method='systemd', launch_label='ap-conductor')

    def test_a_fresh_process_keeps_who_started_it(self):
        with mock.patch.object(conductentry.jobs, 'load_launch_env', return_value={'A': '1'}), \
                mock.patch.object(common, 'WINDOWS', False), \
                mock.patch.object(conductentry.os, 'execve',
                                  side_effect=SystemExit('exec')) as execve:
            with self.assertRaises(SystemExit):
                conductentry.cmd_flow_conduct(self.args())
        exe, argv, env = execve.call_args[0]
        self.assertEqual(argv[2:], ['flow', 'conduct', '--flow', self.FLOW, '--by', 'watchdog',
                                    '--launch-method', 'systemd',
                                    '--launch-label', 'ap-conductor'])
        self.assertNotIn('--env-file', argv)
        self.assertEqual((exe, env), (sys.executable, {'A': '1'}))


if __name__ == '__main__':
    unittest.main()

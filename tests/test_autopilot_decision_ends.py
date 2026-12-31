"""What each caller does when the record of its decision is lost and the recovery ended: `closed` (the
work is done, go on) or `unrecovered` (block one story, or ask the driver question).

The recovery itself is in test_autopilot_decision_read, which has the helpers (`Lost`). No test starts
a process of the driver: each caller runs in this process over the fixture of its own test file. A
restart of the conductor is a new object with the same state folder.

`no_source` gives the end `unrecovered` at once: the record and `job.md` are gone, and the caller has
no source. A prompt has a source, so there the new decision gives up (`gives_no_result`), or its story
has no decision start left.

`ResumedStart` is about a start that ended and that `AP resume` runs again: the record is there.
"""
import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    changeresume, common, conductanswer, conductend, conductepic, conductfix, conductprompt, control,
    decide, decidebudget, decidecheck, decidecli, decidelost, decidestore, decidetries, flows, guard,
    publish, questions, sessions, simpleexplain)
import test_autopilot_change_run as change_tests  # noqa: E402  (no test runs twice)
import test_autopilot_conductor as conductor_tests  # noqa: E402
import test_autopilot_conductor_end as end_tests  # noqa: E402
import test_autopilot_conductor_epic as epic_tests  # noqa: E402
import test_autopilot_conductor_fail as fail_tests  # noqa: E402
import test_autopilot_conductor_fix as fix_tests  # noqa: E402
import test_autopilot_conductor_prompt as prompt_tests  # noqa: E402
import test_autopilot_conductor_simple as simple_tests  # noqa: E402
import test_autopilot_decision as decisions  # noqa: E402
import test_autopilot_simple_changes as simple_changes  # noqa: E402
from test_autopilot_decision_read import Lost  # noqa: E402

CI, MERGE = conductfix.CI, conductfix.MERGE
STOP, RETRY = decide.OPTIONS
PROMPT = {'id': 1, 'kind': 'choice', 'question': 'Which store should the cache use?',
          'options': ['SQLite', 'Files'], 'free_text': False}


class Ends(Lost):
    """The helpers of a caller whose decision ends with a lost record."""

    def no_source(self, ref):
        self.lose(ref, 'job.md')

    def gives_no_result(self, ref):
        """The record of ref is lost, and each start of the new decision gives up."""
        self.lose(ref)
        self.assertEqual(decide.advance(ref)['state'], 'running')
        while decide.advance(ref)['state'] == 'running':
            view = decide.advance(ref)
            path = self.folder(view['session']) / 'state.json'
            common.write_json(path, dict(common.read_json(path), status='done'))
            decide.result_file(self.flow, view['id']).write_text(
                json.dumps({'outcome': 'gave-up', 'summary': 'no answer'}), encoding='utf-8')
        self.assertEqual(decide.advance(ref)['state'], 'unrecovered')

    def stops_during_the_wait(self, ref, qid, answer=STOP):
        """The record of ref is lost for good. The user gives a stop answer to the question qid of
        that decision, while the driver still reads the record again."""
        self.lose(ref)
        self.limits(record_retries=1)
        self.assertEqual(decide.advance(ref)['state'], 'unreadable')
        self.reply(conductprompt.find_question(self.flow, qid), answer)

    def lost_question(self, ref, option=RETRY):
        """The one driver question of the lost decision ref: it is open and recommends the option."""
        [q] = [q for q in flows.flow_questions(self.flow) if flows.unanswered(q)]
        self.assertIn(f'The record of decision {ref} (', q['question'])
        self.assertEqual((q['from'], q['kind'], (q['recommend'] or {}).get('summary'), q['options']),
                         ('driver', 'choice' if option == STOP else 'question', option,
                          decide.OPTIONS))
        self.assertEqual(q['reason'].endswith(f'. {decidebudget.NO_REPLY}'), option is None)
        self.assertEqual(self.pointer(ref)['question'], q['qid'])
        return q

    def reply(self, q, option):
        questions.answer(q['qid'], choice=q['options'].index(option) + 1)

    def is_active(self):
        self.assertNotIn(flows.load_flow(self.flow)['state'], flows.STOP_STATES)

    def assert_blocked(self, passes=3):
        """Only story 1 and its dependent are blocked. Each later pass, also after a restart of the
        conductor, starts no model for it and asks nothing. Story 3 goes on."""
        models, asks = len(self.launch.calls), len(flows.flow_questions(self.flow))
        self.restart_conductor()
        for _ in range(passes):
            self.assertIsNone(self.advance())
        states = self.states()
        self.assertEqual((states['1'], states['2'], self.story('1')['stage']),
                         ('blocked', 'blocked', 'ended'))
        self.assertIn('the recovery gave no result',
                      flows.load_flow(self.flow)['steps']['1']['reason'])
        self.assertEqual((len(self.launch.calls), len(flows.flow_questions(self.flow))),
                         (models, asks))
        self.end_plan('3')
        self.advance()
        self.advance()
        self.assertEqual(self.states()['3'], 'running')
        self.is_active()


class Question(Ends, decisions.DecisionCase):
    """decidelost.ask, asked and old_ended, and `decide wait`."""

    def setUp(self):
        super().setUp()
        self.ref = self.begin('design-format', {'file': 'docs/designs/x.md'})['ref']

    def test_a_kill_before_the_pointer_keeps_the_question_asks_it_once(self):
        self.assertIsNone(decidelost.ask(self.ref))  # its record is there
        self.no_source(self.ref)
        self.assertEqual(decide.advance(self.ref)['state'], 'unrecovered')
        with mock.patch.object(decidestore, 'save_pointer', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            decidelost.ask(self.ref)
        qid = decidelost.ask(self.ref)
        self.assertEqual((qid, decidelost.ask(self.ref)), (self.lost_question(self.ref)['qid'],) * 2)
        self.assertEqual(decide.advance(self.ref)['driver_question'], qid)
        self.assertEqual(len(self.flow_log('autopilot')), len(
            {entry['text'] + str(entry.get('reason')) for entry in self.flow_log('autopilot')}))

    def test_a_question_that_is_gone_from_the_queue_is_asked_again(self):
        self.no_source(self.ref)
        decidelost.asked(self.ref, decide.advance(self.ref))
        [path] = (common.flow_dir(self.flow) / 'questions').glob('q*.json')
        path.unlink()
        for _ in range(2):
            found = decidelost.asked(self.ref, decide.advance(self.ref))
            self.assertEqual(found['driver_question'], self.lost_question(self.ref)['qid'])

    def test_a_queue_that_refuses_the_question_gets_it_in_the_next_pass(self):
        self.no_source(self.ref)
        view = decide.advance(self.ref)
        with mock.patch.object(questions, 'add', side_effect=questions.QuestionError('busy')):
            self.assertIsNone(decidelost.asked(self.ref, view))
        self.assertEqual(decidelost.asked(self.ref, view)['driver_question'],
                         self.lost_question(self.ref)['qid'])

    def test_a_quiet_flow_gets_no_question(self):
        self.no_source(self.ref)
        view = decide.advance(self.ref)
        self.edit_flow_json(self.flow, state='stopping')
        self.assertIsNone(decidelost.asked(self.ref, view))
        self.assertEqual(flows.flow_questions(self.flow), [])

    def test_a_new_model_waits_for_the_end_of_an_old_one_that_does_not_stop(self):
        self.stop_fails = True
        self.lose(self.ref)
        view = decide.advance(self.ref)
        self.assertEqual(view['state'], 'unrecovered')
        self.assertEqual(decidelost.asked(self.ref, view)['driver_question'],
                         self.lost_question(self.ref)['qid'])
        q = self.lost_question(self.ref)
        self.assertIn(f"AP stop {view['session']}", q['reason'])
        self.reply(q, RETRY)
        self.assertIsNone(decidelost.asked(self.ref, decide.advance(self.ref)))
        self.stop_fails = False
        self.assertIsNotNone(decidelost.asked(self.ref, decide.advance(self.ref)))
        self.assertEqual(self.stops, [view['session']])

    def test_the_stop_answer_of_the_user_does_not_wait_for_the_old_model(self):
        self.stop_fails = True
        self.lose(self.ref)
        decidelost.asked(self.ref, decide.advance(self.ref))
        self.reply(self.lost_question(self.ref), STOP)
        self.assertIsNotNone(decidelost.asked(self.ref, decide.advance(self.ref)))

    def test_decide_wait_ends_at_both_ends(self):
        for state in ('unrecovered', 'closed'):
            with self.subTest(state=state):
                ref = self.begin('design-format', {'file': 'docs/designs/x.md'})['ref']
                self.no_source(ref)
                if state == 'closed':
                    decide.advance(ref, abandon=True)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    decidecli.cmd_decide_wait(argparse.Namespace(decision=ref, timeout=3600))
                line = json.loads(out.getvalue())
                self.assertEqual((line['state'], line['timed_out']), (state, False))


class StoryPrompt(Ends, fail_tests.FailCase):
    """A prompt of the plan session of story 1 (conductprompt, with the block of conductstop)."""

    def waits(self):
        """The plan session waits on its prompt, and the decision for it runs; its ref."""
        self.advance()
        self.advance()
        self.plan = self.story('1')['plan_session']
        self.state_of_plan(status='waiting', waiting=PROMPT)
        self.assertIsNone(self.advance())
        return conductprompt.newest_decision(
            self.flow, 'plan-prompt', {'session': self.plan, 'prompt': '1'})

    def state_of_plan(self, **fields):
        path = self.folder(self.plan) / 'state.json'
        common.write_json(path, dict(common.read_json(path), **fields))

    def test_a_closed_prompt_gives_one_problem_and_the_story_goes_on(self):
        ref = self.waits()
        self.state_of_plan(status='running', waiting=None)
        self.lose(ref)
        for _ in range(3):
            self.assertIsNone(self.advance())
        self.assertEqual(decide.advance(ref)['state'], 'closed')
        self.assertEqual(self.lost_problems(ref), [('solved', None)])
        self.assertEqual((self.states()['1'], len(self.launch.calls)), ('planning', 1))
        self.assertEqual(flows.flow_questions(self.flow), [])
        self.end_plan('1')
        self.advance()
        self.advance()
        self.assertEqual(self.states()['1'], 'running')

    def test_a_prompt_with_no_result_blocks_its_story_only(self):
        ref = self.waits()
        self.lose(ref)
        self.limits(record_retries=0, story_decision_starts=1)
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'blocked')
        self.assertIn(self.plan, self.stops)
        self.assert_blocked()
        self.assertEqual(self.lost_problems(ref), [
            ('open', f'AP design step 1 --flow {self.flow} --state queued')])

    def test_a_story_whose_session_does_not_stop_is_blocked_in_a_later_pass(self):
        ref = self.waits()
        self.gives_no_result(ref)
        self.stop_fails = True
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'planning')
        self.stop_fails = False
        self.assert_blocked()


class DesignPrompt(Ends, prompt_tests.PromptCase):
    """A prompt of the design session: no other story can go on, so no timer stops the flow."""

    def setUp(self):
        super().setUp()
        self.prompt = self.ask()
        self.ref = self.handle()['ref']

    def close_prompt(self):
        common.atomic_write(self.sdir / 'inbox' / '1.json', json.dumps(
            {'send': '1\n', 'summary': 'SQLite', 'by': 'user', 'prompt_id': self.prompt['id']}))
        self.sup.process_inbox()

    def test_a_prompt_that_closes_during_the_pass_is_closed(self):
        self.close_prompt()
        self.lose(self.ref)
        self.assertEqual(self.handle(self.prompt)['did'], 'closed')
        self.assertEqual(flows.flow_questions(self.flow), [])

    def test_the_question_waits_and_try_again_starts_one_new_decision(self):
        self.gives_no_result(self.ref)
        with mock.patch.object(questions, 'add', side_effect=questions.QuestionError('busy')):
            out = self.handle()  # the queue has no question yet: no answer can stop the flow
            self.assertEqual((out['did'], out['state']), ('decision', 'unrecovered'))
        for _ in range(2):
            self.assertEqual(self.handle()['did'], 'gave-up')
        self.reply(self.lost_question(self.ref), RETRY)
        out = self.handle()
        self.assertEqual((out['did'], out['ref']), ('retry', f'{self.flow}.d3'))
        self.assertEqual(self.handle()['state'], 'running')
        self.assertEqual(self.decision_refs(), ['d1', 'd2', 'd3'])
        self.assertEqual([state for state, _ in self.lost_problems(self.ref)], ['open'])
        self.close_prompt()
        self.end(self.decision(out['ref']), result={'outcome': 'answered', 'summary': 'SQLite'})
        self.assertEqual(decide.advance(out['ref'])['outcome'], 'answered')
        self.assertEqual([state for state, _ in self.lost_problems(self.ref)], ['solved'])

    def test_a_cancelled_question_is_no_retry(self):
        self.gives_no_result(self.ref)
        self.handle()
        questions.cancel(self.flow, 'by hand', qid=self.lost_question(self.ref)['qid'])
        out = self.handle()
        self.assertEqual((out['did'], out['by'], self.decision_refs()), ('stop', None, ['d1', 'd2']))

    def test_the_timer_takes_the_retry_one_time_and_then_no_question_comes(self):
        self.gives_no_result(self.ref)
        self.handle()
        prompt_tests.timer_answer(self.flow, self.lost_question(self.ref)['qid'])
        out = self.handle()
        self.assertEqual((out['did'], out['ref']), ('retry', f'{self.flow}.d3'))
        self.gives_no_result(out['ref'])
        out = self.handle()
        self.assertEqual((out['did'], out['by']), ('stop', None))
        self.assertEqual(len(flows.flow_questions(self.flow)), 1)

    def test_the_user_stops_the_flow_after_a_retry(self):
        self.gives_no_result(self.ref)
        self.handle()
        self.reply(self.lost_question(self.ref), RETRY)
        out = self.handle()
        self.gives_no_result(out['ref'])
        self.handle()
        self.reply(self.lost_question(out['ref']), STOP)
        out = self.handle()
        self.assertEqual((out['did'], out['by']), ('stop', 'user'))

    def test_the_stop_answer_of_the_user_during_the_wait_counts(self):
        qid = self.model_gives_up(self.ref)
        self.stops_during_the_wait(self.ref, qid)
        for blockable in (False, True):  # True: as for a story of `steps`
            with mock.patch.object(conductanswer, 'blockable', return_value=blockable):
                out = self.handle()
            self.assertEqual((out['did'], out['by'], out['qid']), ('stop', 'user', qid))
        self.assertEqual(self.decision_refs(), ['d1'])

    def test_a_question_of_a_prompt_that_closed_is_cancelled(self):
        self.gives_no_result(self.ref)
        self.handle()
        qid = self.lost_question(self.ref)['qid']
        self.close_prompt()
        out = conductprompt.catch_up(self.flow, self.record(), kind=self.KIND)
        self.assertEqual([(one['did'], one['qid']) for one in out], [('cancelled', qid)])
        self.assertEqual(conductprompt.catch_up(self.flow, self.record(), kind=self.KIND), [])


class SimplePrompt(Ends, simple_tests.SimpleCase):
    """A prompt of the plan session of the SIMPLE story."""

    def test_the_question_comes_and_the_flow_does_not_stop(self):
        self.step()  # the plan session
        self.ask()
        self.assertIsNone(self.step())
        ref = f'{self.flow}.d1'
        self.gives_no_result(ref)
        for _ in range(3):
            self.assertIsNone(self.step())
        q = self.lost_question(ref)
        self.is_active()
        self.reply(q, RETRY)
        self.assertIsNone(self.step())
        self.assertIsNone(self.step())
        self.assertEqual(self.decision(f'{self.flow}.d3')['state'], 'running')
        self.is_active()

    def test_a_plan_session_that_the_mirror_gives_back_keeps_the_retry_of_its_decision(self):
        """The folder is lost while the model runs. One start that gives up never stops the flow."""
        self.step()
        self.ask()
        self.assertIsNone(self.step())
        self.mirror_on()
        self.sup.save()  # written again: now the mirror takes the session
        for name in ('session.json', 'state.json'):
            (self.sdir / name).unlink()
        self.assertIsNone(self.step())
        ref = f'{self.flow}.d1'
        self.end(self.decision(ref), result={'outcome': 'gave-up', 'summary': 'no answer'})
        for _ in range(2):
            self.assertIsNone(self.step())
        self.assertEqual((self.decision(ref)['state'], len(self.launch.calls)), ('running', 2))
        self.is_active()

    def test_a_findings_question_with_no_start_left_takes_its_answer_with_no_question(self):
        self.step()
        self.sup.state['review_findings'] = prompt_tests.NoStartCase.FINDINGS
        self.ask(prompt_tests.NoStartCase.APPLY)
        self.assertIsNone(self.step())
        self.lose(f'{self.flow}.d1')
        self.limits(record_retries=0, story_decision_starts=1)
        self.assertIsNone(self.step())
        self.assertEqual([m['summary'] for m in self.inbox() if 'send' in m],
                         [prompt_tests.REVIEW_ALL])
        self.assertEqual((flows.flow_questions(self.flow), len(self.launch.calls)), ([], 1))


class EndStages(Ends, end_tests.EndCase):
    """The stages `ci` and `merge` of story 1."""

    def fixing(self):
        """The checks of story 1 failed, and the model works on them; its ref."""
        self.to_ci()
        self.checks_fail()
        self.assertIsNone(self.advance())
        return self.newest(CI)

    def publishes_fix(self):
        """The model publishes a new commit; its name."""
        with decide.in_folder(self.worktree('1')):
            publish.publish_run(mock.Mock(step='1', session=self.story()['run_session']))
        return self.step_info()['published_sha']

    def test_a_published_fix_merges_only_after_its_own_checks(self):
        ref = self.fixing()
        new = self.publishes_fix()
        self.checks_run()
        self.lose(ref)
        for _ in range(3):
            self.assertIsNone(self.advance())
            self.assertEqual((self.stage(), self.story()['ci']['sha'], self.merges), ('ci', new, []))
        self.assertEqual(self.lost_problems(ref), [('solved', None)])
        self.checks_pass()
        self.advance()
        self.assertEqual((self.stage(), self.merges), ('merge', []))
        self.advance()
        self.assertEqual([(sid, sha) for sid, sha, *_ in self.merges], [('1', new)])
        self.assertEqual((self.states()['1'], len(self.launch.calls)), ('done', 1))

    def test_a_published_fix_whose_checks_fail_starts_the_next_attempt_of_its_cycle(self):
        ref = self.fixing()
        self.publishes_fix()
        self.lose(ref)
        self.assertIsNone(self.advance())
        self.assertIsNone(self.advance())
        self.assertEqual((len(self.launch.calls), self.merges, self.stage()), (2, [], 'ci'))
        self.assertNotEqual(self.newest(CI), ref)
        self.assertEqual(conductfix.used(conductfix.entry_of(self.story(), CI)), 2)

    def test_a_conflict_that_the_model_merged_needs_nothing_more(self):
        self.to_merge()
        self.conflicts['1'] = end_tests.FILES
        self.assertIsNone(self.advance())
        ref = self.newest(MERGE)
        with flows.edit_flow(self.flow) as info:  # `design merge` of the model
            step = info['steps']['1']
            step.update(state='done', merged_sha='m-1')
            del step['conflicts'], step['conflict_sha']
        self.lose(ref)
        for _ in range(2):
            self.assertIsNone(self.advance())
        self.assertEqual((self.states()['1'], self.stage()), ('done', 'ended'))
        self.assertEqual(self.lost_problems(ref), [('solved', None)])

    def test_failed_checks_with_no_result_block_their_story_only(self):
        self.no_source(self.fixing())
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'blocked')
        self.assert_blocked()
        self.assertEqual(self.merges, [])

    def test_the_stop_answer_to_a_question_of_the_lost_model_stops_the_flow(self):
        ref = self.fixing()
        qid = questions.add(self.flow, f'decision-{ref}', 'Which side?', 'both', 'recovery',
                            options=['Ours', 'Stop the flow'], recommend=1)['qid']
        self.stops_during_the_wait(ref, qid, 'Stop the flow')
        self.assertEqual(self.advance()['conductor'], 'stopped')
        self.assertEqual(len(self.launch.calls), 1)

    def test_a_conflict_with_no_result_blocks_its_story_only(self):
        self.to_merge()
        self.conflicts['1'] = end_tests.FILES
        self.assertIsNone(self.advance())
        self.no_source(self.newest(MERGE))
        self.assertIsNone(self.advance())
        self.assertNotIn('conflicts', self.step_info())
        self.assert_blocked()
        self.assertEqual(len(self.merges), 1)  # the one that stopped on the conflict


class ResumedStart(Ends, end_tests.EndCase):
    """`AP resume` of a decision start that ended (`decidetries.save_head`): the commits that the owner
    made before the resume are not the fix of a model. The worktree of story 1 is a real repository."""

    def setUp(self):
        super().setUp()
        self.kill = None  # `before` or `after` the launch: the next resume dies there
        patcher = mock.patch.object(sessions, 'launch_reserved', self.launch_model)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.limits(decision_retry_delay='5m')

    def launch_model(self, sid, kind, target, cli_args, max_restarts, flow=None, extra=None):
        """`sessions.launch_reserved`: a resume gives no `command`, which FakeLaunch needs."""
        killed, self.kill = self.kill, None
        if killed == 'before':
            raise KeyboardInterrupt
        result = self.launch(sid, kind, target, cli_args, max_restarts, flow,
                             {'command': {'argv': []}, **extra})
        if killed == 'after':
            raise KeyboardInterrupt
        return result

    def fixing(self):
        """The checks of story 1 failed, and the model works on them; its ref."""
        self.ran()
        self.first = self.commit('1', 'story.txt')
        self.advance()  # it publishes the commit
        self.checks_fail()
        self.assertIsNone(self.advance())
        return self.newest(CI)

    def times_out(self, ref):
        """The newest model of the decision ends with no result."""
        self.end(guard.newest(self.decision(ref)['session']), status='failed', last_error='timeout')
        self.advance()

    def ended(self):
        """The first start ended with no commit, and the decision waits for the next one; its ref."""
        ref = self.fixing()
        self.times_out(ref)
        rec = self.decision(ref)
        self.assertEqual((rec['state'], rec['end_head'], rec['starts'][0]['head']),
                         ('waiting', self.first, self.first))
        return ref

    def resume(self, ref):
        """The real `AP resume` of the start; the new session."""
        sdir = self.folder(self.decision(ref)['session'])
        with decide.in_folder(self.repo):  # the resume changes the folder
            return control.resume_session(sdir, common.read_json(sdir / 'session.json'))['session']

    def dies(self, ref, point):
        self.kill = point
        with self.assertRaises(KeyboardInterrupt):
            self.resume(ref)

    def heads(self, ref):
        """(`head` of the only start, `end_head` of the decision)."""
        rec = self.decision(ref)
        [begun] = rec['starts']
        return begun['head'], rec['end_head']

    def assert_no_fix(self, ref, head):
        """The resumed model ends with no commit: the commit head of the owner is not its fix."""
        published = len(self.publishes)
        self.times_out(ref)
        rec = self.decision(ref)
        self.assertNotEqual((rec['state'], rec['problem']), ('settled', decidecheck.COMMITTED))
        self.assertEqual(self.heads(ref), (head, self.first))
        self.assertEqual((self.stage(), len(self.publishes)), ('ci', published))

    def assert_fix(self, ref, head, fix):
        """The resumed model ended after its commit fix, and the story goes on with it."""
        self.times_out(ref)
        rec = self.decision(ref)
        self.assertEqual((rec['state'], rec['problem']), ('settled', decidecheck.COMMITTED))
        self.assertEqual((self.heads(ref), self.stage()), ((head, fix), 'ran'))

    def test_a_commit_of_the_owner_before_the_resume_is_no_fix(self):
        ref = self.ended()
        owner = self.commit('1', 'owner.txt')
        self.assertEqual(self.resume(ref), guard.newest(self.decision(ref)['session']))
        self.assert_no_fix(ref, owner)

    def test_a_commit_of_the_resumed_model_is_its_fix(self):
        ref = self.ended()
        owner = self.commit('1', 'owner.txt')
        self.resume(ref)
        self.assert_fix(ref, owner, self.commit('1', 'fix.txt'))

    def test_a_killed_resume_with_no_model_takes_the_later_commit_of_the_owner_too(self):
        ref = self.ended()
        self.commit('1', 'owner.txt')
        self.dies(ref, 'before')
        owner = self.commit('1', 'more.txt')
        self.resume(ref)
        self.assert_no_fix(ref, owner)

    def test_a_killed_resume_with_a_model_keeps_the_head(self):
        ref = self.ended()
        owner = self.commit('1', 'owner.txt')
        self.dies(ref, 'after')
        fix = self.commit('1', 'fix.txt')  # the model works while the resume is dead
        self.resume(ref)
        self.assertEqual(self.heads(ref)[0], owner)
        self.assert_fix(ref, owner, fix)

    def test_a_start_with_no_recorded_end_keeps_its_head(self):
        ref = self.fixing()
        fix = self.commit('1', 'fix.txt')  # its model made it, and no pass saw the end yet
        self.end(self.decision(ref)['session'], status='failed', last_error='timeout')
        self.resume(ref)
        self.assert_fix(ref, self.first, fix)

    def test_a_busy_or_unreadable_record_starts_no_model_and_the_next_resume_goes_on(self):
        ref = self.ended()
        owner, calls = self.commit('1', 'owner.txt'), len(self.launch.calls)
        flow, did = decide.parse_ref(ref)
        with mock.patch.object(decidetries, 'HEAD_LOCK_S', 0), decide.record_lock(flow, did), \
                self.assertRaises(common.LockTimeout):
            self.resume(ref)
        with mock.patch.object(decidestore, 'read_safe', return_value=(None, 'damaged')), \
                self.assertRaises(common.LockTimeout):
            self.resume(ref)
        self.assertEqual((len(self.launch.calls), self.heads(ref)), (calls, (self.first,) * 2))
        self.resume(ref)
        self.assertEqual(len(self.launch.calls), calls + 1)
        self.assert_no_fix(ref, owner)


class FixAnswers(Ends, fix_tests.FixCase):
    """conductfix: the answer to the driver question, and a story that leaves its stages."""

    def test_checks_that_pass_now_have_no_commit_so_the_caller_reads_them_again(self):
        subject = {'story': '1', 'pr': fix_tests.PR}
        ref = decide.start(self.flow, CI, 'x', subject)['ref']
        raw = self.path(ref).read_bytes()
        self.lose(ref)
        self.limits(record_retries=0, story_decision_starts=1)
        view = decide.advance(ref)
        self.assertEqual((view['state'], view['event']), ('unrecovered', CI))
        view = decidelost.asked(ref, view)
        self.reply(self.lost_question(ref, STOP), RETRY)  # story 1 is a story of `steps`
        self.checks = ('passed',)
        attempt = mock.Mock()
        for back in (False, True):  # True: the old record is there again, but it counts no more
            with self.subTest(back=back), mock.patch.object(
                    conductanswer, 'blockable', return_value=False):  # as for the epic
                if back:
                    self.path(ref).write_bytes(raw)
                self.assertEqual(conductfix.replied(
                    self.conductor, '1', CI, conductfix.entry_of(self.story('1'), CI), view, attempt),
                                 conductfix.CLOSED)
        attempt.assert_not_called()

    def test_a_push_of_the_user_after_a_lost_record_starts_no_model(self):
        ref = self.first()
        self.no_source(ref)
        with mock.patch.object(conductanswer, 'blockable', return_value=False):  # as for the epic
            self.assertEqual(self.handle(CI, gone=lambda: True), conductfix.WAIT)
            self.reply(self.lost_question(ref, STOP), RETRY)
            self.assertEqual(self.handle(CI, gone=lambda: True), conductfix.FIXED)
        self.assertEqual((self.cycle(CI)['refs'], len(self.launch.calls)), ([ref], 1))

    def test_a_kill_and_an_unreadable_record_start_no_second_fix_model(self):
        with mock.patch.object(conductfix, 'save', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):  # the kill: the model runs with no ref
            self.handle(CI)
        ref = f'{self.flow}.d1'
        with self.unreadable(ref):
            for _ in range(2):
                self.assertEqual(self.handle(CI), conductfix.WAIT)
        self.assertEqual((self.cycle(CI)['refs'], len(self.launch.calls)), ([ref], 1))

    def test_a_story_that_ends_leaves_no_model_of_an_unreadable_record(self):
        ref = self.first()
        model = self.decision(ref)['session']
        flows.set_step(self.flow, '1', 'failed', reason='by hand')
        with self.unreadable(ref):
            conductend.end_stage(self.flow, '1', self.story('1'),
                                 flows.load_flow(self.flow)['steps']['1'])
        self.assertEqual((self.story('1')['stage'], self.stops), ('ended', [model]))

    def test_a_story_that_leaves_its_stages_ends_the_decision_and_its_question(self):
        ref = self.first()
        self.stop_fails = True
        self.lose(ref)
        self.assertEqual(decide.advance(ref)['state'], 'unrecovered')
        qid = decidelost.ask(ref)
        story = self.story('1')
        self.assertFalse(conductfix.settled(self.flow, '1', story, 'gone', stop=True))
        self.assertEqual(conductprompt.find_question(self.flow, qid)['state'], 'cancelled')
        self.assertTrue(conductfix.settled(self.flow, '1', story, 'merged'))
        self.stop_fails = False
        self.assertTrue(conductfix.settled(self.flow, '1', story, 'gone', stop=True))
        self.assertEqual(len(self.stops), 1)


class EpicGate(Ends, epic_tests.GateCase):
    """The fix cycles of the final request."""

    def failed(self):
        """The checks of the request failed, and the first decision runs; its ref."""
        self.head_checks(end_tests.run_check('FAILURE'), end_tests.run_check('SUCCESS'))
        self.go(3)
        return self.ref(CI)

    def test_a_pushed_fix_gets_the_checks_of_its_own_head(self):
        ref = self.failed()
        head = self.git.work({'fix.txt': 'fixed\n'})  # the model pushed it
        self.lose(ref)
        self.assertIsNone(self.step())
        self.assertIsNone(self.epic_ci())  # no result counts for the new head
        self.assertEqual(self.notes(conductepic.CHECKS_FIXED), [])
        self.head_checks(end_tests.run_check(status='IN_PROGRESS'))
        self.assertIsNone(self.go(2))
        self.assertEqual(self.epic_ci()['sha'], head)
        self.is_open()
        self.head_checks(end_tests.run_check('SUCCESS'))
        self.is_done(self.settle())
        self.assertEqual((self.lost_problems(ref), len(self.launch.calls)), ([('solved', None)], 1))

    def test_a_pushed_merge_of_the_base_goes_on(self):
        self.git.move_base({'README.md': 'base text\n'})
        self.git.work({'README.md': 'epic text\n'})
        self.assertIsNone(self.step())
        ref = self.ref(MERGE)
        self.git.model_merges(resolve={'README.md': 'both\n'})
        self.lose(ref)
        self.assertIsNone(self.step())
        self.assertEqual(len(self.notes(conductepic.CONFLICT_FIXED)), 1)
        self.head_checks(end_tests.run_check('SUCCESS'))
        self.assertIsNone(self.step())  # the publish
        self.head_checks(end_tests.run_check('SUCCESS'))
        self.is_done(self.settle())

    def test_no_result_asks_and_try_again_starts_the_next_attempt(self):
        ref = self.failed()
        self.no_source(ref)
        self.assertIsNone(self.go(3))
        q = self.lost_question(ref)
        self.is_active()
        self.reply(q, RETRY)
        self.assertIsNone(self.step())
        self.assertNotEqual(self.newest(CI, epic_tests.EPIC), ref)
        self.assertEqual(self.decision(self.newest(CI, epic_tests.EPIC))['state'], 'running')


class FailedRun(Ends, fail_tests.FailCase):
    """conductfail: the `run-failed` decision of story 1."""

    def test_no_result_blocks_the_story_only(self):
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        self.no_source(ref)
        self.assertIsNone(self.advance())
        self.assertEqual(self.states()['1'], 'blocked')
        self.assert_blocked()

    def test_a_run_that_the_model_resumed_is_followed(self):
        run = self.fail_run()
        self.advance()
        [ref] = self.refs(run)
        new = self.resume(run, 'run')
        self.lose(ref)
        for _ in range(2):
            self.assertIsNone(self.advance())
        self.assertEqual(decide.advance(ref)['state'], 'closed')
        self.assertEqual((self.story('1')['run_session'], self.states()['1']), (new, 'running'))
        self.assertEqual((self.lost_problems(ref), len(self.launch.calls)), ([('solved', None)], 1))


class DesignCheck(Ends, conductor_tests.ConductCase):
    """conductor.check: the `design-format` decision."""

    to_decision = conductor_tests.Format.to_decision

    def test_an_epic_that_is_ready_now_goes_on(self):
        ref = self.to_decision()
        self.epic()  # the model corrected it
        self.lose(ref)
        self.assertIsNone(self.step())
        self.assertEqual((self.record()['step'], self.record()['check']['verdict']),
                         ('explain', 'ready'))

    def test_no_result_asks_and_try_again_starts_one_more(self):
        ref = self.to_decision()
        self.no_source(ref)
        for _ in range(2):
            self.assertIsNone(self.step())
        q = self.lost_question(ref)
        self.is_active()
        self.reply(q, RETRY)
        self.assertIsNone(self.step())
        new = self.record()['check']['decision']
        self.assertEqual((new, self.decision(new)['state']), (f'{self.flow}.d2', 'running'))

    def test_the_stop_answer_of_the_user_during_the_wait_stops_the_flow(self):
        ref = self.to_decision()
        for _ in range(3):
            if self.decision(ref)['state'] != 'settled':
                self.end(self.decision(ref), result={'outcome': 'gave-up', 'summary': 'no answer'})
                decide.advance(ref)
        models = len(self.launch.calls)
        self.stops_during_the_wait(ref, self.decision(ref)['driver_question'])
        self.assertEqual(self.step()['conductor'], 'stopped')
        self.assertEqual(len(self.launch.calls), models)


class ChangeBatch(Ends, change_tests.RunCase):
    """changerun and changeresume: a change request of story 1."""

    def stop_session(self, sdir, **kwargs):
        return self.fake_stop(sdir, **kwargs)

    def deciding(self):
        """The decision of the one change runs: (the change, its ref)."""
        [cid] = self.revising()
        self.passes()
        return cid, self.entry()['refs'][cid]

    def test_a_plan_that_has_the_change_is_taken(self):
        cid, ref = self.deciding()
        self.model_ends(text=change_tests.REVISED)
        self.lose(ref)
        self.passes()
        self.assertEqual(self.entry()['done'], [cid])
        self.assertIn(self.message(cid), self.subjects())
        self.assertEqual((self.lost_problems(ref), len(self.launch.calls)), ([('solved', None)], 1))

    def test_a_plan_of_a_stopped_model_is_not_committed_before_the_new_model_ends(self):
        cid, ref = self.deciding()
        self.write_plan(change_tests.REVISED)  # one edit, and more can follow
        self.lose(ref)
        self.passes(2)
        self.assertEqual((self.entry()['done'], len(self.launch.calls)), ([], 2))
        self.assertNotIn(self.message(cid), self.subjects())
        self.write_plan(change_tests.FILTER)
        self.end_decision(decide.advance(ref), {'outcome': 'fixed', 'summary': 'all of the change'})
        self.passes()
        self.assertEqual(self.entry()['done'], [cid])
        self.assertIn(self.message(cid), self.subjects())

    def test_no_result_blocks_the_story_restores_the_plan_and_starts_no_model(self):
        cid, ref = self.deciding()
        self.write_plan(change_tests.REVISED)
        self.no_source(ref)
        models = len(self.launch.calls)
        self.passes()
        self.assertEqual(self.states()['1'], 'blocked')
        self.restart_conductor()
        self.passes(3)
        self.assertEqual((self.text(), self.entry()['phase'], self.entry()['batch']),
                         (change_tests.DONE, None, []))
        self.assertEqual((len(self.launch.calls), self.resumed, self.open_questions()),
                         (models, [], []))
        self.assertNotIn(self.message(cid), self.subjects())
        self.assertNotIn(self.line(cid)[0], ('applied', 'refused'))  # it waits for the requeue
        self.is_active()
        flows.set_step(self.flow, '1', 'queued')
        self.passes(3)
        self.assertEqual(self.line(cid)[0], 'applied')  # the story text has it

    def test_a_batch_that_leaves_waits_for_an_old_model_that_does_not_stop(self):
        cid, ref = self.deciding()
        self.stop_fails = True
        self.lose(ref)
        with mock.patch.object(self, 'fake_stop', side_effect=flows.FlowError('busy')):
            self.assertEqual(decide.advance(ref)['state'], 'unrecovered')
            qid = decidelost.ask(ref)
            self.assertFalse(changeresume.end_decisions(self.flow, '1', [ref]))
        self.assertTrue(changeresume.end_decisions(self.flow, '1', [ref]))
        self.assertEqual(conductprompt.find_question(self.flow, qid)['state'], 'cancelled')


class SimpleBatch(Ends, simple_changes.QuestionCase):
    """The same batch of the SIMPLE story."""

    def stop_session(self, sdir, **kwargs):
        if self.stop_fails:
            raise flows.FlowError('another command moves the session now')
        return self.fake_stop(sdir, **kwargs)

    def test_no_result_refuses_the_change_and_the_flow_goes_on(self):
        [cid] = self.started()
        self.write_plan(simple_changes.NEW_PLAN)
        self.no_source(self.entry()['refs'][cid])
        for _ in range(3):
            self.assertIsNone(self.step())
        self.assertEqual(self.lines()[-1], (cid, 'refused', None, 'no-decision'))
        self.assertEqual((self.text(), self.entry()['phase']), (simple_changes.PLAN_TEXT, None))
        self.assertEqual((len(self.launch.calls), len(self.asked())), (1, 1))
        self.assertTrue(flows.unanswered(self.asked()[-1]))  # the implement question
        self.is_active()

    def test_the_old_plan_comes_back_only_when_no_old_model_can_write_it(self):
        [cid] = self.started()
        ref = self.entry()['refs'][cid]
        self.stop_fails = True
        self.lose(ref)
        for _ in range(2):
            self.assertIsNone(self.step())
        self.assertEqual((decide.advance(ref)['state'], self.lines()[-1][1]),
                         ('unrecovered', 'applying'))
        self.stop_fails = False
        self.assertIsNone(self.step())
        self.assertEqual(self.lines()[-1], (cid, 'refused', None, 'no-decision'))


class SimpleRevision(Ends, simple_changes.decide_tests.DecideCase):
    """simpledecide.revise: `Revise the plan` of the user."""

    def revising(self):
        self.question()
        self.choose(simpleexplain.REVISE, text='Use Redis')
        while not (self.story()['revise'] or {}).get('ref'):
            self.assertIsNone(self.step())
        return self.story()['revise']['ref']

    def test_a_revised_plan_gets_its_check_and_a_new_question(self):
        ref = self.revising()
        self.write_plan(simple_changes.NEW_PLAN)
        self.end(self.decision(ref), result={'outcome': 'fixed', 'summary': 'uses Redis'})
        self.lose(ref)
        for _ in range(3):
            self.assertIsNone(self.step())
        self.assertEqual((len(self.asked()), self.lost_problems(ref)), (2, [('solved', None)]))

    def test_no_result_asks_and_never_stops_the_flow_itself(self):
        ref = self.revising()
        self.no_source(ref)
        for _ in range(3):
            self.assertIsNone(self.step())
        q = self.lost_question(ref)
        self.is_active()
        self.reply(q, RETRY)
        for _ in range(2):
            self.assertIsNone(self.step())
        new = self.story()['revise']['ref']
        self.assertEqual((new, self.decision(new)['state']), (f'{self.flow}.d2', 'running'))

    def test_a_new_revision_does_not_take_an_old_decision_whose_record_comes_back(self):
        ref = self.revising()
        self.write_plan(simple_changes.NEW_PLAN)
        self.end(self.decision(ref), result={'outcome': 'fixed', 'summary': 'uses Redis'})
        while len(self.asked()) < 2:
            self.assertIsNone(self.step())
        with self.unreadable(ref):
            self.choose(simpleexplain.REVISE, text='Use Postgres')
            self.assertIsNone(self.step())  # the next round opens
        while not (self.story()['revise'] or {}).get('ref'):
            self.assertIsNone(self.step())
        new = self.story()['revise']['ref']
        self.assertEqual((new, len(self.launch.calls)), (f'{self.flow}.d2', 2))
        self.assertIn('Use Postgres', Path(self.decision(new)['job']).read_text(encoding='utf-8'))

    def test_the_stop_answer_of_the_user_stops_the_flow(self):
        ref = self.revising()
        self.no_source(ref)
        self.step()
        self.reply(self.lost_question(ref), STOP)
        self.assertEqual(self.step()['conductor'], 'stopped')


if __name__ == '__main__':
    unittest.main()

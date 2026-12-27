"""conductprompt: the prompts of the design session that the conductor runs (Story 4).

Unit tests with no process. The design session is a `Supervisor` object over a session folder of
the flow, with a fake runner (`FakeProc`): the test makes its prompts with `handle_prompt` and
delivers the inbox with `process_inbox`. The decision model is the fake launch of
test_autopilot_decision (`FakeLaunch` writes the decide session by hand, the test writes its end
and its result.json), with a fake `claude` on the program lookup.
"""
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
    common, conductanswer, conductprompt, conductrec, decide, decidebudget, decidejob, flows,
    flowtext, flowwatch, questions, retry, supervisor, timing)
from autopilot_driver.patterns import (  # noqa: E402
    DESIGN_REVIEW_PICK_Q, REVIEW_ALL, REVIEW_APPLY_Q, REVIEW_EXTERNAL, REVIEW_NONE, REVIEW_PICK_Q,
    REVIEW_SAME, REVIEW_SKIP)
import test_autopilot_decision as decisions  # noqa: E402  (a module import: no test runs twice)
from test_autopilot_questions import default_policy  # noqa: E402

SID = '20261210-100000-plan-d1d1'
CHOICE = {'kind': 'choice', 'question': 'Which store should the cache use?',
          'options': ['SQLite', 'Files'], 'free_text': False}


class Killed(BaseException):
    """A kill of the conductor at one step (no `except Exception` catches it)."""


def timer_answer(flow, qid):
    """The timer takes the recommendation of the open question qid: the answer `by auto`."""
    with questions.queue_lock(flow):
        [q] = [x for x in questions.sweep(flow) if x['qid'] == qid]
        questions.settle(q, q['recommend'], 'auto', 'no reply: took the recommended option',
                         waited=15)


class FakeProc:
    """The runner of the design session: it takes the answers and never ends."""

    def __init__(self):
        self.pid, self.rc, self.returncode = 0, None, None
        self.stdin = mock.MagicMock()

    def poll(self):
        return None


class PromptCase(decisions.DecisionCase):
    """A complex flow with a design session (a Supervisor object) and a fake decision model."""

    META = {'mode': 'design'}     # the session.json keys of the kind of the session
    KIND = conductprompt.DESIGN   # the kind that handle and catch_up pass

    def setUp(self):
        super().setUp()
        default_policy(self)  # the asserted times are the built-in ones
        self.flow = flows.start_flow('complex', 'add a design step', str(self.repo))['flow']
        self.sdir = self.state / 'sessions' / SID
        (self.sdir / 'inbox').mkdir(parents=True)
        common.write_json(self.sdir / 'session.json', {
            'kind': 'plan', **self.META, 'target': 'add a design step',
            'repo': str(self.repo), 'argv': ['ralphex'], 'flow': self.flow,
            'queue_prompts': True, 'policy': timing.load_policy(), 'created': common.now()})
        self.sup = supervisor.Supervisor(self.sdir)
        self.addCleanup(self.sup.log.close)
        self.sup.proc = FakeProc()
        self.sup.save()

    def ask(self, prompt=None):
        """The runner asks prompt: the open prompt of the session state."""
        self.sup.handle_prompt(dict(prompt or CHOICE))
        return self.waiting()

    def waiting(self):
        return common.read_json(self.sdir / 'state.json').get('waiting')

    def record(self):
        return conductrec.read(self.flow) or {}

    def handle(self, waiting=None):
        return conductprompt.handle(self.flow, SID, waiting or self.waiting(), self.record(),
                                    self.KIND)

    def handled(self):
        return self.record().get('handled', {})  # no record yet: nothing handled

    def decision(self, ref):
        return decide.view(decide.read_record(*decide.parse_ref(ref)))

    def decision_refs(self):
        root = decide.decisions_dir(self.flow)
        return sorted(d.name for d in root.iterdir() if decide.ID_RE.fullmatch(d.name)) \
            if root.is_dir() else []

    def inbox(self):
        return [common.read_json(p) for p in sorted((self.sdir / 'inbox').glob('*.json'))]

    def flow_entries(self, **match):
        return [e for e in common.read_jsonl(common.flow_dir(self.flow) / 'decisions.jsonl')
                if all(e.get(k) == v for k, v in match.items())]

    def model_asks(self, ref):
        """The model adds the critical question with a recommendation and ends with `asked`."""
        w = self.waiting()
        q = questions.add(self.flow, f'decision-{ref}', 'Which store should the cache use?',
                          'a real trade-off of speed and setup', 'recovery', session=SID,
                          prompt=w['id'], recommend=1)
        self.end(self.decision(ref), result={'outcome': 'asked', 'qid': q['qid'],
                                             'summary': 'a real trade-off'})
        return q['qid']

    def model_gives_up(self, ref):
        """Each start of the decision ends with `gave-up`: decide retries once, then it settles
        with the driver question."""
        for _ in range(1 + retry.SHIPPED['decision']['retries']):
            view = self.decision(ref)
            if view['state'] == 'settled':
                break
            self.end(view, result={'outcome': 'gave-up', 'summary': 'no answer found'})
            decide.advance(ref)
        view = self.decision(ref)
        self.assertEqual((view['state'], view['outcome']), ('settled', 'gave-up'))
        return view['driver_question']


class Keys(unittest.TestCase):
    """handled_key: the session id, the prompt id and the hash of answers.prompt_key."""

    def test_the_kind_of_each_plan_prompt(self):
        pick = {'kind': 'choice', 'question': REVIEW_PICK_Q,
                'options': [REVIEW_EXTERNAL, REVIEW_SAME],
                'review': {'step': 'pick', 'default': {'answer': REVIEW_SAME, 'reason': 'x'}}}
        cases = (
            ({'kind': 'text', 'prompt': 'log in', 'login': 'claude'}, 'login'),
            ({'kind': 'yesno', 'question': 'Continue with plan implementation?'}, 'supervisor'),
            (pick, 'review'),
            ({'kind': 'question', 'question': REVIEW_APPLY_Q, 'options': [REVIEW_ALL],
              'review': {'step': 'apply'}}, 'review'),  # no default: still the rules first
            ({'kind': 'draft', 'question': 'q', 'actions': ['accept']}, 'draft'),
            (CHOICE, 'decision'),
        )
        for prompt, kind in cases:
            with self.subTest(kind=kind, prompt=prompt.get('question') or prompt.get('prompt')):
                self.assertEqual(conductprompt.kind_of(prompt, conductprompt.PLAN), kind)
        self.assertEqual(conductprompt.kind_of(pick), 'default')  # the design kind
        self.assertEqual(conductprompt.event_of(pick, conductprompt.PLAN), 'review-choice')
        self.assertEqual(conductprompt.event_of(CHOICE, conductprompt.PLAN), 'plan-prompt')
        self.assertEqual(conductprompt.event_of(pick), 'design-prompt')


class GaveUp(PromptCase):
    """A decision that gave up: the driver question and its two answers."""

    def gave_up(self):
        w = self.ask()
        ref = self.handle()['ref']
        qid = self.model_gives_up(ref)
        out = self.handle()
        self.assertEqual(out, {'did': 'gave-up', 'key': conductprompt.handled_key(SID, w),
                               'ref': ref, 'qid': qid})
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)
        self.assertEqual((q['from'], q['options']), ('driver', decide.OPTIONS))
        return w, ref, qid

    def test_a_decision_with_no_story_recommends_a_retry_and_only_the_user_stops_the_flow(self):
        """The design stage has no other story to go on, so the recommendation is no stop answer."""
        w, ref, qid = self.gave_up()
        q = next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)
        self.assertEqual((q['kind'], q['recommend']['summary'], q['options']),
                         ('question', conductprompt.RETRY, decide.OPTIONS))
        self.assertNotIn(decidebudget.BLOCKS_ONLY, q['reason'])
        self.assertEqual(self.handle()['did'], 'gave-up')  # it waits for the answer
        questions.answer(qid, choice=1)  # `Stop the story`, by the user
        out = self.handle()
        self.assertEqual((out['did'], out['by']), ('stop', 'user'))

    def taken(self):
        return [key.partition(':')[0] for key in self.record().get('taken', {}).get('design', ())]

    def test_the_timer_takes_the_retry_one_time_for_each_prompt(self):
        w, ref, qid = self.gave_up()
        timer_answer(self.flow, qid)
        out = self.handle()
        self.assertEqual((out['did'], out['old'], self.taken()), ('retry', ref, ['design-prompt']))
        self.assertIsNone(self.model_gives_up(out['ref']))  # no second question
        out = self.handle()
        self.assertEqual((out['did'], out['by'], out['qid']), ('stop', None, None))
        self.assertEqual(len(flows.flow_questions(self.flow)), 1)
        # another prompt has a question of its own
        self.sup.state.update(waiting=None)
        self.ask({'kind': 'choice', 'question': 'Which port?', 'options': ['1', '2']})
        self.assertIsNotNone(self.model_gives_up(self.handle()['ref']))

    def test_a_kill_after_the_answer_of_the_timer_gives_no_second_try(self):
        w, ref, qid = self.gave_up()
        timer_answer(self.flow, qid)
        with mock.patch.object(decide, 'start', side_effect=Killed('start')), \
                self.assertRaises(Killed):
            self.handle()
        self.assertEqual(self.taken(), ['design-prompt'])
        out = self.handle()
        self.assertEqual(out['did'], 'retry')
        self.assertIsNone(self.model_gives_up(out['ref']))

    def test_a_free_reply_of_the_user_is_a_retry_and_clears_the_mark(self):
        w, ref, qid = self.gave_up()
        conductrec.note_answer(self.flow, None, 'start', 'auto')
        questions.answer(qid, text='I fixed the file, go on')
        out = self.handle()
        self.assertEqual((out['did'], out['old'], self.record()['taken']), ('retry', ref, {}))

    def test_a_cancelled_question_is_no_retry(self):
        w, ref, qid = self.gave_up()
        questions.cancel(self.flow, 'no reply', qid=qid)
        out = self.handle()
        self.assertEqual((out['did'], out['by'], out['qid']), ('stop', None, qid))
        self.assertEqual(self.decision_refs(), ['d1'])

    def test_with_no_start_left_no_option_is_recommended(self):
        w = self.ask()
        ref = self.handle()['ref']
        with mock.patch.object(decidebudget, 'starts_left', return_value=False):
            qid = self.model_gives_up(ref)
        q = conductprompt.find_question(self.flow, qid)
        self.assertEqual((q['kind'], q['recommend']), ('question', None))
        self.assertTrue(q['reason'].endswith(decidebudget.NO_REPLY))

    def test_a_prompt_that_closed_during_the_delay_gets_no_new_start(self):
        decisions.autopilot_fence.limits(self, decision_retry_delay='5m')
        w = self.ask()
        ref = self.handle()['ref']
        self.end(self.decision(ref), result={'outcome': 'gave-up', 'summary': 'no answer found'})
        self.assertEqual(self.handle()['state'], 'waiting')
        common.atomic_write(self.sdir / 'inbox' / '1.json', json.dumps(
            {'send': '1\n', 'summary': 'SQLite', 'by': 'user', 'prompt_id': w['id']}))
        self.sup.process_inbox()
        with mock.patch.object(common, 'now', return_value=common.now() + 600):
            conductprompt.catch_up(self.flow, self.record(), kind=self.KIND)
        self.assertEqual((self.decision(ref)['state'], len(self.launch.calls)), ('settled', 1))

    def test_a_kill_after_the_new_start_starts_no_third_decision(self):
        w, ref, qid = self.gave_up()
        questions.answer(qid, choice=2)
        with mock.patch.object(conductprompt, 'remember', side_effect=Killed):
            with self.assertRaises(Killed):
                self.handle()
        self.assertEqual(self.handled(), {conductprompt.handled_key(SID, w): ref})
        out = self.handle()  # the restart reads the old ref and finds the new decision
        self.assertEqual((out['did'], out['ref']), ('retry', f'{self.flow}.d2'))
        self.assertEqual(self.decision_refs(), ['d1', 'd2'])
        self.assertEqual(self.handle()['did'], 'decision')
        self.assertEqual(self.decision_refs(), ['d1', 'd2'])


class Drafts(PromptCase):
    """The design draft: decide whether to answer it or use the queue."""

    DRAFT = '# Epic\n\nThe draft of the epic.\n'

    def draft_prompt(self, problems=True):
        (self.sdir / 'draft.md').write_text(self.DRAFT, encoding='utf-8')
        (self.sdir / 'draft-edited.md').write_text(self.DRAFT, encoding='utf-8')
        if problems:
            (self.sdir / 'draft-problems.md').write_text('- no Goal section\n', encoding='utf-8')
        return {'kind': 'draft', 'question': 'Accept this design?',
                'actions': ['accept', 'revise', 'edited', 'reject'],
                'draft_file': str(self.sdir / 'draft.md'),
                'edited_file': str(self.sdir / 'draft-edited.md'),
                'problems_file': str(self.sdir / 'draft-problems.md') if problems else None}


class NoStartCase(Drafts):
    """Story 14: no decision start is left for the story of the session (a plan session of the story
    2). The helpers of the tests below."""

    META = {'executor': 'claude', 'step': 2}
    KIND = conductprompt.PLAN
    MAX = retry.DEFAULTS[retry.STORY_STARTS]
    WHY = 'no decision start is left for story 2'
    PICK = {'kind': 'choice', 'question': REVIEW_PICK_Q,
            'options': [REVIEW_EXTERNAL, REVIEW_SAME, REVIEW_SKIP], 'free_text': False}
    APPLY = {'kind': 'question', 'question': REVIEW_APPLY_Q, 'options': [REVIEW_ALL, REVIEW_NONE],
             'free_text': False}
    FINDINGS = [{'n': 1, 'severity': 'MAJOR', 'text': 'Task 1 - no test of the lock'},
                {'n': 2, 'severity': 'MINOR', 'text': 'Task 2 - a wrong file name'}]

    def setUp(self):
        super().setUp()
        self.sup.state['review_findings'] = self.FINDINGS  # as the supervisor reads them

    def spend(self, count, story='2'):
        """A settled decision of the story that used count starts: the model never ran."""
        rec = decide.new_record(self.flow, 'plan-prompt',
                                {'session': 'no-such-session', 'prompt': 'p0', 'story': story}, 60)
        start = {'session': None, 'time': 1, 'end': 1, 'problem': 'no-result'}
        decide.save(dict(rec, starts=[dict(start) for _ in range(count)], state='settled',
                         outcome='gave-up'))

    def answered_by_autopilot(self, w):
        return self.flow_entries(session=SID, prompt=w['id'], by='autopilot', kind='decision')

    def queue(self):
        return flows.flow_questions(self.flow)

    def sent(self):
        """The answers in the inbox of the session (not the messages of `hold`)."""
        return [m for m in self.inbox() if 'send' in m]

    def assert_no_start_answer(self, out, w, summary, models=0):
        """The prompt got the answer of no_start: one inbox message, one log line with `trivial`, no
        question and no model but the `models` that ran before; the record keeps the value."""
        self.assertEqual((out['did'], out['answer']), (conductprompt.NO_START, summary))
        self.assertEqual([(m['summary'], m['by']) for m in self.sent()], [(summary, 'autopilot')])
        [entry] = self.answered_by_autopilot(w)
        self.assertEqual((entry['trivial'], entry['reason']), (True, self.WHY))
        self.assertNotIn('decision', entry)  # `log_trivial` and `catch_up` match `decision`
        self.assertFalse(entry['reason'].startswith('trivial:'))  # qshow and termreport read it
        self.assertEqual(flowwatch.not_asked(common.flow_dir(self.flow)), [entry])
        self.assertTrue(flowtext.skipped_line(entry).startswith('⏩ '))
        self.assertEqual(self.handled(),
                         {conductprompt.handled_key(SID, w): conductprompt.NO_START})
        self.assertEqual((len(self.launch.calls), self.queue()), (models, []))
        self.assertEqual(conductprompt.catch_up(self.flow, self.record(), kind=self.KIND), [])


class Findings(NoStartCase):
    """The decision of the findings question of a plan review gets each finding in full."""

    TITLE = '## Review Findings'

    def job_of(self, prompt):
        """The job text of the one decision that the prompt starts."""
        view = self.decision(self.handle(self.ask(prompt))['ref'])
        self.assertEqual((view['state'], len(self.launch.calls)), ('running', 1))
        return Path(view['job']).read_text(encoding='utf-8')

    def test_a_long_list_is_in_the_job_with_each_id_and_its_full_text(self):
        found = [dict(self.FINDINGS[0], n=n, text=f'Task {n} - ' + 'word ' * 1200 + f'end {n}')
                 for n in range(1, 5)]
        self.sup.state['review_findings'] = found
        text = self.job_of(self.APPLY)
        self.assertGreater(sum(len(f['text']) for f in found), 2 * decidejob.TEXT_LIMIT - 1000)
        for one in found:
            self.assertIn(f"\n{one['n']} MAJOR: {one['text']}\n", text)

    def test_a_prompt_with_no_findings_takes_the_ones_of_the_session(self):
        w = self.ask(self.APPLY)
        self.assertEqual(w['review'].pop('findings'), self.FINDINGS)
        view = self.decision(self.handle(w)['ref'])
        self.assertIn('\n1 MAJOR: Task 1 - no test of the lock\n2 MINOR: Task 2 - a wrong file name\n',
                      Path(view['job']).read_text(encoding='utf-8'))

    def test_the_reviewer_pick_starts_with_no_findings_section(self):
        self.assertNotIn(self.TITLE, self.job_of(self.PICK))

    def test_a_clarifying_question_starts_with_no_findings_section(self):
        self.assertNotIn(self.TITLE, self.job_of(CHOICE))

    def test_findings_that_are_not_available_start_no_model_and_give_one_problem(self):
        long = [dict(self.FINDINGS[0], text='x' * decidejob.FINDINGS_LIMIT)]
        for number, found in enumerate(([], long), start=1):
            with self.subTest(findings=len(found)):
                self.sup.state['review_findings'] = found
                w = self.ask(dict(self.APPLY, options=[REVIEW_ALL, f'None {number}']))
                view = self.decision(self.handle(w)['ref'])
                self.assertEqual((view['state'], view['outcome'], view['problem']),
                                 ('settled', 'gave-up', 'findings'))
                self.assertFalse(Path(view['job']).exists())
                self.assertEqual(self.handle(w)['did'], 'gave-up')  # the next pass adds nothing
                [note] = [note for note in retry.problems(self.flow).values()
                          if note['cause'] == view['id']]
                self.assertEqual((note['state'], note['subject'], note['what']), (
                    'open', '2', 'the decision model gave no result: findings'))
        self.assertEqual((len(self.launch.calls), len(retry.problems(self.flow))), (0, 2))


class NoStart(NoStartCase):
    """The conductor starts no model for a new prompt, and a trivial prompt gets its answer."""

    def test_the_findings_question_applies_all_findings_with_no_model(self):
        self.spend(self.MAX)
        w = self.ask(self.APPLY)
        self.assert_no_start_answer(self.handle(w), w, REVIEW_ALL)
        self.assertEqual(self.handle(w)['did'], 'handled')  # once: no second answer
        self.assertEqual(len(self.sent()), 1)

    def test_the_reviewer_pick_takes_its_default(self):
        self.spend(self.MAX)
        w = self.ask(self.PICK)
        self.assert_no_start_answer(self.handle(w), w, w['review']['default']['answer'])

    def test_a_rule_of_the_user_comes_first_and_has_no_trivial_key(self):
        self.spend(self.MAX)
        common.log_decision(common.flow_dir(self.flow), kind='decision', by='user',
                            text='rule: skip-plan-review')
        w = self.ask(self.PICK)
        out = self.handle(w)
        self.assertEqual((out['did'], out['answer']), (conductprompt.RULE, REVIEW_SKIP))
        [entry] = self.answered_by_autopilot(w)
        self.assertNotIn('trivial', entry)

    def test_another_story_with_starts_left_still_starts_its_decision(self):
        self.spend(self.MAX, story='3')
        w = self.ask(self.APPLY)
        self.assertEqual(self.handle(w)['did'], 'decision')
        self.assertEqual((len(self.launch.calls), self.sent()), (1, []))

    def test_a_plan_draft_keeps_its_queue_question_with_accept(self):
        self.spend(self.MAX)
        w = self.ask(self.draft_prompt())
        state = common.read_json(self.sdir / 'state.json')
        common.write_json(self.sdir / 'state.json',
                          dict(state, repo_draft={'path': w['edited_file']}))  # a draft in Git
        out = self.handle(w)
        self.assertEqual(out['did'], 'draft')
        [q] = self.queue()
        self.assertEqual((q['kind'], q['question'], q['qid']),
                         ('draft', conductprompt.PLAN.draft_question, out['qid']))
        self.assertEqual((self.launch.calls, self.sent()), ([], []))
        self.assertEqual(self.handle(w)['did'], 'handled')
        self.assertEqual(len(self.queue()), 1)

    def test_another_prompt_gets_one_queue_question_with_the_safe_answer(self):
        self.spend(self.MAX)
        w = self.ask()
        out = self.handle(w)
        self.assertEqual(out['did'], 'asked')
        [q] = self.queue()
        self.assertEqual((q['qid'], q['from'], q['options'], q['reason']),
                         (out['qid'], conductprompt.SENDER, CHOICE['options'], self.WHY))
        self.assertEqual(q['recommend']['summary'], 'SQLite')  # `fallback_answer`: no stop answer
        self.assertEqual((self.launch.calls, self.sent()), ([], []))
        self.assertEqual(self.handle(w)['did'], 'handled')  # the qid is the handled value
        self.assertEqual(len(self.queue()), 1)

    def test_a_review_prompt_with_no_offered_answer_gets_the_queue_question(self):
        self.spend(self.MAX)
        w = self.ask(dict(self.APPLY, options=[REVIEW_NONE]))  # no `All findings`
        out = self.handle(w)
        self.assertEqual(out['did'], 'asked')
        [q] = self.queue()
        self.assertEqual((q['options'], q['recommend']['summary']), ([REVIEW_NONE], REVIEW_NONE))
        self.assertEqual((self.launch.calls, self.sent()), ([], []))

    def test_a_kill_between_the_answer_and_its_record_gives_one_answer_and_one_line(self):
        self.spend(self.MAX)
        w = self.ask(self.APPLY)
        with mock.patch.object(conductanswer, 'remember', side_effect=Killed):
            with self.assertRaises(Killed):
                self.handle(w)
        self.assertEqual(self.handled(), {})
        self.assert_no_start_answer(self.handle(w), w, REVIEW_ALL)  # the answer waits in the inbox

    def test_a_kill_between_the_post_and_the_line_gets_the_missing_line(self):
        self.spend(self.MAX)
        w = self.ask(self.APPLY)
        with mock.patch.object(conductanswer, 'log_answer', side_effect=Killed):
            with self.assertRaises(Killed):
                self.handle(w)
        self.sup.process_inbox()  # the runner got the answer: the prompt is closed
        self.assertEqual(self.answered_by_autopilot(w), [])
        self.assertEqual(self.handle(w)['did'], 'closed')  # the pass of the restart: no new post
        [entry] = self.answered_by_autopilot(w)
        self.assertEqual((entry['trivial'], entry['reason']), (True, self.WHY))
        self.assertEqual(self.handle(w)['did'], 'closed')
        self.assertEqual(len(self.answered_by_autopilot(w)), 1)
        answers = [e for e in common.read_jsonl(self.sdir / 'events.jsonl')
                   if e.get('kind') == 'answered']
        self.assertEqual([e['by'] for e in answers], ['autopilot'])

    def test_a_closed_prompt_that_the_user_answered_gets_no_line(self):
        self.spend(self.MAX)
        w = self.ask(self.APPLY)
        common.atomic_write(self.sdir / 'inbox' / '1.json', json.dumps(
            {'send': 'None\n', 'summary': 'None', 'by': 'user', 'prompt_id': w['id']}))
        self.sup.process_inbox()
        self.assertEqual(self.handle(w)['did'], 'closed')
        self.assertEqual(self.answered_by_autopilot(w), [])


class NoStartGaveUp(NoStartCase):
    """A review prompt whose decision gave up while no start is left for its story."""

    def start_decision(self, w):
        out = self.handle(w)
        self.assertEqual(out['did'], 'decision')
        return out['ref']

    def finish(self, ref, ends):
        """The model of the decision ends `ends` times with no result."""
        for _ in range(ends):
            self.end(self.decision(ref))
            decide.advance(ref)
        view = self.decision(ref)
        self.assertEqual((view['state'], view['outcome']), ('settled', 'gave-up'))
        return view

    def test_a_decision_that_settled_budget_gives_the_answer_and_no_question(self):
        self.spend(self.MAX - 1)
        w = self.ask(self.APPLY)
        view = self.finish(self.start_decision(w), 1)  # the last start ended: no retry is left
        self.assertEqual((view['problem'], view['driver_question']), ('budget', None))
        self.assert_no_start_answer(self.handle(w), w, REVIEW_ALL, models=1)

    def test_a_retry_that_ran_out_of_starts_gives_the_answer_and_no_question(self):
        self.spend(self.MAX - 2)
        w = self.ask(self.APPLY)
        view = self.finish(self.start_decision(w), 2)  # the retry used the last start
        self.assertEqual((view['problem'], view['driver_question']), ('no-result', None))
        self.assert_no_start_answer(self.handle(w), w, REVIEW_ALL, models=2)

    def test_a_decision_that_started_with_no_start_left_takes_the_same_path(self):
        w = self.ask(self.PICK)
        self.spend(self.MAX)
        view = decide.start(self.flow, 'review-choice', 'text', conductprompt.subject_of(SID, w))
        self.assertEqual((view['outcome'], view['problem'], view['driver_question']),
                         ('gave-up', 'budget', None))
        conductprompt.remember(self.flow, self.record(), conductprompt.handled_key(SID, w),
                               view['ref'])
        self.assert_no_start_answer(self.handle(w), w, w['review']['default']['answer'])

    def test_a_decision_that_gave_up_with_starts_left_keeps_its_driver_question(self):
        w = self.ask(self.APPLY)
        ref = self.start_decision(w)
        qid = self.model_gives_up(ref)
        out = self.handle(w)
        self.assertEqual((out['did'], out['qid']), ('gave-up', qid))
        self.assertEqual(self.sent(), [])

    def test_an_open_driver_question_is_cancelled_when_no_start_is_left(self):
        w = self.ask(self.APPLY)
        qid = self.model_gives_up(self.start_decision(w))  # an older version asked it
        self.spend(self.MAX)
        self.assert_no_start_answer_after_question(self.handle(w), w)
        self.assertEqual({q['qid']: q['state'] for q in self.queue()}, {qid: 'cancelled'})

    def test_try_the_decision_again_with_no_start_left_starts_no_decision(self):
        w = self.ask(self.APPLY)
        qid = self.model_gives_up(self.start_decision(w))
        questions.answer(qid, choice=2)  # Try the decision again
        self.spend(self.MAX)
        refs, calls = self.decision_refs(), len(self.launch.calls)
        self.assert_no_start_answer_after_question(self.handle(w), w)
        self.assertEqual((self.decision_refs(), len(self.launch.calls)), (refs, calls))

    def assert_no_start_answer_after_question(self, out, w):
        self.assertEqual((out['did'], out['answer']), (conductprompt.NO_START, REVIEW_ALL))
        self.assertEqual([m['summary'] for m in self.sent()], [REVIEW_ALL])
        self.assertEqual(self.handled(),
                         {conductprompt.handled_key(SID, w): conductprompt.NO_START})

    def test_a_gave_up_prompt_with_no_offered_answer_gets_the_queue_question_not_stop(self):
        w = self.ask(dict(self.APPLY, options=[REVIEW_NONE]))
        qid = self.model_gives_up(self.start_decision(w))
        self.spend(self.MAX)
        out = self.handle(w)
        self.assertEqual(out['did'], 'asked')
        states = {q['qid']: q['state'] for q in self.queue()}
        self.assertEqual(states.pop(qid), 'cancelled')
        [(new, state)] = states.items()
        self.assertEqual((new, state), (out['qid'], 'open'))
        self.assertEqual(self.sent(), [])


class NoStartDesign(PromptCase):
    """The design session has the group of the decisions of no story, with its own limit."""

    def test_a_prompt_of_the_design_session_gets_the_queue_question(self):
        rec = decide.new_record(self.flow, 'design-prompt', {'session': 'x', 'prompt': 'p0'}, 60)
        decide.save(dict(rec, starts=[{'session': None, 'time': 1, 'end': 1, 'problem': 'x'}]
                         * retry.DEFAULTS[retry.STORY_STARTS], state='settled', outcome='gave-up'))
        w = self.ask()
        out = self.handle(w)
        self.assertEqual(out['did'], 'asked')
        [q] = flows.flow_questions(self.flow)
        self.assertEqual((q['qid'], q['recommend']['choice']), (out['qid'], 1))
        self.assertEqual(self.launch.calls, [])

    def test_the_default_of_a_design_review_pick_is_no_decision_and_keeps_its_entry(self):
        w = self.ask({'kind': 'choice', 'question': DESIGN_REVIEW_PICK_Q,
                      'options': [REVIEW_EXTERNAL, REVIEW_SAME, REVIEW_SKIP], 'free_text': False})
        out = self.handle(w)
        self.assertEqual(out['did'], conductprompt.DEFAULT)
        [entry] = self.flow_entries(session=SID, prompt=w['id'], by='autopilot')
        self.assertNotIn('trivial', entry)


if __name__ == '__main__':
    unittest.main()

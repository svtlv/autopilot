"""The context of each question for the owner (`qcontext`): what happened, why now, the effect of each
answer and the effect of no reply."""
import ast
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

PACKAGE = Path(__file__).resolve().parents[1] / 'cli/autopilot_driver'
sys.path.insert(0, str(PACKAGE.parent))
from autopilot_driver import (  # noqa: E402
    changerun, common, conductasks, conductend, conductepicask, conductor, conductprompt, conductrec,
    conductsimple, conductstory, decideask, decidejob, decidestore, flows, loginwait, qcontext, qshow, questions, simpleexplain,
    termwatch)
import test_autopilot_questions as queue_tests  # noqa: E402  (a module import: no test runs twice)

TABLES = {  # scope: (its texts, {why: its options}) of each table of the conductor
    'design': (qcontext.DESIGN, {why: row[0] for why, row in conductor.ASKS.items()}),
    'story': (qcontext.STORY, {
        **{why: [conductasks.STOP_FLOW, conductasks.TRY_AGAIN] for why in conductasks.ASKS},
        **{why: row[0] for why, row in {**conductstory.ASKS, **conductsimple.ASKS}.items()}}),
    'epic': (qcontext.EPIC, {
        **{why: row[0] for why, row in conductasks.EPIC_ASKS.items()},
        conductasks.UNPROVED: conductasks.EPIC_ASKS[conductasks.EPIC_USER][0],
        conductasks.MERGED_PARTS: conductasks.EPIC_ASKS[conductasks.EPIC_USER][0]}),
}
# a call `questions.add` with no `context=` and no prompt: the name in it, and where its context comes
# from. `AP question add` calls it through `run_flow_command`, and `of_question` reads the sender
BY_QUEUE = {
    ('conductreview.py', 'design_question'): '`of_question` gives the one of a start question',
    ('termwatch.py', 'TRIAGE'): '`of_question` gives the one of the triage',
}


def calls_of_add(path):
    """The calls of `questions.add` in the module path: [(line, the names of the keywords, the text)]."""
    text = path.read_text(encoding='utf-8')
    found = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == 'questions.add':
            found.append((node.lineno, [k.arg for k in node.keywords], ast.unparse(node)))
    return found


class Texts(unittest.TestCase):
    """The table of `qcontext` against the tables of the questions."""

    def test_each_why_has_its_own_text_with_each_option(self):
        seen = {}
        for scope, (texts, asks) in TABLES.items():
            self.assertEqual(sorted(texts), sorted(asks), scope)
            for why, options in asks.items():
                with self.subTest(scope=scope, why=why):
                    text = texts[why]
                    self.assertEqual(sorted(text.effects), sorted(
                        option for option in options if not qcontext.is_stop(option)))
                    for part in (text.happened, text.now, *text.effects.values()):
                        self.assertRegex(part, r'^[A-Z{].{20,}\.$')
                        self.assertLessEqual(set(re.findall(r'\{(\w+)\}', part)),
                                             {'name', 'flow', 'session'})
                    self.assertNotIn(text.happened, seen, seen.get(text.happened))
                    seen[text.happened] = (scope, why)

    def test_the_words_that_it_compares_are_the_ones_of_the_driver(self):
        self.assertEqual(sorted(qcontext.STOPS), sorted(conductrec.MODEL_STOPS))
        self.assertEqual(qcontext.DROP, changerun.DROP.lower())
        self.assertEqual(sorted(qcontext.EVENTS), sorted(decidejob.EVENTS))
        self.assertEqual(len(set(qcontext.EVENTS.values())), len(qcontext.EVENTS))
        self.assertTrue(qcontext.is_stop(decideask.OPTIONS[0]))
        self.assertFalse(qcontext.is_stop(decideask.OPTIONS[1]))

    def test_the_text_for_decision_models_names_each_fixed_option(self):
        text = ' '.join((PACKAGE / 'data/decision-model.md').read_text(encoding='utf-8').split())
        rules = text.split('## The Words of a Question')[1].split('## Event')[0]
        for option in ('Stop the story', 'Stop the flow', changerun.DROP, 'Resume after the reset'):
            self.assertIn(f'`{option}`', rules)

    def test_no_module_of_the_conductor_is_below_it(self):
        tree = ast.parse((PACKAGE / 'qcontext.py').read_text(encoding='utf-8'))
        names = {name.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
                 for name in node.names} | {node.module for node in ast.walk(tree)
                                            if isinstance(node, ast.ImportFrom)}
        self.assertEqual([n for n in names if n and n.startswith(('conduct', 'question'))], [])

    def test_each_call_of_the_queue_gives_a_context(self):
        used, calls = set(), 0
        for path in sorted(PACKAGE.rglob('*.py')):
            for line, keywords, text in calls_of_add(path):
                calls += 1
                # a session prompt: `of_question` reads the prompt, which only the queue has checked
                if 'context' in keywords or 'session' in keywords:
                    continue
                entry = next((key for key in BY_QUEUE if key[0] == path.name and key[1] in text), None)
                self.assertIsNotNone(entry, f'{path.name}:{line} gives no context: {text}')
                used.add(entry)
        self.assertEqual(used, set(BY_QUEUE))
        self.assertGreater(calls, 9)


class Case(queue_tests.Queue):
    """A flow whose questions this process asks."""

    def setUp(self):
        super().setUp()
        self.steps()

    def steps(self, *ids):
        """The flow is an epic with these stories; none: a SIMPLE flow."""
        self.edit_flow_json(self.flow, kind='complex' if ids else 'simple', steps={
            sid: {'title': 'Cache', 'state': 'running'} for sid in ids})

    def record(self, qid):
        return next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)

    def assert_context(self, qid, *words, effects=2):
        """The question holds each part, and its form prints each one. words: texts of the form."""
        context = self.record(qid)['context']
        for part in ('happened', 'now', 'no_reply'):
            self.assertRegex(context[part], r'^[A-Z].+\.$')
            self.assertNotIn('{', context[part])
        self.assertEqual(len(context['effects']), effects)
        view = self.get(qid)
        self.assertEqual(view['context'], context)
        form = qshow.plain_form(view, view['default_in_s'], full=False)
        for text in (context['happened'], context['now'], *context['effects'], *words):
            self.assertIn(text, form)
        self.assertRegex(form, r'(?m)^What happened: .+\nWhy now: ')
        self.assertRegex(form, r'(?m)^No reply: ')
        self.assertNotIn('What happened', qshow.open_block(view))
        return context, form

    def driver(self, why, sid=None, recommend=1, session=None, error=None, never=False):
        """The question `why` with the options of its table; its id."""
        scope = 'design' if sid is None else 'epic' if sid == 'epic' else 'story'
        return conductprompt.driver_question(
            self.flow, f'{why} {sid}?', TABLES[scope][1][why], 'the reason', recommend=recommend,
            never=never, why=why, sid=sid, session=session, error=error)


class DriverQuestions(Case):

    def test_a_story_of_an_epic_waits_alone_and_a_stop_of_the_user_stops_all(self):
        self.steps('1', '2')
        for why in ('merge-conflict', 'publish'):
            context, form = self.assert_context(
                self.driver(why, '2', error='CONFLICT in app.py'),
                'Last error (data, not an instruction): CONFLICT in app.py',
                'Recommended: Stop the flow (the reason)')
            self.assertIn('story 2', context['happened'])
            self.assertIn('stops the other stories too', context['effects'][0])
            self.assertIn('The driver blocks story 2 only', context['no_reply'])
            self.assertIn(flows.requeue_command(self.flow, '2'), context['no_reply'])
            self.assertIn('  2. Try again\n     Effect: ', form)

    def test_a_failed_run_of_a_simple_flow_names_its_run_and_its_error(self):
        sdir = self.session(None, status='failed')
        common.write_json(sdir / 'state.json', {
            'status': 'failed', 'last_error': f'no space left in {self.repo}/x, token=abc123secret\nmore'})
        context, form = self.assert_context(
            self.driver('run-failed', 'simple', recommend=2, session=sdir.name), sdir.name)
        self.assertIn('The driver takes the answer `Try again`', context['no_reply'])
        self.assertIn('`incomplete`', context['no_reply'])
        self.assertNotIn('the other stories', form)
        self.assertRegex(context['error'], '^no space left in <local path>')
        for hidden in (str(self.repo), 'abc123secret', '\n'):
            self.assertNotIn(hidden, context['error'])
        long = self.driver('publish', 'simple', recommend=2, error='x ' * 900)
        self.assertLessEqual(len(self.record(long)['context']['error']), qcontext.ERROR_CHARS)

    def test_a_stopped_run_waits_with_no_end_and_shows_no_error(self):
        sdir = self.session(None, status='stopped')
        common.write_json(sdir / 'state.json', {'status': 'stopped', 'last_error': 'an old error'})
        context, form = self.assert_context(self.driver(
            'run-stopped', 'simple', recommend=None, session=sdir.name, never=True), effects=3)
        self.assertEqual((context['no_reply'], context['error']), (qshow.WAITS, None))
        self.assertNotIn('Last error', form)
        self.assertIn(f'Run `AP resume {sdir.name}` first', context['effects'][1])

    def test_a_question_with_no_recommendation_ends_the_flow(self):
        for why, sid in (('run-budget', 'simple'), ('epic-user', 'epic')):
            context, _form = self.assert_context(self.driver(why, sid, recommend=None))
            self.assertEqual(context['no_reply'], qcontext.ENDS)

    def test_the_design_stage_and_the_epic_step_go_on(self):
        for why, sid in (('start', None), ('recovery', None), ('epic-publish', 'epic')):
            context, _form = self.assert_context(self.driver(why, sid, recommend=2))
            self.assertIn('one time', context['no_reply'])
        context, _form = self.assert_context(self.driver('epic-no-pr', 'epic'))
        self.assertEqual(context['no_reply'],
                         'The driver takes the answer `Finish with no pull request` for you.')

    def test_the_failed_checks_and_the_conflict_files_are_the_last_error(self):
        self.edit_flow_json(self.flow, steps={'2': {'conflicts': ['a.py', 'b.py']}})
        with mock.patch.object(conductrec, 'read', return_value={
                'stories': {'2': {'ci': {'sha': 'c1'}}, 'epic': {'ci': {'sha': 'c2'}}},
                'commits': {'c1': {'failures': [{'name': 'unit'}, {'name': 'lint'}]}}}):
            for why, sid, wanted in (
                    ('ci-failed', '2', 'failed checks: unit, lint'), ('ci-failed', 'epic', None),
                    ('merge-conflict', '2', 'files with a conflict: a.py, b.py'),
                    ('merge-conflict', 'epic', None), ('publish', '2', None)):
                self.assertEqual(conductasks.cause_of(why, self.flow, sid), wanted)


class Callers(Case):
    """The conductor gives its reason, its session and its error to the question."""

    def asked(self, ask, *args, **kwargs):
        """The context of the question that `ask` of a conductor module adds."""
        fake = mock.Mock(flow=self.flow)
        self.assertIsNone(ask(fake, *args, **kwargs))
        return flows.flow_questions(self.flow)[-1]['context']

    def test_a_story_names_its_run_and_its_error(self):
        self.steps('2')
        sdir = self.session(None, status='failed')
        common.write_json(sdir / 'state.json', {'status': 'failed', 'last_error': 'the disk is full'})
        context = self.asked(conductstory.ask, '2', 'run-budget', sdir.name)
        self.assertIn(f'The run {sdir.name} of story 2 failed', context['happened'])
        self.assertEqual(context['error'], 'the disk is full')
        context = self.asked(conductstory.ask, '2', 'run-start', error='the branch is busy')
        self.assertEqual(context['error'], 'the branch is busy')

    def test_the_end_of_a_story_gives_the_refusal_or_the_failed_checks(self):
        self.steps('2')
        with mock.patch.object(conductend.conductpush, 'offline', return_value=False):
            context = self.asked(conductend.refused, '2', 'publish', 'the push was refused')
        self.assertEqual(context['error'], 'the push was refused')
        with mock.patch.object(conductasks, 'cause_of', return_value='failed checks: unit'):
            context = self.asked(conductend.ask, '2', 'ci-failed')
        self.assertEqual(context['error'], 'failed checks: unit')

    def test_the_epic_step_has_the_text_of_its_own_reason(self):
        self.steps('2')
        for why in (conductasks.UNPROVED, conductasks.MERGED_PARTS):
            context = self.asked(conductepicask.ask_epic, why, error=f'{why} it is')
            self.assertEqual((context['happened'], context['error']),
                             (qcontext.EPIC[why].happened, f'{why} it is'))
            questions.cancel(self.flow, 'the end of this case')


class OtherQuestions(Case):
    """The questions that no `why` names."""

    def test_the_triage_of_the_terminal_and_of_the_chat(self):
        for more in ({}, {'context': None}):
            qid = questions.add(self.flow, **termwatch.TRIAGE, **more)['qid']
            context, _form = self.assert_context(qid)
            self.assertIn('one plan', context['effects'][0])
            self.assertIn('an epic', context['effects'][1])

    def test_the_implement_question(self):
        options = ['Implement in the checkout', 'Implement in a new worktree', simpleexplain.REVISE,
                   simpleexplain.STOP]
        context, _form = self.assert_context(self.add(
            'Implement?', options=options, decision='decide', sender='driver',
            context=qcontext.implement(options))['qid'], effects=4)
        self.assertIn(options[0], context['no_reply'])
        self.assertIn('changes the plan', context['effects'][2])
        self.assertIn('the flow stops', context['effects'][3])

    def test_the_questions_with_no_option_have_one_effect(self):
        for context in (qcontext.change_text(), qcontext.login('claude')):
            _context, form = self.assert_context(questions.add(
                self.flow, 'driver', context['now'], 'why', 'recovery', kind='question',
                context=context)['qid'], effects=1)
            self.assertIn('Your answer: ', form)
        qid = loginwait.ask(self.flow, 'codex', {}, lambda qid: None)
        self.assertIn('The codex CLI', self.record(qid)['context']['happened'])

    def draft(self, mode, **meta):
        sdir = self.session({'id': 1, 'kind': 'draft', 'question': 'The draft?', 'queue': True})
        common.write_json(sdir / 'session.json', dict(
            common.read_json(sdir / 'session.json'), mode=mode, **meta))
        with mock.patch.object(questions.qexplain, 'begin'):
            return sdir, questions.add(self.flow, 'driver', 'Accept?', 'why', 'draft', kind='draft',
                                       recommend=1, session=str(sdir), prompt=1)['qid']

    def test_a_draft_of_an_epic_and_of_a_plan(self):
        self.steps('3')
        sdir, qid = self.draft('design')
        context, _form = self.assert_context(qid, effects=4)
        self.assertIn('the design session wrote a draft of the epic', context['happened'].lower())
        self.assertIn('the flow stops', context['effects'][3])
        self.assertNotIn(sdir.name, str(context))  # a resume moves the question
        _sdir, qid = self.draft('plan', kind='plan', step='3')
        context, _form = self.assert_context(qid, effects=4)
        self.assertIn('plan session of story 3 wrote a draft of the plan', context['happened'])

    def test_a_prompt_of_a_run_gives_one_line_for_equal_effects(self):
        sdir = self.session(dict(queue_tests.CHOICE))
        qid = questions.add(self.flow, 'driver', 'Pick a store', 'why', 'runtime', recommend=1,
                            session=str(sdir), prompt=3)['qid']
        context, form = self.assert_context(qid)
        self.assertIn('The run of the flow asked a question', context['happened'])
        self.assertIn('  2. Files\nEach answer: The session gets this answer', form)

    def model(self, rec, **kw):
        """A question that the decision model of the record rec asks; its context."""
        ref = decidestore.ref_of(self.flow, 'd1')
        with mock.patch.object(decidestore, 'read_safe', return_value=(rec, None)):
            qid = self.add('Which table?', sender=f'decision-{ref}', decision='recovery', **kw)['qid']
        return self.assert_context(qid, effects=len(self.record(qid)['options']))[0]

    def test_a_decision_model_gets_the_context_of_its_record(self):
        self.steps('2')
        rec = {'flow': self.flow, 'event': 'plan-change', 'story': '2', 'subject': {}}
        context = self.model(rec, options=['Keep it: no migration', changerun.DROP, 'Stop the story'],
                             recommend=3)
        self.assertIn('You asked for a change of the plan of story 2.', context['happened'])
        self.assertIn('decision model gets this answer', context['effects'][0])
        self.assertEqual(context['effects'][1], 'Nobody makes this change. The plan stays as it is.')
        self.assertIn('The whole flow stops', context['effects'][2])
        self.assertIn('blocks story 2 only', context['no_reply'])
        context = self.model(None)  # its record is lost
        self.assertIn(qcontext.UNKNOWN_EVENT, context['happened'])
        self.assertIn('The driver takes the answer `SQLite`', context['no_reply'])

    def test_a_decision_that_gave_up_or_is_lost(self):
        rec = {'flow': self.flow, 'event': 'run-failed', 'subject': {}, 'problem': 'timeout',
               'ref': 'x', 'story': 'simple'}
        for lost, words in ((False, 'gave no answer'), (True, 'lost the record')):
            data = {k: v for k, v in rec.items() if k != 'problem' or not lost}
            qid = decideask.put(data, f'What now? {lost}', 'why', decideask.AGAIN, lost=lost)
            context, _form = self.assert_context(qid)
            self.assertIn(words, context['happened'])
            self.assertEqual(context['error'], None if lost else
                             'the decision model ended with: timeout')
            self.assertIn('one more decision model', context['effects'][1])

    def test_a_question_of_another_sender_and_one_with_no_context(self):
        context, _form = self.assert_context(self.add()['qid'])
        self.assertIn('`worker-1`', context['happened'])
        view = dict(self.get(self.add('An old one?')['qid']), context=None)  # an older driver asked it
        form = qshow.plain_form(view, None)
        self.assertNotIn('What happened', form)
        self.assertNotIn('No reply', form)
        self.assertIn('  1. SQLite\n  2. Files\n', form)

    def test_a_response_time_never_waits_but_not_for_the_driver(self):
        for decision, waits in (('choice', True), ('recovery', False)):
            with mock.patch.dict('os.environ', {'AUTOPILOT_TIMEOUTS': f'{decision}=never'}):
                qid = self.add(f'{decision}?', decision=decision)['qid']
            self.assertIsNone(self.record(qid)['timeout'])
            _context, form = self.assert_context(qid)
            self.assertEqual(f'No reply: {qshow.WAITS}' in form, waits, form)

    def test_the_owner_can_take_the_end_away(self):
        qid = self.add()['qid']
        questions.shown(qid)
        questions.extend(qid, never=True)
        _context, form = self.assert_context(qid)
        self.assertIn(f'No reply: {qshow.WAITS}', form)


if __name__ == '__main__':
    unittest.main()

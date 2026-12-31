"""The question text holds the explanation of its revision (`qexplain`, `qsource`, `conductreview`).

The start question, the implement question and a draft question print the full explanation of their file
before the question. A file that changes while its question is open gives a new explanation: a new
question for an epic, and the same question with the mark `CHANGED` for a plan or a draft.

The classes start no process but Git. They call `Conductor.step` in this process, over the fixtures of
test_autopilot_conductor (an epic) and test_autopilot_simple_decide (a plan).
"""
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
    common, conductreview, design, epicexplain, flows, flowtext, flowwatch, qexplain, qshow, qsource,
    questions, simpleexplain)
import test_autopilot_conductor as epics  # noqa: E402  (a module import: no test runs twice)
import test_autopilot_simple_decide as plans  # noqa: E402
from test_autopilot_conductor_prompt import Killed, SID  # noqa: E402
from test_autopilot_conductor_simple import PLAN_TEXT  # noqa: E402
from test_autopilot_design import COMPLETE  # noqa: E402

LAST = 'Each service owns its data; CoreAI connects them.'
NEW_EPIC = COMPLETE.replace(LAST, LAST + ' A queue carries the events.')
NEW_PLAN = PLAN_TEXT.replace('More text.', 'It holds 100 rows.')


class TextCase:
    """The helpers of each class below: a flow (`self.flow`) and its questions."""

    def record_of(self, qid):
        return next(q for q in flows.flow_questions(self.flow) if q['qid'] == qid)

    def show(self, qid):
        """`question shown`: (the explanation, the form after it)."""
        return self.parts(questions.shown(qid)['text'])

    def parts(self, text):
        explained, line, form = text.partition('\n\n---\n\n')
        self.assertTrue(line, text)
        self.assertTrue(form.startswith('Question '), form)
        return explained, form

    def assert_describes(self, qid, path):
        """The stored explanation is the one of the file as it is now."""
        explain = self.record_of(qid)['explain']
        self.assertEqual((explain['source'], explain['blob']),
                         (str(path), design.blob_hash(Path(path).read_bytes())))
        return Path(explain['file']).read_text(encoding='utf-8')

    def news(self):
        """The question of one `flow next` that waits for nothing, or None, and its first line."""
        q = flowwatch.flow_next(self.flow, 0)['question']
        return q, flowtext.question_lines(q)[0] if q else None

    def passes(self, n):
        for _ in range(n):
            self.assertIsNone(self.step())


class StartQuestion(TextCase, epics.ConductCase):
    """The start question asks about one revision of the epic."""

    def setUp(self):
        super().setUp()
        self.q = self.to_review()
        self.path = self.repo / epics.EPIC

    def test_each_show_holds_the_full_explanation_before_the_question(self):
        qid = self.q['qid']
        written = self.assert_describes(qid, self.path)
        for _ in range(2):  # a second show too
            explained, form = self.show(qid)
            self.assertEqual(explained, written.strip())
            for part in ('# Digest platform', '\n## Target architecture\n\n' + LAST,
                         '\n## The stories\n', '\n## Risks and owner actions\n'):
                self.assertIn(part, explained)
            lines = form.split('\n')
            self.assertEqual(lines[0], f'Question {qid}: {epicexplain.QUESTION}')
            self.assertEqual([lines[3], lines[5]], ['  1. yes', '  2. no'])  # after the context
            for n, part in ((1, 'What happened: The epic is written'), (2, 'Why now: No story starts'),
                            (4, '     Effect: The stories start'), (6, '     Effect: No story starts'),
                            (8, 'No reply: The driver takes the answer `yes`')):
                self.assertTrue(lines[n].startswith(part), lines[n])
        self.assertIn(LAST, flowwatch.flow_text(flowwatch.flow_next(self.flow, 0)))
        self.assertNotIn(LAST, questions.list_questions(self.flow)['open_block'])

    def test_an_unclear_reply_gives_the_form_only(self):
        questions.shown(self.q['qid'])
        for reply in ('maybe', 'wait'):
            text = questions.answer_reply(self.q['qid'], reply)['text']
            self.assertTrue(text.startswith(f"Question {self.q['qid']}: "), text)

    def test_a_changed_epic_gives_a_new_explanation_and_a_new_question(self):
        old = self.q['qid']
        self.show(old)
        self.epic(NEW_EPIC)
        explained, _form = self.show(old)  # before the next pass: no old explanation
        self.assertEqual(explained, qsource.CHANGED.format(self.path))
        self.passes(3)  # the cancel, the check, the question
        first, second = self.reviews()
        self.assertEqual((first['state'], first['stale_reason'], second['state']),
                         ('cancelled', conductreview.CHANGED, 'open'))
        self.assertEqual(second['design_review']['blob'], second['explain']['blob'])
        self.assert_describes(second['qid'], self.path)
        explained, _form = self.show(second['qid'])
        self.assertIn('- **1 part changed** since the text that you saw.', explained)
        self.assertIn(f'- {LAST}\n+ {LAST} A queue carries the events.', explained)
        questions.answer(second['qid'], choice=1)
        self.passes(2)
        self.assertEqual((self.started, self.record()['step']), ([epics.EPIC], 'stories'))
        self.assertEqual(flows.load_flow(self.flow)['accepted_design']['blob'],
                         second['design_review']['blob'])

    def test_a_kill_after_the_cancel_is_no_answer_of_the_user(self):
        self.epic(NEW_EPIC)
        with mock.patch.object(conductreview, 'review_again', side_effect=Killed('cancel')), \
                self.assertRaises(Killed):
            self.step()
        self.restart()
        self.passes(3)
        self.assertEqual([q['state'] for q in self.reviews()], ['cancelled', 'open'])
        self.assertEqual(flows.load_flow(self.flow)['state'], 'active')

    def test_an_answer_that_came_before_the_change_counts(self):
        questions.answer(self.q['qid'], choice=2)
        self.epic(NEW_EPIC)
        self.assertEqual(self.step()['reason'], conductreview.REJECTED)

    def test_an_answer_right_before_the_cancel_counts(self):
        self.epic(NEW_EPIC)
        cancel = questions.cancel

        def late(*args, **kwargs):
            questions.answer(self.q['qid'], choice=2)
            return cancel(*args, **kwargs)
        with mock.patch.object(questions, 'cancel', late):
            self.passes(1)
        self.assertEqual(self.step()['reason'], conductreview.REJECTED)

    def test_an_epic_that_is_away_for_a_moment_cancels_nothing(self):
        written = self.assert_describes(self.q['qid'], self.path)
        self.path.unlink()
        self.passes(2)
        explained, _form = self.show(self.q['qid'])  # nothing changed: the explanation stays
        self.assertEqual(explained, f'{qsource.GONE.format(self.path)}\n\n{written.strip()}')
        self.epic()
        self.passes(1)
        self.assertEqual([q['state'] for q in self.reviews()], ['open'])

    def test_a_changed_epic_that_fails_the_check_asks_nothing(self):
        self.epic(epics.NOT_READY)
        self.passes(2)
        self.assertEqual([q['state'] for q in self.reviews()], ['cancelled'])
        self.assertEqual(self.decision(self.record()['check']['decision'])['event'],
                         'design-format')

    def test_an_epic_that_changed_after_its_check_is_checked_again_first(self):
        self.epic(NEW_EPIC)
        self.passes(2)  # the cancel, the check
        self.epic(epics.NOT_READY)
        self.passes(2)
        self.assertEqual(len(self.reviews()), 1)
        self.assertIsNotNone(self.record()['check']['decision'])


class UncheckedRevision(TextCase, epics.ConductCase):
    """The epic changes, or goes away, between its check and its start question."""

    def asked_late(self, text, answer=None):
        """The start question whose epic got the text after the check of `review`; the user gives the
        answer before the next pass."""
        add = questions.add
        self.epic()
        self.finish()
        self.passes(2)  # the result line, the check

        def late(*args, **kwargs):
            self.epic(text)
            q = add(*args, **kwargs)
            if answer:
                questions.answer(q['qid'], choice=answer)
            return q
        with mock.patch.object(questions, 'add', late):
            self.assertIsNone(self.step())
        return self.reviews()[0]

    def test_the_question_of_an_unchecked_revision_is_cancelled(self):
        q = self.asked_late(epics.NOT_READY)
        self.passes(3)
        self.assertEqual(self.record_of(q['qid'])['state'], 'cancelled')
        self.assertIsNotNone(self.record()['check']['decision'])

    def test_a_yes_to_an_unchecked_revision_counts_after_its_check(self):
        self.asked_late(NEW_EPIC, answer=1)
        for _ in range(9):
            if self.started:
                break
            self.assertIsNone(self.step())
        self.assertEqual((self.started, len(self.reviews())), ([epics.EPIC], 1))
        epic = (self.repo / epics.EPIC).read_bytes()  # CRLF on Windows
        self.assertEqual(self.record()['check']['blob'], design.blob_hash(epic))

    def test_an_epic_that_is_gone_before_its_question_asks_the_owner(self):
        path = self.epic()
        self.finish()
        self.passes(2)
        path.unlink()
        self.passes(1)
        self.assertEqual((self.record()['ask']['why'], self.reviews()), ('recovery', []))


class AskedByHand(TextCase, epics.ConductCase):
    """`question add --approve-design`: the driver writes the explanation, with or without a file of
    the chat."""

    def test_a_question_with_no_usable_details_file_has_the_explanation(self):
        path, own = self.epic(), self.state / 'own.md'
        own.write_text('one more fact\n', encoding='utf-8')
        for given, details in ((None, None), (str(self.state / 'none.md'), None),
                               (str(own), str(own.resolve()))):
            with self.subTest(given=given):
                out = questions.add(**epicexplain.design_question(self.flow, epics.EPIC),
                                    details_file=given)
                self.assertNotIn('warning', out)
                self.assertEqual(out['details_file'], details or out['explain']['file'])
                self.assert_describes(out['qid'], path)
                self.assertIn(LAST, qshow.plain_form(out, None))
                questions.cancel(self.flow, 'the end of this case')


class DraftQuestion(TextCase, epics.ConductCase):
    """A draft question follows the draft that the user sees."""

    DRAFT = COMPLETE

    def asked(self, **prompt):
        w = self.ask(dict(self.draft_prompt(), **prompt))
        self.passes(1)
        [q] = flows.flow_questions(self.flow)
        return q['qid'], Path(w['edited_file'] or w['draft_file'])

    def test_the_question_explains_the_draft_and_keeps_its_format_problems(self):
        qid, path = self.asked()
        self.assert_describes(qid, path)
        link = f'[Read the full epic draft](<{path.as_posix()}>).'
        problems = (self.sdir / 'draft-problems.md').resolve()  # macOS: /var is /private/var
        for _ in range(2):
            explained, form = self.show(qid)
            for part in (qexplain.INTRO, LAST, link):
                self.assertIn(part, explained)
            self.assertNotIn(qexplain.EDITED, explained)
            self.assertIn(f'\nDetails: {problems}\n', form)

    def test_with_no_file_to_edit_the_source_is_the_draft_of_the_runner(self):
        qid, path = self.asked(edited_file=None)
        self.assertEqual(path, self.sdir / 'draft.md')
        self.assert_describes(qid, path)

    def test_an_edit_gives_a_new_explanation_in_the_same_question(self):
        qid, path = self.asked()
        self.news()
        self.show(qid)
        self.assertIsNone(self.news()[0])
        path.write_text(NEW_EPIC, encoding='utf-8')
        self.assertIsNone(self.news()[0])  # no new explanation yet
        self.passes(1)
        self.assertEqual(len(flows.flow_questions(self.flow)), 1)
        self.assert_describes(qid, path)
        q, line = self.news()
        self.assertEqual((q['qid'], q['changed']), (qid, True))
        self.assertIn(' · CHANGED (its file changed: show the new text)', line)
        explained, _form = self.parts(q['text'])
        for part in (qexplain.EDITED, '**1 part changed** since the text that you saw',
                     'A queue carries the events.'):
            self.assertIn(part, explained)
        self.assertIsNone(self.news()[0])  # one report for each revision
        self.assertEqual(self.show(qid)[0], explained)
        self.assertIsNone(self.news()[0])

    def test_a_show_finds_the_change_before_the_conductor(self):
        qid, path = self.asked()
        self.news()
        self.show(qid)
        path.write_text(NEW_EPIC, encoding='utf-8')
        self.assertIn(qexplain.EDITED, self.show(qid)[0])
        self.assertIsNone(self.news()[0])  # the user has this text already
        path.write_text(COMPLETE, encoding='utf-8')  # back: the user saw the other one last
        self.passes(1)
        self.assertTrue(self.news()[0]['changed'])

    def test_the_question_of_a_decision_model_has_the_explanation_too(self):
        w = self.ask(self.draft_prompt())
        out = questions.add(self.flow, f'decision-{self.flow}.d1', 'Accept this draft?', 'one risk',
                            'design', kind='draft', recommend=1, session=SID, prompt=w['id'])
        self.assert_describes(out['qid'], w['edited_file'])
        self.assertIn(LAST, self.show(out['qid'])[0])

    def test_an_agent_answer_to_a_draft_that_nobody_saw_gets_the_warning(self):
        qid, path = self.asked()
        q = self.record_of(qid)
        self.assertEqual((q['session'], q['edited_file']), (SID, str(path)))
        out = questions.answer(qid, action='accept', by='agent', reason='trivial: it fits the scope')
        self.assertIn(f'question {qid} is critical and was never shown to the user', out['warning'])

    def test_a_question_of_an_older_version_gets_its_explanation(self):
        qid, path = self.asked()
        old = self.record_of(qid)
        del old['explain']
        questions.save(old)
        self.assertTrue(qshow.plain_form(questions.view(old, [old]), None).startswith('Question '))
        self.passes(1)
        self.assert_describes(qid, path)


class ImplementQuestion(TextCase, plans.DecideCase):
    """The implement question follows the plan file."""

    def setUp(self):
        super().setUp()
        self.passes(1)
        [q] = self.asked()
        self.qid, self.path = q['qid'], self.repo / plans.simple.PLAN_REL
        self.steps_of = q['options']

    def test_each_show_holds_the_full_explanation_before_the_question(self):
        written = self.assert_describes(self.qid, self.path)
        for _ in range(2):
            explained, form = self.show(self.qid)
            self.assertEqual(explained, written.strip())
            for part in ('It is fast. More text.', '\n## The tasks\n', '- [ ] add the cache',
                         '\n## The run\n'):
                self.assertIn(part, explained)
            self.assertTrue(form.startswith(f'Question {self.qid}: {simpleexplain.QUESTION}\n'
                                            'What happened: The plan is ready'))

    def test_a_changed_plan_gives_a_new_explanation_in_the_same_question(self):
        self.news()
        self.show(self.qid)
        self.path.write_bytes(NEW_PLAN.encode())  # LF on each system: the round copy keeps the bytes
        self.assertEqual(self.parts(flowwatch.qshow.plain_form(questions.view(
            self.record_of(self.qid), []), None))[0], qsource.CHANGED.format(self.path))
        self.passes(1)
        [q] = self.asked()
        self.assertEqual((q['qid'], q['options'], self.story()['stage']),
                         (self.qid, self.steps_of, 'decide'))
        self.assert_describes(self.qid, self.path)
        q, line = self.news()
        self.assertIn('CHANGED', line)
        explained, _form = self.parts(q['text'])
        self.assertIn('- **1 part changed** since the last explanation.', explained)
        self.assertIn('It holds 100 rows.', explained)
        self.assertIn('\n## The run\n', explained)
        self.show(self.qid)
        # the next round names the changes since the text that the user saw last
        self.assertEqual(simpleexplain.round_before(self.flow, 2), NEW_PLAN)

    def test_a_question_of_an_older_version_shows_its_details_file(self):
        written = self.assert_describes(self.qid, self.path)
        old = {k: v for k, v in self.record_of(self.qid).items() if k not in ('explain', 'context')}
        self.assertEqual(self.parts(qshow.plain_form(questions.view(old, [old]), None))[0],
                         written.strip())

    def test_an_answer_right_before_the_lock_of_a_refresh_stays(self):
        self.path.write_text(NEW_PLAN, encoding='utf-8')
        before, lock = self.record_of(self.qid)['explain'], qexplain.queue_lock

        def late(*args, **kwargs):
            questions.answer(self.qid, choice=1)
            return lock(*args, **kwargs)
        with mock.patch.object(qexplain, 'queue_lock', late):
            self.assertFalse(qexplain.refresh(self.flow, self.qid))
        q = self.record_of(self.qid)
        self.assertEqual((q['state'], q['explain']), ('answered', before))

    def test_a_change_before_the_first_show_names_no_change(self):
        self.path.write_text(NEW_PLAN, encoding='utf-8')
        explained, _form = self.show(self.qid)
        self.assertIn('It holds 100 rows.', explained)
        self.assertNotIn('since the last explanation', explained)

    def test_a_plan_that_did_not_change_is_not_written_again(self):
        file = Path(self.record_of(self.qid)['explain']['file'])
        os.utime(file, (1, 1))
        self.passes(2)
        self.show(self.qid)
        self.assertEqual(file.stat().st_mtime, 1)
        file.unlink()  # a lost explanation comes back
        self.passes(1)
        self.assertTrue(file.is_file())


class Refresh(unittest.TestCase):
    """`refresh` in a pass of the conductor."""

    def test_a_busy_queue_lock_leaves_the_change_for_the_next_pass(self):
        q = {'qid': 'f.q1', 'state': 'open'}
        with mock.patch.object(flows, 'flow_questions', return_value=[q]), \
                mock.patch.object(qexplain, 'outdated', return_value=('a', 'b')), \
                mock.patch.object(qexplain, 'queue_lock', side_effect=common.LockTimeout('busy')), \
                mock.patch.object(qexplain, 'update') as update:
            self.assertFalse(qexplain.refresh('f', 'f.q1'))
        update.assert_not_called()


if __name__ == '__main__':
    unittest.main()

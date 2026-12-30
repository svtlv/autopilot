"""Story 11: the rules of the user (`flowrules`) and their answers (`conductrules`).

Each test has its own temporary state folder. No test starts a conductor, a runner or a model.
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import common, conductrules, flowrules  # noqa: E402
from autopilot_driver.patterns import (  # noqa: E402
    REVIEW_ALL, REVIEW_APPLY_Q, REVIEW_EXTERNAL, REVIEW_NONE, REVIEW_PICK_Q, REVIEW_SAME,
    REVIEW_SKIP)

FLOW = 'flow-20261210-050000-abcd'
PICK = [REVIEW_EXTERNAL, REVIEW_SAME, REVIEW_SKIP]


def pick(options=PICK, kind='choice', default=REVIEW_EXTERNAL, noun=None, reason='why'):
    """A reviewer pick prompt of a plan session."""
    review = {'step': 'pick', 'round': 1, 'plan_file': 'docs/plans/p.md',
              'default': {'answer': default, 'reason': reason}}
    if noun:
        review['noun'] = noun
    return {'id': 7, 'kind': kind, 'question': REVIEW_PICK_Q, 'options': list(options),
            'review': review}


class TempCase(unittest.TestCase):
    """A temporary state folder with one flow and its decision log."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-conductrules-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = mock.patch.dict(os.environ, {'AUTOPILOT_STATE_DIR': str(self.tmp / 'state')})
        env.start()
        self.addCleanup(env.stop)
        self.folder = common.flow_dir(FLOW, create=True)
        common.write_json(self.folder / 'flow.json',
                          {'flow': FLOW, 'kind': 'complex', 'state': 'active'})

    def log(self, text, by='user', kind='decision'):
        common.log_decision(self.folder, kind=kind, by=by, text=text, reason=None)


class Parse(TempCase):
    """rules, skip_review, skip_plan_review and reviewer."""

    def test_a_flow_with_no_log_has_no_rule(self):
        self.assertEqual(flowrules.rules(FLOW), {})
        self.assertFalse(flowrules.skip_review(FLOW))
        self.assertFalse(flowrules.skip_plan_review(FLOW))
        self.assertIsNone(flowrules.reviewer(FLOW))


class ReviewAnswer(TempCase):
    """review_answer: the answer of a plan review prompt from the rules."""

    def answer(self, waiting, **kw):
        return conductrules.review_answer(FLOW, waiting, **kw)

    def test_the_reviewer_rule_picks_the_option_that_runs_that_cli(self):
        cases = [('codex', 'claude', 'codex', REVIEW_EXTERNAL, '1\n'),
                 ('claude', 'claude', 'codex', REVIEW_SAME, '2\n'),
                 ('codex', 'codex', 'codex', REVIEW_SAME, '2\n')]
        for name, executor, tool, option, send in cases:
            with self.subTest(reviewer=name, executor=executor):
                self.log(f'rule: reviewer {name}')
                got = self.answer(pick(), executor=executor, external_tool=tool)
                self.assertEqual(got, (send, option, f'the rule of the user: rule: reviewer {name}'))


class NoStartAnswer(unittest.TestCase):
    """no_start_answer: the answer of a plan review prompt when no decision start is left."""

    WHY = 'no decision start is left for story 2'

    def findings(self, options=(REVIEW_ALL, REVIEW_NONE), noun=None):
        review = {'step': 'apply', 'round': 1, 'default': {'answer': '1', 'reason': 'x'}}
        if noun:
            review['noun'] = noun
        return {'id': 8, 'kind': 'question', 'question': REVIEW_APPLY_Q, 'options': list(options),
                'review': review}

    def test_the_findings_question_takes_all_findings(self):
        send, summary, reason = conductrules.no_start_answer(self.findings(), self.WHY)
        self.assertEqual((send, summary, reason), (REVIEW_ALL + '\n', REVIEW_ALL, self.WHY))

    def test_the_reviewer_pick_takes_its_default_with_the_fixed_reason(self):
        for default in (REVIEW_EXTERNAL, REVIEW_SAME, REVIEW_SKIP):
            with self.subTest(default=default):
                got = conductrules.no_start_answer(pick(default=default, reason='text of the pick'),
                                                   self.WHY)
                self.assertEqual((got[1], got[2]), (default, self.WHY))

    def test_a_prompt_that_does_not_offer_the_answer_gets_none(self):
        no_default = pick()
        del no_default['review']['default']
        cases = {'no all-findings option': self.findings(options=(REVIEW_NONE,)),
                 'a pick with no default': no_default,
                 'a default that is not offered': pick(options=[REVIEW_SAME], default=REVIEW_SKIP),
                 'a design review': self.findings(noun='design'),
                 'a design pick': pick(noun='design'),
                 'a draft': {'id': 1, 'kind': 'draft', 'question': 'q', 'actions': ['accept']},
                 'another question': {'id': 2, 'kind': 'choice', 'question': 'Which?',
                                      'options': ['a', 'b']}}
        for name, waiting in cases.items():
            with self.subTest(name):
                self.assertIsNone(conductrules.no_start_answer(waiting, self.WHY))


if __name__ == '__main__':
    unittest.main()

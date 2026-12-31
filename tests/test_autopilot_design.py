"""Autopilot 2: design (epic) files: steps, `design check`, dependency waves, the step table,
the epic format of the autopilot-design skill and the epic draft questions through the flow
queue."""
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import textwrap
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / 'cli/autopilot.py'
FORMAT = ROOT / 'cli/autopilot_driver/data/design-format.md'
sys.path.insert(0, str(DRIVER.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from autopilot_driver import decidecheck, design, designsession  # noqa: E402

# a complete svtlv-like design: 1 -> 2, 3, 4 -> 5 -> 6a -> 6b; 7 after 3 and 6a
COMPLETE = textwrap.dedent('''\
    # Digest platform — design

    | | |
    |---|---|
    | Status | Not started. |
    | Date | 2026-12-01 |

    ## 1. Goal

    Every user gets their own digests.

    ### Non-goals

    - No billing.

    ## 2. Today

    One digest for one operator.

    ## 3. Target architecture

    Each service owns its data; CoreAI connects them.

    ## 4. Implementation stories

    ```
    1 Catalog ──┬──▶ 2 Setups ────┐
                ├──▶ 3 Users ─────┼──▶ 5 Wiring ──▶ 6a Actions ──▶ 6b Setup
                └──▶ 4 Scheduler ─┘                    └──▶ 7 Memory (also after 3)
    ```
    **Note:** 2, 3 and 4 run in parallel after 1. Memory (7) needs the users of 3 and the chat
    plumbing of 6a.

    ### Story 1 — Crawler catalog
    **Depends on:** none
    **Why:** a new channel needs a config change today.
    **Owner sees:** a new channel joins without a restart.

    - Sources live in a database.
    - **Done when:** the crawler reads its channels from the database.

    ### Story 2 — Digest setups
    **Depends on:** 1
    **Why:** one digest cannot serve many users.
    **Owner sees:** no change yet.

    - Setups, sources and destinations.
    - **Done when:** the seeded setup holds every current source.

    ### Step 3 - User service
    **Depends on:** Story 1
    **Why:** no service knows the people.
    **Owner sees:** no change yet.

    - People and their logins.

    #### Notes for the plan

    The service has no caller yet.

    **Done when:** one login gives one user.

    ### Story 4 – Scheduler
    **Depends on:** `1`
    **Why:** a schedule belongs to one operator.
    **Owner sees:** each digest has its own time.

    - **Done when:** each setup has one schedule job.

    ### Story 5 — CoreAI wiring
    **Depends on:** 2, 3 and 4
    **Why:** the new parts have no caller.
    **Owner sees:** the same digest as before.

    - **Done when:** the seeded setup runs through the new path.

    ### Story 6a — Assistant actions
    **Depends on:** 5
    **Why:** a user cannot subscribe alone.
    **Owner sees:** the chat takes a subscription.

    - **Done when:** a user subscribes from the chat.

    ### Story 6b — Setup and recommendations
    **Depends on:** 6a
    **Why:** a new user starts with no feed.
    **Owner sees:** the setup proposes a feed.

    - **Done when:** a new user gets a feed through setup.

    ### Story 7 — Memory in chat
    **Depends on:** 3, 6a (chat plumbing)
    **Why:** nothing uses the stored memory.
    **Owner sees:** a preference changes the next digest.

    **Done when:** a remembered preference shows up in the next digest
    and `forget` removes it.

    ## 5. Open questions, settled per step

    | # | Step | Question | Proposed default | Effect |
    |---|---|---|---|---|
    | 1 | 2 | Feed caps? | None | A feed can have each number of sources |

    ## 6. Decision log

    | Decision | Alternatives considered | Why | Decided by |
    |---|---|---|---|
    | gRPC inside | HTTP and JSON | Reuse the contracts. | agent |

    ## 7. Risks and owner actions

    - Risk: a digest can come two times on the day of the change.
    - Owner action: check the first digest after the release.
''')


# the epic as an older flow accepted it: without the parts for the owner
OLD = re.sub(r'\*\*(?:Why|Owner sees):\*\* .*\n', '', COMPLETE[:COMPLETE.index('## 7.')]).replace(
    ' | Proposed default | Effect |\n|---|---|---|---|---|', ' |\n|---|---|---|').replace(
    ' | None | A feed can have each number of sources |', ' |').replace(
    ' | Alternatives considered | Why | Decided by |\n|---|---|---|---|', ' |\n|---|').replace(
    ' | HTTP and JSON | Reuse the contracts. | agent |', ' |')


class DesignFile(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, text, name='design.md', full=False):
        path = Path(self.tmp.name) / name
        path.write_bytes(text.encode('utf-8'))
        return design.check_design(path, full=full)


class Steps(DesignFile):

    def test_missing_fields_are_reported_per_step_with_a_fix_hint(self):
        text = COMPLETE.replace('**Depends on:** 6a\n', '').replace(
            '- **Done when:** a user subscribes from the chat.\n', '')
        found = self.check(text)
        self.assertEqual(found['verdict'], 'redesign')
        self.assertEqual(len(found['problems']), 2)
        self.assertIn('Story 6a has no **Done when:** line: add one "**Done when:**',
                      found['problems'][0])
        self.assertIn('Story 6b has no **Depends on:** line: add "**Depends on:** none"',
                      found['problems'][1])
        self.assertIsNone({s['id']: s for s in found['steps']}['6b']['depends_on'])

    def test_unreadable_depends_on_and_two_field_lines(self):
        text = COMPLETE.replace('**Depends on:** 5\n', '**Depends on:** after the wiring\n')
        found = self.check(text)
        self.assertEqual(len(found['problems']), 1)
        self.assertIn('Story 6a: cannot read "after the wiring"', found['problems'][0])
        text = COMPLETE.replace('**Depends on:** 5\n', '**Depends on:** 5\n**Depends on:** 4\n')
        self.assertIn('Story 6a has 2 **Depends on:** lines: keep one', self.check(text)['problems'])


class Dependencies(DesignFile):

    def test_each_cycle_is_reported_once(self):
        text = COMPLETE.replace('**Depends on:** none\n', '**Depends on:** 6a\n')
        problems = self.check(text)['problems']
        self.assertEqual(problems, [f'dependency cycle: 1 needs 6a, 6a needs 5, 5 needs {sid}, '
                                    f'{sid} needs 1: remove one of these dependencies'
                                    for sid in ('2', '3', '4')])
        self.assertEqual(self.check(text)['waves'], [])


class OwnerParts(DesignFile):
    """The parts of the explanation for the owner: only the full check requires them."""

    def full(self, text):
        return self.check(text, full=True)['problems']

    def test_each_missing_part_is_one_problem_of_the_full_check(self):
        cases = (
            ('**Why:** one digest cannot serve many users.\n', '',
             'Story 2 has no **Why:** line: add one "**Why:** <'),
            ('**Owner sees:** a preference changes the next digest.\n', '',
             'Story 7 has no **Owner sees:** line: add one "**Owner sees:** <'),
            ('**Why:** nothing uses the stored memory.\n', '**Why:**\n\n',
             'Story 7 has no **Why:** line'),
            ('**Why:** nothing uses', '**Why:** a.\n**Why:** nothing uses',
             'Story 7 has 2 **Why:** lines: keep one'),
            (' | Proposed default | ', ' | Idea | ',
             'Open questions has a table with no column "Proposed default"'),
            (' | Effect |', ' | Idea |', 'Open questions has a table with no column "Effect"'),
            (' | Alternatives considered | ', ' | Idea | ',
             'Decision log has a table with no column "Alternatives considered"'),
            (' | Why | ', ' | Idea | ', 'Decision log has a table with no column "Why"'),
            (' | Decided by |', ' | Idea |',
             'Decision log has a table with no column "Decided by"'),
            ('## 7. Risks and owner actions', '## 7. Notes',
             'missing section: Risks and owner actions'))
        self.assertEqual(self.full(COMPLETE), [])
        for old, new, problem in cases:
            with self.subTest(problem=problem):
                self.assertEqual(COMPLETE.count(old), 1)
                text = COMPLETE.replace(old, new)
                [found] = self.full(text)
                self.assertTrue(found.startswith(problem), found)
                self.assertEqual(self.check(text)['verdict'], 'ready')

    def test_a_list_needs_a_table_and_one_sentence_does_not(self):
        start, end = COMPLETE.index('| # | Step |'), COMPLETE.index('## 6.')
        listed = COMPLETE[:start] + '- Feed caps for step 2?\n\n' + COMPLETE[end:]
        [found] = self.full(listed)
        self.assertEqual(found, 'Open questions has a list and no table: write one table row for '
                                'each item, with the columns Proposed default, Effect')
        self.assertEqual(self.full(COMPLETE[:start] + 'No open question.\n\n' + COMPLETE[end:]), [])

    def test_the_fields_of_the_owner_stay_in_the_scope(self):
        text = COMPLETE.replace('**Owner sees:** no change yet.\n\n- Setups',
                                '- **Owner sees:** no change\n  before step 5.\n\n- Setups')
        step = {s['id']: s for s in design.parse_steps(text)[0]}['2']
        self.assertEqual((step['why'], step['owner_sees'], step['done_when']),
                         ('one digest cannot serve many users.', 'no change before step 5.',
                          'the seeded setup holds every current source.'))
        self.assertEqual(step['scope'], '**Why:** one digest cannot serve many users.\n'
                         '- **Owner sees:** no change\n  before step 5.\n\n'
                         '- Setups, sources and destinations.')
        self.assertIn('**Owner sees:** no change before step 5.',
                      design.step_brief(text, '2', 'epic.md'))

    def test_the_checks_before_the_approval_are_full(self):
        self.assertEqual(self.check(OLD)['verdict'], 'ready')
        path = Path(self.tmp.name) / 'design.md'
        rec = {'subject': {'file': 'design.md'}, 'folder': self.tmp.name}
        for text, verdict, end in ((OLD, 'redesign', (False, 'design')),
                                   (COMPLETE, 'ready', (True, None))):
            with self.subTest(verdict=verdict):
                path.write_text(text, encoding='utf-8')
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    design.cmd_design_check(SimpleNamespace(file=str(path)))
                self.assertEqual(json.loads(out.getvalue())['verdict'], verdict)
                self.assertEqual(decidecheck.design_ready(rec, None), end)

    def test_the_format_text_and_the_design_prompt_name_each_part(self):
        names = [f'**{name.capitalize()}:**' for name in design.OWNER_FIELDS]
        names += [name for columns in design.COLUMNS.values() for name, _, _ in columns]
        for name in (*names, *design.COLUMNS, design.RISKS[0]):
            with self.subTest(name=name):
                self.assertIn(name, format_doc())
                self.assertIn(name, designsession.OWNER_PARTS)


def format_doc():
    return FORMAT.read_text(encoding='utf-8')


def required_parts():
    """{part: (what design check reads, the problem)} of "The Required Parts" of the design-format text."""
    part = format_doc().split('\n## The Required Parts\n', 1)[1].split('\n## ', 1)[0]
    rows = [line.split(' | ') for line in part.splitlines()
            if line.startswith('| ') and not line.startswith('| Part |')]
    return {cells[0][2:]: (cells[1], cells[2][:-2]) for cells in rows}


class DesignFormat(DesignFile):
    """data/design-format.md of the CLI: the runner writes the epic, so the text keeps the parts
    that `design check` reads, the story rules and the conversion (Story 14: no template)."""

    def test_the_graph_and_the_note_problems_are_the_ones_of_design_check(self):
        _, problem = required_parts()['Implementation steps']
        graph = COMPLETE[COMPLETE.index('```\n1 Catalog'):COMPLETE.index('**Note:**')]
        for text, named in ((COMPLETE.replace(graph, ''), 'has no graph'),
                            (COMPLETE.replace('**Note:** 2, 3', '2, 3'), 'has no **Note:**')):
            with self.subTest(problem=named):
                self.assertIn(f'`{named}`', problem)
                self.assertIn(named, self.check(text)['problems'][0])


if __name__ == '__main__':
    unittest.main()

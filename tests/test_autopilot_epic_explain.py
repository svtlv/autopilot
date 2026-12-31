"""The built-in explanation of an epic (`epicexplain`): each part for the owner in full, and what
changed since the text that the owner saw.

Each test has its own temporary state folder, home, config and repository folder. No test starts
a conductor, a runner, a model or a watchdog.
"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'cli'
sys.path.insert(0, str(SCRIPTS))
from autopilot_driver import common, design, epicexplain, timing  # noqa: E402

FLOW = 'flow-20261210-050000-abcd'
EPIC_REL = 'docs/designs/20261210-digest.md'
EPIC = textwrap.dedent('''\
    # Send a daily digest

    | | |
    |---|---|
    | Status | draft |

    ## 1. Goal

    The service sends one digest mail each day. It collects the new items of the day.
    A third sentence that the explanation also holds.

    - a list item of the goal

    ### Non-goals

    - a second mail each day

    ## 2. Today

    No digest exists. A user reads each item alone.

    ## 3. Target architecture

    A job collects the items and a mailer sends them.

    ```
    items ─► job ─► mailer ─► user
    ```
    **Note:** the job runs one time each day.

    #### The mailer

    It retries a failed mail.

    ## 4. Implementation steps

    ```
    1 ──> 3
    2
    ```

    **Note:** story 3 needs story 1.

    ### Story 1 — Collect the items
    **Depends on:** none
    **Why:** no code knows the items
    of one day.
    **Owner sees:** a list of the items in the log.

    - The job reads the items of the day.
    - **Done when:** a test gives the items of one day.

    ### Story 2 — Write the mail template
    **Depends on:** none
    **Why:** a mail needs a form.
    **Owner sees:** no change.

    - Add the template.
    - **Done when:** a test renders the template.

    ### Story 3 — Send the digest
    **Depends on:** 1
    **Why:** the items reach no user today.
    **Owner sees:** one mail each day.

    - The mailer sends the mail.
    - **Done when:** a test sends one mail with the items.

    ## 5. Open questions

    | # | Story | Question | Proposed default | Effect |
    |---|---|---|---|---|
    | 1 | 1 | Which time zone sets the day? | UTC | A day starts at 00:00 UTC |
    | 2 | 3 | Which mail server sends the digest? | the local server | |

    ## 6. Decision log

    | Decision | Alternatives considered | Why | Decided by |
    |---|---|---|---|
    | One digest each day | One mail each item | The user wants less mail | user |
    | Plain text mail | HTML mail | Works in each client | agent |

    ## 7. Risks and owner actions

    - Risk: a mail server can refuse the mail.
    - Owner action: open port 25.

    ## 8. Security

    The mail holds no login.
    ''')


CONFIG_PATHS = timing.autopilot_config_paths  # the real one: TempCase replaces it


class TempCase(unittest.TestCase):
    """A temporary state folder, home, config and a repository folder with the epic."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-epicexplain-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state, self.repo, self.home = (self.tmp / n for n in ('state', 'repo', 'home'))
        for folder in (self.state, self.repo, self.home):
            folder.mkdir()
        env = mock.patch.dict(os.environ, {
            'AUTOPILOT_STATE_DIR': str(self.state), 'HOME': str(self.home),
            'USERPROFILE': str(self.home), 'AUTOPILOT_CONFIG': str(self.tmp / 'autopilot.config'),
            'AUTOPILOT_LAUNCH_METHOD': 'popen', 'AUTOPILOT_TIMEOUTS': ''})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('AUTOPILOT_CRASH_AT', None)
        paths = mock.patch.object(timing, 'autopilot_config_paths', lambda repo=None: [])
        paths.start()
        self.addCleanup(paths.stop)
        self.epic = self.write_epic(EPIC)
        common.write_json(common.flow_dir(FLOW, create=True) / 'flow.json',
                          {'flow': FLOW, 'kind': 'complex', 'state': 'active', 'stage': 'design',
                           'repo': str(self.repo)})

    def write_epic(self, text, rel=EPIC_REL):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def explain(self, epic=EPIC_REL):
        path = Path(epicexplain.write_explain(FLOW, epic))
        self.assertEqual(path, self.state / 'flows' / FLOW / 'epic-explain.md')
        return path.read_text(encoding='utf-8')

    def part(self, text, name):
        """The text of one `## ` part of the explanation."""
        self.assertEqual(text.count(f'\n## {name}\n'), 1, name)
        return text.split(f'\n## {name}\n')[1].split('\n## ')[0].strip()

    def saw(self, text):
        """The owner saw the epic with this text."""
        common.atomic_write(common.flow_dir(FLOW) / epicexplain.SEEN, text)


class WriteExplain(TempCase):
    def test_the_text_holds_each_part_of_the_epic_in_full(self):
        text = self.explain()
        self.assertEqual([line[3:] for line in text.split('\n') if line.startswith('## ')], [
            'Summary', 'Goal', 'Non-goals', 'Today', 'Target architecture', 'The stories',
            'The order of the stories', 'Open questions', 'Decisions made without the user',
            'Risks and owner actions'])
        self.assertEqual(self.part(text, 'Goal'), (
            'The service sends one digest mail each day. It collects the new items of the day.\n'
            'A third sentence that the explanation also holds.\n\n- a list item of the goal'))
        self.assertEqual(self.part(text, 'Non-goals'), '- a second mail each day')
        self.assertEqual(self.part(text, 'Today'),
                         'No digest exists. A user reads each item alone.')
        self.assertEqual(self.part(text, 'Target architecture'), (
            'A job collects the items and a mailer sends them.\n\n'
            '```\nitems ─► job ─► mailer ─► user\n```\n'
            '**Note:** the job runs one time each day.\n\n'
            '#### The mailer\n\nIt retries a failed mail.'))
        self.assertEqual(self.part(text, 'Risks and owner actions').split('\n')[:2], [
            '- Risk: a mail server can refuse the mail.', '- Owner action: open port 25.'])
        self.assertIn(f'not in this text: [8. Security]({EPIC_REL}:', text)
        for line in ('- **[3 stories]', '- **Design check: ready**.', '- **2 open questions**',
                     '- **1 decision made without the user**.'):
            self.assertIn(line, self.part(text, 'Summary'))

    def test_each_story_says_what_it_changes_why_and_what_the_owner_sees(self):
        stories = self.part(self.explain(), 'The stories').split('### ')[1:]
        self.assertEqual(len(stories), 3)
        head, body = stories[0].strip().split('\n', 1)
        self.assertRegex(head, r'^\[Story 1\]\(.*:\d+\) — Collect the items$')
        self.assertEqual(body.strip().split('\n\n'), [
            '**What it changes:**', '- The job reads the items of the day.',
            '**Why:** no code knows the items of one day.',
            '**What you will see:** a list of the items in the log.',
            '**Done when:** a test gives the items of one day.', '**Depends on:** none'])

    def test_the_order_names_the_waves_and_what_runs_in_parallel(self):
        order = self.part(self.explain(), 'The order of the stories')
        self.assertIn('| 1 | 1 (Collect the items), 2 (Write the mail template) | the start of '
                      'the epic |\n| 2 | 3 (Send the digest) | wave 1 is merged |', order)
        self.assertIn('wave 2  ── [3] Send the digest  ◀── 1', order)
        self.assertIn('run in parallel, at most 3 stories at the same time.', order)

    def test_a_cycle_hides_no_story(self):
        self.write_epic(EPIC.replace('**Depends on:** 1\n', '**Depends on:** 2\n').replace(
            '### Story 2 — Write the mail template\n**Depends on:** none',
            '### Story 2 — Write the mail template\n**Depends on:** 3'))
        order = self.part(self.explain(), 'The order of the stories')
        self.assertIn('| none | 2, 3 | never: a dependency cycle stops them |', order)
        self.assertIn('no wave', order)

    def test_the_tables_hold_each_question_and_each_decision_not_of_the_user(self):
        common.append_jsonl(common.flow_dir(FLOW) / 'decisions.jsonl', {
            't': '2026-12-10 05:00:00', 'kind': 'answer', 'by': 'auto', 'question': 'Which mail?',
            'options': ['text', 'html', 'both'], 'answer': 'text', 'reason': 'no reply'})
        text = self.explain()
        self.assertEqual(self.part(text, 'Open questions').split('\n'), [
            '| # | Story | Question | Proposed default | Effect |', '|---|---|---|---|---|',
            '| 1 | 1 | Which time zone sets the day? | UTC | A day starts at 00:00 UTC |',
            '| 2 | 3 | Which mail server sends the digest? | the local server | not given |'])
        decisions = self.part(text, 'Decisions made without the user')
        self.assertIn('| Plain text mail | HTML mail | Works in each client | agent |', decisions)
        self.assertIn('| Which mail? → text | html; both | no reply | auto |', decisions)
        self.assertNotIn('One digest each day', decisions)
        self.assertIn('**2 decisions made without the user**', text)

    def test_a_missing_part_gives_one_fixed_line(self):
        self.write_epic('# Today: only a title\n\nSome text.\n')
        text = self.explain()
        for name in ('Goal', 'Non-goals', 'Today', 'Target architecture', 'Open questions',
                     'Decisions made without the user', 'Risks and owner actions'):
            self.assertEqual(self.part(text, name).split('\n')[0], epicexplain.NO_PART, name)
        for name in ('The stories', 'The order of the stories'):
            self.assertEqual(self.part(text, name), epicexplain.NO_STORIES, name)
        self.assertIn('**Design check: redesign', text)

    def test_an_epic_of_the_old_format_names_the_parts_that_it_does_not_give(self):
        self.write_epic(EPIC.replace('**Why:**', 'Reason:').replace(' | Effect |', ' |').replace(
            '| Which', '| Which one: which').replace(' | user |', ' | `user` |').replace(
            '| Plain text mail | HTML mail | Works in each client | agent |\n', ''))
        text = self.explain()
        self.assertEqual(text.count('**Why:** not given'), 3)
        self.assertIn('| Question | Proposed default | Effect |', text)
        self.assertIn('| UTC | not given |', text)
        self.assertEqual(self.part(text, 'Decisions made without the user'),
                         'The epic names no decision made without the user.')

    def test_an_open_code_block_hides_no_text_after_its_part(self):
        self.write_epic(EPIC.split('## 8. Security')[0] + '- An example:\n\n  ```\n  port 25\n')
        text = self.explain()
        self.assertIn('  ```\n  port 25\n  ```\n\n[Read the full epic]', text)

    def test_the_explanation_names_the_limit_of_active_stories(self):
        config = self.tmp / 'active.config'
        cases = ((None, 'At most 3 stories run at the same time.',
                  'run in parallel, at most 3 stories at the same time.'),
                 (5, 'At most 5 stories run at the same time.',
                  'run in parallel, at most 5 stories at the same time.'),
                 (1, 'At most 1 story runs at the same time.',
                  'run one at a time, at most 1 story at the same time.'))
        with mock.patch.object(timing, 'autopilot_config_paths', lambda repo=None: [config]):
            for value, summary, note in cases:
                with self.subTest(value=value):
                    if value:
                        config.write_text(f'[epic]\nmax_active_stories = {value}\n',
                                          encoding='utf-8')
                    text = self.explain()
                    self.assertIn(summary, text)
                    self.assertIn(note, text)

    def test_the_limit_comes_from_the_repository_of_the_flow(self):
        own = self.repo / '.autopilot/config'
        own.parent.mkdir()
        own.write_text('[epic]\nmax_active_stories = 5\n', encoding='utf-8')
        with mock.patch.object(timing, 'autopilot_config_paths', CONFIG_PATHS):
            self.assertIn('At most 5 stories run at the same time.', self.explain())

    def test_an_absolute_epic_path_gives_the_same_file(self):
        self.assertEqual(self.explain(str(self.epic)), self.explain())


class Changes(TempCase):
    """The part "What changed since the text that you saw"."""
    PART = 'What changed since the text that you saw'

    def test_no_seen_copy_and_an_equal_text_give_no_change_part(self):
        self.assertNotIn(self.PART, self.explain())
        table = design.render_steps(EPIC, design.parse_steps(EPIC)[0])
        for name, seen in (('equal', EPIC), ('other line ends', EPIC.replace('\n', '\r\n')),
                           ('a story table', table),
                           ('other numbers', EPIC.replace('## 7. Risks', '## 9. Risks'))):
            with self.subTest(name):
                self.saw(seen)
                self.assertNotIn(self.PART, self.explain())

    def test_a_second_revision_names_its_changed_new_and_removed_parts(self):
        long = 'The job starts at midnight. ' * 20
        self.saw(EPIC.replace('It retries a failed mail.', long + 'It retries one time.'))
        new = EPIC.replace('It retries a failed mail.', long + 'It retries two times.')
        new = new.replace('Story 1 — Collect the items', 'Story 1 — Collect the new items')
        new = new.replace('### Story 2 — Write the mail template', '### Story 4 — Write the form')
        self.write_epic(new.replace('## 8. Security\n\nThe mail holds no login.\n',
                                    '## 8. Costs\n\n' + 'One more line.\n' * 10))
        text = self.explain()
        self.assertIn('- **6 parts changed** since the text that you saw.', text)
        changes = self.part(text, self.PART)
        self.assertRegex(changes, r'\*\*3\. Target architecture › The mailer\*\* \(changed\)\n\n'
                         r'```diff\n- \.\.\..* one time\.\n\+ \.\.\..* two times\.\n```')
        self.assertIn('**Story 1 — Collect the new items** (changed)\n\n```diff\n'
                      '- ### Story 1 — Collect the items\n'
                      '+ ### Story 1 — Collect the new items\n```', changes)
        for line in ('**Story 4 — Write the form** (new)',
                     '**Story 2 — Write the mail template** (removed)', '**8. Costs** (new)',
                     '**8. Security** (removed)\n\n```diff\n- The mail holds no login.\n```',
                     '2 more changed lines.'):
            self.assertIn(line, changes)
        self.assertLess(max(map(len, changes.split('\n'))), epicexplain.CHANGED_CHARS + 10)

    def test_no_line_shows_a_secret(self):
        value = 'hunter' * 60  # the cut of a changed line starts after the name of the key
        self.saw(EPIC.replace('The mail holds no login.', f'Use smtp_password={value}2 for it.'))
        self.write_epic(EPIC.replace('- Add the template.', '- Set api_key=hunter3 once.').replace(
            'The mail holds no login.', f'Use smtp_password={value}3 for the mail.'))
        text = self.explain()
        self.assertIn('smtp_password=<set>', text)
        self.assertIn('api_key=<set> once.', text)
        self.assertNotIn('hunter', text)


if __name__ == '__main__':
    unittest.main()

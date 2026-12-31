"""Story 15: the texts of a SIMPLE flow with no model (`simpleexplain`): the plan explanation, the
decide question and the pull request body. Also the explanation of a draft (`qexplain`).

Each test has its own temporary state folder, home, config and repository folder. No test starts a
conductor, a runner, a model or a watchdog. Only `RealPlace` makes a Git repository.
"""
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
import test_autopilot_epic_explain as epic_explain  # noqa: E402  (the text of its epic)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import (  # noqa: E402
    common, epicexplain, flows, ini, qexplain, simpleexplain, timing)

FLOW = 'flow-20261211-050000-abcd'
PLAN_REL = 'docs/plans/20261211-digest.md'
SECRET = 'sk-a-value-that-no-text-shows'
WHY = 'planned on the default branch: the run gets its own worktree'

PLAN = textwrap.dedent('''\
    # Plan: Send a daily digest

    ## Overview

    The service sends one digest mail each day. It collects the new items | of the day.
    A third sentence that the explanation also holds.

    - a list item that is no sentence

    ## Context

    - Files involved (all in `src/` unless noted): `collect.py` (`read_items`), `mailer.py`
      - `src/config.py`: `load_config` reads the time
    - Related patterns: `src/pattern.py`

    ## Risks

    - a mail server can refuse the mail

    ## Development Approach

    - code first, then tests

    ## Validation Commands

    - `python3 -m pytest`

    ## Implementation Steps

    Do the tasks in this order.

    ### Task 1: Collect the items

    **Files:**
    - Create: `src/collect.py`
    - Modify: `src/app.py`, `src/cli.py` (only if `run_job` in `src/jobs.py` needs it)
    - Create: `tests/test_collect.py`

    - [x] read the items of the day
    - [x] write tests for the collector

    ### Task 2: Send the mail

    **Files:**
    - Modify: `src/app.py`
    - Delete: `Makefile`

    ```
    ### Task 9: an example in a code block
    - [ ] no step of the plan
    ```

    - [x] render the mail
    - [ ] send the mail
    - [ ] run `pytest` - must pass before task 3

    ### A note of the task

    The mail has no picture.

    ### Task 3: Write the guide

    - [ ] write the guide

    ## Post-Completion

    - look at the first mail
    ''')


def worktree_option(**fields):
    return {'option': 'worktree', 'usable': True, 'reason': None, 'path': '/work/Send-a-daily-digest',
            'run_args': ['--new-worktree'], 'moves': [PLAN_REL], 'keeps': [],
            'text': 'a new worktree in /work/Send-a-daily-digest from master', **fields}


def here_option(**fields):
    return {'option': 'here', 'usable': True, 'reason': None, 'run_args': [],
            'text': 'a new branch in this checkout', **fields}


def place_of(*options, recommended='worktree', why=WHY, branch='master'):
    """A result of `place.implementation_place`, with the recommended option first."""
    return {'branch': branch, 'recommended': recommended, 'why': why,
            'options': list(options or (worktree_option(), here_option()))}


class TempCase(unittest.TestCase):
    """A temporary state folder, home, config and a repository folder with the plan."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ap-simpleexplain-')).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.state, self.repo, self.home = (self.tmp / n for n in ('state', 'repo', 'home'))
        for folder in (self.state, self.repo, self.home):
            folder.mkdir()
        env = mock.patch.dict(os.environ, {
            'AUTOPILOT_STATE_DIR': str(self.state), 'HOME': str(self.home),
            'USERPROFILE': str(self.home), 'AUTOPILOT_CONFIG': str(self.tmp / 'autopilot.config'),
            'RALPHEX_CONFIG_DIR': str(self.home / 'ralphex'),
            'AGROUTER_CONFIG_DIR': str(self.home / 'agrouter'),
            'CODEX_HOME': str(self.home / 'codex'),
            'AUTOPILOT_LAUNCH_METHOD': 'popen', 'AUTOPILOT_TIMEOUTS': ''})
        env.start()
        self.addCleanup(env.stop)
        paths = mock.patch.object(timing, 'autopilot_config_paths', lambda repo=None: [])
        paths.start()
        self.addCleanup(paths.stop)
        self.plan = self.write_plan(PLAN)
        self.folder = common.flow_dir(FLOW, create=True)
        self.save_flow()

    def write_plan(self, text, rel=PLAN_REL, folder=None):
        path = (folder or self.repo) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def save_flow(self, **fields):
        common.write_json(self.folder / 'flow.json', {
            'flow': FLOW, 'kind': 'simple', 'state': 'active', 'stage': 'plan',
            'repo': str(self.repo), 'plan': PLAN_REL, 'task': 'send a digest', **fields})

    def explain(self, n=1):
        path = Path(simpleexplain.write_explain(FLOW, PLAN_REL, n, place_of()))
        self.assertEqual(path, self.folder / f'plan-explain-{n}.md')
        return path.read_text(encoding='utf-8')

    def part(self, text, name):
        """The text of one `## ` part of the explanation."""
        self.assertEqual(text.count(f'\n## {name}\n'), 1, name)
        return text.split(f'\n## {name}\n')[1].split('\n## ')[0].strip()

    def session(self, sid, **meta):
        """A session of the flow, with its session.json."""
        common.write_json(self.state / 'sessions' / sid / 'session.json',
                          {'flow': FLOW, 'kind': 'plan', **meta})
        return sid

    def log(self, **entry):
        common.append_jsonl(self.folder / 'decisions.jsonl', {
            't': '2026-12-11 05:00:00', 'kind': 'answer', 'by': 'agent', **entry})


class PlanExplanation(TempCase):
    """The explanation of a plan holds each part for the owner in full."""

    def test_the_text_holds_each_part_of_the_plan_in_full(self):
        text = self.explain()
        self.assertEqual([line[3:] for line in text.split('\n') if line.startswith('## ')], [
            'Summary', 'Overview', 'Context', 'Risks', 'The tasks', 'The tests', 'The files',
            'The run', 'Decisions made without the user', 'Your actions after the run'])
        for name, first, last in (
                ('Overview', 'The service sends', '- a list item that is no sentence'),
                ('Context', '- Files involved', '- Related patterns: `src/pattern.py`')):
            with self.subTest(name):
                body = self.part(text, name)
                self.assertTrue(body.startswith(first) and body.endswith(last), body)
                self.assertIn(body, PLAN)
        self.assertIn('A third sentence', self.part(text, 'Overview'))
        self.assertEqual(self.part(text, 'Risks'), '- a mail server can refuse the mail')
        self.assertEqual(self.part(text, 'Your actions after the run').split('\n')[0],
                         '- look at the first mail')
        self.assertRegex(text, r'not in this text: \[Development Approach\]\(\S+:\d+\)\.\n')
        for line in ('- **[3 tasks]', '- **2 test steps**, in 2 of the 3 tasks.',
                     '- **Place: a new worktree in ', '- **0 decisions made without the user**.'):
            self.assertIn(line, self.part(text, 'Summary'))

    def test_each_task_has_its_files_and_all_its_steps(self):
        tasks = self.part(self.explain(), 'The tasks')
        self.assertTrue(tasks.startswith('Do the tasks in this order.\n\n### [Task 1]('), tasks)
        first, second, third = tasks.split('\n### [Task ')[1:]
        source = PLAN.split('### Task ')
        for shown, number, title in ((first, 1, 'Collect the items (2 of 2 steps done)'),
                                     (third, 4, 'Write the guide')):
            head, body = shown.split('\n', 1)
            self.assertTrue(head.endswith(f') — {title}'), head)
            self.assertEqual(body.strip(),
                             source[number].split('\n', 1)[1].split('\n## ')[0].strip())
        # a heading in a code block is no task, and another heading stays below its task
        self.assertIn(' — Send the mail (1 of 3 steps done)\n', second)
        self.assertIn('```\n### Task 9: an example in a code block\n', second)
        self.assertIn('\n#### A note of the task\n\nThe mail has no picture.', second)

    def test_the_tests_are_the_commands_and_the_test_steps(self):
        tests = self.part(self.explain(), 'The tests')
        for line in ('- `python3 -m pytest`', '| 1 | write tests for the collector |',
                     '| 2 | run `pytest` - must pass before task 3 |',
                     'Tasks with no test step: 3.'):
            self.assertIn(line, tests)

    def test_a_missing_part_gives_one_fixed_line(self):
        self.write_plan('# Overview: only a title\n\nSome text.\n')
        text = self.explain()
        for name, line in (('Overview', simpleexplain.NO_PART), ('Context', simpleexplain.NO_PART),
                           ('The tasks', 'The plan has no tasks.'),
                           ('The tests', 'The plan has no test steps.'),
                           ('The files', 'The plan names no files.'),
                           ('Your actions after the run', 'The plan names no action for you.')):
            with self.subTest(name):
                self.assertEqual(self.part(text, name).split('\n')[0], line)

    def test_tasks_below_the_overview_are_no_part_of_it(self):
        self.write_plan('# Plan: A\n\n## Overview\n\nThe goal.\n\n### Task 1: One\n\n- [ ] do it\n')
        text = self.explain()
        self.assertEqual(self.part(text, 'Overview'), 'The goal.')
        self.assertTrue(self.part(text, 'The tasks').endswith(') — One\n\n- [ ] do it'))

    def test_a_decision_names_its_other_options(self):
        self.log(question='Which mail?', options=['text', 'html'], answer='text', reason='no reply')
        text = self.explain()
        self.assertIn('| Which mail? → text | html | no reply | agent |',
                      self.part(text, 'Decisions made without the user'))
        self.assertIn('- **1 decision made without the user**.', text)


class Rounds(TempCase):
    """From round 2, the explanation names what changed since the round before."""
    PART = 'What changed since the last explanation'

    def test_a_new_round_names_its_changed_new_and_removed_parts(self):
        self.assertNotIn('since the last explanation', self.explain(1))
        text = PLAN.replace('- [ ] send the mail', '- [ ] send the mail two times')
        text = text.replace('### Task 3: Write the guide', '### Task 4: Write the notes')
        self.write_plan(text.replace('Task 1: Collect the items', 'Task 1: Collect the new items'))
        text = self.explain(2)
        self.assertIn('- **4 parts changed** since the last explanation.', text)
        changes = self.part(text, self.PART)
        for line in ('**Task 1: Collect the new items** (changed)',
                     '**Task 2: Send the mail** (changed)\n\n```diff\n- - [ ] send the mail\n'
                     '+ - [ ] send the mail two times\n```',
                     '**Task 4: Write the notes** (new)', '**Task 3: Write the guide** (removed)'):
            self.assertIn(line, changes)
        self.assertEqual(self.explain(2), text)  # a restart writes the same text again

    def test_an_equal_plan_says_that_no_part_changed(self):
        self.explain(1)
        text = self.explain(3)  # round 2 had no question, so it has no copy of the plan
        self.assertIn('- **No part changed** since the last explanation.', text)
        self.assertNotIn(f'## {self.PART}', text)


class Drafts(TempCase):
    """The explanation of a draft (`qexplain`)."""

    def draft(self, text, n=1, **meta):
        """The explanation of a draft with this text, in the state folder of its session."""
        path = self.state / 'my drafts' / 'draft.md'
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding='utf-8')
        found = Path(qexplain.write_draft(FLOW, n, path, self.session('plan-1', **meta)))
        self.assertEqual(found, self.folder / f'draft-explain-{n}.md')
        out = found.read_text(encoding='utf-8')
        self.assertEqual(out.split('\n')[2], qexplain.INTRO)
        self.assertIn(f'(<{path.as_posix()}:', out)  # a path with a space
        return out, path.as_posix()

    def test_an_epic_draft_has_the_full_text_of_an_epic(self):
        out, path = self.draft(epic_explain.EPIC, mode='design')
        self.assertTrue(out.startswith('# Send a daily digest\n'))
        for name in ('Goal', 'Non-goals', 'Today', 'Target architecture', 'The stories',
                     'The order of the stories', 'Open questions', 'Risks and owner actions'):
            self.assertNotIn(epicexplain.NO_PART, self.part(out, name), name)
        self.assertTrue(out.endswith(f'[Read the full epic draft](<{path}>).\n'))

    def test_a_plan_draft_has_the_full_text_of_a_plan_with_no_run(self):
        out, path = self.draft(PLAN, n=4)
        for name, text in (('Overview', 'A third sentence'), ('The tasks', '- [ ] send the mail'),
                           ('Your actions after the run', '- look at the first mail')):
            self.assertIn(text, self.part(out, name))
        self.assertNotIn('## The run', out)
        self.assertNotIn('Place:', out)
        self.assertTrue(out.endswith(f'[Read the full plan draft](<{path}>).\n'))

    def test_a_draft_with_missing_parts_has_the_fixed_lines(self):
        text = '# A draft\n\n## Overview\n\nA goal.\n\n### Task 1: One\n\n- [ ] do it\n'
        self.assertEqual(self.part(self.draft(text)[0], 'Context'), simpleexplain.NO_PART)
        epic = '# A draft\n\n### Story 1 — One\n\nThe work.\n'
        out, _ = self.draft(epic, mode='design')
        self.assertEqual(self.part(out, 'Goal'), epicexplain.NO_PART)
        self.assertIn('**Why:** not given', out)

    def test_a_draft_that_is_gone_gives_a_short_text(self):
        found = qexplain.write_draft(FLOW, 2, self.tmp / 'gone.md', self.session('plan-1'))
        self.assertIn('The driver cannot read the draft file.',
                      Path(found).read_text(encoding='utf-8'))

    def test_the_draft_of_a_story_has_only_the_decisions_of_its_plan_sessions(self):
        self.save_flow(kind='complex')
        self.session('plan-2', step='2')
        for sid, qid in (('plan-1', 'q1'), ('plan-2', 'q2')):
            common.write_json(self.folder / 'questions' / f'{qid}.json',
                              {'qid': f'{FLOW}.{qid}', 'seq': int(qid[1:]), 'session': sid})
            self.log(qid=f'{FLOW}.{qid}', question=f'Question of {sid}?', answer='yes')
            self.log(kind='decision', session=sid, text=f'Choice of {sid}')
        self.log(kind='decision', text='Choice of the epic')
        rows = self.part(self.draft(PLAN, step='1')[0], 'Decisions made without the user')
        self.assertIn('| Question of plan-1? → yes |', rows)
        self.assertIn('| Choice of plan-1 |', rows)
        self.assertNotIn('plan-2', rows)
        self.assertNotIn('Choice of the epic', rows)


class Limits(TempCase):
    """What the files never hold, and where they are kept."""

    def test_no_secret_key_name_or_value_is_in_a_text(self):
        """The driver adds no line of a config: the texts come from the plan, the place and the
        log."""
        config = f'classifier_api_key = {SECRET}\nnotify_telegram_token = {SECRET}\n'
        for path in (self.home / 'agrouter/config', self.home / 'ralphex/config',
                     self.repo / '.agrouter/config', self.repo / '.ralphex/config'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(config, encoding='utf-8')
        details = simpleexplain.write_explain(FLOW, PLAN_REL, 1, place_of())
        question = simpleexplain.decide_question(FLOW, PLAN_REL, details, place_of())
        body = simpleexplain.pr_body(FLOW, flows.load_flow(FLOW))
        for text in (Path(details).read_text(encoding='utf-8'), str(question),
                     Path(body).read_text(encoding='utf-8')):
            self.assertNotIn(SECRET, text)
            self.assertFalse([word for word in re.findall(r'\w+', text)
                              if ini.SECRET_KEY.search(word)])

    def test_no_line_shows_a_secret_of_the_plan(self):
        self.write_plan(PLAN.replace('- [ ] write the guide', f'- [ ] set api_key={SECRET}'))
        self.explain(1)
        self.write_plan(PLAN.replace('- [ ] write the guide', f'- [ ] set api_key={SECRET}2 once'))
        text = self.explain(2)
        self.assertIn('- [ ] set api_key=<set> once', text)
        self.assertNotIn(SECRET, text)


if __name__ == '__main__':
    unittest.main()

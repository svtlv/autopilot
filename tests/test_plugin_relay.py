"""In a flow, the chat is only a relay: it runs `AP`, shows the text and relays an answer.

The first class reads each document of `plugin/skills/`. No instruction for the chat of a flow runs
`git`, `gh` or `glab`, and none edits a plan or a code file or commits a change. The driver does this
work, or the owner. A section for a run with no flow can hold such an instruction: `EXCEPTIONS` names
it with its reason. The section must say this itself, and an entry with no use fails.

The second class is a chat that comes back to a `done` flow whose final request got a conflict after
the end. The texts of `flow next` and `flow recover` and the sections that it reads give no step that
corrects something.
"""
import os
import re
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (a temporary home; the mirror and the watchdog are off)
sys.path.insert(0, str(TESTS.parent / 'cli'))
from autopilot_driver import (  # noqa: E402
    common, flows, flowtext, flowwatch, recover, recovertext, updateblock)
import test_autopilot_recover as recovery  # noqa: E402  (the module: its tests do not run here)
from test_plugin_contract import FENCE_RE, INLINE_RE  # noqa: E402
from test_plugin_find_cli import documents, sections  # noqa: E402

# Text that is no instruction for the chat of a flow, with the reason.
SKIPPED = {
    'autopilot-setup/': 'the setup skill changes the config before a flow starts',
    'autopilot/references/driver.md': 'it says what the driver does; ComesBack reads its two end parts'}
# {(file, section): reason}: a section for a run or a plan with no flow, whose chat does the work.
EXCEPTIONS = {
    ('autopilot/references/control.md', 'Mid-Run Requests'):
        'the column "With no flow" changes the code after a safe stop',
    ('autopilot/references/monitoring.md', 'Delegating to Subagents'):
        'a read-only subagent reads the commits of the run',
    ('autopilot/references/plan-revision.md', 'Choosing the Way'):
        'the chat edits a finished plan before its run',
    ('autopilot/references/plan-revision.md', 'Showing the Change'):
        'the chat edits a finished plan before its run',
    ('autopilot/references/preflight.md', 'When to Check'):
        'the setup check reads the repository before the flow starts',
    ('autopilot/references/recovery.md', 'Known Problems'): 'the chat repairs its run',
    ('autopilot/references/recovery.md', 'Diagnosing Unknown Failures'): 'the chat repairs its run',
    ('autopilot/references/recovery.md', 'Guardrails'): 'the Git commands that the chat never runs',
    ('autopilot/references/response-times.md', 'Late Replies'):
        'the row of a plan with no flow edits the draft or the plan',
    ('autopilot/references/reviews.md', 'Plan Review'):
        'the chat looks for changes after the review of a plan',
    ('autopilot-plan/SKILL.md', 'Step 4 — Relay Until Done'): 'the user edits the draft of the plan',
    ('autopilot-run/SKILL.md', 'Step 2 — Preflight'): 'the user can change the plan before the run',
    ('autopilot-run/SKILL.md', 'Where the Run Works'): 'the worktree of one run',
    ('autopilot-run/SKILL.md', 'Step 5 — Final Report'): 'the chat publishes its run',
}
# The head of these files says that the whole skill is for no flow.
NO_FLOW_SKILLS = ('autopilot-plan/SKILL.md', 'autopilot-run/SKILL.md')
NO_FLOW = re.compile(r'\bno\s+(?:flow|conductor)\b', re.I)

# `<git common dir>` is a folder, and two error texts start with the word `git`
HOST_COMMAND = re.compile(
    r'(?<![\w<./-])(?:git|gh|glab)[ \t]+(?!common\b|repository\b|operation\b)(?:-C \S+ )?[a-z][a-z-]+')
CHANGE = 'edit|revise|reword|rewrite|fix|correct|commit|repair|resolve|merge|rebase|push|change'
WORK = 'plans?|code|drafts?|branch|files?|conflicts?|directly|fix|changes?|cause|tests?|checks?'
# an instruction: the verb starts a sentence, or a part of it, and one of the words of WORK follows
EDIT = re.compile(rf"(?:^|[;:,(]\s*|\b(?:then|and|or)\s+)(?:{CHANGE})\b(?:\s+[\w`'-]+){{0,3}}?"
                  rf'\s+(?:{WORK})\b', re.I)
CHAT_EDITS = re.compile(
    r'\bthe (?:chat|orchestrator)\b(?:(?!\bthe (?:user|owner|driver|conductor|model)\b)[^.])*?\b'
    r'(?:edits|revises|fixes|corrects?|commits|repairs|merges|rebases|pushes|resolves|makes the change)'
    r'\b(?!\s+(?:no|nothing)\b)', re.I)
NEGATIVE = re.compile(r'\b(?:no|not|never|nothing)\b', re.I)
OTHER_ACTOR = re.compile(r'(?:then )?the (?:user|owner|driver|conductor|runner|model|setup skill)\b', re.I)
IN_A_FLOW = re.compile(r'in a flow\b', re.I)
MARKER = re.compile(r'-{5} update lines to post \(.*?\) -{5}')


def cells(body):
    """[(text, heading of its column or '')]: each paragraph, list item and table cell, in one line."""
    found, heads = [], None
    for part in re.split(r'\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s)|\n(?=\|)', FENCE_RE.sub('\n\n', body)):
        if not part.startswith('|'):
            heads = None
            found.append((part, ''))
            continue
        row = [c.strip() for c in re.split(r'(?<!\\)\|', part.strip())[1:-1]]
        if heads is None:
            heads = row
        found += [(cell, heads[n] if n < len(heads) else '') for n, cell in enumerate(row)]
    return [(re.sub(r'^(?:[-*#>]+|\d+\.)\s+', '', ' '.join(text.split())).replace('**', ''), head)
            for text, head in found]


def is_edit(sentence):
    """True when the sentence tells the chat to change a file, and does not forbid it."""
    for pattern in (EDIT, CHAT_EDITS):
        for m in pattern.finditer(sentence):
            clause = re.split(r'[;:]|, then\b', sentence[:m.end()].rstrip(';:'))[-1]
            if not NEGATIVE.search(NO_FLOW.sub('', clause)):
                return True
    return False


def work(body):
    """[(text, for_a_flow)]: each instruction of a section that is no work of a relay. for_a_flow: the
    text itself says that it is for a flow, so no exception of the section covers it."""
    found = [(m.group(), False) for block in FENCE_RE.finditer(body)
             for m in HOST_COMMAND.finditer(block.group(3))]
    for text, head in cells(body):
        for sentence in re.split(r'(?<=[.!?])\s+', text):
            if OTHER_ACTOR.match(sentence):
                continue
            commands = '\n'.join(m.group(1) for m in INLINE_RE.finditer(sentence))
            if HOST_COMMAND.search(commands) or is_edit(sentence):
                found.append((sentence, bool(IN_A_FLOW.match(head) or IN_A_FLOW.match(sentence))))
    return found


def section(name, title):
    """The text of one section of a document, with its lines."""
    return dict(sections(dict(documents())[name]))[title]


class Relay(unittest.TestCase):
    """The documents of the plugin."""

    def found(self):
        """{(file, section): [(text, for_a_flow)]} of the documents, without the skipped files."""
        out = {}
        for name, text in documents():
            if not name.startswith(tuple(SKIPPED)):
                for title, body in sections(text):
                    if hits := work(body):
                        out.setdefault((name, title), []).extend(hits)
        return out

    def test_no_instruction_of_a_flow_is_work_of_the_chat(self):
        for place, hits in self.found().items():
            for text, for_a_flow in hits:
                with self.subTest(place=place, text=text):
                    self.assertTrue(place in EXCEPTIONS and not for_a_flow,
                                    'in a flow, the chat runs no Git and edits no file: let the driver '
                                    'or the owner do it, or add an entry for a run with no flow')

    def test_each_exception_is_for_a_run_with_no_flow_and_is_in_use(self):
        found, texts = self.found(), dict(documents())
        for place in EXCEPTIONS:
            with self.subTest(place=place):
                self.assertIn(place, found, 'the section needs no exception: remove the entry')
                name, title = place
                scope = section(name, title)
                if name in NO_FLOW_SKILLS:
                    scope = texts[name].split('\n## ')[0]
                self.assertRegex(scope, NO_FLOW, 'the section must say that it is for no flow')

    def test_the_reader_finds_the_work_and_leaves_the_rest(self):
        for text in ('Run `git status` in the folder.', '```\ngh pr view\n```', 'Edit the plan.',
                     'Stop the run, then fix it on the branch.', 'With no flow, fix the code.',
                     'Until the final report, the chat corrects it.', '- Do not wait: commit the change.',
                     '| Case | Do |\n|---|---|\n| A conflict | Resolve the conflict |'):
            with self.subTest(text=text):
                self.assertEqual([flow for _, flow in work(text)], [False])
        for text in ('In a flow, edit the plan.', '| User | In a flow |\n|---|---|\n| x | Fix the code |'):
            with self.subTest(text=text):
                self.assertEqual([flow for _, flow in work(text)], [True])
        for text in ('Never edit the plan.', 'The chat edits no plan and makes no commit.',
                     'Change no plan and no code.', 'The user commits the change (`git commit`).',
                     'The lock is in `<git common dir>/x`.', 'Run `AP change add --flow <flow>`.'):
            with self.subTest(text=text):
                self.assertEqual(work(text), [])

    def test_each_quote_of_the_update_block_is_the_marker_line_of_the_driver(self):
        """The marker line of a flow asks for no text of the chat, so an old quote would ask for it."""
        driver = dict(documents())['autopilot/references/driver.md']
        self.assertEqual(set(MARKER.findall(driver)), {updateblock.OPEN_MARK, updateblock.FLOW_MARK})
        row = next(line for line in driver.splitlines() if line.startswith('| `flow next --flow ID'))
        self.assertEqual(MARKER.findall(row), [updateblock.FLOW_MARK])
        self.assertNotIn('1 to 3 short plain sentences', row)


class ComesBack(recovery.Recover):
    """A chat comes back to a `done` flow. Its final request has a conflict and a failed check now."""

    def done_flow(self):
        flow = self.epic('1', '2', '3')
        self.add_session(flow, status='failed', step='1')
        request = {'url': 'https://github.com/o/r/pull/7', 'number': 7, 'state': 'open', 'final': True}
        self.edit_flow_json(flow, state=flows.DONE, done_at=common.now(), result='complete',
                            requests=[request])
        common.write_json(common.flow_dir(flow) / 'conductor.json', {
            'state': 'done', 'step': 'done',
            'epic': {'stage': 'done', 'ready': {'result': 'conflict', 'checks': 'failed'}}})
        return flow

    def test_the_commands_give_no_step_that_corrects(self):
        flow = self.done_flow()
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'chat-2'
        out = flowwatch.flow_next(flow, 0)
        text = flowtext.flow_text(out)
        self.assertEqual((out['state'], text.splitlines()[-1]), (flows.DONE, flowtext.FLOW_DONE))
        self.assertEqual(sorted(set(re.findall(r'\bAP ([a-z][a-z -]*[a-z]) --', text))),
                         ['mark-reported', 'report'])
        found = recover.plan(flow)
        self.assertEqual((found['items'], found['why']), ([], 'it is done'))
        for shown in (text, recovertext.recover_text(found)):
            self.assertEqual(work(shown), [])
            self.assertNotRegex(shown, r'(?i)\b(?:conflict|correct|merge|fix)')

    def test_the_documents_give_no_step_that_corrects(self):
        for place in (('autopilot/references/control.md', 'Reattach'),
                      ('autopilot/references/orchestrator.md', 'Reattach'),
                      ('autopilot/references/orchestrator.md', 'End the Flow'),
                      ('autopilot/references/driver.md', 'The Done State')):
            with self.subTest(place=place):
                self.assertEqual(work(section(*place)), [])
        driver = dict(documents())['autopilot/references/driver.md']
        self.assertIsNone(CHAT_EDITS.search(driver))
        self.assertIn('run nothing for it',
                      ' '.join(section('autopilot/references/control.md', 'Reattach').split()))


if __name__ == '__main__':
    unittest.main()

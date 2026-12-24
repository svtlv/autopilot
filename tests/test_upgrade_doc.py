"""The recovery steps of `docs/upgrade-from-2.2.1.md` fit the CLI.

A user types these commands with no chat that corrects them. So each `autopilot <command>` of the
document is a command of the real parser with options that it has, and each output or answer that the
document tells the user to look for is the text of the driver. The behavior itself is tested in
test_autopilot_upgrade, test_autopilot_upgrade_watchdog and test_autopilot_upgrade_decision.
"""
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import (  # noqa: E402
    cli, conductrec, decide, decidejob, recover, recovertext, timing, watchdogjob)
import test_plugin_contract as contract  # noqa: E402  (its scanner; no test of it runs twice)

DOC = ROOT / 'docs/upgrade-from-2.2.1.md'
COMMAND_RE = re.compile(r'(?<![\w/.$-])autopilot[ \t]+(?=[a-z-])[^\n]*')
LINK_RE = re.compile(r'\]\((?!https?://)[^)]*\)')


def commands(text):
    """Each `autopilot <command>` in the code of a Markdown text: (words, options)."""
    return [contract.split_command(m[0].partition('autopilot')[2])
            for code in contract.code_texts(text) for m in COMMAND_RE.finditer(code)]


def problems(text, parser):
    """Each command of the text that the parser does not have, and each unknown option."""
    found = []
    for words, options in commands(text):
        path = contract.command_path(words, parser)
        leaf = contract.leaf(parser, path)
        if words and not path or contract.subparsers(leaf) and path:
            found.append(' '.join(words))
        found += [f"{' '.join(path)} {name}".strip() for name in sorted(options)
                  if name not in leaf._option_string_actions]
    return found


class Commands(unittest.TestCase):

    def setUp(self):
        self.parser = cli.build_parser()
        self.text = DOC.read_text(encoding='utf-8')

    def test_each_command_is_one_of_the_cli(self):
        self.assertEqual(problems(self.text, self.parser), [])
        used = {contract.command_path(words, self.parser) for words, _ in commands(self.text)}
        for path in (('flow', 'list'), ('flow', 'recover'), ('flow', 'conduct'), ('flow', 'stop'),
                     ('resume',), ('watchdog', 'status'), ('question', 'answer')):
            self.assertIn(path, used)

    def test_the_checker_reports_an_unknown_command_and_option(self):
        text = ('Run `autopilot flow recover --flow <flow>`, `autopilot flow mend` or `autopilot '
                'mend`.\n```bash\nautopilot --version\nautopilot resume <session> --now\n```\n'
                'The output is `autopilot 1.0.0`. The folder is `autopilot-mirror`.\n')
        self.assertEqual(sorted(problems(text, self.parser)), ['flow mend', 'mend', 'resume --now'])


class Facts(unittest.TestCase):

    def setUp(self):
        self.text = DOC.read_text(encoding='utf-8')

    def test_the_texts_of_the_driver(self):
        self.assertTrue(recover.NO_CONDUCTOR.startswith('no conductor runs it'))
        minutes = timing.load_policy([])[decidejob.QUESTION_KEY]['timeout'] // 60
        for fact in ('`no conductor runs it`', f'`version` is `{watchdogjob.LEGACY_VERSION}`',
                     f'1. `{decide.OPTIONS[0]}` (recommended)', f'2. `{decide.OPTIONS[1]}`',
                     f'The default time is {minutes} minutes'):
            with self.subTest(fact=fact):
                self.assertIn(fact, self.text)

    def test_the_outputs_of_flow_recover(self):
        """The first column of the table of section 4 is what `flow recover` prints."""
        def conducted(**record):
            with mock.patch.object(conductrec, 'owns', return_value=True), \
                    mock.patch.object(conductrec, 'read', return_value=record):
                return recover.conducted('flow-1', {'kind': 'simple', 'state': 'running'})

        item = {'story': None, 'stage': 'run', 'why': 'lost', 'folder': None}
        items = [{**item, 'action': 'blocked', 'user_step': 'a step'},
                 {**item, 'action': 'resume', 'command': 'AP resume <session>'},
                 {**item, 'action': 'continue', 'command': 'AP flow conduct --flow <flow>'}]
        shown = recovertext.recover_text(
            {'flow': '<flow>', 'kind': 'simple', 'stage': 'run', 'items': items})
        ended = [self.plan_why(state) for state in ('done', 'stopped')]
        for text, output in ((shown, 'run here: AP flow conduct --flow <flow>'),
                             (shown, 'run here: AP resume <session>'), (shown, 'BLOCKED'),
                             (conducted(), 'its conductor runs it'),
                             (conducted(refused='3 starts'), 'its conductor stopped'),
                             (ended[0], 'it is done'), (ended[1], 'it is stopped')):
            with self.subTest(output=output):
                self.assertIn(output, text)
                self.assertIn(f'`{output}`', self.text)

    def plan_why(self, state):
        data = mock.Mock(info={'kind': 'simple', 'state': state, 'stage': 'run'},
                         due=False)
        with mock.patch.object(recover, 'Flow', return_value=data):
            return recover.plan('flow-1')['why']

    def test_it_has_no_relative_link(self):
        """Story 14 copies the text into the release notes, which are in another folder."""
        self.assertEqual(LINK_RE.findall(self.text), [])


if __name__ == '__main__':
    unittest.main()

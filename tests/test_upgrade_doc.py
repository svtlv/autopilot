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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror and the watchdog are off in tests)
from autopilot_driver import cli, decide, decidejob, recover, timing, watchdogjob  # noqa: E402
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

    def test_it_has_no_relative_link(self):
        """Story 14 copies the text into the release notes, which are in another folder."""
        self.assertEqual(LINK_RE.findall(self.text), [])


if __name__ == '__main__':
    unittest.main()

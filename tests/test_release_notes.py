"""The release notes of the CLI: `docs/releases/v1.0.0.md` (Story 14), `v1.1.0.md` and `v1.2.0.md`.

The job `publish` of `release.yml` passes the file `docs/releases/<tag>.md` as `--notes-file` and adds
the generated notes. This file checks that:
- the name of the file is the tag of the `VERSION` file, and the workflow still passes it;
- the two JSON entries for the `cc-stuff` pull request parse, use `git-subdir` with `path: plugin`
  and have no `ref`, no `version` and no `sha`, and they agree with the manifest and this
  repository's own marketplaces;
- the recovery section is the text of `docs/upgrade-from-2.2.1.md`, with its headings one level
  deeper, and the notes have no relative link;
- the notes name the budget of each story, the merge rule, the epic that is ready to merge and both
  model choices, and they do not call Agrouter optional.

Every file is read. No test here writes a file, a state folder or anything below the real home.
"""
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the fences of every autopilot test: set first)
import test_agents_md as agents_md  # noqa: E402  (its checker for "optional" near Agrouter)
import test_plugin_contract as contract  # noqa: E402  (its command paths of the parser)
import test_upgrade_doc as upgrade_doc  # noqa: E402  (its scanner of `autopilot <command>`)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'cli'))
import build_release  # noqa: E402
from autopilot_driver import cli, retrykeys  # noqa: E402

RELEASES = ROOT / 'docs/releases'
UPGRADE = ROOT / 'docs/upgrade-from-2.2.1.md'
RECOVERY_TITLE = 'Upgrade From the 2.2.1 Plugin'
FENCE_RE = re.compile(r'^```([\w-]*)[ \t]*\n(.*?)^```[ \t]*$', re.M | re.S)
FORBIDDEN_KEYS = ('ref', 'version', 'sha')
SOURCE = {'source': 'git-subdir', 'url': 'https://github.com/svtlv/autopilot.git', 'path': 'plugin'}


def sections(text):
    """{title: body} of each `## ` section. A line in a fenced block is no heading."""
    found, title, lines, fenced = {}, None, [], False
    for line in text.split('\n'):
        if line.startswith('```'):
            fenced = not fenced
        elif not fenced and line.startswith('## '):
            if title is not None:
                found[title] = '\n'.join(lines)
            title, lines = line[3:].strip(), []
            continue
        if title is not None:
            lines.append(line)
    if title is not None:
        found[title] = '\n'.join(lines)
    return found


def deepen(text):
    """The text with each Markdown heading one level deeper. A line in a fenced block stays."""
    lines, fenced = [], False
    for line in text.split('\n'):
        if line.startswith('```'):
            fenced = not fenced
        elif not fenced and line.startswith('#'):
            line = '#' + line
        lines.append(line)
    return '\n'.join(lines)


def pinned(value):
    """Each key of an entry, at any depth, that pins the plugin: `ref`, `version` or `sha`."""
    if isinstance(value, dict):
        return [key for key in value if key in FORBIDDEN_KEYS] + [
            name for item in value.values() for name in pinned(item)]
    if isinstance(value, list):
        return [name for item in value for name in pinned(item)]
    return []


def json_blocks(text):
    return [json.loads(body) for lang, body in FENCE_RE.findall(text) if lang == 'json']


V1_0_0_RANGE = '>=1.0.0,<2.0.0'


def notes_files():
    """The notes files that the checks of `Notes` run over."""
    return [RELEASES / name for name in ('v1.0.0.md', 'v1.1.0.md', 'v1.2.0.md')]


class Notes(unittest.TestCase):

    def setUp(self):
        self.version = build_release.read_version()
        self.path = RELEASES / f'v{self.version}.md'
        self.text = self.path.read_text(encoding='utf-8')

    def test_the_file_is_named_by_the_tag_of_the_version_file(self):
        self.assertEqual(build_release.check_tag(self.path.stem), self.version)
        self.assertEqual(self.version, '1.2.0')
        self.assertTrue(self.text.startswith(f'# Autopilot CLI {self.version}\n'))

    def test_each_notes_file_has_the_name_of_a_tag(self):
        """The workflow looks for `docs/releases/$TAG.md`: a file with another name is never used."""
        for path in sorted(RELEASES.glob('*')):
            with self.subTest(path=path.name):
                self.assertEqual(path.suffix, '.md')
                self.assertTrue(build_release.TAG_PATTERN.fullmatch(path.stem), path.name)

    def test_the_workflow_passes_the_file_with_the_generated_notes(self):
        workflow = (ROOT / '.github/workflows/release.yml').read_text(encoding='utf-8')
        self.assertIn('notes="docs/releases/$TAG.md"', workflow)
        self.assertIn('if [ -f "$notes" ]; then\n            args+=(--notes-file "$notes")', workflow)
        self.assertIn('args=(--generate-notes --verify-tag)', workflow)

    def test_the_notes_have_no_relative_link(self):
        """A GitHub release has no folder of the repository: a relative link would not work."""
        for path in notes_files():
            with self.subTest(path=path.name):
                text = path.read_text(encoding='utf-8')
                self.assertEqual(upgrade_doc.LINK_RE.findall(text), [])

    def test_each_command_of_the_notes_is_one_of_the_cli(self):
        parser = cli.build_parser()
        # `autopilot setup` with no subcommand is the guide of the terminal: its parser takes it
        self.assertEqual(parser.parse_args(['setup']).setup_cmd, None)
        for path in notes_files():
            with self.subTest(path=path.name):
                text = path.read_text(encoding='utf-8')
                found = upgrade_doc.problems(text, parser)
                self.assertEqual([item for item in found if item != 'setup'], [])
                self.assertTrue(upgrade_doc.commands(text))


class SideNotes(unittest.TestCase):
    """The notes of 1.1.0: the side commands and the removed flags are real, in the parser."""

    SIDE = ('start', 'show', 'done', 'list', 'clean')
    # (the command of the parser, the words of its row in the table "Removed")
    REMOVED = (('next',), ('wait',), ('question', 'wait'), ('design', 'check'), ('design', 'start'),
               ('design', 'step'), ('design', 'worktree'), ('design', 'merge'),
               ('design', 'publish'), ('publish',), ('backlog', 'add'))

    def setUp(self):
        self.text = (RELEASES / 'v1.1.0.md').read_text(encoding='utf-8')
        self.parser = cli.build_parser()

    def test_the_version_is_in_the_notes(self):
        self.assertTrue(self.text.startswith('# Autopilot CLI 1.1.0\n'))
        self.assertIn('`autopilot 1.1.0`', self.text)
        self.assertIn('the tag `v1.1.0`', self.text)
        self.assertIn('| Plugin | 2.4.0 | No tag.', self.text)

    def test_the_range_of_the_plugin_is_the_real_one(self):
        accepted = json.loads((ROOT / 'plugin/scripts/cli-versions.json').read_text(
            encoding='utf-8'))['cli']
        self.assertEqual(accepted, '>=1.1.0,<2.0.0')
        self.assertIn(f'`{accepted}`', self.text)
        self.assertIn('the plugin 2.3.0 uses none of the removed flags', self.text.lower())
        self.assertIn('refuses the CLI 1.0.0', self.text)
        self.assertIn('pushes the tag `v1.1.0` at once after the story pull requests merge', self.text)

    def test_each_side_command_of_the_notes_is_in_the_parser(self):
        found = {words[1] for words, _ in upgrade_doc.commands(self.text)
                 if len(words) > 1 and words[0] == 'side'}
        self.assertEqual(found, set(self.SIDE))
        for name in self.SIDE:
            with self.subTest(command=name):
                self.assertEqual(contract.command_path(['side', name], self.parser), ('side', name))

    def test_the_route_type_side_is_real_and_watch_is_gone(self):
        args = self.parser.parse_args(['route-agent', '--flow', 'f', '--role', 'r', '--type', 'side',
                                       '--brief-file', 'b', '--host', 'claude'])
        self.assertEqual(args.type, 'side')
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.parser.parse_args(['route-agent', '--flow', 'f', '--role', 'r', '--type', 'watch',
                                    '--brief-file', 'b', '--host', 'claude'])
        self.assertIn('`plan`, `run`, `review` and `side`', self.text)

    def test_each_removed_flag_is_named_and_absent_from_the_parser(self):
        removed = self.text.partition('## Removed')[2].partition('## Fixes')[0]
        self.assertEqual(removed.count('`--worker`'), 6)
        for path in self.REMOVED:
            with self.subTest(command=' '.join(path)):
                leaf = contract.leaf(self.parser, path)
                self.assertNotIn('--worker', leaf._option_string_actions)
        # the flag that stays is named as staying
        self.assertIn('`question add --from` stays', removed)
        add = contract.leaf(self.parser, ('question', 'add'))
        self.assertIn('--from', add._option_string_actions)

    def test_the_notes_name_no_secret(self):
        for word in ('api_key', 'sk-', 'password'):
            self.assertNotIn(word, self.text)


class RetryNotes(unittest.TestCase):
    """The notes of 1.2.0: the retry limits, the end of a flow and the new report."""

    def setUp(self):
        self.text = (RELEASES / 'v1.2.0.md').read_text(encoding='utf-8')

    def test_the_two_versions_and_the_range(self):
        for fact in ('`autopilot 1.2.0`', 'the tag `v1.2.0`', '| Plugin | 2.14.0 | No tag.',
                     '`>=1.1.0,<2.0.0`'):
            with self.subTest(fact=fact):
                self.assertIn(fact, self.text)

    def test_each_key_of_the_limit_table_has_an_effect(self):
        rows = [line.split('|')[4] for line in sections(self.text)['One Retry Rule'].split('\n')
                if line.startswith('| ') and line.count('|') == 5][1:]
        keys = [key for cell in rows for key in re.findall(r'`(\w+)`', cell)]
        self.assertIn('runner_retry_delay', keys)
        self.assertEqual([key for key in keys if key not in retrykeys.EFFECTIVE], [])

    def test_the_end_of_a_flow_and_the_report(self):
        for fact in ('`[limits]`', '`Do not merge yet`', '`complete`', '`incomplete`',
                     'Owner actions', '| Problems |', 'only you merge the final pull request'):
            with self.subTest(fact=fact):
                self.assertIn(fact, self.text)


class Entries(unittest.TestCase):
    """The two entries of the pull request of `cc-stuff`."""

    def setUp(self):
        self.text = (RELEASES / 'v1.0.0.md').read_text(encoding='utf-8')
        self.blocks = json_blocks(self.text)
        self.claude = json.loads((ROOT / '.claude-plugin/marketplace.json').read_text(
            encoding='utf-8'))['plugins'][0]
        self.codex = json.loads((ROOT / '.agents/plugins/marketplace.json').read_text(
            encoding='utf-8'))['plugins'][0]
        self.manifest = json.loads((ROOT / 'plugin/.claude-plugin/plugin.json').read_text(
            encoding='utf-8'))

    def test_two_json_blocks_parse(self):
        self.assertEqual(len(self.blocks), 2)

    def test_the_claude_entry(self):
        entry = self.blocks[0]
        self.assertEqual(sorted(entry), ['description', 'name', 'source'])
        self.assertEqual(entry['name'], 'autopilot')
        self.assertEqual(entry['source'], SOURCE)
        self.assertEqual(entry['description'], self.claude['description'])

    def test_the_codex_entry(self):
        entry = self.blocks[1]
        self.assertEqual(sorted(entry), ['category', 'name', 'policy', 'source'])
        self.assertEqual(entry['name'], 'autopilot')
        self.assertEqual(entry['source'], SOURCE)
        self.assertEqual(entry['policy'], self.codex['policy'])
        self.assertEqual(entry['category'], self.codex['category'])

    def test_the_source_points_to_the_repository_of_the_manifest(self):
        self.assertEqual(SOURCE['url'], self.manifest['repository'] + '.git')
        self.assertEqual(self.manifest['name'], self.blocks[0]['name'])

    def test_no_entry_pins_the_plugin(self):
        self.assertEqual([pinned(block) for block in self.blocks], [[], []])

    def test_the_checker_finds_a_pin(self):
        entry = {'name': 'autopilot', 'source': {**SOURCE, 'ref': 'v2.3.0'}, 'version': '2.3.0',
                 'policy': [{'sha': 'abc'}]}
        self.assertEqual(sorted(pinned(entry)), ['ref', 'sha', 'version'])

    def test_the_notes_say_what_to_remove_in_the_same_pull_request(self):
        self.assertIn('In that same pull request, remove the old local `./autopilot` entries '
                      'and the Autopilot files of `cc-stuff`.', self.text)
        self.assertIn('no `ref`, no `version` and no `sha`', self.text)


class Recovery(unittest.TestCase):
    """The recovery steps are the upgrade document, copied one heading level deeper."""

    def setUp(self):
        self.notes = (RELEASES / 'v1.0.0.md').read_text(encoding='utf-8')
        self.doc = UPGRADE.read_text(encoding='utf-8')
        self.title, _, self.body = self.doc.partition('\n')

    def test_the_section_equals_the_upgrade_document(self):
        self.assertEqual(self.title, f'# {RECOVERY_TITLE}')
        section = sections(self.notes)[RECOVERY_TITLE]
        self.assertEqual(section.strip(), deepen(self.body).strip())

    def test_a_changed_copy_is_found(self):
        section = sections(self.notes)[RECOVERY_TITLE]
        changed = section.replace('autopilot flow recover --flow <flow>',
                                  'autopilot flow recover', 1)
        self.assertNotEqual(changed.strip(), deepen(self.body).strip())

    def test_the_deeper_headings_stay_in_the_section(self):
        """The steps are `###` headings of the section, and no `#` line of a code block changes."""
        section = sections(self.notes)[RECOVERY_TITLE]
        headings = [line for line in section.split('\n') if line.startswith('#')]
        self.assertEqual(headings[0], '### 1. Before the Upgrade')
        self.assertIn('#### No Conductor Runs It', headings)
        self.assertEqual(deepen('# a\n```\n# b\n```\n## c'), '## a\n```\n# b\n```\n### c')

    def test_the_section_comes_before_the_entries_of_the_owner(self):
        titles = list(sections(self.notes))
        self.assertLess(titles.index(RECOVERY_TITLE), titles.index('Entries for the cc-stuff Marketplaces'))


class Content(unittest.TestCase):
    """The changes that matter to a user, in the words of the code and the README."""

    def setUp(self):
        self.text = (RELEASES / 'v1.0.0.md').read_text(encoding='utf-8')
        self.readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.parts = sections(self.text)

    def test_the_two_versions_and_the_range(self):
        # v1.0.0.md is history: it holds the range of its own release, not the range now
        for fact in ('`autopilot 1.0.0`', 'the tag `v1.0.0`', '| Plugin | 2.3.0 | No tag.',
                     f'`{V1_0_0_RANGE}`'):
            with self.subTest(fact=fact):
                self.assertIn(fact, self.text)

    def test_the_budget_of_each_story(self):
        part = self.text.partition('### A decision budget for each story')[2].split('\n### ', 1)[0]
        self.assertIn('each story has 30 starts', part)  # the limit of 1.0.0
        self.assertIn('A timer that ends on a critical question blocks that story only', part)
        self.assertIn('Only your own stop answer stops the whole flow', part)

    def test_the_merge_rule(self):
        part = self.text.partition('### A story merges after the checks')[2].split('\n### ', 1)[0]
        self.assertIn('It merges only after the checks of the new commit passed', part)
        self.assertIn('the repository is known to have no checks', part)
        self.assertIn('The result `none` counts as "no checks" only when', part)

    def test_the_epic_that_is_ready_to_merge(self):
        part = self.text.partition('### An epic is ready to merge')[2].split('\n## ', 1)[0]
        for fact in ('It merges the base branch into `epic/<slug>` with a normal merge commit',
                     'It fixes a conflict and failed checks with the decision models',
                     'sets the flow to `done` only when the final pull request can merge',
                     'never does a rebase, a force push, a write to the base branch '
                     'or a merge of the final pull request',
                     'That question has no timer', 'the stage `final checks`',
                     'only for an epic that is ready to merge'):
            with self.subTest(fact=fact):
                self.assertIn(fact, part)

    def test_both_model_choices_and_the_recommended_one(self):
        part = self.text.partition('### Two model choices')[2].split('\n### ', 1)[0]
        self.assertIn('| Agrouter (recommended) | `agrouter` and a classifier key |', part)
        self.assertIn('| Fixed models | No router and no key |', part)
        self.assertIn('Agrouter is the recommended choice of a new setup. Fixed models are for a '
                      'user who does not want Agrouter.', part)
        self.assertIn('`--replace`', part)

    def test_no_text_calls_agrouter_optional(self):
        self.assertEqual(agents_md.optional_router_lines(self.text), [])

    def test_the_install_commands_are_the_ones_of_the_readme(self):
        """One text for each command: a code block of the install part is in the README too."""
        install = self.parts['Install']
        blocks = [body for lang, body in FENCE_RE.findall(install) if lang in ('bash', 'powershell')]
        self.assertEqual(len(blocks), 3)
        for block in blocks:
            with self.subTest(block=block.strip()):
                self.assertIn(block, self.readme)
        spans = re.findall(r'`((?:claude|codex) plugin [^`]+)`', install)
        self.assertEqual(len(spans), 8)
        for span in spans:
            with self.subTest(span=span):
                self.assertIn(f'`{span}`', self.readme)


if __name__ == '__main__':
    unittest.main()

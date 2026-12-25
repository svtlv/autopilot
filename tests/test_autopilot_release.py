"""The autopilot release version and skill list agree across manifests, skills and READMEs."""
import argparse
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
from autopilot_driver import cli, templates, timing  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'
SKILLS = sorted(p.parent.name for p in (PLUGIN / 'skills').glob('*/SKILL.md'))
VERSION_RE = re.compile(r'^metadata:\n(?:  .*\n)*?  version: "([^"]+)"$', re.M)


def manifest(host):
    return json.loads((PLUGIN / f'.{host}-plugin/plugin.json').read_text(encoding='utf-8'))


def frontmatter(skill):
    text = (PLUGIN / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
    return text.split('---', 2)[1]


class Release(unittest.TestCase):
    def test_manifests_share_the_version(self):
        self.assertEqual(manifest('claude')['version'], manifest('codex')['version'])

    def test_every_skill_version_equals_the_manifest_version(self):
        version = manifest('claude')['version']
        self.assertEqual(len(SKILLS), 5)
        for skill in SKILLS:
            with self.subTest(skill=skill):
                found = VERSION_RE.search(frontmatter(skill))
                self.assertIsNotNone(found, f'{skill}: no metadata.version')
                self.assertEqual(found.group(1), version)

    def test_root_readme_table_shows_the_manifest_version(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        row = next(line for line in text.splitlines()
                   if line.startswith('| [autopilot](./plugin/)'))
        self.assertTrue(row.rstrip().endswith(f"| {manifest('claude')['version']} |"), row)

    def test_root_readme_row_names_no_worker(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        row = next(line for line in text.splitlines()
                   if line.startswith('| [autopilot](./plugin/)'))
        self.assertIsNone(re.search(r'(?i)\bworkers?\b', row), row)

    @staticmethod
    def root_section():
        """The section "autopilot" of the root README, up to the next plugin section."""
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        start = text.index('### [autopilot](./plugin/)')
        end = text.find('\n### ', start + 1)
        return text[start:] if end < 0 else text[start:end]

    def test_root_readme_section_names_no_worker(self):
        self.assertIsNone(re.search(r'(?i)\bworkers?\b', self.root_section()))

    def test_root_readme_requires_line_names_the_runner_version_of_an_epic(self):
        line = next(item for item in self.root_section().splitlines()
                    if item.startswith('**Requires:**'))
        self.assertIn('an epic needs v1.7.0-windows.7 or newer', line)

    def test_readmes_name_every_skill_for_both_hosts(self):
        root = (ROOT / 'README.md').read_text(encoding='utf-8')
        plugin = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        for skill in SKILLS:
            with self.subTest(skill=skill):
                self.assertIn(f'/autopilot:{skill}', root)
                self.assertIn(f'${skill}`', root)
                self.assertIn(f'/autopilot:{skill}', plugin)
                self.assertIn(f'`${skill}`', plugin)

    def test_keywords_name_the_v2_features(self):
        for keyword in ('orchestrator', 'design', 'backlog'):
            self.assertIn(keyword, manifest('claude')['keywords'])


CURRENT_HEADING = f"## What Is New in {manifest('claude')['version']}"  # the part of the manifest version
END_HEADING = '## What Is New in 2.13.0'  # the end of each flow
WAIT_HEADING = '## What Is New in 2.12.0'  # the end of each long wait
RESTART_HEADING = '## What Is New in 2.11.0'  # the conductor restart
PUBLISH_HEADING = '## What Is New in 2.10.0'  # the publish retry and the dirty epic worktree
LOST_HEADING = '## What Is New in 2.9.0'  # the lost decision record
FIX_HEADING = '## What Is New in 2.8.0'  # the conflict resume and the accepted retry
CI_HEADING = '## What Is New in 2.7.0'  # the CI wait with a proof
LIMITS_HEADING = '## What Is New in 2.6.0'  # the retry limits
ACTIVE_HEADING = '## What Is New in 2.5.0'  # the limit of active stories
SIDE_HEADING = '## What Is New in 2.4.0'  # the side work and the end of the old chat-worker path
RELEASE_HEADING = '## What Is New in 2.3.0'  # the first release with a separate CLI
PATCH_HEADING = '## What Is New in 2.2.1'  # the last patch release of the old plugin line
NEW_HEADING = '## What Is New in 2.2.0'  # the last release with its own epic
BACKLOG_ADOPT = '20261212-autopilot-adopt-a-flow-from-2-1-0.md'
# the five backlog items of the epic: Story 8 deletes the last one (full names, never a part)
EPIC_BACKLOG_ITEMS = (
    '20261206-autopilot-false-failed-update.md',
    '20261206-autopilot-router-warning-reason.md',
    '20261207-autopilot-held-prompt-timers.md',
    '20261209-autopilot-missing-text-file-traceback.md',
    '20261207-autopilot-use-ralphex-design-step.md',
)
SIDE_WORK_BACKLOG_ITEMS = (
    '20261213-autopilot-side-work-subagents.md',
    '20261219-plugin-readme-names-cli-1-0-0.md',
)


def whats_new(heading=NEW_HEADING):
    """The part of the plugin README under heading (by default the 2.2.0 part)."""
    text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
    start = text.index(heading)
    end = text.find('\n## ', start + 1)
    return text[start:end if end != -1 else len(text)]


def readme_anchors(text):
    """The anchors of the headings of a README, as the Git hosts make them."""
    return {re.sub(r'[^a-z0-9 -]', '', h.lower()).replace(' ', '-')
            for h in re.findall(r'^#{1,6} (.+)$', text, re.M)}


def command_known(parser, words):
    """True when each word that names a nested command is a command of its parser."""
    for word in words:
        if word.startswith('-') or word.startswith('<'):
            return True
        subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not subs or word not in subs[0].choices:
            return False
        parser = subs[0].choices[word]
    return True


# the one action that the old path of a flow with no conductor record still gives
RECOVER_ROW = '| `flow recover` |'
WORKER_RE = re.compile(r'(?i)\bworker\b')
OLD_PHRASES = ('WORKER NEEDED', 'AP route-agent', 'design worker', 'story worker', 'final worker',
               'SIMPLE worker', 'next --worker', 'lost worker', 'A worker waits')


def readme_parts():
    """The README as five lists of lines: the manifest version part, the 2.4.0 part, the 2.2.0 part, the
    2.1.0 part and the rest.

    A part runs from its `## ` heading to the next `## ` heading, so the `###` notes stay in it.
    """
    parts = {'current': [], 'side': [], 'new': [], 'old': [], 'rest': []}
    where = 'rest'
    for line in (PLUGIN / 'README.md').read_text(encoding='utf-8').splitlines():
        if line.startswith('## '):
            where = ('current' if line == CURRENT_HEADING else
                     'side' if line == SIDE_HEADING else
                     'new' if line == NEW_HEADING else
                     'old' if line == '## What Is New in 2.1.0' else 'rest')
        parts[where].append(line)
    return parts


class WhatIsNew(unittest.TestCase):
    def test_the_manifest_version_has_one_part_above_the_older_ones(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(RELEASE_HEADING + '\n'), 1)
        self.assertLess(text.index('\n## Skills\n'), text.index(RELEASE_HEADING))
        self.assertLess(text.index(RELEASE_HEADING), text.index(PATCH_HEADING))
        for word in ('CLI', 'find_cli.py', 'cli-versions.json', 'each story', 'checks of its commit',
                     'ready to merge', 'Agrouter', 'Fixed models', '(#install)',
                     'upgrade-from-2.2.1.md'):
            with self.subTest(word=word):
                self.assertIn(word, whats_new(RELEASE_HEADING))

    def test_the_part_of_2_4_0_names_the_side_work_and_has_no_worker_flag(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(SIDE_HEADING + '\n'), 1)
        self.assertLess(text.index(SIDE_HEADING), text.index(RELEASE_HEADING))
        part = whats_new(SIDE_HEADING)
        for word in ('route-agent', 'conductor claim', 'worker flag', '1.1.0', 'side start', 'SIDE s1 ended'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_the_manifest_version_is_the_first_part_and_has_no_worker_flag(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(CURRENT_HEADING + '\n'), 1)
        self.assertLess(text.index('\n## Skills\n'), text.index(CURRENT_HEADING))
        self.assertLess(text.index(CURRENT_HEADING), text.index(END_HEADING))
        part = whats_new(CURRENT_HEADING)
        for word in ('final report', '"Owner actions"', 'Problems', 'draft state', 'CI job',
                     'no local path', 'stop answer', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_2_13_0_names_the_end_of_each_flow(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(END_HEADING + '\n'), 1)
        self.assertLess(text.index(END_HEADING), text.index(WAIT_HEADING))
        part = whats_new(END_HEADING)
        for word in ('`[limits]`', '`answer_wait`', '`recovery = never`', '`complete`', '`incomplete`',
                     '`Do not merge yet`', 'publish choice', 'the end pass', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_2_12_0_names_the_end_of_each_long_wait(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(WAIT_HEADING + '\n'), 1)
        self.assertLess(text.index(WAIT_HEADING), text.index(RESTART_HEADING))
        part = whats_new(WAIT_HEADING)
        for word in ('`[limits]`', '`usage_wait`', '`login_wait`', '`network_wait`',
                     '`agent_exit_wait`', '`agent_wait`', 'first loss', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_2_11_0_names_the_conductor_restart(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(RESTART_HEADING + '\n'), 1)
        self.assertLess(text.index(RESTART_HEADING), text.index(PUBLISH_HEADING))
        part = whats_new(RESTART_HEADING)
        for word in ('queue a story again', 'starts a conductor', '`AP flow conduct --flow <flow>`',
                     'next try', 'exact blocker', '`story_decision_starts`', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_2_10_0_names_the_publish_retry(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(PUBLISH_HEADING + '\n'), 1)
        self.assertLess(text.index(PUBLISH_HEADING), text.index(LOST_HEADING))
        part = whats_new(PUBLISH_HEADING)
        for word in ('`publish_retries`', '`worktree_retries`', 'server error', 'pushed commits',
                     'closed', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_2_9_0_names_the_lost_decision_record(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(LOST_HEADING + '\n'), 1)
        self.assertLess(text.index(LOST_HEADING), text.index(FIX_HEADING))
        part = whats_new(LOST_HEADING)
        for word in ('`[limits]`', '`record_retries`', '`record_retry_delay`', 'state mirror',
                     'one new decision model', 'question with no timer', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)

    def test_the_part_of_2_8_0_names_the_conflict_and_the_accepted_retry(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(FIX_HEADING + '\n'), 1)
        self.assertLess(text.index(FIX_HEADING), text.index(CI_HEADING))
        part = whats_new(FIX_HEADING)
        for word in ('queue a story', 'conflict is saved', 'leaves a merge open', 'one more attempt',
                     '`fix_retry_delay`', '`[limits]`', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)

    def test_the_part_of_2_7_0_names_the_proof_before_a_merge(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(CI_HEADING + '\n'), 1)
        self.assertLess(text.index(CI_HEADING), text.index(LIMITS_HEADING))
        part = whats_new(CI_HEADING)
        for word in ('`[limits]`', '`ci_wait`', '`runner_retries`', 'proof', 'Nothing merges',
                     'one more time', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)

    def test_the_part_of_2_6_0_names_the_retry_limits(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(LIMITS_HEADING + '\n'), 1)
        self.assertLess(text.index(LIMITS_HEADING), text.index(ACTIVE_HEADING))
        part = whats_new(LIMITS_HEADING)
        for word in ('`[limits]`', 'story_decision_starts', '`AP doctor`', '`AP report`', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)

    def test_the_part_of_2_5_0_names_the_limit_of_active_stories(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(ACTIVE_HEADING + '\n'), 1)
        self.assertLess(text.index(ACTIVE_HEADING), text.index(SIDE_HEADING))
        part = whats_new(ACTIVE_HEADING)
        for word in ('max_active_stories', '[epic]', 'AP config-summary', '1.1.0'):
            with self.subTest(word=word):
                self.assertIn(word, part)
        self.assertNotIn('--worker', part)

    def test_the_part_of_the_manifest_version_says_that_agrouter_is_recommended(self):
        part = whats_new(RELEASE_HEADING)
        self.assertIn('Agrouter is the recommended choice', part)
        self.assertNotIn('optional', part.lower())

    def test_the_patch_part_of_2_2_1_stays_above_the_old_release_part(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(PATCH_HEADING + '\n'), 1)
        self.assertLess(text.index('\n## Skills\n'), text.index(PATCH_HEADING))
        self.assertLess(text.index(PATCH_HEADING), text.index(NEW_HEADING))
        for word in ('`url`', '.agrouter/config', 'AP setup-check', 'router_place'):
            with self.subTest(word=word):
                self.assertIn(word, whats_new(PATCH_HEADING))

    def test_part_comes_after_skills_and_names_commands(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count(NEW_HEADING), 1)
        self.assertLess(text.index('\n## Skills\n'), text.index(NEW_HEADING))
        self.assertTrue(re.findall(r'`AP ([^`]+)`', whats_new()))

    def test_every_named_command_exists_in_the_driver(self):
        parser = cli.build_parser()
        parts = (whats_new(CURRENT_HEADING) + whats_new(RELEASE_HEADING) + whats_new(PATCH_HEADING)
                 + whats_new())
        for span in re.findall(r'`AP ([^`]+)`', parts):
            with self.subTest(command=span):
                self.assertTrue(command_known(parser, span.split()), span)

    def test_every_relative_link_resolves(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        anchors = readme_anchors(text)
        parts = whats_new(RELEASE_HEADING) + whats_new(PATCH_HEADING) + whats_new()
        for target in re.findall(r'\]\(([^)\s]+)\)', parts):
            with self.subTest(link=target):
                if target.startswith('#'):
                    self.assertIn(target[1:], anchors)
                elif not target.startswith('http'):
                    self.assertTrue((PLUGIN / target.split('#')[0]).exists())

    def test_every_anchor_link_of_the_whole_readme_has_a_heading(self):
        """The older parts stay as history, but their links must follow a renamed heading."""
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        anchors = readme_anchors(text)
        links = re.findall(r'\]\(#([^)\s]+)\)', text)
        self.assertTrue(links)
        for anchor in sorted(set(links)):
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, anchors)

    def test_the_part_of_the_older_version_stays_below_it(self):
        text = (PLUGIN / 'README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count('## What Is New in 2.1.0\n'), 1)
        self.assertLess(text.index(NEW_HEADING), text.index('## What Is New in 2.1.0\n'))

    def test_part_names_each_change_of_the_release(self):
        part = whats_new()
        for word in ('design_model', 'epic_runner', 'AP change add', 'AP decide start',
                     'AP flow conduct', 'ralphex --design',
                     'v1.7.0-windows.7', 'story worker'):
            with self.subTest(word=word):
                self.assertIn(word, part)

    def test_part_has_the_upgrade_notes_for_the_flows_of_the_old_version(self):
        part = whats_new()
        self.assertIn('\n### Upgrade Notes\n', part)
        notes = part[part.index('### Upgrade Notes'):]
        self.assertIn(BACKLOG_ADOPT, notes)
        self.assertIn('v1.7.0-windows.7', notes)
        self.assertIn('design_model', notes)

    def test_part_names_the_invocation_of_both_hosts_and_links_the_install_part(self):
        part = whats_new()
        for skill in ('autopilot', 'autopilot-design', 'autopilot-setup'):
            with self.subTest(skill=skill):
                self.assertIn(f'`/autopilot:{skill}`', part)
                self.assertIn(f'`${skill}`', part)
        self.assertIn('(#install)', part)
        self.assertIn('(#skills)', part)

    def test_part_does_not_repeat_the_install_commands(self):
        part = whats_new()
        for command in ('plugin install', 'plugin update', 'marketplace add', 'plugin add'):
            with self.subTest(command=command):
                self.assertNotIn(command, part)

    def test_the_removed_agent_has_only_its_two_names_in_the_part(self):
        part = re.sub(r'story worker agent|autopilot:story-worker|WORKER NEEDED', '', whats_new())
        self.assertIsNone(re.search(r'(?i)\bworker\b', part))


class BodyDescribesTheDriver(unittest.TestCase):
    """The README body has no flow path of a worker subagent (the 2.1.0 part is history)."""

    def test_the_three_parts_hold_the_whole_readme(self):
        parts = readme_parts()
        self.assertTrue(parts['new'] and parts['old'] and parts['rest'])
        self.assertIn('### Upgrade Notes', parts['new'])

    def test_route_reuse_names_the_executor_like_decideroute_reusable(self):
        """`decideroute.reusable` also compares the host, so the README says so."""
        text = (ROOT / 'plugin/README.md').read_text(encoding='utf-8')
        self.assertEqual(text.count('same job, brief and executor'), 2)
        self.assertNotIn('same job and brief', text)

    def test_the_rest_names_no_worker(self):
        for number, line in enumerate(readme_parts()['rest'], 1):
            with self.subTest(line=number, text=line[:60]):
                self.assertIsNone(WORKER_RE.search(line), line)

    def test_the_rest_has_none_of_the_phrases_of_the_worker_path(self):
        rest = '\n'.join(readme_parts()['rest'])
        for phrase in OLD_PHRASES:
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase.lower(), rest.lower())

    def test_the_recover_row_names_the_actions_of_the_chat_only(self):
        row = next(line for line in readme_parts()['rest'] if line.startswith(RECOVER_ROW))
        self.assertNotIn('new-worker', row)
        for action in ('finish-op', 'watch', 'resume', 'continue', 'blocked'):
            self.assertIn(f'`{action}`', row)

    def test_the_driver_commands_name_the_conductor_and_the_new_command_groups(self):
        rows = [line for line in readme_parts()['rest'] if line.startswith('| `')]
        for first in ('| `flow conduct` |', '| `change add`, `change list`, `change show` |',
                      '| `decide start`, `decide wait`, `decide show` |'):
            with self.subTest(row=first):
                self.assertTrue([line for line in rows if line.startswith(first)])
        decide = next(line for line in rows if line.startswith('| `decide start`'))
        self.assertIn('Debug commands', decide)

    def test_the_intro_shows_the_conductor_and_not_a_worker(self):
        intro = '\n'.join(readme_parts()['rest'][:30])
        for word in ('conductor', 'AP flow conduct', 'AP flow next', 'AP change add',
                     'queue questions'):
            with self.subTest(word=word):
                self.assertIn(word, intro)

    def test_the_requirements_row_names_the_runner_version_of_an_epic(self):
        row = next(line for line in readme_parts()['rest']
                   if line.startswith('| `ralphex.windows` or `ralphex` ('))
        self.assertNotIn('windows.6+ recommended', row)
        self.assertIn('an epic needs v1.7.0-windows.7 or newer', row)


REGISTRIES = {
    'claude': ROOT / '.claude-plugin/marketplace.json',
    'codex': ROOT / '.agents/plugins/marketplace.json',
}


def registry_source(host):
    """The plugin folder that the registry of a host gives for autopilot."""
    entries = json.loads(REGISTRIES[host].read_text(encoding='utf-8'))['plugins']
    source = next(e['source'] for e in entries if e['name'] == 'autopilot')
    return ROOT / (source['path'] if isinstance(source, dict) else source)


class InstallSource(unittest.TestCase):
    """What a host copies at install: the registry folder holds the plugin of its host."""

    def test_each_registry_source_holds_the_manifest_of_its_host(self):
        for host in REGISTRIES:
            with self.subTest(host=host):
                self.assertTrue((registry_source(host) / f'.{host}-plugin/plugin.json').is_file())

    def test_registries_point_to_the_plugin_folder(self):
        for host in REGISTRIES:
            with self.subTest(host=host):
                self.assertEqual(registry_source(host).resolve(), PLUGIN.resolve())

    def test_codex_manifest_declares_the_skills_folder(self):
        self.assertEqual(manifest('codex')['skills'], './skills/')


class BacklogAndConfig(unittest.TestCase):
    def test_every_backlog_item_has_a_line_in_the_readme(self):
        folder = ROOT / 'docs/backlog'
        readme = (folder / 'README.md').read_text(encoding='utf-8')
        items = sorted(p.name for p in folder.glob('*.md') if p.name != 'README.md')
        for name in items:
            with self.subTest(item=name):
                self.assertIn(f']({name})', readme)

    def test_the_readme_links_only_files_that_exist(self):
        folder = ROOT / 'docs/backlog'
        readme = (folder / 'README.md').read_text(encoding='utf-8')
        names = re.findall(r'\]\((\d{8}-[^)\s]+\.md)\)', readme)
        for name in names:
            with self.subTest(item=name):
                self.assertTrue((folder / name).is_file())

    def test_the_relative_links_of_the_readme_point_to_files_that_exist(self):
        """Also the links to the completed plans, not only the item files."""
        folder = ROOT / 'docs/backlog'
        readme = (folder / 'README.md').read_text(encoding='utf-8')
        links = [l.split('#')[0] for l in re.findall(r'\]\(([^)\s]+)\)', readme)
                 if not l.startswith(('http', '#', 'mailto:'))]
        for link in links:
            with self.subTest(link=link):
                self.assertTrue((folder / link).exists())

    def test_the_item_of_the_readme_rewrite_is_gone_with_its_line(self):
        """Task 2 of the plan of Story 8 did the work of this item."""
        name = '20261211-autopilot-readme-describes-workers.md'
        self.assertFalse((ROOT / 'docs/backlog' / name).exists())
        self.assertNotIn(name, (ROOT / 'docs/backlog/README.md').read_text(encoding='utf-8'))

    def test_the_five_items_of_the_epic_are_gone_with_their_lines(self):
        """Full file names only: a name part would also match an open item such as
        `20261209-autopilot-agent-error-line-false-update.md`."""
        folder = ROOT / 'docs/backlog'
        readme = (folder / 'README.md').read_text(encoding='utf-8')
        for name in EPIC_BACKLOG_ITEMS:
            with self.subTest(item=name):
                self.assertFalse((folder / name).exists())
                self.assertNotIn(name, readme)

    def test_the_item_of_the_retry_epic_is_gone_with_its_line(self):
        """Story 9 of the retry epic did the last work of this item."""
        name = '20261211-autopilot-requeue-after-the-conductor-ended.md'
        self.assertFalse((ROOT / 'docs/backlog' / name).exists())
        self.assertNotIn(name, (ROOT / 'docs/backlog/README.md').read_text(encoding='utf-8'))

    def test_the_side_work_item_and_the_readme_item_are_gone_with_their_lines(self):
        """Story 6 built the side work and changed the README lines of the CLI version."""
        folder = ROOT / 'docs/backlog'
        readme = (folder / 'README.md').read_text(encoding='utf-8')
        for name in SIDE_WORK_BACKLOG_ITEMS:
            with self.subTest(item=name):
                self.assertFalse((folder / name).exists())
                self.assertNotIn(name, readme)

    def test_the_numbered_list_of_the_readme_counts_from_one_without_a_gap(self):
        """Task 3 removed entry 4 and renumbered the entries below it."""
        readme = (ROOT / 'docs/backlog/README.md').read_text(encoding='utf-8')
        numbers = [int(n) for n in re.findall(r'^(\d+)\. \[', readme, re.MULTILINE)]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))

    def test_the_autopilot_template_has_the_four_sections_that_autopilot_reads(self):
        text = templates.autopilot_template()
        parsed = templates.parse_template(text)
        self.assertEqual([name for name in parsed if name], ['timeouts', 'decision', 'epic', 'limits'])
        self.assertEqual(parsed['epic']['keys']['max_active_stories']['value'],
                         str(timing.MAX_ACTIVE))


if __name__ == '__main__':
    unittest.main()

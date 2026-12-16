"""The items of `docs/backlog/`: each one has valid front matter, a `where:` path that exists, links
that resolve and no path of the old layout. The test never depends on the number of items: later
stories remove items with `git rm`."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cli'))
from autopilot_driver import backlog  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BACKLOG = ROOT / 'docs/backlog'
PIN = '05cea8310581043dd118ad640e8fe4732211f13c'  # the full commit of the source repository that the links name
SOURCE_NAME = 'cc' + '-stuff'
PIN_RE = re.compile(r'https://github\.com/svtlv/' + SOURCE_NAME + r'/blob/([^/)\s]+)/([^)\s#]+)')
LINK_RE = re.compile(r'\]\(([^)\s]+)\)')
# the paths of the layout before the move; `.autopilot/config` is not one of them
OLD_PREFIXES = ('autopilot/skills', 'autopilot/hooks', 'autopilot/scripts',
                'skills/autopilot/scripts', 'scripts/autopilot_driver')
PATH_RE = re.compile(r'^[\w./-]+(?::\d+)?$')
# the item of this epic and the five items that stories 4, 5, 6 and 8 fix: none moves here
NOT_MOVED = (
    '20261213-autopilot-extract-the-cli-to-its-own-repository.md',
    '20261211-autopilot-remove-the-worker-path-code.md',
    '20261207-autopilot-older-tests-read-user-configs.md',
    '20261206-autopilot-lock-stale-hook-names.md',
    '20261210-autopilot-recover-lost-conductor.md',
    '20261207-autopilot-session-start-hook.md',
)


def item_files(folder):
    """The item files of a backlog folder (every `.md` file except the index)."""
    return sorted(p for p in Path(folder).glob('*.md') if p.name != backlog.README)


def broken_links(folder):
    """(file, target) of each relative link of a `.md` file of the folder that does not resolve.

    The `#fragment` is removed first. A link with a scheme and a link to a heading are not checked.
    """
    found = []
    for path in sorted(Path(folder).glob('*.md')):
        for target in LINK_RE.findall(path.read_text(encoding='utf-8')):
            if re.match(r'^([a-z][a-z0-9+.-]*:|#)', target):
                continue
            if not (path.parent / target.split('#', 1)[0]).exists():
                found.append((path.name, target))
    return found


def old_paths(folder):
    """(file, line number, prefix) of each line of a `.md` file with a path of the old layout."""
    found = []
    for path in sorted(Path(folder).glob('*.md')):
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            found += [(path.name, number, prefix) for prefix in OLD_PREFIXES if prefix in line]
    return found


def front_matter_errors(folder):
    """One text for each item of the folder with a missing or invalid field of its front matter."""
    errors = []
    keys = {}
    for path in item_files(folder):
        item = backlog.parse_item(path)
        if item.get('worth') not in backlog.WORTH:
            errors.append(f"{path.name}: worth {item.get('worth')!r}")
        if item.get('priority') not in backlog.PRIORITIES:
            errors.append(f"{path.name}: priority {item.get('priority')!r}")
        if not item.get('title'):
            errors.append(f'{path.name}: no title')
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(item.get('added', ''))):
            errors.append(f"{path.name}: added {item.get('added')!r}")
        key = item.get('finding_key')
        if not key:
            errors.append(f'{path.name}: no finding_key')
        elif key in keys:
            errors.append(f'{path.name}: finding_key of {keys[key]}')
        else:
            keys[key] = path.name
    return errors


def missing_where(folder, root):
    """(file, path) of each `where:` of an item that names a file or folder missing under root.

    A `where:` that starts with `https://` or that is prose (several paths, a note) is skipped.
    """
    found = []
    for path in item_files(folder):
        where = backlog.parse_item(path).get('where', '')
        if where and PATH_RE.match(where) and not (Path(root) / where.split(':')[0]).exists():
            found.append((path.name, where))
    return found


def pinned_links(folder):
    """(file, commit, path) of each link of a `.md` file that names a file of the source repository."""
    found = []
    for path in sorted(Path(folder).glob('*.md')):
        for commit, target in PIN_RE.findall(path.read_text(encoding='utf-8')):
            found.append((path.name, commit, target))
    return found


def readme_sections(folder):
    """{heading: [file names linked by a list line]}, the list of the numbers of the numbered lines and
    {file name: priority of its line}.

    A line is `N. [title](file) (P#)` or the bullet `- [title](file) (P#)` that `AP backlog add` writes.
    """
    sections, numbers, priorities, heading = {}, [], {}, None
    for line in (Path(folder) / backlog.README).read_text(encoding='utf-8').splitlines():
        if line.startswith('## '):
            heading = line
            sections[heading] = []
        m = re.match(r'^(?:(\d+)\.|-) \[.+?\]\((\d{8}-[^)\s]+\.md)\) \((P\d)\)', line)
        if m and heading:
            if m.group(1):
                numbers.append(int(m.group(1)))
            sections[heading].append(m.group(2))
            priorities[m.group(2)] = m.group(3)
    return sections, numbers, priorities


def index_errors(folder):
    """One text for each item without exactly one README line in the section of its worth, and
    for each README heading of the driver that is missing or out of place."""
    sections, numbers, priorities = readme_sections(folder)
    errors = []
    if list(sections)[:3] != list(backlog.BACKLOG_HEADINGS.values()):
        errors.append('the three headings of the driver are missing or out of order')
    if numbers != list(range(1, len(numbers) + 1)):
        errors.append('the numbers do not count from 1 with no gap')
    for path in item_files(folder):
        item = backlog.parse_item(path)
        worth = item.get('worth')
        if priorities.get(path.name) != item.get('priority'):
            errors.append(f"{path.name}: README priority {priorities.get(path.name)}, "
                          f"item priority {item.get('priority')}")
        lines = {h: s.count(path.name) for h, s in sections.items() if path.name in s}
        want = backlog.BACKLOG_HEADINGS.get(worth)
        if lines != {want: 1}:
            errors.append(f'{path.name}: lines {lines}, want one under {want}')
    return errors


class RealBacklog(unittest.TestCase):
    def test_each_item_has_valid_front_matter(self):
        self.assertEqual(front_matter_errors(BACKLOG), [])

    def test_each_where_path_exists(self):
        self.assertEqual(missing_where(BACKLOG, ROOT), [])

    def test_each_relative_link_resolves(self):
        self.assertEqual(broken_links(BACKLOG), [])

    def test_no_path_of_the_old_layout_remains(self):
        self.assertEqual(old_paths(BACKLOG), [])

    def test_the_driver_reads_each_item(self):
        files = {p.name for p in item_files(BACKLOG)}
        self.assertEqual({Path(i['file']).name for i in backlog.repo_items(ROOT)}, files)

    def test_the_items_that_stay_or_that_a_later_story_fixes_are_not_here(self):
        for name in NOT_MOVED:
            with self.subTest(item=name):
                self.assertFalse((BACKLOG / name).exists())

    def test_the_index_lists_each_item_once_in_the_section_of_its_worth(self):
        self.assertEqual(index_errors(BACKLOG), [])

    def test_each_link_to_the_source_repository_holds_the_pinned_commit(self):
        for name, commit, target in pinned_links(BACKLOG):
            with self.subTest(item=name, path=target):
                self.assertEqual(commit, PIN)

    def test_each_pinned_path_exists_at_the_pinned_commit(self):
        """Needs a clone of the source repository: BACKLOG_SOURCE_REPO names its folder (CI has none)."""
        source = os.environ.get('BACKLOG_SOURCE_REPO')
        if not source:
            self.skipTest('BACKLOG_SOURCE_REPO is not set')

        def cat_file(*args):
            return subprocess.run(['git', '-C', source, 'cat-file', *args],
                                  capture_output=True, text=True)

        if cat_file('-e', PIN + '^{commit}').returncode != 0:
            self.skipTest(f'the commit {PIN} is not in {source}')
        links = pinned_links(BACKLOG)
        self.assertTrue(links)
        for name, commit, target in links:
            with self.subTest(item=name, path=target):
                self.assertEqual(cat_file('-e', f'{commit}:{target}').returncode, 0)


class QuotaItem(unittest.TestCase):
    """The quota item keeps the Autopilot work open and points to the Agrouter side."""
    NAME = '20261206-agrouter-prompt-free-quota-command.md'
    AGROUTER = 'https://github.com/svtlv/agrouter/'

    def setUp(self):
        if not (BACKLOG / self.NAME).exists():
            self.skipTest('a later story removed the item')  # the Agrouter command shipped
        self.text = (BACKLOG / self.NAME).read_text(encoding='utf-8')

    def test_it_links_both_agrouter_urls(self):
        self.assertIn(self.AGROUTER + 'tree/master/docs/backlog)', self.text)
        self.assertIn(self.AGROUTER + 'blob/master/docs/backlog/'
                      'claude-usage-probe-not-reported-on-some-plans.md', self.text)

    def test_it_names_the_new_step_and_its_document(self):
        self.assertEqual(backlog.parse_item(BACKLOG / self.NAME)['where'], 'cli/autopilot_driver/quota.py')
        self.assertIn('plugin/skills/autopilot/references/limits.md', self.text)

    def test_the_dependency_section_has_no_open_checkbox(self):
        head = '## Dependency (svtlv/agrouter)'
        self.assertIn(head, self.text)
        section = self.text.split(head, 1)[1].split('\n## ', 1)[0]
        self.assertNotIn('- [ ]', section)
        self.assertIn('- `agrouter quota', section)


class GoRewriteItem(unittest.TestCase):
    """The Go rewrite item exists, is set and names the changes that the rewrite causes."""
    NAME = '20261216-autopilot-rewrite-in-go.md'

    def setUp(self):
        if not (BACKLOG / self.NAME).exists():
            self.skipTest('a later story removed the item')

    def test_it_has_worth_and_priority_and_no_where(self):
        item = backlog.parse_item(BACKLOG / self.NAME)
        self.assertEqual((item['worth'], item['priority']), ('later', 'P3'))
        self.assertFalse(item.get('where'))

    def test_it_names_the_release_and_install_changes(self):
        text = (BACKLOG / self.NAME).read_text(encoding='utf-8')
        for name in ('GoReleaser', 'checksums.txt', 'install.sh', 'install-windows.ps1'):
            self.assertIn(name, text)


class Helpers(unittest.TestCase):
    """The checks find a fault in a folder of their own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def write(self, name, text):
        (self.folder / name).write_text(text, encoding='utf-8')

    @staticmethod
    def item(title='Title', key='a-key', worth='later', priority='P3', extra='', body=''):
        return (f'---\nworth: {worth}\nadded: 2026-12-16\n{extra}finding_key: {key}\n'
                f'priority: {priority}\n---\n# {title}\n{body}')

    def test_a_valid_item_has_no_front_matter_error(self):
        self.write('20261216-a.md', self.item())
        self.assertEqual(front_matter_errors(self.folder), [])

    def test_a_missing_finding_key_is_found(self):
        self.write('20261216-a.md', '---\nworth: later\nadded: 2026-12-16\npriority: P3\n---\n# Title\n')
        self.assertEqual(front_matter_errors(self.folder), ['20261216-a.md: no finding_key'])

    def test_a_wrong_worth_priority_and_a_repeated_key_are_found(self):
        self.write('20261216-a.md', self.item(worth='maybe', priority='P9'))
        self.write('20261216-b.md', self.item(key='b-key'))
        self.write('20261216-c.md', self.item())
        errors = front_matter_errors(self.folder)
        self.assertIn("20261216-a.md: worth 'maybe'", errors)
        self.assertIn("20261216-a.md: priority 'P9'", errors)
        self.assertIn('20261216-c.md: finding_key of 20261216-a.md', errors)
        self.assertEqual(len(errors), 3)

    def test_a_broken_link_is_found_and_the_other_links_are_not(self):
        self.write('20261216-a.md', self.item(body='[ok](20261216-b.md#head) [web](https://x.test/a) '
                                                   '[up](#top) [bad](20261216-gone.md#x)\n'))
        self.write('20261216-b.md', self.item(key='b-key'))
        self.assertEqual(broken_links(self.folder), [('20261216-a.md', '20261216-gone.md#x')])

    def test_an_old_path_is_found_but_not_the_repository_config(self):
        self.write('20261216-a.md', self.item(body='Reads `.autopilot/config` and '
                                                   '`~/.config/autopilot/config`.\n'))
        self.write('20261216-b.md', self.item(key='b-key', body='See `autopilot/skills/autopilot/x.py`.\n'))
        self.assertEqual(old_paths(self.folder), [('20261216-b.md', 8, 'autopilot/skills')])

    def test_a_missing_where_path_is_found_and_prose_or_a_url_is_skipped(self):
        (self.folder / 'here.py').write_text('', encoding='utf-8')
        self.write('20261216-a.md', self.item(key='a', extra='where: here.py:3\n'))
        self.write('20261216-b.md', self.item(key='b', extra='where: gone.py:3\n'))
        self.write('20261216-c.md', self.item(key='c', extra='where: here.py, a note\n'))
        self.write('20261216-d.md', self.item(key='d', extra='where: https://x.test/gone.py#L3\n'))
        self.assertEqual(missing_where(self.folder, self.folder), [('20261216-b.md', 'gone.py:3')])

    def test_the_index_check_finds_a_wrong_section_a_missing_line_and_a_gap(self):
        self.write('20261216-a.md', self.item(worth='yes'))
        self.write('20261216-b.md', self.item(key='b-key', worth='later'))
        self.write('20261216-c.md', self.item(key='c-key', worth='later'))
        heads = backlog.BACKLOG_HEADINGS
        self.write(backlog.README, '# Backlog navigation\n\n' + heads['yes'] + '\n\n'
                   '1. [A](20261216-a.md) (P3).\n2. [B](20261216-b.md) (P3).\n\n'
                   + heads['later'] + '\n\n4. [C](20261216-c.md) (P3).\n\n' + heads['no'] + '\n')
        errors = index_errors(self.folder)
        self.assertEqual(len(errors), 2)
        self.assertIn('the numbers do not count from 1 with no gap', errors)
        self.assertTrue(errors[1].startswith('20261216-b.md:'))
        self.write(backlog.README, '# Backlog navigation\n')
        self.assertEqual(len(index_errors(self.folder)), 7)  # the headings, and a line and a priority error for each of 3 items

    def test_the_index_check_accepts_the_bullet_line_of_backlog_add(self):
        self.write('20261216-a.md', self.item())
        self.write('20261216-b.md', self.item(key='b-key'))
        raw = backlog.readme_text(backlog.readme_template(), 'later', 'A', '20261216-a.md', 'P3')
        self.write(backlog.README, backlog.readme_text(raw, 'later', 'B', '20261216-b.md', 'P3'))
        self.assertEqual(index_errors(self.folder), [])

    def test_a_branch_link_is_a_pinned_link_too(self):
        url = f'https://github.com/svtlv/{SOURCE_NAME}/blob/master/docs/plans/x.md'
        self.write('20261216-a.md', self.item(body=f'[plan]({url})\n'))
        self.assertEqual(pinned_links(self.folder), [('20261216-a.md', 'master', 'docs/plans/x.md')])

    def test_a_pinned_link_gives_its_commit_and_path(self):
        url = f'https://github.com/svtlv/{SOURCE_NAME}/blob/{PIN}abc/docs/plans/x.md'
        self.write('20261216-a.md', self.item(body=f'[plan]({url}) and [other](https://x.test/y)\n'))
        self.assertEqual(pinned_links(self.folder), [('20261216-a.md', PIN + 'abc', 'docs/plans/x.md')])


if __name__ == '__main__':
    unittest.main()

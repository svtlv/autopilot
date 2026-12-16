"""The permissions and the shape of the workflow files.

The standard library has no YAML parser, so `parse` reads a workflow as text by its indentation.
It handles only the forms that these workflows use: block maps, `[a, b]` lists and `- a` lists.
"""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the fences of every autopilot test: set first)

ROOT = Path(__file__).resolve().parent.parent
RELEASE = ROOT / '.github/workflows/release.yml'
TESTS = ROOT / '.github/workflows/tests.yml'

TAG_CONDITION = "startsWith(github.ref, 'refs/tags/v')"
PUSH_CONDITION = "github.event_name == 'push'"
WRITER = 'publish'
WRITER_PERMISSIONS = {'contents': 'write', 'pull-requests': 'write'}
WRITER_NEEDS = {'check', 'test', 'build', 'smoke', 'homebrew'}


def strip_comment(line):
    """The line without a `# ...` comment that is outside quotes."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in '\'"':
            quote = char
        elif char == '#' and (index == 0 or line[index - 1] in ' \t'):
            return line[:index].rstrip()
    return line.rstrip()


def indent_of(line):
    return len(line) - len(line.lstrip(' '))


def blocks(lines, indent):
    """Split `lines` into {key: (value, child lines)} for the keys at `indent`."""
    found, current = {}, None
    for line in lines:
        if not line.strip():
            continue
        if indent_of(line) == indent and ':' in line:
            key, _, value = line.strip().partition(':')
            current = key.strip().strip('\'"')
            found[current] = (value.strip(), [])
        elif current is not None and indent_of(line) > indent:
            found[current][1].append(line)
    return found


def as_map(entry):
    """A permissions entry as a dict, or the plain word (`write-all`) when it is no map."""
    if entry is None:
        return None
    value, children = entry
    if value:
        return value
    return {key: item[0] for key, item in blocks(children, indent_of(children[0])).items()} \
        if children else {}


def as_list(entry):
    if entry is None:
        return []
    value, children = entry
    if value.startswith('['):
        return [item.strip() for item in value.strip('[]').split(',') if item.strip()]
    if value:
        return [value]
    return [line.strip()[1:].strip().strip('\'"') for line in children
            if line.strip().startswith('-')]


def parse(text):
    """The top-level keys, the triggers and the jobs of a workflow text."""
    lines = [strip_comment(line) for line in text.splitlines()]
    top = blocks(lines, 0)
    triggers = blocks(top['on'][1], 2) if 'on' in top else {}
    jobs = {}
    for name, (_, children) in blocks(top.get('jobs', ('', []))[1], 2).items():
        fields = blocks(children, 4)
        jobs[name] = {
            'permissions': as_map(fields.get('permissions')),
            'if': fields.get('if', ('', []))[0],
            'needs': as_list(fields.get('needs')),
            'runs-on': fields.get('runs-on', ('', []))[0],
            'text': '\n'.join(children),
        }
    return {
        'permissions': as_map(top.get('permissions')),
        'triggers': triggers,
        'jobs': jobs,
        'text': '\n'.join(lines),
    }


def has_write(permissions):
    if isinstance(permissions, dict):
        return any('write' in value for value in permissions.values())
    return permissions is not None and 'write' in permissions


def problems(text, writers):
    """What breaks the permission rules. `writers` maps the one allowed job to its needs."""
    workflow = parse(text)
    found = []
    if workflow['permissions'] != {'contents': 'read'}:
        found.append(f"the permissions of the workflow are {workflow['permissions']}")
    if 'pull_request_target' in workflow['text']:
        found.append('pull_request_target')
    for name, job in workflow['jobs'].items():
        if not has_write(job['permissions']):
            continue
        if name not in writers:
            found.append(f'{name} has write permission')
            continue
        if job['permissions'] != WRITER_PERMISSIONS:
            found.append(f"{name} has the permissions {job['permissions']}")
        if [part.strip() for part in job['if'].split('&&')] != [PUSH_CONDITION, TAG_CONDITION]:
            found.append(f'{name} does not need a pushed tag')
        missing = writers[name] - set(job['needs'])
        if missing:
            found.append(f'{name} does not need {sorted(missing)}')
    return found


def good_text():
    return (
        'on:\n  push:\n    tags:\n      - v*\n  pull_request:\n'
        'permissions:\n  contents: read\n'
        'jobs:\n'
        '  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo\n'
        '  publish:\n    needs: [build]\n'
        "    if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')\n"
        '    permissions:\n      contents: write\n      pull-requests: write\n'
        '    steps:\n      - run: echo\n')


class ParserAndRules(unittest.TestCase):
    """The checks fail on a bad text, so a regression of the workflow cannot pass."""
    WRITERS = {'publish': {'build'}}

    def test_the_good_text_passes(self):
        self.assertEqual(problems(good_text(), self.WRITERS), [])

    def test_write_at_workflow_level_fails(self):
        text = good_text().replace('permissions:\n  contents: read',
                                   'permissions:\n  contents: write', 1)
        self.assertTrue(problems(text, self.WRITERS))

    def test_write_all_fails(self):
        text = good_text().replace('permissions:\n  contents: read', 'permissions: write-all', 1)
        self.assertTrue(problems(text, self.WRITERS))
        job = good_text().replace('    permissions:\n      contents: write\n'
                                  '      pull-requests: write\n', '    permissions: write-all\n')
        self.assertTrue(problems(job, self.WRITERS))

    def test_a_write_job_without_a_tag_condition_fails(self):
        text = good_text().replace(" && startsWith(github.ref, 'refs/tags/v')", '')
        self.assertIn('publish does not need a pushed tag', problems(text, self.WRITERS))
        no_if = text.replace("    if: github.event_name == 'push'\n", '')
        self.assertIn('publish does not need a pushed tag', problems(no_if, self.WRITERS))

    def test_an_or_condition_of_a_write_job_fails(self):
        text = good_text().replace(' && startsWith', ' || startsWith')
        self.assertIn('publish does not need a pushed tag', problems(text, self.WRITERS))

    def test_a_write_job_that_misses_a_needed_job_fails(self):
        self.assertEqual(problems(good_text(), {'publish': {'build', 'smoke'}}),
                         ["publish does not need ['smoke']"])

    def test_a_second_write_job_fails(self):
        text = good_text() + ('  extra:\n    permissions:\n      contents: write\n'
                              '    steps:\n      - run: echo\n')
        self.assertEqual(problems(text, self.WRITERS), ['extra has write permission'])

    def test_a_write_job_with_more_permissions_fails(self):
        text = good_text().replace('      pull-requests: write\n',
                                   '      pull-requests: write\n      id-token: write\n')
        self.assertTrue(problems(text, self.WRITERS))

    def test_pull_request_target_fails(self):
        text = good_text().replace('  pull_request:\n', '  pull_request_target:\n')
        self.assertIn('pull_request_target', problems(text, self.WRITERS))

    def test_a_comment_is_not_read(self):
        text = good_text().replace('jobs:\n', '# permissions: write-all\njobs:\n  # contents: write\n')
        self.assertEqual(problems(text, self.WRITERS), [])

    def test_the_parser_reads_the_lists_and_the_jobs(self):
        workflow = parse(good_text().replace('needs: [build]', 'needs:\n      - build'))
        self.assertEqual(workflow['jobs']['publish']['needs'], ['build'])
        self.assertEqual(set(workflow['jobs']), {'build', 'publish'})
        self.assertEqual(set(workflow['triggers']), {'push', 'pull_request'})


class RealWorkflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release_text = RELEASE.read_text(encoding='utf-8')
        cls.release = parse(cls.release_text)
        cls.tests_text = TESTS.read_text(encoding='utf-8')

    def test_the_release_workflow_follows_the_permission_rules(self):
        self.assertEqual(problems(self.release_text, {WRITER: WRITER_NEEDS}), [])

    def test_the_tests_workflow_has_no_write_permission(self):
        self.assertEqual(problems(self.tests_text, {}), [])

    def test_only_the_publish_job_writes(self):
        writers = [name for name, job in self.release['jobs'].items()
                   if has_write(job['permissions'])]
        self.assertEqual(writers, [WRITER])
        job = self.release['jobs'][WRITER]
        self.assertEqual(job['permissions'], WRITER_PERMISSIONS)
        self.assertEqual(set(job['needs']), WRITER_NEEDS)
        self.assertIn(PUSH_CONDITION, job['if'])
        self.assertIn(TAG_CONDITION, job['if'])

    def test_the_jobs_are_the_six_of_the_design(self):
        self.assertEqual(set(self.release['jobs']),
                         {'check', 'test', 'build', 'smoke', 'homebrew', 'publish'})

    def test_the_triggers(self):
        triggers = self.release['triggers']
        self.assertEqual(set(triggers), {'push', 'pull_request', 'workflow_dispatch'})
        self.assertIn("'v*'", '\n'.join(triggers['push'][1]))
        self.assertIn('tags:', '\n'.join(triggers['push'][1]))
        self.assertIn("'cli/**'", '\n'.join(triggers['pull_request'][1]))

    def test_the_tag_jobs_run_only_on_a_tag(self):
        jobs = self.release['jobs']
        self.assertIn(TAG_CONDITION, jobs['test']['if'])
        check = jobs['check']['text']
        self.assertIn('git merge-base --is-ancestor "$GITHUB_SHA" origin/master', check)
        self.assertIn('git fetch origin master', check)
        self.assertIn('fetch-depth: 0', check)
        self.assertIn('build_release.py check-tag', check)
        self.assertEqual(check.count('if: ' + TAG_CONDITION), 2)
        self.assertIn('run_tests.py --all --retries 2', jobs['test']['text'])

    def test_the_read_jobs_keep_no_credentials(self):
        for name, job in self.release['jobs'].items():
            if name == WRITER:
                continue
            with self.subTest(job=name):
                self.assertEqual(job['text'].count('uses: actions/checkout@'),
                                 job['text'].count('persist-credentials: false'))
                self.assertIn('uses: actions/checkout@', job['text'])

    def test_the_smoke_matrix_has_the_three_systems(self):
        job = self.release['jobs']['smoke']
        found = re.search(r'^\s+os: \[([^\]]*)\]$', job['text'], re.M)
        self.assertIsNotNone(found, 'no os matrix')
        self.assertEqual({name.strip() for name in found.group(1).split(',')},
                         {'ubuntu-latest', 'windows-latest', 'macos-latest'})
        self.assertEqual(job['runs-on'], '${{ matrix.os }}')
        self.assertIn('build_release.py smoke dist', job['text'])
        self.assertIn('name: dist', job['text'])

    def test_the_homebrew_job_runs_on_macos(self):
        job = self.release['jobs']['homebrew']
        self.assertTrue(job['runs-on'].startswith('macos-'))
        self.assertIn("AUTOPILOT_HOMEBREW_TEST: '1'", job['text'])
        self.assertIn('python -m unittest tests.test_release_homebrew', job['text'])

    def test_the_publish_job_makes_the_release_and_the_cask_pull_request(self):
        text = self.release['jobs'][WRITER]['text']
        self.assertIn('fetch-depth: 0', text)
        self.assertNotIn('persist-credentials', text)  # the push of the cask branch needs it
        self.assertIn('uses: actions/download-artifact@', text)
        self.assertIn('github-actions[bot]', text)
        self.assertIn('41898282+github-actions[bot]@users.noreply.github.com', text)
        self.assertIn('gh auth setup-git', text)
        self.assertIn('gh release create', text)
        self.assertIn('--generate-notes', text)
        self.assertIn('--notes-file', text)
        self.assertIn('docs/releases/$TAG.md', text)
        self.assertIn('--prerelease', text)
        self.assertIn('homebrew-$version', text)
        self.assertIn('gh pr create --base master', text)
        self.assertIn("if: ${{ !contains(github.ref_name, '-') }}", text)  # no cask for a pre-release
        self.assertLess(text.index('gh release create'), text.index('gh pr create'))

    def test_the_publish_job_checks_the_tag_and_can_resume(self):
        text = self.release['jobs'][WRITER]['text']
        # the tag must still point to the tested commit before anything is published
        self.assertIn('git ls-remote origin', text)
        self.assertIn('GITHUB_SHA', text)
        self.assertLess(text.index('git ls-remote origin'), text.index('gh release create'))
        # a retry after a failed cask pull request skips the release that exists
        self.assertIn('gh release view "$TAG"', text)
        self.assertIn('gh pr list --head "$branch"', text)
        # a draft of a failed upload is no release: it is deleted, and the release is made again
        self.assertIn('--json isDraft', text)
        self.assertIn('draft=$(gh release view "$TAG" --json isDraft', text)  # a failed lookup stops
        self.assertIn('$2 == ref "^{}"', text)  # the tag check matches the full ref name
        # the cask branch check matches the full ref name, not the tail of `try/homebrew-1.0.0`
        self.assertIn('--heads origin "refs/heads/$branch"', text)
        self.assertIn("$2 == ref { found = 1 }", text)
        # a retry that skips the release checks that the published files equal this build
        self.assertIn('gh release download "$TAG"', text)
        self.assertIn('cmp -s "$file"', text)
        self.assertLess(text.index('gh release download "$TAG"'), text.index('skip the creation'))
        self.assertIn('gh release delete "$TAG"', text)
        # only a draft that the workflow made is deleted: the draft of a maintainer stops the job
        self.assertIn('--json author', text)
        self.assertLess(text.index('--json author'), text.index('gh release delete "$TAG"'))
        self.assertIn('"$author" != "github-actions[bot]"', text)
        # a closed pull request that is not merged stops the job; the reused branch holds the cask
        self.assertIn('--json state,isCrossRepository', text)
        self.assertIn("grep -qE '^(OPEN|MERGED)$'", text)
        self.assertIn('closed and not merged', text)
        # no rename detection: a file moved to the cask path shows its old path too
        self.assertIn('git diff --name-only --no-renames "origin/master...origin/$branch"', text)
        # a closed pull request stops the job only while its branch exists (GitHub keeps the closed pull request)
        self.assertLess(text.index('branch_exists=true'), text.index('closed and not merged'))
        self.assertIn('[ "$branch_exists" = true ]', text)
        self.assertIn('cmp -s - dist/Casks/autopilot.rb', text)
        # only a pull request of this repository into master stops the cask pull request
        self.assertIn('--base master', text)
        self.assertIn('isCrossRepository == false', text)

    def test_the_text_uses_the_version_file_and_utf8(self):
        self.assertIn('python-version-file: .python-version', self.release_text)
        self.assertNotRegex(self.release_text, r'python-version:\s')
        self.assertIn("PYTHONUTF8: '1'", self.release_text)

    def test_the_concurrency_never_cancels_a_tag(self):
        self.assertIn('group: release-${{ github.ref }}', self.release_text)
        self.assertIn("cancel-in-progress: ${{ !startsWith(github.ref, 'refs/tags/') }}",
                      self.release_text)

    def test_a_value_of_the_run_is_not_inserted_into_a_script(self):
        # An expression stands only on a line of a key (`TAG: ${{ ... }}`, `if: ...`), never on
        # the `run:` line or on a line of a script block: a tag name goes through `env`.
        key = re.compile(r'(- )?[A-Za-z_-]+:\s')
        for number, line in enumerate(self.release_text.splitlines(), 1):
            if '${{' in line:
                text = line.strip()
                with self.subTest(line=number):
                    self.assertRegex(text, key)
                    self.assertFalse(text.startswith('run:'), text)


if __name__ == '__main__':
    unittest.main()

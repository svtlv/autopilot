"""The versions of the release and the frontmatter of the skills (Story 14).

Two checks that no other test has:
- The plugin version (2.4.0) is the same in both manifests, in the `metadata` of the five skills and
  in the table of `README.md`. The CLI version (1.1.0) is in its range and its tag passes.
  `scripts/validate_plugins.py` already checks that the two manifests agree and that no marketplace
  entry pins a version, so this file does not repeat that.
- The frontmatter of each `SKILL.md` is strict YAML. A plain value has no colon and a space, and no
  space and a hash: a strict parser refuses it. The test reads the frontmatter with the standard
  library only (no YAML package), and it keeps the trigger phrases of each description.

Every file is read. No test here writes a file, a state folder or anything below the real home.
"""
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the fences of every autopilot test: set first)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'cli'))
import build_release  # noqa: E402
import validate_plugins  # noqa: E402
from autopilot_driver import watchdogjob  # noqa: E402

PLUGIN = ROOT / 'plugin'
PLUGIN_VERSION = '2.4.0'
CLI_VERSION = '1.1.0'
CLI_TAG = 'v1.1.0'
MANIFESTS = (PLUGIN / '.claude-plugin/plugin.json', PLUGIN / '.codex-plugin/plugin.json')
SKILLS = tuple(sorted(PLUGIN.glob('skills/*/SKILL.md')))
SKILL_NAMES = ('autopilot', 'autopilot-design', 'autopilot-plan', 'autopilot-run', 'autopilot-setup')
# The marks that open a value that is not plain: a quote, a block scalar and a flow collection.
NOT_PLAIN = ('"', "'", '|', '>', '[', '{')

# The quoted trigger phrases of each description, as the skills had them before the quotes of the
# frontmatter changed. The decoded description must keep every one of them, in this order.
TRIGGERS = {
    'autopilot': (
        '/autopilot', '$autopilot', 'autopilot this', 'plan and implement this autonomously',
        'do the full autopilot run', 'take this from idea to code',
        'plan it, explain it, then build it', 'run the whole plan-and-execute flow',
        "build this while I'm away", 'autopilot: wake flow'),
    'autopilot-design': (
        '/autopilot-design', '$autopilot-design', 'design this', 'write an epic', 'plan an epic',
        'write a design document for autopilot', 'split this into stories',
        'design it before planning', 'convert this svtlv design into an epic'),
    'autopilot-plan': (
        '/autopilot-plan', '$autopilot-plan', 'plan this with autopilot',
        'create an autopilot plan', 'make an implementation plan for autonomous execution',
        'start planning only', 'draft a plan for the runner',
        "plan it but don't implement yet", 'turn this design doc into a plan',
        'redesign this plan for autopilot'),
    'autopilot-run': (
        '/autopilot-run', '$autopilot-run', 'run this plan with autopilot', 'execute the plan',
        'implement docs/plans/x.md autonomously', 'start the autopilot run',
        'resume the autopilot run', 'watch the run', 'pause after this task',
        'autopilot: reattach to run', 'reattach to flow ... run watch-status'),
    'autopilot-setup': (
        '/autopilot-setup', '$autopilot-setup', 'set up autopilot', 'install the plan runner',
        'install or upgrade ralphex.windows', 'install agrouter',
        'configure model routing for this repo', 'set the classifier API key',
        'choose models and effort for autopilot', 'configure autopilot for this repository',
        'reconfigure autopilot', 'change the models for this repo',
        'switch this repo to the Codex executor', 'update the routing docs',
        'set up autopilot notifications', 'check the autopilot setup',
        'ask me about the new settings'),
}


def frontmatter_lines(text):
    """The lines between the first two `---` lines of a skill file."""
    lines = text.split('\n')
    if lines[0] != '---' or '---' not in lines[1:]:
        raise ValueError('the file has no frontmatter')
    return lines[1:lines.index('---', 1)]


def fields(lines):
    """(indent, key, raw value) of each key line of the frontmatter.

    A line with no key is the next line of a plain value: it comes back with the key None. The lines
    of a block scalar (`|` or `>`) are free text, so they are skipped.
    """
    found = []
    block_indent = None
    for line in lines:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(' '))
        if block_indent is not None:
            if indent > block_indent:
                continue
            block_indent = None
        match = re.match(r'([A-Za-z_][\w-]*):(?: (.*))?$', line.strip())
        if match is None:
            found.append((indent, None, line.strip()))
            continue
        raw = (match.group(2) or '').strip()
        found.append((indent, match.group(1), raw))
        if raw[:1] in ('|', '>'):
            block_indent = indent
    return found


def plain_problem(raw):
    """Why a strict YAML parser refuses this plain value, or None. A value that is not plain passes."""
    if not raw or raw.startswith(NOT_PLAIN):
        return None
    if ': ' in raw:
        return 'a plain value holds a colon and a space'
    if ' #' in raw:
        return 'a plain value holds a space and a hash'
    if raw.endswith(':'):
        return 'a plain value ends with a colon'
    return None


def problems(text):
    """The strict YAML problems of the frontmatter of one skill file, as (key, reason) pairs."""
    found = []
    for _, key, raw in fields(frontmatter_lines(text)):
        reason = plain_problem(raw)
        if reason:
            found.append((key, reason))
    return found


def scalar(raw):
    """The text of a plain, a single-quoted or a double-quoted value."""
    if raw.startswith("'"):
        inner = raw[1:-1] if raw.endswith("'") and len(raw) > 1 else None
        if inner is None or "'" in inner.replace("''", ''):
            raise ValueError(f'the single quotes of {raw[:30]!r} do not close')
        return inner.replace("''", "'")
    if raw.startswith('"'):
        inner = raw[1:-1] if raw.endswith('"') and len(raw) > 1 else None
        if inner is None or re.search(r'(?<!\\)(?:\\\\)*"', inner):
            raise ValueError(f'the double quotes of {raw[:30]!r} do not close')
        return inner.replace('\\"', '"').replace('\\\\', '\\')
    return raw


def read_skill(path):
    """The fields of one skill file: a dict with the key `description`, `name` and `version`."""
    values = {}
    parent = None
    for indent, key, raw in fields(frontmatter_lines(path.read_text(encoding='utf-8'))):
        if key is None:
            continue
        if indent == 0:
            parent = key if not raw else None
            values[key] = scalar(raw) if raw else None
        elif parent == 'metadata':
            values['metadata.' + key] = scalar(raw)
    return values


def quoted_phrases(description):
    return tuple(re.findall(r'"([^"]+)"', description))


class SkillFrontmatter(unittest.TestCase):
    def test_the_five_skills_are_found(self):
        self.assertEqual(tuple(path.parent.name for path in SKILLS), SKILL_NAMES)

    def test_each_plain_value_is_strict_yaml(self):
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                self.assertEqual(problems(path.read_text(encoding='utf-8')), [])

    def test_the_check_fails_on_a_colon_and_a_space(self):
        sample = '---\nname: x\ndescription: Say hello: and go\n---\n# X\n'
        self.assertEqual(problems(sample),
                         [('description', 'a plain value holds a colon and a space')])

    def test_the_check_fails_on_a_space_and_a_hash(self):
        sample = '---\nname: x\ndescription: Say hello #1\n---\n# X\n'
        self.assertEqual(problems(sample),
                         [('description', 'a plain value holds a space and a hash')])

    def test_the_check_fails_on_a_value_in_the_metadata_block(self):
        sample = '---\nname: x\nmetadata:\n  version: 2.3.0: new\n---\n'
        self.assertEqual([key for key, _ in problems(sample)], ['version'])

    def test_quotes_and_block_values_pass(self):
        sample = ('---\nname: x\ndescription: \'Say hello: and go\'\n'
                  'argument-hint: "[task: text]"\nnotes: |\n  one: two # three\nmetadata:\n'
                  '  version: "2.3.0"\n---\n')
        self.assertEqual(problems(sample), [])

    def test_a_hash_without_a_space_and_a_colon_without_a_space_pass(self):
        sample = '---\nname: x\ndescription: a#b and a:b and epic/<slug>\n---\n'
        self.assertEqual(problems(sample), [])

    def test_a_quote_that_does_not_close_is_an_error(self):
        for raw in ("'open", "'it's'", '"open', '"say "hi""'):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    scalar(raw)

    def test_a_quoted_value_decodes_to_its_text(self):
        self.assertEqual(scalar("'it''s: here'"), "it's: here")
        self.assertEqual(scalar('"say \\"hi\\": now"'), 'say "hi": now')
        self.assertEqual(scalar('plain text'), 'plain text')

    def test_each_skill_has_its_name_and_a_description_in_the_form_of_the_conventions(self):
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                values = read_skill(path)
                self.assertEqual(values['name'], path.parent.name)
                self.assertTrue(values['description'].startswith('This skill should be used when'))

    def test_each_description_keeps_its_trigger_phrases(self):
        for path in SKILLS:
            name = path.parent.name
            with self.subTest(skill=name):
                self.assertEqual(quoted_phrases(read_skill(path)['description']), TRIGGERS[name])

    def test_the_two_commands_of_each_skill_are_the_first_two_phrases(self):
        for path in SKILLS:
            name = path.parent.name
            with self.subTest(skill=name):
                phrases = quoted_phrases(read_skill(path)['description'])
                self.assertEqual(phrases[:2], ('/' + name, '$' + name))

    def test_the_two_descriptions_with_a_colon_in_a_phrase_are_quoted(self):
        for name in ('autopilot', 'autopilot-run'):
            with self.subTest(skill=name):
                text = (PLUGIN / 'skills' / name / 'SKILL.md').read_text(encoding='utf-8')
                line = next(l for l in text.split('\n') if l.startswith('description: '))
                self.assertTrue(line.startswith("description: '") and line.endswith("'"))


class Versions(unittest.TestCase):
    def test_both_manifests_hold_the_plugin_version(self):
        for path in MANIFESTS:
            with self.subTest(manifest=path.parent.name):
                data = json.loads(path.read_text(encoding='utf-8'))
                self.assertEqual(data['version'], PLUGIN_VERSION)

    def test_each_skill_holds_the_plugin_version_in_its_metadata(self):
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                self.assertEqual(read_skill(path)['metadata.version'], PLUGIN_VERSION)

    def test_the_version_of_the_readme_table_is_the_version_of_the_manifest(self):
        rows = [line for line in (ROOT / 'README.md').read_text(encoding='utf-8').split('\n')
                if line.startswith('| [autopilot](./plugin/) |')]
        self.assertEqual(len(rows), 1)
        manifest = json.loads(MANIFESTS[0].read_text(encoding='utf-8'))['version']
        self.assertEqual(rows[0].strip().strip('|').split('|')[-1].strip(), manifest)

    def test_the_cli_version_is_1_1_0_and_is_in_the_accepted_range(self):
        version = build_release.read_version()
        self.assertEqual(version, CLI_VERSION)
        accepted = json.loads((PLUGIN / validate_plugins.RANGE_FILE).read_text(encoding='utf-8'))
        self.assertEqual(accepted, {'cli': '>=1.1.0,<2.0.0'})
        low, high = (validate_plugins.version_of(m.group(2)) for m in
                     (validate_plugins.CLAUSE_RE.fullmatch(part) for part in accepted['cli'].split(',')))
        self.assertLessEqual(low, validate_plugins.version_of(version))
        self.assertLess(validate_plugins.version_of(version), high)
        # the minimum is the CLI of this release
        self.assertEqual(low, validate_plugins.version_of(CLI_VERSION))

    def test_the_tag_of_the_cli_passes_and_another_tag_fails(self):
        self.assertEqual(build_release.check_tag(CLI_TAG), CLI_VERSION)
        for tag in ('v1.0.0', 'v1.1.1', 'v2.3.0', '1.1.0'):
            with self.subTest(tag=tag):
                with self.assertRaises(build_release.ReleaseError):
                    build_release.check_tag(tag)

    def test_the_watchdog_job_keeps_the_version_of_the_old_plugin_line(self):
        self.assertEqual(watchdogjob.LEGACY_VERSION, '2.2.1')


if __name__ == '__main__':
    unittest.main()

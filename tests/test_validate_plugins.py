"""scripts/validate_plugins.py: the real repository passes, and each broken copy of its small tree fails."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import validate_plugins  # noqa: E402

OLD_NAME = 'cc' + '-stuff'  # the word is in two parts: the import test scans this file for it
CLAUDE_REGISTRY = '.claude-plugin/marketplace.json'
CODEX_REGISTRY = '.agents/plugins/marketplace.json'
CLAUDE_MANIFEST = 'plugin/.claude-plugin/plugin.json'
CODEX_MANIFEST = 'plugin/.codex-plugin/plugin.json'
HOOKS = 'plugin/hooks/hooks.json'
RANGE = 'plugin/scripts/cli-versions.json'
SMALL_TREE = (CLAUDE_REGISTRY, CODEX_REGISTRY, CLAUDE_MANIFEST, CODEX_MANIFEST, HOOKS,
              'plugin/hooks/hook.sh', 'plugin/hooks/bus.sh', RANGE)
COMMAND = {'type': 'command', 'command': 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh" prompt'}


def set_both_manifests(**fields):
    def change(tree):
        for name in (CLAUDE_MANIFEST, CODEX_MANIFEST):
            edit(tree, name, lambda data: data.update(fields))
    return change


def edit(tree, name, change):
    path = tree / name
    data = json.loads(path.read_text(encoding='utf-8'))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


def add_second_plugin(data):
    data['plugins'].append(dict(data['plugins'][0], name='second'))


def set_skill_name(tree):
    skill = tree / 'plugin/skills/autopilot-run/SKILL.md'
    skill.write_text(skill.read_text(encoding='utf-8').replace(
        'name: autopilot-run\n', 'name: other\n', 1), encoding='utf-8')


def set_hook_command(command):
    def change(tree):
        def swap(data):
            for event in data['hooks'].values():
                event[0]['hooks'][0]['command'] = command
        edit(tree, HOOKS, swap)
    return change


def set_hooks(value):
    return lambda tree: edit(tree, HOOKS, lambda data: data.update(hooks=value))


def set_both_events(groups):
    """Give the required events the same groups, so a test reaches the check of the group."""
    return set_hooks({name: groups for name in validate_plugins.HOOK_EVENTS})


def add_to_entry(**fields):
    return lambda data: data['plugins'][0].update(fields)


def add_to_codex_source(**fields):
    return lambda data: data['plugins'][0]['source'].update(fields)


def set_range(text):
    return lambda tree: edit(tree, RANGE, lambda data: data.update(cli=text))


def add_plugin_file(name, text):
    def change(tree):
        path = tree / 'plugin' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return change


def write_text(name, text):
    return lambda tree: (tree / name).write_text(text, encoding='utf-8')


def set_skill_text(text):
    return lambda tree: (tree / 'plugin/skills/autopilot-run/SKILL.md').write_text(text, encoding='utf-8')


# Each case: a name, a change of the small tree and the text of the message that the change must give.
BROKEN = (
    ('the repository field names the old repository',
     set_both_manifests(repository='https://github.com/svtlv/' + OLD_NAME), 'repository must be'),
    ('the marketplace names differ',
     lambda tree: edit(tree, CODEX_REGISTRY, lambda d: d.update(name='other')), 'names differ'),
    ('the Claude source is wrong',
     lambda tree: edit(tree, CLAUDE_REGISTRY, lambda d: d['plugins'][0].update(source='./plugins')),
     'source must be ./plugin'),
    ('the Codex source is wrong',
     lambda tree: edit(tree, CODEX_REGISTRY,
                       lambda d: d['plugins'][0]['source'].update(path='./other')),
     'source must be ./plugin'),
    ('the Codex source is not local',
     lambda tree: edit(tree, CODEX_REGISTRY,
                       lambda d: d['plugins'][0]['source'].update(source='git')), 'not local'),
    ('the Codex policy is wrong',
     lambda tree: edit(tree, CODEX_REGISTRY,
                       lambda d: d['plugins'][0]['policy'].update(installation='NOT_AVAILABLE')),
     'installation'),
    ('the Claude registry has a second plugin',
     lambda tree: edit(tree, CLAUDE_REGISTRY, add_second_plugin), 'exactly one plugin'),
    ('the Codex registry has a second plugin',
     lambda tree: edit(tree, CODEX_REGISTRY, add_second_plugin), 'exactly one plugin'),
    ('the Claude manifest is missing',
     lambda tree: (tree / CLAUDE_MANIFEST).unlink(), 'plugin.json: file is missing'),
    ('the Codex manifest is missing',
     lambda tree: (tree / CODEX_MANIFEST).unlink(), 'plugin.json: file is missing'),
    ('the versions differ',
     lambda tree: edit(tree, CODEX_MANIFEST, lambda d: d.update(version='2.2.2')),
     'version differs'),
    ('the version is not three numbers', set_both_manifests(version='2.2'), 'not three numbers'),
    ('the manifest name is not autopilot', set_both_manifests(name='other'),
     'manifest name must be autopilot'),
    ('the homepage is of another repository',
     set_both_manifests(homepage='https://github.com/svtlv/autopilot-other'), 'homepage must be'),
    ('a manifest field is missing',
     lambda tree: edit(tree, CLAUDE_MANIFEST, lambda d: d.pop('license')), 'license is missing'),
    ('a skill name is not its folder', set_skill_name, 'name must equal the folder'),
    ('a registry is not valid JSON', write_text(CLAUDE_REGISTRY, '{'), 'not valid JSON'),
    ('a registry is a list', write_text(CODEX_REGISTRY, '[]'), 'not an object'),
    ('the marketplace name is missing',
     lambda tree: [edit(tree, name, lambda d: d.pop('name')) for name in (CLAUDE_REGISTRY, CODEX_REGISTRY)],
     'name is missing'),
    ('the Claude source is not a string',
     lambda tree: edit(tree, CLAUDE_REGISTRY, lambda d: d['plugins'][0].update(source={})),
     'not a string'),
    ('the Codex authentication is wrong',
     lambda tree: edit(tree, CODEX_REGISTRY,
                       lambda d: d['plugins'][0]['policy'].update(authentication='NONE')),
     'authentication'),
    ('the Codex category is missing',
     lambda tree: edit(tree, CODEX_REGISTRY, lambda d: d['plugins'][0].pop('category')),
     'category is missing'),
    ('a skill has no front matter', set_skill_text('name: autopilot-run\n'), 'no front matter'),
    ('a skill has no description', set_skill_text('---\nname: autopilot-run\n---\nText\n'),
     'description is missing'),
    ('the hooks are empty', set_hooks({}), 'no hooks'),
    ('a required hook event is missing', set_hooks({'Stop': [{'hooks': [{'type': 'command', 'command': 'x'}]}]}),
     'event UserPromptSubmit is missing'),
    ('the session-start event is missing', set_hooks({
        'UserPromptSubmit': [{'hooks': [COMMAND]}], 'Stop': [{'hooks': [COMMAND]}]}),
     'event SessionStart is missing'),
    ('the event after a tool call is missing', set_hooks({
        'UserPromptSubmit': [{'hooks': [COMMAND]}], 'Stop': [{'hooks': [COMMAND]}],
        'SessionStart': [{'hooks': [COMMAND]}]}),
     'event PostToolUse is missing'),
    ('a required hook event has no command', set_hooks({
        'UserPromptSubmit': [{'hooks': [COMMAND]}], 'Stop': [], 'SessionStart': [{'hooks': [COMMAND]}],
        'PostToolUse': [{'hooks': [COMMAND]}]}),
     'event Stop has no hook command'),
    ('the Codex policy is not an object',
     lambda tree: edit(tree, CODEX_REGISTRY, lambda d: d['plugins'][0].update(policy='AVAILABLE')),
     'policy is not an object'),
    ('a skill has an empty description', set_skill_text('---\nname: autopilot-run\ndescription:   \n---\nText\n'),
     'description is missing or empty'),
    ('a skill has no closing front matter line', set_skill_text('---\nname: autopilot-run\ndescription: Text\n'),
     'no closing ---'),
    ('an event is not a list', set_hooks({name: {} for name in validate_plugins.HOOK_EVENTS}), 'not a list'),
    ('a hook group has no hooks list', set_both_events([{}]), 'no hooks list'),
    ('a hook has no command', set_both_events([{'hooks': [{'type': 'command'}]}]),
     'not a command'),
    ('a hook is not a command type',
     set_both_events([{'hooks': [{'type': 'prompt', 'command': 'x'}]}]), 'not a command'),
    ('a hook does not use the plugin root variable',
     set_hook_command('bash hooks/hook.sh prompt'), 'must use ${CLAUDE_PLUGIN_ROOT}'),
    ('a hook names a missing file',
     set_hook_command('bash "${CLAUDE_PLUGIN_ROOT}/hooks/missing.sh" prompt'), 'path is missing'),
    ('a hook leaves the plugin folder',
     set_hook_command('bash "${CLAUDE_PLUGIN_ROOT}/../cli/autopilot.py" prompt'),
     'path leaves the folder'),
    ('the range file is missing', lambda tree: (tree / RANGE).unlink(), 'cli-versions.json: file is missing'),
    ('the range file is not valid JSON', write_text(RANGE, '{'), 'not valid JSON'),
    ('the range file is a list', write_text(RANGE, '[]'), 'needs {"cli"'),
    ('the range has no text', lambda tree: edit(tree, RANGE, lambda d: d.update(cli=1)), 'needs {"cli"'),
    ('the range is no range', set_range('latest'), 'is not a range'),
    ('the range has only a lower bound', set_range('>=1.0.0'), 'one lower bound and one upper bound'),
    ('the range has two lower bounds', set_range('>=1.0.0,>=1.1.0'), 'one lower bound and one upper bound'),
    ('the lower bound is above the upper bound', set_range('>=2.0.0,<1.0.0'), 'not below the upper bound'),
    ('the bounds are equal', set_range('>=1.0.0,<1.0.0'), 'not below the upper bound'),
    ('the marketplace has the name of the old marketplace',
     lambda tree: [edit(tree, name, lambda d: d.update(name=OLD_NAME)) for name in (CLAUDE_REGISTRY, CODEX_REGISTRY)],
     'name of the old marketplace'),
    ('the Claude entry sets a version',
     lambda tree: edit(tree, CLAUDE_REGISTRY, add_to_entry(version='2.2.1')), 'must not set version'),
    ('the Claude entry sets a sha', lambda tree: edit(tree, CLAUDE_REGISTRY, add_to_entry(sha='abc')),
     'must not set sha'),
    ('the Codex entry sets a ref', lambda tree: edit(tree, CODEX_REGISTRY, add_to_entry(ref='v1')),
     'must not set ref'),
    ('the Codex source sets a ref', lambda tree: edit(tree, CODEX_REGISTRY, add_to_codex_source(ref='v1')),
     'must not set ref'),
    ('the Codex source sets a sha', lambda tree: edit(tree, CODEX_REGISTRY, add_to_codex_source(sha='abc')),
     'must not set sha'),
    ('a skill names the entry file of the driver',
     add_plugin_file('skills/autopilot-run/notes.md', 'Run `python3 autopilot.py flow next`.\n'),
     'names a driver path'),
    ('a document names the cli folder', add_plugin_file('notes.md', 'Run ../cli/tool.\n'), 'names a driver path'),
    ('a script names a launcher of the driver', add_plugin_file('scripts/run.sh', 'exec cli/autopilot "$@"\n'),
     'names a driver path'),
    ('a hook file names the driver path',
     add_plugin_file('hooks/other.sh', 'python3 "$root/cli/autopilot.py" "$@"\n'), 'names a driver path'),
    ('a document holds the old placeholder', add_plugin_file('notes.md', 'Run <driver> now.\n'),
     'names a driver path'),
)


class SmallTree(unittest.TestCase):
    """A copy of the files that the check reads, in a new temporary folder."""

    def make_tree(self):
        tree = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tree, True)
        for name in SMALL_TREE:
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, tree / name)
        for skill in (ROOT / 'plugin/skills').glob('*/SKILL.md'):
            target = tree / skill.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(skill, target)
        return tree


class RealRepository(SmallTree):
    def test_the_repository_passes(self):
        count = validate_plugins.validate()
        self.assertEqual(count, len(list((ROOT / 'plugin/skills').glob('*/SKILL.md'))))
        self.assertGreater(count, 0)

    def test_the_small_tree_passes(self):
        self.assertEqual(validate_plugins.validate(self.make_tree()),
                         validate_plugins.validate())

    def test_the_homepage_may_be_the_repository_or_a_path_below_it(self):
        for homepage in (validate_plugins.REPOSITORY, validate_plugins.REPOSITORY + '/tree/master/plugin'):
            with self.subTest(homepage=homepage):
                tree = self.make_tree()
                set_both_manifests(homepage=homepage)(tree)
                validate_plugins.validate(tree)

    def test_a_pinned_entry_field_of_a_host_other_than_the_plugin_is_still_found(self):
        """The pin check reads the entry and its source for both hosts."""
        tree = self.make_tree()
        edit(tree, CODEX_REGISTRY, add_to_codex_source(version='1'))
        with self.assertRaisesRegex(validate_plugins.Invalid, 'must not set version'):
            validate_plugins.validate(tree)

    def test_module_names_and_documents_that_only_look_like_the_driver_pass(self):
        """The folder of the modules and the word `driver` alone are no driver path."""
        tree = self.make_tree()
        add_plugin_file('notes.md', 'The modules are in `cli/autopilot_driver/` and the driver runs steps.\n')(tree)
        validate_plugins.validate(tree)

    def test_main_prints_the_count(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(validate_plugins.main(), 0)
        self.assertIn(f'{validate_plugins.validate()} skills', out.getvalue())


class BrokenTree(SmallTree):
    def test_each_broken_copy_fails_with_its_own_message(self):
        for name, change, message in BROKEN:
            with self.subTest(name):
                tree = self.make_tree()
                change(tree)
                with self.assertRaises(validate_plugins.Invalid) as raised:
                    validate_plugins.validate(tree)
                self.assertIn(message, str(raised.exception))

    def test_a_plugin_with_no_skills_fails(self):
        tree = self.make_tree()
        shutil.rmtree(tree / 'plugin/skills')
        (tree / 'plugin/skills').mkdir()
        with self.assertRaisesRegex(validate_plugins.Invalid, 'no skills'):
            validate_plugins.validate(tree)

    def test_an_unregistered_plugin_folder_fails(self):
        tree = self.make_tree()
        other = tree / 'other/.claude-plugin/plugin.json'
        other.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / CLAUDE_MANIFEST, other)
        with self.assertRaisesRegex(validate_plugins.Invalid, 'unregistered plugin'):
            validate_plugins.validate(tree)

    def test_main_prints_the_message_and_returns_1(self):
        tree = self.make_tree()
        (tree / CODEX_MANIFEST).unlink()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(validate_plugins.main(tree), 1)
        self.assertEqual(out.getvalue(), '')
        self.assertIn('file is missing', err.getvalue())


if __name__ == '__main__':
    unittest.main()

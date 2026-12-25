"""AGENTS.md names only paths that exist, and holds the rules of the plan runner."""
import contextlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)
import test_plugin_contract as contract  # noqa: E402  (its scanner and the finder; no test runs twice)
import test_upgrade_doc as upgrade_doc  # noqa: E402  (its scanner of `autopilot <command>`)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
sys.path.insert(0, str(ROOT / 'scripts'))
import build_release  # noqa: E402  (the owner steps run its `check-tag`)
from autopilot_driver import cli, docsconfig, ini, tools  # noqa: E402
# set-docs writes the .cmd wrapper on Windows, so both are valid
CODEX_WRAPPERS = ('.ralphex/scripts/codex-agrouter.sh', '.ralphex/scripts/codex-agrouter.cmd')
TOP_FOLDERS = ('cli/', 'plugin/', 'tests/', 'scripts/', 'docs/', '.github/',
               '.agents/', '.claude-plugin/', '.ralphex/', '.autopilot/')
BARE_SUFFIXES = ('.py', '.md', '.sh')
SKIPPED_CHARS = (' ', '<', '>', '*', '$', '~')
FENCE_RE = re.compile(r'^```.*?^```[ \t]*$', re.M | re.S)
SPAN_RE = re.compile(r'`([^`\n]+)`')
DOTFILE_RE = re.compile(r'\.[A-Za-z][\w.-]*')  # a root file such as .python-version
TREE_RE = re.compile(r'^((?:│   |    )*)(?:├── |└── )(\S+)')


def section(text, title):
    head, found, rest = text.partition(f'## {title}\n')
    assert found, f'AGENTS.md has no section "{title}"'
    return rest.split('\n## ', 1)[0]


def tree_paths(text):
    """Build the path of each entry of the layout tree from its indentation."""
    paths = []
    for block in FENCE_RE.findall(text):
        lines = block.splitlines()[1:-1]
        if not lines or not lines[0].rstrip().endswith('/') or ' ' in lines[0].split('#')[0].strip():
            continue
        stack = []
        for line in lines[1:]:
            match = TREE_RE.match(line)
            if not match:
                continue
            depth = len(match.group(1)) // 4
            del stack[depth:]
            stack.append(match.group(2))
            paths.append(''.join(stack))
    return paths


def span_paths(text):
    """Return the backtick spans of the text (outside code blocks) that name a path."""
    names = []
    for span in SPAN_RE.findall(FENCE_RE.sub('', text)):
        if any(char in span for char in SKIPPED_CHARS):
            continue
        if span.startswith(TOP_FOLDERS):
            names.append(span)
        elif '/' not in span and span.endswith(BARE_SUFFIXES) and span not in BARE_SUFFIXES:
            names.append(span)
        elif DOTFILE_RE.fullmatch(span) and span not in BARE_SUFFIXES:
            names.append(span)
    return names


def bare_name_exists(name, root):
    if DOTFILE_RE.fullmatch(name):
        return (root / name).exists()  # a root dotfile sits at the root
    return any(path.name == name and '.git' not in path.relative_to(root).parts
               for path in root.rglob(name))


def missing_paths(text, root):
    """List each path of the text that is not in the repository at root."""
    root = Path(root)
    missing = []
    tree = tree_paths(text)
    for name in tree + span_paths(text):
        # a tree entry is a full path; a bare span may sit in any folder
        found = bare_name_exists(name, root) if '/' not in name and name not in tree \
            else (root / name).exists()
        if not found and name not in missing:
            missing.append(name)
    return missing


class PathCheck(unittest.TestCase):
    def test_every_path_of_agents_md_exists(self):
        text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertEqual(missing_paths(text, ROOT), [])

    def test_the_tree_and_the_spans_are_read(self):
        text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertIn('plugin/.claude-plugin/plugin.json', tree_paths(text))
        self.assertIn('.agents/plugins/marketplace.json', tree_paths(text))
        self.assertIn('plugin/skills/autopilot/references/driver.md', span_paths(text))
        self.assertIn('hostenv.py', span_paths(text))
        self.assertIn('.python-version', span_paths(text))
        self.assertNotIn('.md', span_paths(text))

    def test_the_checker_reports_a_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'cli').mkdir()
            (root / 'cli' / 'real.py').write_text('', encoding='utf-8')
            (root / 'cli' / 'deep').mkdir()
            (root / 'cli' / 'deep' / 'found.py').write_text('', encoding='utf-8')
            (root / 'sub').mkdir()
            (root / 'sub' / 'root.md').write_text('', encoding='utf-8')
            (root / '.real-version').write_text('', encoding='utf-8')
            (root / 'sub' / '.deep-version').write_text('', encoding='utf-8')
            text = ('```\nproject/\n├── cli/\n│   ├── real.py\n│   ├── deep/\n'
                    '│   │   └── found.py\n│   └── gone.py\n├── root.md\n└── docs/\n```\n'
                    '```\nnot a tree\n├── ignored.py\n```\n'
                    'Read `cli/real.py`, `cli/other.py`, `ghost.md`, `found.py`, `state.json`, `a b/c`, `.real-version`, `.gone-version`, `.deep-version`.\n')
            # root.md exists only in sub/: a tree entry is a full path, so it is missing
            self.assertEqual(missing_paths(text, root),
                             ['cli/gone.py', 'root.md', 'docs/', 'cli/other.py', 'ghost.md', '.gone-version', '.deep-version'])


class Sections(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')

    def test_skill_conventions(self):
        body = section(self.text, 'Skill Conventions')
        for word in ('**Description (frontmatter):**', '**Worker guard:**', '**Reports:**',
                     'argument-hint', 'allowed-tools', 'metadata', 'REPORTS', 'GUARDED',
                     'WORKER_PHRASES', 'plugin/skills/'):
            self.assertIn(word, body)
        self.assertNotIn('autopilot/skills/autopilot/skills', body)
        self.assertNotIn('(autopilot)', body)

    def test_plan_rules(self):
        body = section(self.text, 'Plan Rules')
        self.assertIn('mktemp -d', body)
        self.assertIn('docs/backlog/', body)
        self.assertIn('index line', body)

    def test_release_pipeline(self):
        body = section(self.text, 'Release Pipeline')
        for word in ('release.yml', 'build_release.py', 'TAG_PATTERN', 'Casks/autopilot.rb',
                     '--out', '`publish`', 'contents: read', 'workflow_dispatch',
                     'pull_request_target',
                     'One archive for each OS', 'pushes a tag'):
            self.assertIn(word, body)
        layout = self.text.split('## Release Pipeline')[0]
        self.assertIn('release.yml', layout)
        self.assertIn('build_release.py', layout)

    def test_the_driver_rules_of_the_story_merge_and_the_epic_gate(self):
        rules = {line for line in self.text.splitlines() if line.startswith('- In `autopilot_driver/`, ')}
        restart = next(rule for rule in rules if rule.startswith(
            '- In `autopilot_driver/`, a restart path makes no commit'))
        for word in ('Two exceptions', '`changerun`', '`epicsync`', 'merges it into `epic/<slug>`',
                     'pushes it', 'also after a restart of the conductor', 'no rebase',
                     'no force push', 'no write to the base branch'):
            with self.subTest(restart=word):
                self.assertIn(word, restart)
        self.assertNotIn('One exception', restart)
        proof = next(rule for rule in rules if 'a story merges only with a proof' in rule)
        for word in ('the exact commit', '`conductend.proof_of`', '`conductci.merge_ci`',
                     '`conductend.recheck`', '`cihost.merge_state`', 'the remote has no host',
                     'a missing `gh` or `glab`', 'never "no checks"'):
            with self.subTest(proof=word):
                self.assertIn(word, proof)
        blocked = next(rule for rule in rules if 'a story with no proof' in rule)
        for word in ('asks no question', '`no_proof`', '`conductend.last_look`'):
            with self.subTest(blocked=word):
                self.assertIn(word, blocked)
        merge = next(rule for rule in rules if 'makes an epic `complete` only through its gate' in rule)
        for word in ('`conductepic`', '`epicready.read`', '`flowend.close`', '`incomplete` and a draft',
                     '`close=False`', '`steps.publish_epic`', 'only the manual `design publish`',
                     'a rebase, a force push, a write to the base branch', '`epicstory.EPIC_ID`'):
            with self.subTest(merge=word):
                self.assertIn(word, merge)

    def test_the_driver_rules_of_a_question_with_no_reply_and_of_the_end(self):
        rules = [line for line in self.text.splitlines() if line.startswith('- In `autopilot_driver/`, ')]
        asked = next(rule for rule in rules if 'no question holds a flow with no end' in rule)
        for word in ('`conductstop.timer`', 'one time for each subject and question',
                     '`conductrec.is_taken`', '`conductgiveup.give_up`', '`askdeadline.expire`',
                     '`answer_wait`', '`askdeadline.held`'):
            with self.subTest(asked=word):
                self.assertIn(word, asked)
        end = next(rule for rule in rules if 'each end that the conductor makes' in rule)
        for word in ('`flowend.settle`', '`result`', '`finalpr`', 'never merges the final request',
                     'no commit, no push and no base merge', '`flow stop` open no request'):
            with self.subTest(end=word):
                self.assertIn(word, end)
        self.assertTrue(any('ends through `endpass` only' in rule for rule in rules))
        limits = next(rule for rule in rules if 'The limits in force are' in rule)
        self.assertIn('`answer_wait`', limits)
        self.assertNotIn('NO_TIMER', self.text)

    def test_the_rules_of_other_plugins_are_dropped(self):
        for title in ('Marketplace Registry', 'Adding a New Plugin', 'Plugin Naming',
                      'Optional Plugin Dependencies'):
            self.assertNotIn(f'## {title}', self.text)
        self.assertNotIn('partner-agents', self.text)


class ClaudeMd(unittest.TestCase):
    def test_it_only_includes_agents_md(self):
        text = (ROOT / 'CLAUDE.md').read_text(encoding='utf-8')
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.assertIn('@AGENTS.md', lines)
        self.assertEqual([line for line in lines if not line.startswith('#')], ['@AGENTS.md'])

    def test_the_layout_tree_names_it(self):
        text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertIn('CLAUDE.md', tree_paths(text))


class DocSettings(unittest.TestCase):
    def test_the_runner_config_passes_agents_md(self):
        docs = docsconfig.claude_docs(self.claude_args())
        self.assertIn('AGENTS.md', docs)
        self.assertIn('README.md', docs)

    def test_the_runner_uses_the_codex_wrapper(self):
        self.assertIn(self.config_value('codex_command'), CODEX_WRAPPERS)

    def test_the_codex_wrapper_names_agents_md(self):
        wrapper = docsconfig.parse_wrapper(ROOT, self.config_value('codex_command'))
        self.assertIsNotNone(wrapper, 'the Codex wrapper is missing')
        self.assertIn('AGENTS.md', wrapper['docs'])

    def test_the_config_and_the_wrapper_agree(self):
        command = self.config_value('codex_command')
        self.assertIsNone(docsconfig.doc_drift(ROOT, self.claude_args(), command))
        wrapper = docsconfig.parse_wrapper(ROOT, command)
        self.assertIsNotNone(wrapper, 'the Codex wrapper is missing')
        bash = command.endswith('.sh')  # only the shell glob *.md skips hidden files
        wrapper_docs = set(wrapper['docs']) | {
            str(path.relative_to(ROOT)).replace('\\', '/')
            for folder in wrapper['doc_dirs'] for path in (ROOT / folder).glob('*.md')
            if not (bash and path.name.startswith('.'))}
        self.assertEqual(sorted(wrapper_docs), sorted(docsconfig.claude_docs(self.claude_args())))

    def claude_args(self):
        return self.config_value('claude_args')

    def config_value(self, key):
        # ralphex reads the config like this: the last line of a key wins
        settings = ini.runner_settings([ROOT / '.ralphex/config'])
        self.assertIn(key, settings, f'.ralphex/config has no {key} line')
        return settings[key]


class PluginCallsCli(unittest.TestCase):
    """The shared docs agree with the finder, its range file and the hooks file."""

    def read(self, name):
        return (ROOT / name).read_text(encoding='utf-8')

    def accepted(self):
        return json.loads(self.read('plugin/scripts/cli-versions.json'))['cli']

    def test_agents_md_names_the_finder_rules(self):
        text = self.read('AGENTS.md')
        for need in ('plugin/scripts/', 'find_cli.py', 'cli-versions.json', 'CONTRACT',
                     'tests/test_plugin_contract.py', 'toolcheck.lookup'):
            self.assertIn(need, text)
        self.assertIn('find_cli.py run hook', section(text, 'Path Portability'))
        conventions = section(text, 'Skill Conventions')
        self.assertIn('find_cli.py where', conventions)
        self.assertIn('`CONTRACT`', conventions)

    def test_agents_md_layout_lists_the_scripts_folder(self):
        self.assertIn('plugin/scripts/', tree_paths(self.read('AGENTS.md')))

    def test_both_readmes_state_the_range_and_the_session_start_hook(self):
        accepted = self.accepted()
        for name in ('README.md', 'plugin/README.md'):
            text = self.read(name)
            self.assertIn(accepted, text, name)
            self.assertIn('find_cli.py', text, name)
            self.assertIn('session-start', text, name)
            self.assertNotIn('not yet available', text, name)
            self.assertNotIn('after story 8', text, name)

    def test_readmes_give_the_update_commands_of_each_host(self):
        for name in ('README.md', 'plugin/README.md'):
            text = self.read(name)
            for command in ('claude plugin marketplace update svtlv-autopilot',
                            'claude plugin update autopilot@svtlv-autopilot',
                            'codex plugin marketplace upgrade svtlv-autopilot',
                            'codex plugin add autopilot@svtlv-autopilot'):
                self.assertIn(command, text, name)

    def test_plugin_readme_lists_each_exit_of_where(self):
        text = self.read('plugin/README.md')
        part = text.split('### The CLI That the Plugin Needs', 1)[1].split('### Install from a checkout')[0]
        for code in ('| 0 |', '| 3 |', '| 4 |', '| 5 |', '| 6 |'):
            self.assertIn(code, part)

    def test_driver_md_describes_the_finder(self):
        text = self.read('plugin/skills/autopilot/references/driver.md')
        note = text.split('## Code Layout', 1)[1]
        self.assertIn('plugin/scripts/find_cli.py', note)
        self.assertIn('fails open', note)

    def test_hooks_file_registers_the_three_events_of_the_docs(self):
        hooks = json.loads(self.read('plugin/hooks/hooks.json'))['hooks']
        self.assertEqual(sorted(hooks), ['SessionStart', 'Stop', 'UserPromptSubmit'])
        text = self.read('plugin/README.md')
        for event in hooks:
            self.assertIn(f'`{event}`', text)


# the documents that must not call Agrouter optional (the decision of story 9): both READMEs, the
# skills and their references, the data texts of the driver and the recovery steps
ROUTER_DOCS = ('README.md', 'plugin/README.md', 'docs/upgrade-from-2.2.1.md')
ROUTER_RE = re.compile(r'(?i)\b(?:agrouter|model router|router)\b')
OPTIONAL_RE = re.compile(r'(?i)\b(?:optional|optionally|opt-in)\b')
SENTENCE_RE = re.compile(r'(?<=[.!?])\s+|\n')


def optional_router_lines(text):
    """Each sentence or line of the text that names Agrouter (or the router) and says `optional`."""
    return [part.strip() for part in SENTENCE_RE.split(text)
            if ROUTER_RE.search(part) and OPTIONAL_RE.search(part)]


def checked_router_docs():
    names = list(ROUTER_DOCS)
    names += sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'plugin/skills').rglob('*.md'))
    names += sorted(p.relative_to(ROOT).as_posix()
                    for p in (ROOT / 'cli/autopilot_driver/data').glob('*.md'))
    return names


def code_lines(text):
    """The lines of the fenced blocks of a Markdown text."""
    return [line.strip() for block in contract.FENCE_RE.findall(text) for line in block[2].splitlines()]


class InstallGuide(unittest.TestCase):
    """The install guide of README.md: the commands are real, and the model choices are right."""

    def setUp(self):
        self.text = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.plugin_text = (ROOT / 'plugin/README.md').read_text(encoding='utf-8')

    def test_each_autopilot_command_is_a_command_of_the_parser(self):
        parser = cli.build_parser()
        found = upgrade_doc.problems(self.text, parser)
        # `autopilot setup` with no subcommand is the guide of the terminal: its parser takes it
        self.assertEqual(parser.parse_args(['setup']).setup_cmd, None)
        self.assertEqual([item for item in found if item != 'setup'], [])
        used = {contract.command_path(words, parser) for words, _ in upgrade_doc.commands(self.text)}
        for path in (('setup',), ('setup', 'check'), ('setup', 'repo'), ('flow', 'start'),
                     ('flow', 'watch')):
            self.assertIn(path, used)

    def test_the_setup_options_of_the_readme_are_real(self):
        options = {name for _, names in upgrade_doc.commands(self.text) for name in names}
        for name in ('--executor', '--models', '--replace', '--watch', '--task', '--flow'):
            self.assertIn(name, options)

    def test_the_checker_reports_a_wrong_command(self):
        text = 'Run `autopilot setup init`, `autopilot flow begin` or `autopilot flow watch --now`.'
        self.assertEqual(sorted(upgrade_doc.problems(text, cli.build_parser())),
                         ['flow begin', 'flow watch --now', 'setup init'])

    def test_the_install_commands_equal_those_of_the_driver(self):
        """One text: tools.native_install, the finder and the README give the same commands."""
        table = {'autopilot': ('svtlv/autopilot', 'master')}
        lines = code_lines(self.text)
        for system, manager in (('darwin', 'brew'), ('linux', None), ('win32', 'winget')):
            host = types.SimpleNamespace(system=system, manager=manager)
            with mock.patch.dict(tools.NATIVE, table):
                command, _ = tools.native_install('autopilot', host)
            with self.subTest(system=system):
                self.assertIn(command, lines)
                self.assertEqual(' && '.join(contract.find_cli.INSTALL[system][:2])
                                 if system == 'darwin' else contract.find_cli.INSTALL[system][0],
                                 command)

    def test_the_update_command_of_the_cli_is_the_one_of_the_finder(self):
        command = contract.find_cli.UPGRADE['darwin'][0]
        self.assertEqual(command, 'brew update && brew upgrade --cask autopilot')
        self.assertIn(command, self.text)
        self.assertIn(command, self.plugin_text)

    def test_the_commands_of_the_cc_stuff_marketplace_are_present(self):
        for text in (self.text, self.plugin_text):
            for command in ('claude plugin marketplace add svtlv/cc-stuff',
                            'claude plugin install autopilot@svtlv-cc-stuff',
                            'codex plugin marketplace add svtlv/cc-stuff',
                            'codex plugin add autopilot@svtlv-cc-stuff',
                            'claude plugin marketplace update svtlv-cc-stuff',
                            'claude plugin update autopilot@svtlv-cc-stuff',
                            'codex plugin marketplace upgrade svtlv-cc-stuff'):
                self.assertIn(command, text)

    def test_the_direct_marketplace_commands_are_present(self):
        for command in ('claude plugin marketplace add svtlv/autopilot',
                        'claude plugin install autopilot@svtlv-autopilot',
                        'codex plugin marketplace add svtlv/autopilot',
                        'codex plugin add autopilot@svtlv-autopilot'):
            self.assertIn(command, self.text)
            self.assertIn(command, self.plugin_text)

    def test_the_marketplace_names_are_the_real_ones(self):
        claude = json.loads((ROOT / '.claude-plugin/marketplace.json').read_text(encoding='utf-8'))
        codex = json.loads((ROOT / '.agents/plugins/marketplace.json').read_text(encoding='utf-8'))
        self.assertEqual((claude['name'], codex['name']), ('svtlv-autopilot', 'svtlv-autopilot'))
        self.assertIn('Add only one', self.text)

    def test_the_readme_names_the_two_parts_and_their_versions(self):
        plugin = json.loads((ROOT / 'plugin/.claude-plugin/plugin.json').read_text(encoding='utf-8'))
        version = (ROOT / 'cli/autopilot_driver/data/VERSION').read_text(encoding='utf-8').strip()
        for need in (f'v{version}', f'| CLI |', f'| Plugin |', f'autopilot {version}',
                     'No tag', plugin['version']):
            self.assertIn(need, self.text)

    def test_the_readme_names_both_model_choices_and_recommends_agrouter(self):
        for need in ('Choice 1 (recommended): Agrouter', 'Choice 2: fixed models',
                     '--models agrouter', '--models fixed', '--replace',
                     'A user who does not want Agrouter', 'no router and no key'):
            self.assertIn(need, self.text)
        self.assertIn('Agrouter, recommended, or fixed models', self.text)

    def test_the_readme_names_the_dependencies_and_the_recovery_guide(self):
        for need in ('v1.7.0-windows.7', 'ralphex.windows', 'Python 3.9+', 'git',
                     './docs/upgrade-from-2.2.1.md', 'autopilot flow start --watch --task',
                     'autopilot flow watch --flow'):
            self.assertIn(need, self.text)
        self.assertTrue((ROOT / 'docs/upgrade-from-2.2.1.md').is_file())

    def test_each_diagram_has_a_note(self):
        diagrams = [m for m in contract.FENCE_RE.finditer(self.text)
                    if not m.group(0).splitlines()[0].strip('`~ ')]  # a fence with no language
        self.assertGreaterEqual(len(diagrams), 3)
        for diagram in diagrams:
            after = self.text[diagram.end():].lstrip('\n')
            with self.subTest(diagram=diagram.group(3)[:40]):
                self.assertTrue(after.startswith('**Note:**'), after[:60])

    def test_the_relative_links_of_the_readme_resolve(self):
        anchors = {'README.md': upgrade_doc_anchors(self.text),
                   'plugin/README.md': upgrade_doc_anchors(self.plugin_text)}
        for name, text in (('README.md', self.text), ('plugin/README.md', self.plugin_text)):
            base = (ROOT / name).parent
            for target in re.findall(r'\]\((?!https?://)([^)\s]*)\)', text):
                path, _, anchor = target.partition('#')
                with self.subTest(document=name, target=target):
                    if path:
                        self.assertTrue((base / path).exists(), target)
                    if anchor:
                        other = (base / path).relative_to(ROOT).as_posix() if path else name
                        if other in anchors:
                            self.assertIn(anchor, anchors[other])

    def test_no_checked_document_calls_agrouter_optional(self):
        for name in checked_router_docs():
            text = (ROOT / name).read_text(encoding='utf-8')
            with self.subTest(document=name):
                self.assertEqual(optional_router_lines(text), [])

    def test_the_checker_finds_a_text_that_calls_agrouter_optional(self):
        text = 'Agrouter is optional.\nThe model router is an opt-in.\nOrca is optional. Agrouter is recommended.'
        self.assertEqual(optional_router_lines(text),
                         ['Agrouter is optional.', 'The model router is an opt-in.'])

    def test_orca_stays_optional(self):
        self.assertIn('Orca is optional', self.plugin_text)


def owner_steps(text):
    """The text of the subsection "Release Steps of the Owner", split by its three lists."""
    body = text.partition('### Release Steps of the Owner\n')[2].split('\n### ', 1)[0].split('\n## ', 1)[0]
    first, _, rest = body.partition('The first release')
    cli_part = rest.partition('A later CLI release:')
    plugin_part = cli_part[2].partition('A later plugin release:')
    return {'all': body, 'first': cli_part[0], 'cli': plugin_part[0], 'plugin': plugin_part[2]}


class OwnerReleaseSteps(unittest.TestCase):
    """AGENTS.md lists the steps of the owner for the first release and for each later release."""

    def setUp(self):
        self.text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        self.steps = owner_steps(self.text)

    def test_the_subsection_has_its_three_lists(self):
        for key in ('first', 'cli', 'plugin'):
            with self.subTest(list=key):
                self.assertTrue(self.steps[key].strip(), key)
        self.assertIn('No story and no agent does them', self.steps['all'])

    def test_the_first_release_names_each_step_in_order(self):
        marks = ('create pull requests', '`v*`', 'restrict updates', 'restrict deletions',
                 'Merge the story pull requests', 'check-tag v1.0.0`', 'git tag v1.0.0',
                 'git push origin v1.0.0', '`check`, `test`, `build` and `publish`',
                 '`homebrew-1.0.0`', 'Start its CI by hand', 'merge it',
                 'svtlv/cc-stuff', 'docs/releases/v1.0.0.md', 'claude plugin install autopilot@svtlv-cc-stuff',
                 'codex plugin add autopilot@svtlv-cc-stuff')
        text, last = self.steps['first'], -1
        for mark in marks:
            with self.subTest(step=mark):
                at = text.find(mark, last + 1)  # a later step may name a path again
                self.assertGreater(at, last, f'"{mark}" is missing or out of order')
                last = at
        numbers = re.findall(r'^(\d+)\. ', text, re.M)
        self.assertEqual(numbers, [str(i) for i in range(1, len(numbers) + 1)])
        self.assertEqual(len(numbers), 10)

    def test_the_first_release_names_the_cask_and_the_two_entries(self):
        text = self.steps['first']
        for word in ('`Casks/autopilot.rb`', 'Never edit the cask by hand', 'the Claude entry and the Codex entry',
                     'no `ref`, `version` or `sha`', 'old local `./autopilot` entries',
                     'the Autopilot files of `cc-stuff`', 'Never move or delete a pushed tag'):
            with self.subTest(word=word):
                self.assertIn(word, text)

    def test_the_tag_and_the_versions_of_the_steps_are_the_real_ones(self):
        # The first-release steps name the fixed tag v1.0.0; the current version has its own notes.
        self.assertIn('v1.0.0', self.steps['first'])
        version = build_release.read_version()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(build_release.main(['check-tag', f'v{version}']), 0)
        self.assertIn(f'valid for version {version}', out.getvalue())
        self.assertTrue((ROOT / 'docs/releases' / f'v{version}.md').is_file())
        self.assertIn('plugin 2.3.0', self.steps['first'])
        manifest = json.loads((ROOT / 'plugin/.claude-plugin/plugin.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['version'], '2.14.0')

    def test_a_later_cli_release_names_the_version_the_notes_and_the_tag(self):
        text = self.steps['cli']
        for word in ('`cli/autopilot_driver/data/VERSION`', 'a patch for a fix', 'a minor for a new command or option',
                     'a major for a removed or changed command', '`docs/releases/<tag>.md`',
                     '`plugin/scripts/cli-versions.json`', '`tests/test_plugin_find_cli.py`',
                     'steps 4 to 8 of the first release', '`v1.1.0-rc1`', 'no cask pull request',
                     'needs no change in `cc-stuff`'):
            with self.subTest(word=word):
                self.assertIn(word, text)

    def test_a_later_plugin_release_has_no_tag_and_raises_the_minimum_after_the_cli(self):
        text = self.steps['plugin']
        for word in ('`plugin/.claude-plugin/plugin.json`', '`plugin/.codex-plugin/plugin.json`',
                     '`metadata.version`', 'table of `README.md`', 'always raises it',
                     '`tests/test_release_versions.py`', '`scripts/validate_plugins.py`',
                     'has no tag and no change in `cc-stuff`', 'never holds a `version`, `sha` or `ref`',
                     'only after that CLI release', 'raises the minimum in `plugin/scripts/cli-versions.json`'):
            with self.subTest(word=word):
                self.assertIn(word, text)

    def test_the_commands_of_the_steps_are_real(self):
        used = tools_commands(self.steps['all'])
        for command in ('git tag', 'git push', 'claude plugin', 'codex plugin'):
            with self.subTest(used=command):
                self.assertIn(command, used)
        # the plugin commands equal those of the install guide of README.md
        guide = (ROOT / 'README.md').read_text(encoding='utf-8')
        for command in ('claude plugin install autopilot@svtlv-cc-stuff',
                        'codex plugin add autopilot@svtlv-cc-stuff'):
            with self.subTest(command=command):
                self.assertIn(command, guide)
                self.assertIn(command, self.steps['first'])

    def test_every_path_of_the_steps_exists(self):
        self.assertIn('plugin/scripts/cli-versions.json', span_paths(self.steps['all']))
        self.assertEqual(missing_paths(self.steps['all'], ROOT), [])
        self.assertEqual(missing_paths(self.text, ROOT), [])

    def test_the_old_story_14_text_is_gone(self):
        self.assertNotIn('story 14 copies', self.text.lower())
        self.assertIn('hold a copy of them', self.text)
        release = section(self.text, 'Release Pipeline')
        self.assertNotIn('Story 14', release)
        self.assertIn('"Release Steps of the Owner"', release)
        self.assertIn('No story and no agent pushes a tag or makes a release.', release)


def tools_commands(text):
    """The first two words of each backtick span that is a `git`, `claude` or `codex` command."""
    found = set()
    for span in SPAN_RE.findall(text):
        words = span.split()
        if len(words) > 1 and words[0] in ('git', 'claude', 'codex'):
            found.add(' '.join(words[:2]))
    return found


def upgrade_doc_anchors(text):
    """The anchors of the headings of a README, as the Git hosts make them."""
    return {re.sub(r'[^a-z0-9 -]', '', h.lower()).replace(' ', '-')
            for h in re.findall(r'^#{1,6} (.+)$', text, re.M)}


if __name__ == '__main__':
    unittest.main()

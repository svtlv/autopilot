"""AGENTS.md names only paths that exist, and holds the rules of the plan runner."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import docsconfig, ini  # noqa: E402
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
                     'AUTOPILOT_HOMEBREW_TEST=1', 'pull_request_target',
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
        merge = next(rule for rule in rules if 'a story merges only after the checks' in rule)
        for word in ('`conductend.recheck`', '`ciwait.merge_state`', '`conductepic`',
                     '`epicready.read`', '`flowdone.close_epic`', '`close=False`',
                     '`steps.publish_epic`', 'a rebase, a force push, a write to the base branch',
                     '`epicstory.EPIC_ID`', 'has no timer'):
            with self.subTest(merge=word):
                self.assertIn(word, merge)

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


if __name__ == '__main__':
    unittest.main()

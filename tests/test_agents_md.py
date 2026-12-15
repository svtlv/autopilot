"""AGENTS.md names only paths that exist, and holds the rules of the plan runner."""
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autopilot_fence  # noqa: E402,F401  (the state mirror is off in tests)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import docsconfig  # noqa: E402
TOP_FOLDERS = ('cli/', 'plugin/', 'tests/', 'scripts/', 'docs/', '.github/',
               '.agents/', '.claude-plugin/', '.ralphex/', '.autopilot/')
BARE_SUFFIXES = ('.py', '.md', '.sh')
SKIPPED_CHARS = (' ', '<', '>', '*', '$', '~')
FENCE_RE = re.compile(r'^```.*?^```[ \t]*$', re.M | re.S)
SPAN_RE = re.compile(r'`([^`\n]+)`')
TREE_RE = re.compile(r'^((?:│   |    )*)(?:├── |└── )(\S+)')


def section(text, title):
    return text.split(f'## {title}\n', 1)[1].split('\n## ', 1)[0]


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
    return names


def bare_name_exists(name, root):
    return any(path.name == name and '.git' not in path.relative_to(root).parts
               for path in root.rglob(name))


def missing_paths(text, root):
    """List each path of the text that is not in the repository at root."""
    root = Path(root)
    missing = []
    for name in tree_paths(text) + span_paths(text):
        found = bare_name_exists(name, root) if '/' not in name else (root / name).exists()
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
        self.assertNotIn('.md', span_paths(text))

    def test_the_checker_reports_a_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'cli').mkdir()
            (root / 'cli' / 'real.py').write_text('', encoding='utf-8')
            text = ('```\nproject/\n├── cli/\n│   ├── real.py\n│   └── gone.py\n└── docs/\n```\n'
                    'Read `cli/real.py`, `cli/other.py`, `ghost.md`, `state.json`, `a b/c`.\n')
            self.assertEqual(missing_paths(text, root),
                             ['cli/gone.py', 'docs/', 'cli/other.py', 'ghost.md'])


class Sections(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')

    def test_skill_conventions(self):
        body = section(self.text, 'Skill Conventions')
        for word in ('argument-hint', 'allowed-tools', 'metadata', 'REPORTS', 'GUARDED',
                     'WORKER_PHRASES', 'plugin/skills/'):
            self.assertIn(word, body)
        self.assertNotIn('autopilot/skills/autopilot/skills', body)
        self.assertNotIn('(autopilot)', body)

    def test_plan_rules(self):
        body = section(self.text, 'Plan Rules')
        self.assertIn('mktemp -d', body)
        self.assertIn('docs/backlog/', body)
        self.assertIn('index line', body)

    def test_the_rules_of_other_plugins_are_dropped(self):
        for title in ('Marketplace Registry', 'Adding a New Plugin', 'Plugin Naming',
                      'Optional Plugin Dependencies'):
            self.assertNotIn(f'## {title}', self.text)
        self.assertNotIn('partner', self.text)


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
        text = (ROOT / '.ralphex/config').read_text(encoding='utf-8')
        line = next(l for l in text.splitlines() if l.startswith('claude_args'))
        self.assertIn('AGENTS.md', docsconfig.claude_docs(line.split('=', 1)[1].strip()))

    def test_the_codex_wrapper_names_agents_md(self):
        text = (ROOT / '.ralphex/scripts/codex-agrouter.sh').read_text(encoding='utf-8')
        docs = re.search(r'^docs=\(\n(.*?)\n\)', text, re.M | re.S).group(1)
        self.assertIn("'AGENTS.md'", docs)


if __name__ == '__main__':
    unittest.main()

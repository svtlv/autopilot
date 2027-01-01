#!/usr/bin/env python3
"""Check the plugin of this repository: both marketplace files, both manifests, the skills and the hooks.

The repository holds one plugin, `autopilot`, in `plugin/`. Claude Code and Codex read the same folder.
"""
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_NAME = 'autopilot'
PLUGIN_SOURCE = './plugin'
REPOSITORY = 'https://github.com/svtlv/autopilot'
# The hook events that the plugin needs, for both hosts: hook.sh handles the first three, and bus.sh
# handles PostToolUse.
HOOK_EVENTS = ('UserPromptSubmit', 'Stop', 'SessionStart', 'PostToolUse')
# The word of the old marketplace.
OLD_MARKETPLACE = 'cc' + '-stuff'
# The fields of a marketplace entry that would pin a version of the plugin: the host reads `master`.
PINNING_FIELDS = ('version', 'sha', 'ref')
# The ways to name the driver in a file of the plugin: the entry file, the launchers, the folder of
# the checkout and the old placeholders. The plugin calls the installed command through the finder.
DRIVER_NAMES = (re.compile(r'(?<![\w-])autopilot\.py\b'),
                re.compile(r'\bcli/autopilot(?![\w])'),
                re.compile(r'\.\./cli\b'),
                re.compile(r'<driver>|driver path', re.I))
TEXT_SUFFIXES = ('.md', '.sh', '.py', '.json', '.cmd')
RANGE_FILE = 'scripts/cli-versions.json'
CLAUSE_RE = re.compile(r'(>=|<=|==|>|<)\s*(\d+(?:\.\d+){0,2})')
# The manifest fields that the two hosts must share.
SHARED_FIELDS = ('name', 'version', 'description', 'author', 'homepage', 'repository', 'license',
                 'keywords')


class Invalid(Exception):
    """The plugin files break a rule. The message names the rule."""


def check(condition, message):
    if not condition:
        raise Invalid(message)


def read_json(path):
    check(path.is_file(), f'{path}: file is missing')
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise Invalid(f'{path}: not valid JSON ({error})')


def contained_path(root, value):
    """The path of a `./relative` value that exists inside `root`."""
    check(isinstance(value, str) and value.startswith('./'), f'{value!r}: not a ./relative path')
    check('..' not in Path(value).parts, f'{value}: path leaves the folder')
    path = (root / value).resolve()
    check(path.is_relative_to(root.resolve()) and path.exists(), f'{path}: path is missing')
    return path


def registry_source(host, item):
    """The `source` path of a marketplace entry: a string for Claude Code, a `local` object for Codex."""
    source = item.get('source')
    if host == 'claude':
        check(isinstance(source, str), f'claude marketplace: source of {item.get("name")} is not a string')
        return source
    check(isinstance(source, dict) and source.get('source') == 'local',
          f'codex marketplace: source of {item.get("name")} is not local')
    policy = item.get('policy')
    check(isinstance(policy, dict), 'codex marketplace: policy is not an object')
    check(policy.get('installation') == 'AVAILABLE', 'codex marketplace: installation is not AVAILABLE')
    check(policy.get('authentication') == 'ON_INSTALL', 'codex marketplace: authentication is not ON_INSTALL')
    check(item.get('category'), 'codex marketplace: category is missing')
    return source.get('path')


def validate_marketplaces(root):
    registries = {'claude': read_json(root / '.claude-plugin/marketplace.json'),
                  'codex': read_json(root / '.agents/plugins/marketplace.json')}
    check(all(isinstance(r, dict) for r in registries.values()), 'marketplace: the file is not an object')
    check(registries['claude'].get('name') == registries['codex'].get('name'),
          'marketplace names differ')
    name = registries['claude'].get('name')
    check(name, 'marketplace name is missing')
    check(name != OLD_MARKETPLACE, 'marketplace name is the name of the old marketplace')
    for host, registry in registries.items():
        plugins = registry.get('plugins')
        check(isinstance(plugins, list) and len(plugins) == 1,
              f'{host} marketplace: must list exactly one plugin')
        item = plugins[0]
        check(isinstance(item, dict), f'{host} marketplace: the plugin entry is not an object')
        check(item.get('name') == PLUGIN_NAME,
              f'{host} marketplace: the plugin must be named {PLUGIN_NAME}, not {item.get("name")!r}')
        source = registry_source(host, item)
        check(source == PLUGIN_SOURCE,
              f'{host} marketplace: source must be {PLUGIN_SOURCE}, not {source!r}')
        contained_path(root, source)
        # The entry and its source never pin a version: the host reads the plugin from `master`.
        for where in (item, item.get('source')):
            if isinstance(where, dict):
                pinned = [key for key in PINNING_FIELDS if key in where]
                check(not pinned, f'{host} marketplace: the entry must not set {", ".join(pinned)}')


def validate_manifests(root):
    plugin = contained_path(root, PLUGIN_SOURCE)
    # A plugin folder that no marketplace lists must not exist.
    packaged = {p.parent.parent.resolve() for host in ('claude', 'codex')
                for p in root.glob(f'*/.{host}-plugin/plugin.json')}
    check(packaged <= {plugin}, f'unregistered plugin: {sorted(str(p) for p in packaged - {plugin})}')
    claude = read_json(plugin / '.claude-plugin/plugin.json')
    codex = read_json(plugin / '.codex-plugin/plugin.json')
    check(isinstance(claude, dict) and isinstance(codex, dict), 'manifests: a file is not an object')
    for key in SHARED_FIELDS:
        check(key in claude and key in codex, f'manifests: {key} is missing')
        check(claude[key] == codex[key], f'manifests: {key} differs')
    check(claude['name'] == PLUGIN_NAME, f'manifest name must be {PLUGIN_NAME}, not {claude["name"]!r}')
    check(re.fullmatch(r'\d+\.\d+\.\d+', str(claude['version'])),
          f'manifest version {claude["version"]!r} is not three numbers')
    check(claude['repository'] == REPOSITORY,
          f'manifest repository must be {REPOSITORY}, not {claude["repository"]!r}')
    homepage = str(claude['homepage'])
    check(homepage == REPOSITORY or homepage.startswith(REPOSITORY + '/'),
          f'manifest homepage must be {REPOSITORY} or below it, not {homepage!r}')
    return plugin, codex


def has_description(frontmatter):
    """True when the front matter lines hold a `description:` key with text (also a block scalar)."""
    for number, line in enumerate(frontmatter):
        if line.startswith('description:'):
            value = line[len('description:'):].strip()
            if value in ('>', '|', '>-', '|-', '>+', '|+'):
                return any(l.strip() for l in frontmatter[number + 1:number + 2])
            return bool(value)
    return False


def validate_skills(plugin, codex):
    skills = contained_path(plugin, codex.get('skills'))
    skill_files = sorted(skills.glob('*/SKILL.md'))
    check(skill_files, 'plugin: no skills')
    for skill in skill_files:
        text = skill.read_text(encoding='utf-8')
        check(text.startswith('---\n'), f'{skill}: no front matter')
        lines = text.split('\n')[1:]
        check('---' in lines, f'{skill}: front matter has no closing ---')
        frontmatter = lines[:lines.index('---')]
        check(f'name: {skill.parent.name}' in frontmatter,
              f'{skill}: name must equal the folder {skill.parent.name}')
        check(has_description(frontmatter), f'{skill}: description is missing or empty')
    return len(skill_files)


def validate_hooks(plugin, codex):
    hooks = contained_path(plugin, codex.get('hooks'))
    check(hooks == (plugin / 'hooks/hooks.json').resolve(), f'{hooks}: not hooks/hooks.json')
    data = read_json(hooks)
    events = data.get('hooks') if isinstance(data, dict) else None
    check(isinstance(events, dict) and events, f'{hooks}: no hooks')
    for name in HOOK_EVENTS:
        check(name in events, f'{hooks}: the event {name} is missing')
    for name, event in events.items():
        check(isinstance(event, list), f'{hooks}: an event is not a list')
        for group in event:
            check(isinstance(group, dict) and isinstance(group.get('hooks'), list),
                  f'{hooks}: a hook group has no hooks list')
        if name in HOOK_EVENTS:
            check(any(group['hooks'] for group in event), f'{hooks}: the event {name} has no hook command')
        for group in event:
            for hook in group['hooks']:
                check(isinstance(hook, dict) and hook.get('type') == 'command'
                      and isinstance(hook.get('command'), str), f'{hooks}: a hook is not a command')
                command = hook['command']
                found = re.search(r'\$\{CLAUDE_PLUGIN_ROOT\}/([^"\s]+)', command)
                check(found, f'{command}: hook must use ${{CLAUDE_PLUGIN_ROOT}}')
                script = contained_path(plugin, './' + found.group(1))
                check(script.is_file(), f'{script}: hook file is missing')


def version_of(text):
    return tuple(int(part) for part in text.split('.'))


def validate_range(plugin):
    """The file of the CLI versions that the plugin accepts: one range, a lower bound below the upper."""
    data = read_json(plugin / RANGE_FILE)
    text = data.get('cli') if isinstance(data, dict) else None
    check(isinstance(text, str), f'{RANGE_FILE}: needs {{"cli": ">=X.Y.Z,<X.Y.Z"}}')
    clauses = [CLAUSE_RE.fullmatch(part.strip()) for part in text.split(',')]
    check(all(clauses), f'{RANGE_FILE}: {text!r} is not a range such as ">=1.1.0,<2.0.0"')
    low = [version_of(m[2]) for m in clauses if m[1] in ('>=', '>')]
    high = [version_of(m[2]) for m in clauses if m[1] in ('<=', '<')]
    check(len(clauses) == 2 and len(low) == 1 and len(high) == 1,
          f'{RANGE_FILE}: {text!r} needs one lower bound and one upper bound')
    check(low[0] < high[0], f'{RANGE_FILE}: the lower bound of {text!r} is not below the upper bound')


def validate_no_driver_path(plugin):
    """No text file of the plugin names the driver of the checkout."""
    for path in sorted(plugin.rglob('*')):
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES or '__pycache__' in path.parts:
            continue
        text = path.read_text(encoding='utf-8')
        for pattern in DRIVER_NAMES:
            found = pattern.search(text)
            if found:
                raise Invalid(f'{path}: names a driver path ({found.group(0)!r}); '
                              'the plugin calls the installed autopilot command through the finder')


def validate(root=ROOT):
    """Check the plugin below `root` and return the number of skills. Raise `Invalid` on a broken rule."""
    root = Path(root)
    validate_marketplaces(root)
    plugin, codex = validate_manifests(root)
    count = validate_skills(plugin, codex)
    validate_hooks(plugin, codex)
    validate_range(plugin)
    validate_no_driver_path(plugin)
    return count


def main(root=ROOT):
    try:
        count = validate(root)
    except Invalid as error:
        print(f'validate_plugins: {error}', file=sys.stderr)
        return 1
    print(f'Validated the plugin {PLUGIN_NAME} with {count} skills for both hosts.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

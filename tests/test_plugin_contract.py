"""Story 8, task 6: the contract between the plugin and the installed CLI.

The skills call the CLI as `AP <command> ...`. The plugin and the CLI ship apart, so a renamed
command, a dropped option or a changed output field breaks a skill with no test that fails. The
`CONTRACT` table below lists each command and option that the documents of `plugin/` use, and the
output fields that the skills read.

1. The scanner reads every `AP <command> ...` of the `.md` files (a fenced block or an inline code
   span), the `hook` call of `hooks/hook.sh` and the `--version` run of the finder. A command or an
   option that the documents use and `CONTRACT` lacks fails the test. So does an entry that no
   document uses. A new use needs a new entry.
2. Each entry parses with the real parser (`build_parser`): the command and each option.
3. Each `run` entry runs against the real CLI code in a temporary state folder, a temporary
   repository and a temporary home, and the test checks the output fields. A `parse` entry starts a
   real runner, model, login, job or message, or costs money: it has a reason, and the test only
   parses it.
4. The CLI of this checkout answers `--version` inside the range of `cli-versions.json`.

Every folder comes from `tempfile.mkdtemp`. The run uses the isolation variables of `AGENTS.md`
(`tests/autopilot_fence.py`): a temporary home, no mirror, no watchdog, no wake line and no Orca. A
placeholder stands in front of each tool that a check starts, so no real tool of the user starts.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import autopilot_fence  # noqa: E402,F401  (a temporary home; the mirror and the watchdog are off)
import autopilot_ready  # noqa: E402

ROOT = TESTS.parent
sys.path.insert(0, str(ROOT / 'cli'))
from autopilot_driver import cli, common, conductlaunch, flows  # noqa: E402

PLUGIN = ROOT / 'plugin'
HOOK = PLUGIN / 'hooks/hook.sh'
HOOKS_JSON = PLUGIN / 'hooks/hooks.json'
FINDER = PLUGIN / 'scripts/find_cli.py'
RANGE_FILE = PLUGIN / 'scripts/cli-versions.json'
SPEC = importlib.util.spec_from_file_location('find_cli', FINDER)
find_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(find_cli)

# ---------------------------------------------------------------------------------------------
# The scanner
# ---------------------------------------------------------------------------------------------
FENCE_RE = re.compile(r'^([ \t]*)(`{3,}|~{3,})[^\n]*\n(.*?)^\1\2[`~]*[ \t]*$', re.M | re.S)
INLINE_RE = re.compile(r'`([^`\n]+(?:\n[^`\n]+)*)`')
AP_RE = re.compile(r'(?<![\w/.$-])AP[ \t]+(?=[a-z-])')
VERSION_RE = re.compile(r'`autopilot (--version)`')
# the end of a command in a line: a closing bracket, a pipe, a list of commands, a comment or a
# character of a diagram or of prose (the arrows, the dashes and the dots of the documents)
CUT_RE = re.compile(r'\)|;|&&|\|\||[ \t]\|[ \t]|[^\x00-\x7f]|\s#\s')
QUOTED_RE = re.compile(r'"[^"]*"|\'[^\']*\'')
OPTION_RE = re.compile(r'(?<![\w-])(--[a-z][a-z-]*)')
WORD_RE = re.compile(r'([a-z][a-z-]*)([,.:;]?)')
HOOK_CALL_RE = re.compile(r'\brun hook\b')
VERSION_ARG_RE = re.compile(r"\[path, '--version'\]")


def code_texts(text):
    """The fenced blocks and the inline code spans of a Markdown text."""
    blocks = []

    def take(m):
        blocks.append(m.group(3))
        return '\n'

    rest = FENCE_RE.sub(take, text)
    return blocks + [m.group(1).replace('\n', ' ') for m in INLINE_RE.finditer(rest)]


def command_texts(code):
    """The text after each `AP ` of one code text: the line, and the lines that a `\\` continues."""
    for m in AP_RE.finditer(code):
        lines = []
        for line in code[m.end():].split('\n'):
            lines.append(line.rstrip().rstrip('\\'))
            if not line.rstrip().endswith('\\'):
                break
        yield ' '.join(lines)


def split_command(text):
    """(words, options) of the text after `AP`. The words are the lower-case words up to the first
    other token; the options are the `--name` tokens up to a bare `--` (the flags of the runner) and
    outside quotes."""
    cut = CUT_RE.search(text)
    if cut:
        text = text[:cut.start()]
    tokens = QUOTED_RE.sub('""', text).split()
    if '--' in tokens:
        tokens = tokens[:tokens.index('--')]
    words, done = [], False
    for token in tokens:
        m = WORD_RE.fullmatch(token)
        if m and not done:
            words.append(m[1])
            done = bool(m[2])
        else:
            done = True
    options = {name for token in tokens for name in OPTION_RE.findall(token)}
    return words, options


def subparsers(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def command_path(words, parser):
    """The leading words that name a command (`('flow', 'next')`); the others are its arguments."""
    path, current = [], parser
    for word in words:
        choices = subparsers(current)
        if word not in choices:
            break
        path.append(word)
        current = choices[word]
    return tuple(path)


def scan_text(text, parser):
    """({command path: set of options}, [text of each form that names no command]) of the `AP` forms
    of one document. A form that names no command is a command that the CLI lacks (a renamed or a
    removed one), or a group with no command (`AP flow`)."""
    found, unknown = {}, []
    for code in code_texts(text):
        for command in command_texts(code):
            words, options = split_command(command)
            if not words and options == {'--version'}:  # an option of `AP`, with no command
                found.setdefault(('--version',), set())
                continue
            path = command_path(words, parser)
            if path and not subparsers(leaf(parser, path)):
                found.setdefault(path, set()).update(options)
            else:
                unknown.append(' '.join(words) or command.strip()[:40])
    for m in VERSION_RE.finditer(text):
        found.setdefault((m[1],), set())
    return found, unknown


def leaf(parser, path):
    for word in path:
        parser = subparsers(parser)[word]
    return parser


def scan_plugin(parser):
    """({command path: set of options}, {command path: names of the files}, {file: forms that name
    no command}) of every document and script of the plugin that calls the CLI."""
    found, files, unknown = {}, {}, {}

    def add(path, options, name):
        found.setdefault(path, set()).update(options)
        files.setdefault(path, set()).add(name)

    for path in sorted(PLUGIN.rglob('*.md')):
        name = path.relative_to(PLUGIN).as_posix()
        scanned, names_no_command = scan_text(path.read_text(encoding='utf-8'), parser)
        for command, options in scanned.items():
            add(command, options, name)
        if names_no_command:
            unknown[name] = names_no_command
    if HOOK_CALL_RE.search(HOOK.read_text(encoding='utf-8')):
        add(('hook',), (), 'hooks/hook.sh')
    if VERSION_ARG_RE.search(FINDER.read_text(encoding='utf-8')):
        add(('--version',), (), 'scripts/find_cli.py')
    return found, files, unknown


# ---------------------------------------------------------------------------------------------
# The contract
# ---------------------------------------------------------------------------------------------
def entry(mode, options=(), fields=None, why=None):
    """One command of the contract. fields: {variant: [output field]} for a `run` entry. A field is
    a name of the top level, or `list[].name` for each item of a list. The variant names the form of
    the command whose output the fields describe (the key of the step that runs it)."""
    return {'mode': mode, 'options': sorted(options), 'fields': fields or {}, 'why': why}


def run(options=(), **fields):
    return entry('run', options, fields)


def parse(why, options=()):
    return entry('parse', options, why=why)


# the commands that the test runs: a `parse` entry for one of them is refused
RUN_COMMANDS = {
    ('--version',), ('flow', 'start'), ('flow', 'list'), ('flow', 'next'), ('flow', 'kind'),
    ('flow', 'pause'), ('flow', 'stop'), ('flow', 'status'), ('status',), ('question', 'add'),
    ('question', 'shown'), ('question', 'answer'), ('question', 'list'), ('question', 'extend'),
    ('change', 'add'), ('change', 'show'), ('change', 'list'), ('side', 'start'), ('side', 'list'),
    ('side', 'show'), ('side', 'done'), ('side', 'clean'),
    ('backlog', 'add'), ('design', 'check'), ('config-show',), ('config-summary',),
    ('config-init',), ('config-set',), ('config-unset',), ('config-changes',), ('layout',),
    ('place',), ('policy',), ('catalog',), ('plan-rev',), ('list',), ('log',), ('watch-status',),
    ('check-plan',), ('recommend',), ('tools',), ('doctor',), ('guide',), ('hook',), ('timer',),
    ('ask-timer',), ('extend',), ('set-docs',), ('setup', 'check'), ('setup', 'models'),
    ('setup', 'repo'), ('setup', 'user')}

# the names of a hook output: the host reads them (the SessionStart and UserPromptSubmit schema),
# no skill does
HOST_FIELDS = {'hookSpecificOutput', 'hookEventName', 'additionalContext'}

# words after `AP` in a document that are no command: a label of a diagram
NOT_COMMANDS = {'commands'}

LIVE = 'starts a real runner, model, login, job or message, or costs money'

# Built from the output of the scanner (`TheDocumentsMatchTheContract`), not from memory.
CONTRACT = {
    ('--version',): run(text=['autopilot ']),
    ('account',): parse(f'{LIVE}: reads the login of the user'),
    ('answer',): parse(f'{LIVE}: sends the answer to the stdin of a live session',
                       ['--action', '--by', '--prompt', '--reason', '--text']),
    ('ask-timer',): run(['--by', '--decision', '--id', '--text'],
                        start=['state', 'decision', 'waited_min'],
                        wait=['state', 'decision']),
    ('backlog', 'add'): run(['--flow'], **{'': [
        'flow', 'step', 'finding_key', 'created', 'recovered', 'readme', 'pending', 'file', 'path',
        'worktree']}),
    ('catalog',): run(**{'': ['models', 'source']}),
    ('change', 'add'): run(['--flow', '--step', '--text'], **{'': [
        'change', 'id', 'flow', 'story', 'target', 'state', 'task', 'reason', 't', 'stories']}),
    ('change', 'list'): run(**{'': ['flow', 'changes', 'changes[].change', 'changes[].state',
                                    'changes[].story']}),
    ('change', 'show'): run(**{'': [
        'change', 'id', 'flow', 'story', 'target', 'state', 'task', 'reason', 't', 'stories',
        'text']}),
    ('check-plan',): run(**{'': [
        'verdict', 'status', 'title', 'problems', 'warnings', 'checkboxes', 'tasks', 'plan']}),
    ('classifier',): parse(f'{LIVE}: writes the key of the classifier into the user config',
                           ['--provider']),
    ('config-changes',): run(['--answer', '--scope', '--set', '--value'], **{'': [
        'ok', 'versions', 'answered', 'changes']}),
    ('config-init',): run(['--merge', '--tool'], **{'': [
        'ok', 'tool', 'file', 'created', 'state', 'merged', 'backup']}),
    ('config-set',): run(['--comment', '--private', '--section', '--value', '--value-stdin'],
                         **{'': ['ok', 'file', 'set', 'value']}),
    ('config-show',): run(**{'': ['claude_args = --verbose']}),
    ('config-summary',): run(**{'': [
        'configured', 'executor', 'router', 'phases', 'docs', 'external_review', 'reviews']}),
    ('config-unset',): run(['--section'], **{'': ['ok', 'file', 'unset', 'lines']}),
    ('decide', 'show'): parse(f'{LIVE}: a decision model job'),
    ('decide', 'start'): parse(f'{LIVE}: starts a decision model'),
    ('decide', 'wait'): parse(f'{LIVE}: waits for a decision model'),
    ('design', 'check'): run(**{'': ['verdict', 'title', 'problems', 'steps', 'waves',
                                     'steps[].id', 'steps[].title', 'steps[].depends_on',
                                     'steps[].done_when']}),
    ('design', 'create'): parse(f'{LIVE}: starts the design step of the runner'),
    ('design', 'merge'): parse(f'{LIVE}: merges a story branch and pushes the epic branch'),
    ('design', 'publish'): parse(f'{LIVE}: pushes a branch and opens the pull request of an epic',
                                 ['--flow']),
    ('design', 'review'): parse(f'{LIVE}: starts the design review of the runner'),
    ('design', 'step'): parse('sets the state of a story of a flow: the conductor owns it',
                              ['--flow', '--state']),
    ('doctor',): run(['--json', '--latest', '--plugin-host', '--plugin-marketplace',
                      '--plugin-version', '--repo-tools', '--setup', '--skip-updates',
                      '--updates'], **{'': [
        'host', 'os', 'python', 'cli', 'router', 'tools', 'repo', 'docs_layout', 'setup_gate',
        'setup_case', 'state_dir', 'autopilot', 'active_sessions', 'active_sessions_all']}),
    ('extend',): run(['--by', '--never', '--prompt'], **{'': ['ok', 'auto_answer_in_s']}),
    ('flow', 'cleanup'): parse(
        f'{LIVE}: reads the final request on the host and removes the merged worktrees and branches',
        ['--flow']),
    ('flow', 'conduct'): parse(f'{LIVE}: the conductor process of a flow', ['--by', '--flow']),
    ('flow', 'done'): parse('ends a flow after its final report: needs a finished flow',
                            ['--flow']),
    ('flow', 'kind'): run(['--flow', '--kind', '--reason'],
                          **{'': ['flow', 'kind', 'stage', 'conductor', 'conductor.method']}),
    ('flow', 'list'): run(['--active'], **{'': [
        'repo', 'flows', 'flows[].flow', 'flows[].kind', 'flows[].stage', 'flows[].state',
        'flows[].task', 'flows[].owner', 'flows[].active', 'flows[].why_active',
        'flows[].watched', 'flows[].open_questions', 'flows[].head', 'flows[].stories',
        'flows[].sessions', 'flows[].next']}),
    ('flow', 'next'): run(['--flow', '--timeout'],
                          json=['flow', 'kind', 'stage', 'state', 'task', 'switches', 'updates',
                                'question', 'closed', 'steps_changed', 'lost', 'lapsed',
                                'wake_due', 'wake_to_arm', 'waiting_for_you', 'open_questions'],
                          text=['flow {flow} · simple · stage plan', 'NO NEWS']),
    ('flow', 'pause'): run(['--flow', '--reason'], **{'': [
        'flow', 'sessions', 'state', 'next']}),
    ('flow', 'publish-choice'): parse('records the publish choice of a flow: the conductor reads '
                                      'it', ['--flow']),
    ('flow', 'rebuild'): parse(f'{LIVE}: rebuilds a lost flow from its Git branches',
                               ['--base', '--epic', '--flow', '--take-over']),
    ('flow', 'recover'): parse('reads a lost flow: needs a killed flow', ['--flow']),
    ('flow', 'resume'): parse(f'{LIVE}: opens a held flow and starts its conductor',
                              ['--flow']),
    ('flow', 'start'): run(['--kind', '--plan', '--task'], **{'': [
        'flow', 'kind', 'stage', 'repo', 'base_branch', 'state_root', 'flow_dir',
        'baseline_files', 'env']}),
    ('flow', 'status'): run(['--flow'], **{'': [
        'flow', 'kind', 'stage', 'state', 'task', 'repo', 'base_branch', 'owner', 'state_root',
        'accepted_design', 'design', 'epic', 'claims', 'active_claims', 'steps', 'run', 'publish',
        'ready', 'result', 'sessions', 'waiting_for_you']}),
    ('flow', 'stop'): run(['--after-task', '--flow', '--reason'], **{'': [
        'flow', 'sessions', 'cancelled', 'stopped_claims', 'state']}),
    ('flow', 'wake'): parse('arms or fires the idle wake line of a flow: sends a line to a chat',
                            ['--at', '--fire', '--flow']),
    ('guide',): run(text=['decision-model', 'design-format']),
    ('hook',): run(session_start=['hookSpecificOutput', 'hookSpecificOutput.hookEventName',
                                  'hookSpecificOutput.additionalContext']),
    ('install-wrapper',): parse('writes the Codex wrapper into the repository of the user',
                                ['--doc-dirs', '--docs', '--force']),
    ('layout',): run(['--create'], **{'': [
        'repo', 'folders', 'problems', 'files', 'context_files', 'missing']}),
    ('list',): run(**{'': ['sessions']}),
    ('log',): run(['--by', '--flow', '--kind', '--question', '--reason', '--text', '--waited'],
                  **{'': ['ok']}),
    ('mark-reported',): parse('marks the final report of a flow as sent: needs a done flow',
                              ['--flow', '--group']),
    ('next',): parse(f'{LIVE}: waits on a live session', ['--catch-up', '--timeout']),
    ('notifications',): parse(f'{LIVE}: `--test` sends a message', [
        '--off', '--on', '--prepare', '--test']),
    ('notify',): parse(f'{LIVE}: shows a desktop notification', ['--text']),
    ('place',): run(['--plan'], **{'': [
        'checkout', 'branch', 'default_branch', 'dirty', 'operation',
        'use_worktree', 'recommended', 'why', 'names', 'options']}),
    ('plan',): parse(f'{LIVE}: starts the plan runner', ['--desc', '--flow', '--step']),
    ('plan-rev',): run(['--by'], snapshot=['ok', 'revision', 'snapshot'],
                       diff=['revision', 'changed', 'diff', 'added', 'removed', 'check']),
    ('plan-review',): parse(f'{LIVE}: starts the plan review of the runner', ['--flow']),
    ('policy',): run(**{'': ['policy']}),
    ('probe',): parse(f'{LIVE}: the probes start processes and model calls and write session '
                      'files', ['--cli', '--from', '--report', '--stop', '--to']),
    ('publish',): parse(f'{LIVE}: pushes a branch and opens a pull request',
                        ['--body-file', '--step']),
    ('question', 'add'): run(['--decision', '--flow', '--from', '--option', '--question',
                              '--reason', '--recommend'],
                             **{'': ['qid', 'flow', 'state', 'from', 'kind', 'question', 'options',
                                     'recommended', 'reason', 'decision', 'position', 'head',
                                     'never_expires']}),
    ('question', 'answer'): run(['--by', '--reason', '--reply'], **{'': [
        'qid', 'state', 'answer']}),
    ('question', 'extend'): run(['--by'], **{'': [
        'qid', 'flow', 'state', 'never_expires', 'auto_answer_in_s']}),
    ('question', 'list'): run(['--flow'], **{'': [
        'flow', 'head', 'open', 'questions', 'open_block', 'questions[].qid',
        'questions[].state', 'questions[].default_in_s']}),
    ('question', 'shown'): run(['--notify', '--nudge'], **{'': [
        'qid', 'state', 'shown', 'text', 'already_shown']}),
    ('quota-probe',): parse(f'{LIVE}: may make one model call', ['--cli', '--session']),
    ('recommend',): run(['--prompt', '--reason', '--text'], **{'': [
        'ok', 'recommended', 'auto_answer_in_s']}),
    ('report',): parse('builds the final report of a flow: needs a finished flow',
                       ['--flow', '--group', '--text']),
    ('resume',): parse(f'{LIVE}: restarts a runner'),
    ('run',): parse(f'{LIVE}: starts the plan runner',
                    ['--flow', '--max-restarts', '--new-worktree', '--plan', '--step']),
    ('set-docs',): run(['--doc-dirs', '--docs'], **{'': ['ok']}),
    ('setup', 'check'): run(['--json', '--models'], **{'': [
        'ok', 'case', 'executor', 'models', 'choices', 'choices[].name', 'choices[].label',
        'choices[].needs', 'choices[].ready', 'choices[].missing', 'tools', 'tools[].name',
        'tools[].ok', 'tools[].fix', 'ralphex', 'ralphex.ok', 'ralphex.fix', 'configs', 'items',
        'model_problems']}),
    ('setup', 'models'): run(['--json'], **{'': [
        'choices', 'choices[].name', 'choices[].label', 'choices[].needs', 'executors']}),
    ('setup', 'repo'): run(['--classifier', '--executor', '--json', '--models', '--replace'],
                           **{'': ['ok', 'executor', 'models', 'classifier', 'changed', 'files',
                                   'files[].path', 'files[].state', 'values', 'missing',
                                   'alternative', 'note']}),
    ('setup', 'user'): run(['--init', '--json'], **{'': [
        'ok', 'path', 'exists', 'created', 'layers', 'layers[].path', 'layers[].scope',
        'layers[].exists']}),
    ('side', 'clean'): run(['--flow', '--id'], **{'': [
        'flow', 'id', 'removed', 'done', 'worktree', 'branch', 'local_branch', 'kept', 'note']}),
    ('side', 'done'): run(['--flow', '--id', '--result-file'], **{'': [
        'flow', 'already', 'id', 'state', 'work', 'route', 'done', 'result_size',
        'checkout_changed', 'result_file']}),
    ('side', 'list'): run(['--flow'], **{'': [
        'flow', 'tasks', 'tasks[].id', 'tasks[].state', 'tasks[].work', 'tasks[].route',
        'tasks[].result_file', 'tasks[].stale']}),
    ('side', 'show'): run(['--flow', '--id'], **{'': [
        'flow', 'id', 'state', 'result_size', 'secret', 'result_file', 'text', 'cut']}),
    ('side', 'start'): run(['--base', '--brief-file', '--dir', '--flow', '--host', '--repo',
                            '--worktree'], **{'': [
        'flow', 'id', 'state', 'work', 'work.kind', 'work.path', 'work.branch', 'route',
        'route.host', 'started', 'result_file', 'brief_file', 'stale', 'checkout']}),
    ('setup-check',): parse(f'{LIVE}: `--routing` calls a model and costs money',
                            ['--repo-tools', '--routing']),
    ('skip-review',): parse(f'{LIVE}: stops the external review of a live session'),
    ('status',): run(['--flow'], text=['| # | Story | State | Now |',
                                       'There are no open questions.']),
    ('stop',): parse(f'{LIVE}: stops a live session', ['--after-task', '--cancel']),
    ('timer',): run(**{'': ['ok']}),
    ('tools',): run(['--list'], **{'': [
        'ok', 'system', 'package_manager', 'repo', 'remote', 'tools', 'tools[].command',
        'tools[].name', 'tools[].group', 'tools[].needed', 'tools[].found', 'tools[].path',
        'tools[].starts', 'tools[].version', 'tools[].install']}),
    ('upgrade-wrapper',): parse('rewrites the Codex wrapper of the repository of the user'),
    ('wait',): parse(f'{LIVE}: waits on a live session', ['--timeout']),
    ('watch-status',): run(**{'': [
        'sessions', 'sessions[].session', 'sessions[].kind', 'sessions[].flow',
        'sessions[].status', 'sessions[].alive', 'sessions[].waiting', 'sessions[].needs_resume']}),
    ('watchdog', 'status'): parse(f'{LIVE}: reads and may touch the user job of the watchdog'),
    ('watchdog', 'stop'): parse(f'{LIVE}: removes the user job of the watchdog'),
}


# ---------------------------------------------------------------------------------------------
# The run: a temporary sandbox and an ordered list of steps
# ---------------------------------------------------------------------------------------------
DESIGN = ROOT / 'tests/fixtures/svtlv-design-example-converted.md'
PLAN = '# Plan\n\n## Overview\n\nx\n\n### Task 1: a\n\n- [ ] one\n- [ ] two\n'


# the programs that `doctor` and `tools` look up and start: a placeholder of each goes in front of
# the `PATH`, so a tool of the user is never found. `git` and Python stay: they are the system
PLACEHOLDERS = ('ralphex.windows', 'ralphex', 'agrouter', 'claude', 'codex', 'gh', 'glab')
LOGGED_IN = json.dumps({'loggedIn': True})


def placeholders(folder):
    """A folder with a placeholder for each tool that a check starts. Each prints a logged-in answer
    and exits 0 (as `tests/autopilot_ready.py` does)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in PLACEHOLDERS:
        if os.name == 'nt':
            (folder / f'{name}.cmd').write_bytes(f'@echo {LOGGED_IN}\r\n'.encode())
        else:
            (folder / name).write_bytes(f"#!/bin/sh\necho '{LOGGED_IN}'\n".encode())
            (folder / name).chmod(0o755)
    return str(folder)


class Scene:
    """The things that a step names: the flow, the question, the session, the plan, the config file.
    A step reads them when it runs, so a later step sees what an earlier one made."""

    def __init__(self, tmp, repo, state):
        self.tmp, self.repo, self.state = tmp, repo, state
        self.flow = self.qid = self.qid2 = self.session = self.hooked = None
        self.plan = repo / 'docs/plans/20261216-contract.md'
        self.cfg = tmp / 'cfg/ralphex.conf'
        self.evidence = tmp / 'evidence.md'
        self.setup_repo = tmp / 'setup-repo'  # a new Git repository for the `setup` steps
        self.brief = tmp / 'side-brief.md'  # the brief of the side task
        self.side = self.side_result = None  # the id and the result file of the side task


def ap_step(path, variant, argv, **extra):
    return dict(path=path, variant=variant, argv=argv, **extra)


# (command path, variant, argv of the step, how the output is read); the order is the order of the
# scenario: the flow comes first, the question needs the flow, the session needs the flow
STEPS = [
    ap_step(('--version',), 'text', lambda s: ['--version'], text=True, process=True),
    ap_step(('flow', 'start'), '', lambda s: ['flow', 'start', '--task', 'add caching']),
    ap_step(('flow', 'kind'), '', lambda s: ['flow', 'kind', '--flow', s.flow, '--kind', 'simple',
                                             '--reason', 'one story']),
    ap_step(('flow', 'status'), '', lambda s: ['flow', 'status', '--flow', s.flow]),
    ap_step(('status',), 'text', lambda s: ['status', '--flow', s.flow], text=True),
    ap_step(('flow', 'next'), 'json', lambda s: ['flow', 'next', '--flow', s.flow, '--timeout',
                                                 '1', '--json']),
    ap_step(('flow', 'next'), 'text', lambda s: ['flow', 'next', '--flow', s.flow, '--timeout',
                                                 '1'], text=True),
    ap_step(('question', 'add'), '', lambda s: [
        'question', 'add', '--flow', s.flow, '--from', 'plan-1', '--question', 'Which store?',
        '--option', 'SQLite', '--option', 'Files', '--recommend', '1', '--reason', 'fewer services',
        '--decision', 'choice']),
    ap_step(('question', 'list'), '', lambda s: ['question', 'list', '--flow', s.flow]),
    ap_step(('question', 'shown'), '', lambda s: ['question', 'shown', s.qid]),
    ap_step(('question', 'answer'), '', lambda s: ['question', 'answer', s.qid, '--choice', '1',
                                                   '--by', 'user']),
    ap_step(('question', 'extend'), '', lambda s: ['question', 'extend', s.qid2, '--by', '10m'],
            before=lambda test, s: test.second_question(s)),
    ap_step(('log',), '', lambda s: ['log', '--flow', s.flow, '--kind', 'decision', '--text',
                                     'use sqlite', '--reason', 'fewer services']),
    ap_step(('change', 'add'), '', lambda s: ['change', 'add', '--flow', s.flow, '--text',
                                              'rename the helper']),
    ap_step(('change', 'list'), '', lambda s: ['change', 'list', '--flow', s.flow]),
    ap_step(('change', 'show'), '', lambda s: ['change', 'show', f'{s.flow}.c1']),
    ap_step(('backlog', 'add'), '', lambda s: [
        'backlog', 'add', '--title', 'Fix the helper', '--slug', 'fix-helper', '--worth', 'yes',
        '--priority', 'P2', '--finding-key', 'helper-1', '--evidence-file', str(s.evidence),
        '--criterion', 'the helper works', '--flow', s.flow]),
    ap_step(('design', 'check'), '', lambda s: ['design', 'check', str(DESIGN)]),
    ap_step(('config-init',), '', lambda s: ['config-init', '--tool', 'autopilot', str(s.cfg)]),
    ap_step(('config-set',), '', lambda s: ['config-set', str(s.cfg), 'claude_args',
                                            '--value=--verbose']),
    ap_step(('config-show',), '', lambda s: ['config-show', str(s.cfg)], text=True),
    ap_step(('config-unset',), '', lambda s: ['config-unset', str(s.cfg), 'claude_args']),
    ap_step(('config-summary',), '', lambda s: ['config-summary']),
    ap_step(('config-changes',), '', lambda s: ['config-changes']),
    ap_step(('layout',), '', lambda s: ['layout']),
    ap_step(('place',), '', lambda s: ['place', '--plan', str(s.plan)]),
    ap_step(('policy',), '', lambda s: ['policy']),
    ap_step(('catalog',), '', lambda s: ['catalog']),
    ap_step(('check-plan',), '', lambda s: ['check-plan', str(s.plan)]),
    ap_step(('plan-rev',), 'snapshot', lambda s: ['plan-rev', 'snapshot', str(s.plan)]),
    ap_step(('plan-rev',), 'diff', lambda s: ['plan-rev', 'diff', str(s.plan)]),
    ap_step(('tools',), '', lambda s: ['tools']),
    ap_step(('doctor',), '', lambda s: ['doctor', '--json']),
    ap_step(('guide',), 'text', lambda s: ['guide'], text=True),
    ap_step(('timer',), '', lambda s: ['timer', '1']),
    ap_step(('ask-timer',), 'start', lambda s: ['ask-timer', 'start', '--id', 'contract-1',
                                                '--decision', 'choice', '--seconds', '1h']),
    ap_step(('ask-timer',), 'wait', lambda s: ['ask-timer', 'wait', '--id', 'contract-1', '--max',
                                               '1']),
    ap_step(('set-docs',), '', lambda s: ['set-docs', '--docs', 'README.md']),
    ap_step(('setup', 'check'), '', lambda s: ['setup', 'check', '--json', '--models', 'fixed'],
            cwd=lambda s: s.setup_repo),
    ap_step(('setup', 'models'), '', lambda s: ['setup', 'models', '--json']),
    ap_step(('setup', 'repo'), '', lambda s: [
        'setup', 'repo', '--executor', 'claude', '--models', 'fixed', '--json'],
            cwd=lambda s: s.setup_repo, before=lambda test, s: test.runner_template(s)),
    ap_step(('setup', 'user'), '', lambda s: ['setup', 'user', '--json'],
            cwd=lambda s: s.setup_repo),
    ap_step(('watch-status',), '', lambda s: ['watch-status', s.session],
            before=lambda test, s: test.waiting_session(s, 1)),
    ap_step(('list',), '', lambda s: ['list']),
    ap_step(('recommend',), '', lambda s: ['recommend', s.session, '--yes', '--reason', 'safe']),
    ap_step(('extend',), '', lambda s: ['extend', s.session, '--by', '10m'],
            before=lambda test, s: test.waiting_session(s, 2)),
    ap_step(('flow', 'list'), '', lambda s: ['flow', 'list']),
    ap_step(('hook',), 'session_start', lambda s: ['hook', 'session-start'], stdin=True,
            before=lambda test, s: test.unwatched_flow(s)),
    # the second flow, which has a claim and no session: the first one goes on with the steps
    ap_step(('flow', 'pause'), '', lambda s: ['flow', 'pause', '--flow', s.hooked, '--reason',
                                              'the contract test pauses it']),
    ap_step(('side', 'start'), '', lambda s: ['side', 'start', '--flow', s.flow, '--brief-file',
                                              str(s.brief), '--host', 'claude']),
    ap_step(('side', 'list'), '', lambda s: ['side', 'list', '--flow', s.flow]),
    ap_step(('side', 'show'), '', lambda s: ['side', 'show', '--flow', s.flow, '--id', s.side],
            before=lambda test, s: test.side_result(s)),
    ap_step(('side', 'done'), '', lambda s: ['side', 'done', '--flow', s.flow, '--id', s.side]),
    ap_step(('side', 'clean'), '', lambda s: ['side', 'clean', '--flow', s.flow, '--id', s.side]),
    ap_step(('flow', 'stop'), '', lambda s: ['flow', 'stop', '--flow', s.flow, '--reason',
                                             'the contract test ends']),
]


def has_field(data, dotted):
    """Whether `data` holds the field: `a.b` is a key of a dict, and `a[].b` is a key of each item
    of the list `a` (at least one item)."""
    head, _, rest = dotted.partition('.')
    each = head.endswith('[]')
    name = head[:-2] if each else head
    if not isinstance(data, dict) or name not in data:
        return False
    value = data[name]
    if each:
        return isinstance(value, list) and bool(value) and (
            not rest or all(has_field(item, rest) for item in value))
    return has_field(value, rest) if rest else True


def step_variants(path):
    return [step['variant'] for step in STEPS if step['path'] == path]


def doc_words():
    """The words of the documents: the names that the skills know. A field such as
    `external_review` may stand in prose as `external review`."""
    found = set()
    for path in PLUGIN.rglob('*.md'):
        found.update(re.findall(r'[A-Za-z_][A-Za-z0-9_]*', path.read_text(encoding='utf-8')))
    return found


class Sandbox(unittest.TestCase):
    """A temporary repository, state folder and home for the run of the steps."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='ap-contract-')).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.repo, cls.state, cls.bin = cls.tmp / 'repo', cls.tmp / 'state', cls.tmp / 'bin'
        for folder in (cls.repo, cls.state):
            folder.mkdir()
        cls.bin = Path(placeholders(cls.bin))
        env = {'AUTOPILOT_STATE_DIR': str(cls.state), 'AUTOPILOT_LAUNCH_METHOD': 'popen',
               'PATH': os.pathsep.join([str(cls.bin), os.environ.get('PATH', '')]),
               'AUTOPILOT_WATCHDOG': 'off', 'AUTOPILOT_WAKE': 'off', 'AUTOPILOT_NET_CHECK': 'on',
               **autopilot_ready.NO_SANDBOX_CHECK}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        cls.addClassCleanup(patch.stop)
        for name in ('AUTOPILOT_CLI', 'AUTOPILOT_NO_ROUTER', 'AGROUTER_CLASSIFIER_API_KEY',
                     'CODEX_SANDBOX_NETWORK_DISABLED'):
            os.environ.pop(name, None)
        cls.start_dir = os.getcwd()
        cls.addClassCleanup(os.chdir, cls.start_dir)
        cls.git('init', '-q', '-b', 'main')
        cls.git('config', 'user.email', 'contract@example.test')
        cls.git('config', 'user.name', 'contract')
        autopilot_ready.configs(cls.repo)
        (cls.repo / 'README.md').write_text('contract\n', encoding='utf-8')
        cls.git('add', '-A')
        cls.git('commit', '-qm', 'first')
        os.chdir(cls.repo)
        # no conductor starts here: `flow kind` records the intent and the launch is a stub
        patch = mock.patch.object(conductlaunch, 'start', side_effect=lambda flow, by: {
            'flow': flow, 'by': by, 'method': 'popen', 'pid': None})
        patch.start()
        cls.addClassCleanup(patch.stop)

    @classmethod
    def git(cls, *argv):
        return subprocess.run(['git', *argv], cwd=cls.repo, check=True, capture_output=True,
                              text=True, encoding='utf-8').stdout

    def ap(self, argv, stdin=''):
        """(exit code, stdout text, stderr text) of one command of the CLI in this process, as the
        entry file runs it (`cli.main`)."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch('sys.stdin', io.StringIO(stdin)):
            try:
                cli.main(list(argv))
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------------------------------------
# The tests
# ---------------------------------------------------------------------------------------------
class ScannerRules(unittest.TestCase):
    """The scanner reads the forms that the documents use."""

    parser = cli.build_parser()

    def scan(self, text):
        return scan_text(text, self.parser)[0]

    def test_an_inline_span_a_fenced_block_and_a_continued_line(self):
        found = self.scan(
            'Run `AP flow next --flow <flow> --timeout <s>` now.\n\n'
            '```bash\nAP log <session> --kind decision --by auto \\\n   --reason "x --fake" \\\n'
            '   --text "y"\n```\n')
        self.assertEqual(found, {
            ('flow', 'next'): {'--flow', '--timeout'},
            ('log',): {'--kind', '--by', '--reason', '--text'}})

    def test_an_inline_span_that_wraps_a_line(self):
        found = self.scan('run `AP flow start --kind simple\n--task "<plan>" --plan <file> -- '
                          '<runner flags>`. Next.')
        self.assertEqual(found, {('flow', 'start'): {'--kind', '--task', '--plan'}})

    def test_the_flags_of_the_runner_and_quoted_words_are_no_options(self):
        found = self.scan('`AP flow start --task "use --force" -- --codex --design`')
        self.assertEqual(found, {('flow', 'start'): {'--task'}})

    def test_the_text_of_a_diagram_after_an_arrow_is_no_part_of_the_command(self):
        found = self.scan('```\n task ─► AP flow start --kind complex ─► runner --design\n```')
        self.assertEqual(found, {('flow', 'start'): {'--kind'}})

    def test_a_pipe_a_value_with_a_bar_and_a_trailing_mark(self):
        found = self.scan('`AP config-init --tool agrouter|autopilot`, then `AP flow next: stop`.\n'
                          '```\nprintf x | AP config-set <path> api_key --value-stdin | head\n```')
        self.assertEqual(found, {('config-init',): {'--tool'}, ('flow', 'next'): set(),
                                 ('config-set',): {'--value-stdin'}})

    def test_a_group_alone_and_a_word_of_prose_are_no_command(self):
        found, unknown = scan_text('`AP flow` and `AP commands` and `AP flow nextt` and '
                                   '`AP policy again`', self.parser)
        self.assertEqual(found, {('policy',): set()})
        self.assertEqual(unknown, ['flow', 'commands', 'flow nextt'])

    def test_the_version_option_of_the_command(self):
        for form in ('`autopilot --version` prints it', 'run `AP --version` first'):
            self.assertEqual(scan_text(form, self.parser), ({('--version',): set()}, []))

    def test_text_outside_code_is_not_read(self):
        self.assertEqual(self.scan('The AP flow next command and AP log are plain words.'), {})


class TheDocumentsMatchTheContract(unittest.TestCase):
    """A new use in a document needs a new entry; a dead entry goes."""

    parser = cli.build_parser()

    @classmethod
    def setUpClass(cls):
        cls.found, cls.files, cls.unknown = scan_plugin(cls.parser)

    def test_the_scanner_finds_the_commands_of_the_plugin(self):
        self.assertGreater(len(self.found), 60)
        for path in (('flow', 'next'), ('question', 'add'), ('config-set',), ('doctor',),
                     ('hook',), ('--version',), ('watchdog', 'status'), ('decide', 'start'),
                     ('design', 'check'), ('change', 'add'), ('backlog', 'add')):
            self.assertIn(path, self.found)
        self.assertEqual(self.files[('hook',)], {'hooks/hook.sh'})
        self.assertIn('scripts/find_cli.py', self.files[('--version',)])
        self.assertIn('--timeout', self.found[('flow', 'next')])

    def test_each_form_of_the_documents_names_a_command_of_the_cli(self):
        """A command that a document names and the CLI lacks is a break. The one word that is no
        command: `AP commands`, the label of a diagram in control.md."""
        names_none = {name: [form for form in forms if form not in NOT_COMMANDS]
                      for name, forms in self.unknown.items()}
        self.assertEqual({name: forms for name, forms in names_none.items() if forms}, {})

    def test_each_command_of_the_documents_is_in_the_contract(self):
        missing = {' '.join(path): sorted(self.files[path]) for path in self.found
                   if path not in CONTRACT}
        self.assertEqual(missing, {}, 'add an entry to CONTRACT for each command')

    def test_each_option_of_the_documents_is_in_the_contract(self):
        missing = {' '.join(path): sorted(options - set(CONTRACT[path]['options']))
                   for path, options in self.found.items()
                   if path in CONTRACT and options - set(CONTRACT[path]['options'])}
        self.assertEqual(missing, {}, 'add each option to the entry of its command')

    def test_each_entry_and_each_option_of_the_contract_is_used(self):
        unused = sorted(' '.join(path) for path in CONTRACT if path not in self.found)
        self.assertEqual(unused, [], 'no document uses these commands: remove the entries')
        dead = {' '.join(path): sorted(set(entry_['options']) - self.found[path])
                for path, entry_ in CONTRACT.items()
                if path in self.found and set(entry_['options']) - self.found[path]}
        self.assertEqual(dead, {}, 'no document uses these options: remove them')


def hook_events():
    """The events that `hooks.json` passes to `hook.sh`. A group of another script passes none."""
    data = json.loads(HOOKS_JSON.read_text(encoding='utf-8'))['hooks']
    found = (re.search(r'hook\.sh"? (\S+)$', group['hooks'][0]['command'])
             for groups in data.values() for group in groups)
    return [match[1] for match in found if match]


class TheEntries(unittest.TestCase):
    """The rules of the table itself."""

    def test_each_entry_has_a_mode_and_a_parse_entry_has_a_reason(self):
        for path, item in CONTRACT.items():
            with self.subTest(command=' '.join(path)):
                self.assertIn(item['mode'], ('run', 'parse'))
                self.assertEqual(item['options'], sorted(set(item['options'])))
                if item['mode'] == 'parse':
                    self.assertTrue((item['why'] or '').strip(), 'a parse entry needs a reason')
                    self.assertEqual(item['fields'], {})
                else:
                    self.assertIsNone(item['why'])
                    self.assertTrue(item['fields'], 'a run entry lists the fields that it checks')

    def test_a_command_that_the_test_can_run_is_never_parse_only(self):
        for path in sorted(RUN_COMMANDS):
            with self.subTest(command=' '.join(path)):
                self.assertIn(path, CONTRACT)
                self.assertEqual(CONTRACT[path]['mode'], 'run')
        for path, item in CONTRACT.items():
            if item['mode'] == 'run':
                self.assertIn(path, RUN_COMMANDS, f'{path}: list the command in RUN_COMMANDS')

    def test_each_run_entry_has_a_step_for_each_of_its_variants(self):
        for path, item in CONTRACT.items():
            if item['mode'] == 'run':
                with self.subTest(command=' '.join(path)):
                    self.assertEqual(sorted(step_variants(path)),
                                     sorted(item['fields']), 'one step for each variant')
        for step in STEPS:
            self.assertEqual(CONTRACT[step['path']]['mode'], 'run', step['path'])

    def test_the_fields_are_names_that_the_documents_know(self):
        """A field of the contract is one that the skills read: its name is in the documents. The
        output of a text step has no fields: its entries are words of the text."""
        known = doc_words()
        texts = {(step['path'], step['variant']) for step in STEPS if step.get('text')}
        for path, item in CONTRACT.items():
            for variant, fields in item['fields'].items():
                if (path, variant) in texts:
                    continue
                for name in fields:
                    for part in re.split(r'\.', name.replace('[]', '')):
                        with self.subTest(command=' '.join(path), field=name):
                            self.assertTrue(
                                part in known or part in HOST_FIELDS
                                or all(word in known for word in part.split('_')),
                                f'`{part}` is in no document')


class EachEntryParses(unittest.TestCase):
    """Each command and option of the contract parses with the real parser."""

    parser = cli.build_parser()

    def sample(self, action):
        """A value that the action accepts: its first choice, else a word that its type takes."""
        if action.choices:
            return next(iter(action.choices))
        for text in ('x', '1', 'planner'):
            try:
                if action.type is not None:
                    action.type(text)
                return text
            except (ValueError, TypeError, argparse.ArgumentTypeError):
                continue
        raise AssertionError(f'no sample value for {action.option_strings}')

    def argv_of(self, path, options):
        """The words of a call: the command, each necessary argument, and each named option. Two
        options of one exclusive group never go together: the first one that is named wins, and a
        required group with none named gets its first option."""
        if path == ('--version',):
            return ['--version']
        parser = leaf(self.parser, path)
        words, wanted, taken = list(path), set(options), []
        by_group = {}
        for group in parser._mutually_exclusive_groups:
            for action in group._group_actions:
                by_group[action] = group
        for action in parser._actions:
            if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
                continue
            if not action.option_strings:  # a positional word
                if action.nargs in ('?', '*') and not action.required:
                    continue
                words.append(self.sample(action))
                continue
            group = by_group.get(action)
            named = bool(set(action.option_strings) & wanted)
            if group is not None:
                if group in taken:
                    continue
                first = next((a for a in group._group_actions
                              if set(a.option_strings) & wanted), None)
                if first is None and not group.required:
                    continue
                if first is not None and first is not action:
                    continue  # the named option of this group comes in its own turn
                taken.append(group)
            elif not (action.required or named):
                continue
            flag = sorted(set(action.option_strings) & wanted or action.option_strings)[0]
            if action.nargs == 0:
                words.append(flag)
            else:
                words += [flag, self.sample(action)]
        return words

    def test_each_command_and_option_parses_and_names_a_function(self):
        for path, item in CONTRACT.items():
            with self.subTest(command=' '.join(path)):
                if path == ('--version',):
                    with self.assertRaises(SystemExit) as stop, \
                            contextlib.redirect_stdout(io.StringIO()):
                        self.parser.parse_args(['--version'])
                    self.assertEqual(stop.exception.code, 0)
                    continue
                known = {name for action in leaf(self.parser, path)._actions
                         for name in action.option_strings}
                self.assertEqual(sorted(set(item['options']) - known), [],
                                 'an option that the parser does not know')
                for options in [item['options']] + [[name] for name in item['options']]:
                    for words in ([['hook', event] for event in hook_events()]
                                  if path == ('hook',) else [self.argv_of(path, options)]):
                        with self.subTest(argv=' '.join(words)):
                            self.assertTrue(callable(self.parser.parse_args(words).fn))

    def test_a_wrong_option_does_not_parse(self):
        """The check has teeth: an unknown option and a missing necessary option fail."""
        for argv in (['flow', 'next', '--flow', 'x', '--no-such-option'],
                     ['flow', 'next', '--timeout', '1'], ['no-such-command']):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stop:
                    self.parser.parse_args(argv)
                self.assertEqual(stop.exception.code, 2)


class EachRunEntryRuns(Sandbox):
    """The steps run in order against the CLI, and the output has the fields of the contract."""

    def setUp(self):
        self.scene = Scene(self.tmp, self.repo, self.state)
        self.scene.cfg.parent.mkdir(exist_ok=True)
        self.scene.evidence.write_text('The helper breaks on an empty list.\n', encoding='utf-8')
        self.scene.brief.write_text('Count the open tasks of the plan.\n', encoding='utf-8')
        self.scene.plan.parent.mkdir(parents=True, exist_ok=True)
        self.scene.plan.write_text(PLAN, encoding='utf-8')

    def dead_pid(self):
        """The pid of a process that has ended. No step may signal a live process of the test run:
        the pid of this process or of a parent would stop the tests, and a shell with them."""
        done = subprocess.Popen([sys.executable, '-c', 'pass'])
        done.wait()
        return done.pid

    def waiting_session(self, scene, prompt=1):
        """A runner session that waits on a yes/no prompt, as the supervisor writes its files. It
        names no flow and a dead pid: `flow stop` and `stop` reach no live process through it."""
        sdir = scene.state / 'sessions' / '20261216-100000-run-0001'
        (sdir / 'inbox').mkdir(parents=True, exist_ok=True)
        common.write_json(sdir / 'session.json', {
            'kind': 'run', 'repo': str(scene.repo), 'owner': None, 'queue_prompts': True,
            'target': 'docs/plans/20261216-contract.md'})
        common.write_json(sdir / 'state.json', {
            'status': 'waiting', 'pid': self.dead_pid(), 'seq': prompt, 'events': [],
            'started': common.now(),
            'waiting': {'id': prompt, 'kind': 'yesno', 'question': f'Go on ({prompt})?',
                        'options': ['yes', 'no'], 'phase': 'run'}})
        scene.session = sdir.name

    def side_result(self, scene):
        """The subagent wrote its result as its last act, and the file is older than the quiet time
        of the driver (`side.QUIET_S`), so `side show` reads it."""
        path = Path(scene.side_result)
        path.write_text('There are 2 open tasks.\n', encoding='utf-8')
        old = common.now() - 60
        os.utime(path, (old, old))

    def second_question(self, scene):
        """A new open question (the first one is answered) for the step that moves its deadline."""
        code, out, err = self.ap(['question', 'add', '--flow', scene.flow, '--from', 'plan-1',
                                  '--question', 'Which cache?', '--option', 'Memory', '--option',
                                  'Disk', '--recommend', '1', '--reason', 'fast', '--decision',
                                  'choice'])
        self.assertEqual(code, 0, f'{out} {err}')
        scene.qid2 = json.loads(out)['qid']

    def unwatched_flow(self, scene):
        """A second flow with an active claim and no chat that watches it: only such a flow makes
        the hook speak. (The first flow was watched by `flow next` a moment ago.)"""
        scene.hooked = flows.start_flow('simple', 'cache the lists', str(scene.repo))['flow']
        flows.claim(scene.hooked, 'plan-1', 'plan')

    def runner_template(self, scene):
        """The placeholder of the plan runner writes the config template into the folder that
        `--dump-defaults` names (`setup repo` makes the full file from it) and prints the logged-in
        answer for anything else."""
        template = scene.tmp / 'ralphex-template.config'
        shutil.copyfile(ROOT / 'tests/fixtures/ralphex-template.config', template)
        for name in ('ralphex.windows', 'ralphex'):
            if os.name == 'nt':
                body = (f'@if "%1"=="--dump-defaults" (mkdir "%2" & copy "{template}" "%2\\config") '
                        f'else (echo {LOGGED_IN})\r\n').encode()
                (self.bin / f'{name}.cmd').write_bytes(body)
            else:
                body = (f"#!/bin/sh\nif [ \"$1\" = --dump-defaults ]; then mkdir -p \"$2\"; "
                        f"cp '{template}' \"$2/config\"; else echo '{LOGGED_IN}'; fi\n").encode()
                (self.bin / name).write_bytes(body)
                (self.bin / name).chmod(0o755)

    def enter(self, folder):
        """Go into a new Git repository of the test (made once): a `setup` step writes its configs
        there, never into the repository of the other steps."""
        folder = Path(folder)
        if not folder.exists():
            folder.mkdir()
            subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=folder, check=True,
                           capture_output=True)
        os.chdir(folder)

    def remember(self, step, scene, data):
        """What a later step needs from the output of this one."""
        if step['path'] == ('flow', 'start'):
            scene.flow = data['flow']
        if step['path'] == ('question', 'add'):
            scene.qid = data['qid']
        if step['path'] == ('side', 'start'):
            scene.side, scene.side_result = data['id'], data['result_file']

    def test_each_step_runs_and_gives_its_fields(self):
        scene, seen = self.scene, set()
        for step in STEPS:
            name = ' '.join(step['path']) + (f" [{step['variant']}]" if step['variant'] else '')
            with self.subTest(step=name):
                if step.get('before'):
                    step['before'](self, scene)
                if step.get('cwd'):
                    self.enter(step['cwd'](scene))
                argv = step['argv'](scene)
                stdin = ''
                if step.get('stdin'):
                    stdin = json.dumps({'session_id': 'chat-1', 'cwd': str(scene.repo)})
                if step.get('process'):
                    done = subprocess.run(
                        [sys.executable, str(common.SCRIPT), *argv], cwd=str(scene.repo),
                        capture_output=True, text=True, encoding='utf-8', timeout=60)
                    code, out, err = done.returncode, done.stdout, done.stderr
                else:
                    code, out, err = self.ap(argv, stdin)
                self.assertEqual(code, 0, f'{argv}: {out} {err}')
                fields = CONTRACT[step['path']]['fields'][step['variant']]
                if step.get('text'):
                    for text in fields:
                        self.assertIn(text.replace('{flow}', str(scene.flow)), out)
                    self.assertFalse(out.lstrip().startswith('{'), out[:80])
                else:
                    data = json.loads(out)
                    for field in fields:
                        self.assertTrue(has_field(data, field), f'{field} is not in {out[:500]}')
                    self.remember(step, scene, data)
                seen.add((step['path'], step['variant']))
                os.chdir(self.repo)
                if step['path'] == ('flow', 'start'):
                    self.assertTrue(data['env'].startswith('AUTOPILOT_STATE_DIR='))
                    self.assertEqual(Path(data['state_root']).resolve(), scene.state.resolve())
                if step['path'] == ('flow', 'kind'):
                    self.assertEqual((data['kind'], data['stage']), ('simple', 'plan'))
                if step['path'] == ('hook',):
                    found = data['hookSpecificOutput']
                    self.assertEqual(found['hookEventName'], 'SessionStart')
                    self.assertIn(scene.hooked, found['additionalContext'])
        wanted = {(path, variant) for path, item in CONTRACT.items() if item['mode'] == 'run'
                  for variant in item['fields']}
        self.assertEqual(seen, wanted)

    def test_the_run_starts_no_tool_of_the_user_and_touches_no_real_state_or_home(self):
        """Each tool that a check starts is a placeholder, the state folder is the temporary one,
        and the home and the switches are those of the fence."""
        for name in PLACEHOLDERS:
            with self.subTest(tool=name):
                self.assertEqual(Path(shutil.which(name)).parent, self.bin)
        self.assertEqual(os.environ['AUTOPILOT_STATE_DIR'], str(self.state))
        self.assertTrue(Path(os.environ['HOME']).name.startswith('ap-home-'))
        self.assertTrue(Path(os.environ['AUTOPILOT_MIRROR_FENCE']).name.startswith('ap-fence-'))
        self.assertEqual((os.environ['AUTOPILOT_WAKE'], os.environ['AUTOPILOT_WATCHDOG']),
                         ('off', 'off'))
        self.assertEqual(os.environ['AUTOPILOT_LAUNCH_METHOD'], 'popen')
        self.assertFalse([name for name in os.environ if name.startswith('ORCA_')])
        self.assertFalse(shutil.which('orca'))


class TheCheckoutCliIsInTheRange(unittest.TestCase):
    """The CLI that this repository builds is one that the plugin of this repository accepts."""

    def test_the_checkout_cli_answers_version_inside_the_range_of_the_plugin(self):
        done = subprocess.run([sys.executable, str(common.SCRIPT), '--version'],
                              capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        version = find_cli.parse_version(done.stdout)
        self.assertIsNotNone(version, done.stdout)
        accepted = json.loads(RANGE_FILE.read_text(encoding='utf-8'))['cli']
        self.assertEqual(find_cli.state_of(version, find_cli.parse_range(accepted)), 'inside',
                         f'{done.stdout.strip()} is outside {accepted}')

    def test_the_version_line_is_the_one_that_the_finder_reads(self):
        done = subprocess.run([sys.executable, str(common.SCRIPT), '--version'],
                              capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertRegex(done.stdout, r'^autopilot \d+\.\d+\.\d+\r?\n$')


if __name__ == '__main__':
    unittest.main()

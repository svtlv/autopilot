#!/usr/bin/env python3
"""Make the 2.2.1 fixture: a state folder that the real 2.2.1 driver wrote.

    python3 scripts/make_legacy_fixture.py --source <cc-stuff checkout> --out <new folder>

The old driver is the commit 05cea83 of cc-stuff, the last one of the plugin 2.2.1. The script reads
it with `git archive` into its own new temporary folder. It never writes the checkout. Then it runs
the driver there with the isolation variables of "Autopilot Test Isolation" (AGENTS.md) and with
fake `claude`, `ralphex`, `gh` and `ssh` programs. It calls no real model, runner or GitHub.

The old driver makes these parts, each one with its own commands and processes:

    the watchdog       `watchdog run`, then a kill; `watchdogjob.save_job` writes its job.json
    the finished flow  a SIMPLE flow from its plan to its pull request, then `report`
    the active flow    a SIMPLE flow that waits for the answer of a plan draft. Then a kill of the
                       conductor and of the plan session
    the pending        a second active flow: its decision model never writes `result.json`. Then a
    decision           kill of each process

The result has no path, pid or process token of this computer: each path starts with a token
(`tests/legacy_state.py` lists them), and each pid and process token is a fixed dead one. The
`job_sha` of a decision is the one of its job file with the tokens. All else is as the old driver
wrote it.

    <out>/state/         the state folder
    <out>/repo/          the files that the old driver left in the repository with no commit
    <out>/check_221.py   the job check of the 2.2.1 watchdog, cut out of the commit word for word
    <out>/README.md      the commit, the rebuild command and the tokens
    <out>/MANIFEST.json  the flows, the ignore rules of the repository, the empty folders, and each
                         file with its sha256

It runs on macOS and Linux, because it ends the processes with signals.
"""
import argparse
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
import legacy_state  # noqa: E402  (the tokens and the repository: the loader uses the same)

COMMIT = '05cea83'
PLUGIN = 'autopilot'  # the folder of the plugin in cc-stuff
SCRIPTS = f'{PLUGIN}/skills/autopilot/scripts'
JOB_MODULE = f'{SCRIPTS}/autopilot_driver/watchdogjob.py'
# the functions of the job check; each name of the module that they use comes with them
CHECK_NAMES = ('version_key', 'own_job', 'read_job', 'owner', 'outdated', 'needs_ensure',
               'save_job')
# what the old module took from its package: a test sets these attributes
CHECK_ATTRIBUTES = ('common', 'plugin_version')

WAIT_S = 90
DEAD_PID = 2147483646  # no system gives this pid
DEAD_TOKEN = 'a process of 2.2.1 that is gone'
PID_KEYS = ('pid', 'child_pid', 'supervisor_pid')
TOKEN_KEYS = ('pid_token', 'child_token', 'token', 'proc')  # of a session, a record and a lock
PLAN = 'docs/plans/20261201-cache.md'
PLACE = 'Implement in a new branch'  # the start of an option of the implement question
PLAN_TEXT = '''# Plan: Add the cache

## Overview
The reader gets a cache. It is fast.

### Task 1: the store

**Files:**
- Create: `src/cache.py`

- [ ] add the store
- [ ] write tests
'''

# the plan runner: `--plan` asks one planner question and shows a draft, a run commits its work
RUNNER = f'''\
import os, shutil, subprocess, sys
from pathlib import Path
args = [a for a in sys.argv[1:] if a != '--no-color']
if args == ['--version']:
    print('ralphex v1.7.0-windows.8')
    sys.exit(0)


def git(*argv):
    return subprocess.run(['git', *argv], check=True, capture_output=True, text=True).stdout


def out(text, end='\\n'):
    print(text, end=end, flush=True)


plan = Path({PLAN!r})
if '--plan' in args:
    out('--- plan iteration 1 ---')
    subprocess.run([shutil.which('fzf'), '--prompt', 'Which cache backend?: ', '--height', '10'],
                   input='Redis\\nIn-memory, local\\nOther (type your own answer)\\n', text=True,
                   capture_output=True)
    out('Enter your answer: ', end='')
    sys.stdin.readline()
    text = {PLAN_TEXT!r}
    out('\\n━━━ Plan Draft ━━━\\n' + text + '━━━━━━━━━━━━━━━━━━\\n')
    out('Review the plan draft')
    for n, option in enumerate(('Accept', 'Revise', 'Interactive review', 'Reject'), 1):
        out(f'  {{n}}) {{option}}')
    out('Enter number (1-4): ', end='')
    if sys.stdin.readline().strip() != '1':
        sys.exit(1)
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(text, encoding='utf-8')
    out('plan creation completed in 1s, created ' + plan.as_posix())
    sys.exit(0)
branch = args[args.index('--branch') + 1]
if git('branch', '--show-current').strip() != branch:
    git('checkout', '-q', '-b', branch)
out('--- task iteration 1 ---')
Path('src').mkdir(exist_ok=True)
Path('src/cache.py').write_text('cache = {{}}\\n')
done = plan.parent / 'completed' / plan.name
done.parent.mkdir(parents=True, exist_ok=True)
done.write_text(plan.read_text(encoding='utf-8').replace('- [ ]', '- [x]'), encoding='utf-8')
plan.unlink()
git('add', '-A')
git('commit', '-qm', 'feat: add the cache')
'''

# the decision model: it answers the planner question and gives the draft to the user. With
# FAKE_MODEL_HANGS it never writes a result
MODEL = '''\
import json, os, re, shlex, subprocess, sys, time
from pathlib import Path
if '--version' in sys.argv:
    print('cli 0.169.0')
    sys.exit(0)
if 'auth' in sys.argv:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)
if os.environ.get('FAKE_MODEL_HANGS'):
    time.sleep(3600)


def find(pattern, text):
    return re.search(pattern, text, re.M).groups()


def run(args):
    return subprocess.run(args, check=True, capture_output=True, encoding='utf-8').stdout


[path] = find('job file (.+) and do exactly', ' '.join(sys.argv))
job = Path(path).read_text(encoding='utf-8')
result = {'outcome': 'answered', 'summary': 'the local store needs no new service'}
if '- review: draft' in job.splitlines():
    [command] = find('^- `(.+ question add --flow .+)`$', job)
    added = run(shlex.split(command.replace('<N>', '1').replace('<one line>', 'confirm the scope')))
    result = {'outcome': 'asked', 'summary': 'the user confirms the scope',
              'qid': json.loads(added)['qid']}
else:
    [session], [prompt] = find('^- session: (.+)$', job), find('^- prompt: (.+)$', job)
    driver = find('^- `"(.+?)" "(.+?)" answer`$', job)
    run([*driver, 'answer', session, '--prompt', prompt, '--choice', '2', '--by', 'agent',
         '--reason', 'no new service'])
[target] = find('Write exactly one JSON object to `(.+)`:$', job)
Path(target).write_text(json.dumps(result), encoding='utf-8')
'''

# GitHub: no open request, and one request that `pr create` makes
GH = '''\
import json, sys
url, args = 'https://github.com/o/r/pull/1', sys.argv[1:]
if args[:2] == ['pr', 'list']:
    print('[]')
elif args[:2] == ['pr', 'create']:
    print(url)
elif args[:2] == ['pr', 'view']:
    sys.exit(1)
'''

# ssh: it serves the bare remote for each repository
SSH = '''\
import subprocess, sys
if sys.argv[1] == '-G':
    print('hostname ' + sys.argv[-1].split('@')[-1])
    sys.exit(0)
service = sys.argv[-1].split()[0].replace('git-', '', 1)
sys.exit(subprocess.call(['git', service, REMOTE]))
'''

README = '''\
# The 2.2.1 Fixture

A state folder that the real 2.2.1 driver made: `cc-stuff` at `{commit}`.
`scripts/make_legacy_fixture.py` ran that driver once with fake programs. Do not edit a file here: a
test compares each file with `MANIFEST.json`.

Build it again into a new folder, then replace this folder with it:

```bash
python3 scripts/make_legacy_fixture.py --source <cc-stuff checkout> --out <new folder>
```

Add it with `git add -f`, because `.gitignore` ignores `*.log` and `*.pid`.

| Path | What it holds |
|---|---|
| `state/` | The state folder: a finished flow, an active flow, a flow with a pending decision, and the files of a dead watchdog |
| `repo/` | The files that the old driver left in the repository with no commit |
| `check_221.py` | The job check of the 2.2.1 watchdog, word for word |
| `MANIFEST.json` | The flow ids, the ignore rules that the old driver added to the repository, the empty folders (Git does not keep them) and the sha256 of each file |

Each path starts with a token. `restore` in `tests/legacy_state.py` replaces it:

| Token | Path |
|---|---|
| `@STATE@` | The state folder |
| `@REPO@` | The repository of the flows |
| `@OLD_PLUGIN@` | The folder of the 2.2.1 plugin |
| `@HOME@` | The home folder |
| `@WORKSPACES@` | The folder of the worktrees |
| `@BIN@` | The folder of the programs `claude`, `ralphex`, `gh` and `ssh` |
| `@PYTHON@` | The Python that ran the driver |

Each process of the fixture is dead: its pid is `{pid}` and its start token is `{token}`.
The `job_sha` of a decision is the sha256 of its `job.md`. `restore` changes both together.
'''


class Build:
    """One run of the old driver in the temp folder `base`."""

    def __init__(self, base, source):
        self.base = Path(os.path.realpath(base))
        self.state, self.repo, self.home, self.bin = (
            self.base / name for name in ('state', 'repo', 'home', 'bin'))
        self.remote, self.old = self.base / 'remote.git', self.base / 'source'
        self.commit = self.export(source)
        self.plugin = self.old / PLUGIN
        self.driver = self.old / SCRIPTS / 'autopilot.py'
        self.python = sys.executable
        self.env = self.environment()
        legacy_state.make_repository(self.repo, self.remote, self.env)
        self.git('remote', 'set-url', 'origin', 'git@github.com:o/r.git')

    def export(self, source):
        """Read the old plugin out of the checkout; the full id of its commit."""
        def git(*args):
            return subprocess.run(['git', '-C', str(source), *args], check=True,
                                  stdout=subprocess.PIPE).stdout
        with tarfile.open(fileobj=io.BytesIO(git('archive', COMMIT, PLUGIN))) as archive:
            safe = {'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}
            archive.extractall(self.old, **safe)
        return git('rev-parse', f'{COMMIT}^{{commit}}').decode('ascii').strip()

    def environment(self):
        """A clean environment: the fake programs, a temporary home and each test-only switch.
        Nothing of the chat or of the configs of this computer is in it."""
        for folder in (self.home, self.bin, self.base / 'tmp', self.base / 'fence'):
            folder.mkdir()
        (self.home / '.gitconfig').write_text('[maintenance]\n\tauto = false\n[gc]\n\tauto = 0\n',
                                              encoding='utf-8')
        for name, text in (('ralphex', RUNNER), ('claude', MODEL), ('gh', GH),
                           ('ssh', SSH.replace('REMOTE', repr(str(self.remote))))):
            path = self.bin / name
            path.write_text(f'#!{self.python}\n{text}', encoding='utf-8')
            path.chmod(0o755)
        config = self.home / '.config'
        folders = dict.fromkeys([str(self.bin), str(Path(shutil.which('git')).parent), '/usr/bin',
                                 '/bin', '/usr/sbin', '/sbin'])
        return {
            'PATH': os.pathsep.join(folders), 'LANG': 'en_US.UTF-8', 'PYTHONUTF8': '1',
            'PYTHONDONTWRITEBYTECODE': '1', 'TMPDIR': str(self.base / 'tmp'),
            'HOME': str(self.home), 'USERPROFILE': str(self.home),
            'CODEX_HOME': str(self.home / '.codex'),
            'AGROUTER_CONFIG_DIR': str(config / 'agrouter'),
            'RALPHEX_CONFIG_DIR': str(config / 'ralphex'),
            'AUTOPILOT_CONFIG': str(config / 'autopilot/config'),
            'AUTOPILOT_STATE_DIR': str(self.state),
            'AUTOPILOT_MIRROR_FENCE': str(self.base / 'fence'),
            'AUTOPILOT_WATCHDOG': 'off', 'AUTOPILOT_WAKE': 'off', 'AUTOPILOT_NET_CHECK': 'on',
            'AUTOPILOT_LAUNCH_METHOD': 'popen', 'AUTOPILOT_SLEEP_GUARD': 'off',
            'AUTOPILOT_NO_ROUTER': '1', 'AUTOPILOT_CLI': str(self.bin / 'ralphex'),
            'AUTOPILOT_CODEX_LOGIN_OK': '1', 'RALPHEX_DOCKER': '1',  # no Codex sandbox check
            'AUTOPILOT_CONDUCT_POLL_S': '0.1', 'AUTOPILOT_BACKOFF': '0',
            'GIT_SSH_COMMAND': str(self.bin / 'ssh'), 'GIT_SSH_VARIANT': 'ssh',
            **legacy_state.GIT_ENV}

    def git(self, *args):
        return legacy_state.git(self.repo, *args, env=self.env)

    def ap(self, *args, **env):
        """Run one command of the old driver; its last line as JSON."""
        res = subprocess.run([self.python, str(self.driver), *args], cwd=self.repo,
                             env={**self.env, **env}, capture_output=True, encoding='utf-8')
        if res.returncode:
            raise SystemExit(f"{' '.join(args)} failed:\n{res.stdout}{res.stderr}")
        return json.loads(res.stdout.strip().splitlines()[-1])

    # the processes ------------------------------------------------------------------------------

    def processes(self):
        """The pids of each process that names the temp folder in its command."""
        out = subprocess.run(['ps', '-axww', '-o', 'pid=,command='], check=True,
                             capture_output=True, encoding='utf-8', errors='replace').stdout
        rows = (line.split(None, 1) for line in out.splitlines())
        return [int(row[0]) for row in rows
                if len(row) == 2 and str(self.base) in row[1] and int(row[0]) != os.getpid()]

    def kill(self):
        """End each process of the temp folder at once, as a lost computer does."""
        end = time.monotonic() + WAIT_S
        while True:
            found = self.processes()
            if not found:
                return
            if time.monotonic() > end:
                raise SystemExit(f'these processes do not end: {found}')
            for pid in found:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            time.sleep(0.2)

    def wait_for(self, test, what):
        """The value of test() as soon as it has one."""
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            value = test()
            if value:
                return value
            time.sleep(0.1)
        raise SystemExit(f'no {what} in {WAIT_S} s')

    # what the old driver makes ------------------------------------------------------------------

    def read(self, *parts):
        """A JSON file of the state folder, or an empty dict while it is not there."""
        try:
            return json.loads(self.state.joinpath(*parts).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def open_questions(self, flow):
        return [q for q in self.ap('question', 'list', '--flow', flow)['questions']
                if q['state'] == 'open']

    def watchdog(self):
        """The files of a watchdog that a kill ended, and its job record."""
        code = ('import sys\nfrom autopilot_driver import watchdogjob as job\n'
                'root = sys.argv[1]\njob.common.write_json(job.home(root) / "env.json", '
                'job.login_env(root))\njob.save_job(root, job.own_job(), "launchd")\n')
        self.state.mkdir()
        # the entry file puts its folder on the path; this code needs it too
        subprocess.run([self.python, '-c', code, str(self.state)], check=True, cwd=self.repo,
                       env={**self.env, 'PYTHONPATH': str(self.driver.parent)})
        with (self.state / 'watchdog/output.log').open('wb') as out:
            subprocess.Popen([self.python, str(self.driver), 'watchdog', 'run', '--root',
                              str(self.state)], env=self.env, stdout=out, stderr=out,
                             start_new_session=True)
        self.wait_for(lambda: self.read('watchdog/run.lock') and self.read('watchdog/state.json'),
                      'check of the watchdog')
        self.kill()

    def begin(self, task, *args, **env):
        """`flow start` of a SIMPLE flow: its conductor runs when the command ends."""
        return self.ap('flow', 'start', '--kind', 'simple', '--task', task, *args, **env)['flow']

    def finished(self):
        """A flow from its plan to its pull request, with its report."""
        plan = self.repo / PLAN
        plan.parent.mkdir(parents=True)
        plan.write_text(PLAN_TEXT, encoding='utf-8')
        flow = self.begin('add the cache', '--plan', PLAN)
        [question] = self.wait_for(lambda: self.open_questions(flow), 'implement question')
        [choice] = [n for n, option in enumerate(question['options'], 1)
                    if option.startswith(PLACE)]
        self.ap('question', 'answer', question['qid'], '--choice', str(choice), '--by', 'user')
        self.wait_for(lambda: self.read('flows', flow, 'flow.json').get('state') == 'done',
                      'end of the flow')
        self.wait_for(lambda: not self.processes(), 'end of the processes of the flow')
        self.ap('report', '--flow', flow)  # what the chat does at the end of a flow
        self.ap('mark-reported', '--flow', flow)
        branch = self.git('branch', '--show-current')
        self.git('checkout', '-q', legacy_state.BRANCH)  # the next flow starts as this one did
        self.git('branch', '-D', branch)
        self.git('clean', '-qfdx')
        return flow

    def active(self):
        """A flow that waits for the user, then loses its conductor and its plan session."""
        flow = self.begin('add a faster cache')
        self.wait_for(lambda: self.open_questions(flow), 'question about the plan draft')
        self.wait_for(lambda: self.decision(flow, 'd2').get('state') == 'settled',
                      'end of the decision about the draft')
        self.kill()
        return flow

    def decision(self, flow, did):
        return self.read('flows', flow, 'decisions', did, 'decision.json')

    def deciding(self):
        """A flow whose decision model is lost before it writes a result; (flow, decision ref)."""
        flow = self.begin('add a shared cache', FAKE_MODEL_HANGS='1')

        def model():
            """The decision when its model runs."""
            rec = self.decision(flow, 'd1')
            session = (rec.get('starts') or [{}])[-1].get('session')
            runs = session and self.read('sessions', session, 'state.json').get('child_pid')
            return rec if runs and rec.get('state') == 'running' else None
        rec = self.wait_for(model, 'decision model')
        self.kill()
        return flow, rec['ref']

    # the result ---------------------------------------------------------------------------------

    def plain(self, text):
        """text with tokens for the paths and fixed values for the pids and process tokens."""
        for path, token in ((self.state, '@STATE@'), (self.repo, '@REPO@'),
                            (self.plugin, '@OLD_PLUGIN@'), (self.home, '@HOME@'),
                            (self.base / 'workspaces', '@WORKSPACES@'), (self.bin, '@BIN@'),
                            (self.python, '@PYTHON@')):
            text = text.replace(str(path), token)
        text = re.sub(rf'"({"|".join(PID_KEYS)})"(:\s*)\d+', rf'"\1"\g<2>{DEAD_PID}', text)
        text = re.sub(rf'"({"|".join(TOKEN_KEYS)})"(:\s*)"[^"]*"', rf'"\1"\g<2>"{DEAD_TOKEN}"',
                      text)
        if str(self.base) in text or str(Path.home()) in text:
            raise SystemExit(f'a path of this computer has no token:\n{text}')
        return text

    def copy_state(self, out):
        """Copy the state folder with `plain`. A link or a special file is an error."""
        files, jobs = {}, {}
        for path in sorted(self.state.rglob('*')):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise SystemExit(f'{path} is no plain file')
            target = out / path.relative_to(self.state)
            if path.is_dir():
                target.mkdir(parents=True)
                continue
            raw = path.read_bytes()
            files[target] = self.plain(raw.decode('utf-8'))
            if path.name == 'job.md':
                jobs[legacy_state.sha256(raw)] = legacy_state.sha256(files[target].encode('utf-8'))
        for target, text in files.items():
            for old, new in jobs.items():
                text = text.replace(old, new)
            target.write_bytes(text.encode('utf-8'))

    def copy_repo(self, out):
        """Copy the files of the repository that are in no commit."""
        for name in self.git('ls-files', '--others').splitlines():
            target = out / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.plain((self.repo / name).read_bytes().decode('utf-8'))
                               .encode('utf-8'))

    def exclude(self):
        """The ignore rules that the old driver added to the repository."""
        text = (self.repo / legacy_state.EXCLUDE).read_text(encoding='utf-8')
        return [line for line in text.splitlines() if line and not line.startswith('#')]


def cut_check(source, commit):
    """The text of check_221.py: each function of CHECK_NAMES and each name of the old module that
    they use, word for word and in the old order."""
    tree = ast.parse(source)
    known = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            known[node.name] = node
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            known[node.targets[0].id] = node
    found, left = set(), list(CHECK_NAMES)
    while left:
        name = left.pop()
        if name not in found:
            found.add(name)
            left += [n.id for n in ast.walk(known[name]) if isinstance(n, ast.Name)
                     and n.id in known and n.id not in CHECK_ATTRIBUTES]
    parts = [ast.get_source_segment(source, node) for name, node in known.items() if name in found]
    head = textwrap.dedent(f'''\
        """The job check of the 2.2.1 watchdog, word for word.

        commit: cc-stuff {commit}
        source: {JOB_MODULE}

        `scripts/make_legacy_fixture.py` cut this text out of the commit. Do not edit it. The old
        module took the two names below from its package. A test sets them (`load_check` in
        tests/legacy_state.py).
        """
        import os
        from pathlib import Path
        import re
        import sys

        ''') + ''.join(f'{name} = None\n' for name in CHECK_ATTRIBUTES)
    return head + ''.join(('\n' if '\n' not in part else '\n\n') + part + '\n' for part in parts)


def write_manifest(out, **facts):
    """MANIFEST.json: the facts about the build, each empty folder and the sha256 of each file."""
    everything = sorted(out.rglob('*'))

    def name(path):
        return path.relative_to(out).as_posix()
    data = {**facts,
            'folders': [name(p) for p in everything if p.is_dir() and not any(p.iterdir())],
            'files': {name(p): legacy_state.sha256(p.read_bytes())
                      for p in everything if p.is_file()}}
    (out / legacy_state.MANIFEST).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def make(source, out):
    base = Path(tempfile.mkdtemp(prefix='ap-legacy-'))
    build = Build(base, source)
    try:
        build.watchdog()
        flows = {'finished': build.finished(), 'active': build.active()}
        flows['deciding'], decision = build.deciding()
        build.copy_state(out / legacy_state.STATE)
        build.copy_repo(out / legacy_state.REPO)
        text = (build.old / JOB_MODULE).read_text(encoding='utf-8')
        (out / legacy_state.CHECK).write_text(cut_check(text, build.commit), encoding='utf-8')
        (out / 'README.md').write_text(
            README.format(commit=build.commit, pid=DEAD_PID, token=DEAD_TOKEN), encoding='utf-8')
        write_manifest(out, commit=build.commit, flows=flows, decision=decision,
                       exclude=build.exclude())
    finally:
        build.kill()
        shutil.rmtree(base, ignore_errors=True)
    return flows


def main():
    parser = argparse.ArgumentParser(description='make the 2.2.1 fixture of the upgrade tests')
    parser.add_argument('--source', required=True, type=Path,
                        help='a checkout of cc-stuff that has the commit; it is only read')
    parser.add_argument('--out', required=True, type=Path, help='the new folder of the fixture')
    args = parser.parse_args()
    if os.name == 'nt':
        parser.error('run it on macOS or Linux')
    if args.out.exists():
        parser.error(f'{args.out} exists: give a new folder')
    print(json.dumps(make(args.source.resolve(), args.out.resolve())))


if __name__ == '__main__':
    main()

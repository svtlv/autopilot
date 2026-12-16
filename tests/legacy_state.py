"""The loader of the 2.2.1 fixture, a helper that no test file runs.

`tests/fixtures/legacy_221/` holds a state folder that the real 2.2.1 driver made
(`scripts/make_legacy_fixture.py`), with tokens in place of its paths. `restore(dest)` makes a live
copy of it in a new folder:

    the token         it becomes
    @STATE@           <dest>/state, the copy of the state folder
    @REPO@            <dest>/repo, a new Git repository with the first commit of the old one
    @OLD_PLUGIN@      <dest>/old-plugin, a path that does not exist: the old plugin is gone
    @HOME@            <dest>/home, an empty folder
    @WORKSPACES@      <dest>/workspaces, a path that does not exist: no flow has a worktree
    @BIN@             <dest>/bin, an empty folder: a test puts its fake programs there
    @PYTHON@          the Python of this process

The repository is the same in each copy: `make_repository` fixes the identity, the dates and the
bytes of its first commit. Its other files come from the folder `repo/` of the fixture, and its
ignore rules from the manifest. So the records of the state folder fit the repository, and a lost
session can resume.

The `job_sha` of a decision is the sha256 of its job file, which holds paths. `restore` gives each
record the one of the new job file.

`load_check` gives the module `check_221.py` of the fixture: the job check of the 2.2.1 watchdog.

This module uses the standard library only, and it imports no driver: the script that makes the
fixture uses it too.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import types
from typing import NamedTuple

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'legacy_221'
MANIFEST = 'MANIFEST.json'
CHECK = 'check_221.py'
STATE, REPO = 'state', 'repo'  # the folders of the fixture
TOKENS = ('@STATE@', '@REPO@', '@OLD_PLUGIN@', '@HOME@', '@WORKSPACES@', '@BIN@', '@PYTHON@')
# a token and the rest of its path, up to a character that ends a path in the files of the driver
TOKEN_PATH = re.compile('(' + '|'.join(TOKENS) + r''')([^\s"'`,;:\\]*)''')
JSON_FILES = ('.json', '.jsonl', '.lock')  # a Windows path needs its escapes in these files

BRANCH = 'main'
EXCLUDE = '.git/info/exclude'  # the ignore rules of one checkout
# the files of the first commit: a repository with a ready setup and no router
REPO_FILES = {'README.md': 'readme\n',
              '.ralphex/config': '# ralphex configuration\n',
              '.autopilot/config': '# autopilot repository config\n'}
COMMIT_DATE = '2026-12-01T10:00:00 +0000'
GIT_ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_AUTHOR_DATE': COMMIT_DATE,
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
           'GIT_COMMITTER_DATE': COMMIT_DATE}


class Legacy(NamedTuple):
    """A live copy of the fixture: its folders and its flow ids."""
    base: Path
    state: Path
    repo: Path
    remote: Path
    old_plugin: Path  # it does not exist
    home: Path
    bin: Path
    finished: str  # the flow that is done, with its report
    active: str    # the flow with a lost conductor, a lost session and an open question
    deciding: str  # the flow with the pending decision
    decision: str  # the ref of the pending decision, `<flow>.d<N>`


def git(folder, *args, env=None):
    """The output of a Git command in folder, with the fixed identity and dates."""
    return subprocess.run(
        ['git', '-c', 'core.autocrlf=false', '-c', 'commit.gpgsign=false', *args], cwd=folder,
        env={**(os.environ if env is None else env), **GIT_ENV}, check=True, capture_output=True,
        encoding='utf-8').stdout.strip()


def make_repository(repo, remote, env=None):
    """A repository with one commit on BRANCH and the bare folder `remote` as its origin. The
    commit has the same id each time."""
    repo, remote = Path(repo), Path(remote)
    for folder, more in ((repo, ()), (remote, ('--bare',))):
        folder.mkdir(parents=True)
        git(folder, 'init', '-q', *more, env=env)
        git(folder, 'symbolic-ref', 'HEAD', f'refs/heads/{BRANCH}', env=env)
    for name, text in REPO_FILES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
    git(repo, 'add', '.', env=env)
    git(repo, 'commit', '-qm', 'init', env=env)
    git(repo, 'remote', 'add', 'origin', str(remote), env=env)
    git(repo, 'push', '-q', 'origin', BRANCH, env=env)
    git(repo, 'remote', 'set-head', 'origin', BRANCH, env=env)
    return git(repo, 'rev-parse', 'HEAD', env=env)


def manifest():
    """The manifest of the fixture: `commit`, `flows`, `decision`, `exclude` (the ignore rules of
    the repository), `folders` (the empty ones) and `files` (path: sha256)."""
    return json.loads((FIXTURE / MANIFEST).read_text(encoding='utf-8'))


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def fill(text, values, escape=False):
    """text with each token path in the form of this system. escape: the text is JSON."""
    def path(match):
        found = values[match[1]] + match[2].replace('/', os.sep)
        return json.dumps(found, ensure_ascii=False)[1:-1] if escape else found
    return TOKEN_PATH.sub(path, text)


def restore(dest):
    """A live copy of the fixture in the folder `dest`, which is new or empty (`Legacy`)."""
    base = Path(dest)
    base.mkdir(parents=True, exist_ok=True)
    if any(base.iterdir()):
        raise ValueError(f'{base} is not empty')
    base = Path(os.path.realpath(base))  # the form that Git gives: no link in a path
    known = manifest()
    flows = known['flows']
    paths = Legacy(base, base / 'state', base / 'repo', base / 'remote.git', base / 'old-plugin',
                   base / 'home', base / 'bin', flows['finished'], flows['active'],
                   flows['deciding'], known['decision'])
    make_repository(paths.repo, paths.remote)
    rules = paths.repo / EXCLUDE
    rules.parent.mkdir(exist_ok=True)
    rules.write_bytes(''.join(f'{line}\n' for line in known['exclude']).encode('utf-8'))
    for folder in (paths.home, paths.bin):
        folder.mkdir()
    values = dict(zip(TOKENS, map(str, (
        paths.state, paths.repo, paths.old_plugin, paths.home, base / 'workspaces', paths.bin,
        sys.executable))))
    for name in known['folders']:  # Git keeps no empty folder
        (base / name).mkdir(parents=True, exist_ok=True)
    files, jobs = {}, {}
    for name in known['files']:
        source, target = FIXTURE / name, base / name
        if name.split('/')[0] not in (STATE, REPO):
            continue
        raw = source.read_bytes()
        files[target] = fill(raw.decode('utf-8'), values, source.suffix in JSON_FILES)
        if source.name == 'job.md':
            jobs[sha256(raw)] = sha256(files[target].encode('utf-8'))
    for target, text in files.items():
        for old, new in jobs.items():
            text = text.replace(old, new)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode('utf-8'))
    return paths


def load_check(common, version='2.2.1'):
    """A new copy of the module `check_221.py`, ready to use. common: the module that gives
    `read_json`, `write_json`, `lock_owner`, `owner_gone` and `SCRIPT` to it."""
    path = FIXTURE / CHECK
    module = types.ModuleType(path.stem)
    # no import: it would write a cache file into the fixture
    exec(compile(path.read_text(encoding='utf-8'), str(path), 'exec'), module.__dict__)
    module.common = common
    module.plugin_version = lambda: version
    return module

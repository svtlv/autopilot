"""An open merge in a worktree of a flow: keep it, or save its work and then abort it (Story 4).

A kill, a time limit or a decision model that asks can leave a merge open, with staged files. Only
this module aborts such a merge, and only after its work is safe:

    open merge ──► the rule of its worktree
                     ├─ keep: the fix cycle goes on with it (`base_first`: the story merges wait)
                     └─ save ──► verify the copy ──► git merge --abort
                          │ a failed save: no abort, a problem, `SaveFailed` with the files
                          ▼
        <flow folder>/merges/<owner>-<start>-<merge head>/merge.json, files/
                          │ the next fix attempt
                          ▼
        merge the saved head again ──► put back each file whose Git entries are the same

Note: `start` is the commit of the branch when the merge began. The owner is the story id, or `epic`
for the integration worktree. Two story worktrees with one merge head have two saves.

| Worktree | Open merge | Rule |
|---|---|---|
| Story | A commit of the epic branch (`base`) | keep |
| Story | `other` | save, abort |
| Story, before a new plan | each kind | save, abort |
| Integration | A story merge (`story`) | save, abort: its journal runs the merge again |
| Integration | `base`, and the fix cycle can continue | keep: the story merge waits |
| Integration | `base` with no attempt left, or `other` | save, abort |

Rules:
- A save holds each path whose index entry differs from HEAD, each resolved conflict (also one that
  took the text of HEAD) and each open conflict. It holds the staged content with its mode, a
  deletion, and the text of the worktree when it differs from the staged one. An unstaged edit of a
  file that the merge did not change is not in it: `git merge --abort` keeps that edit.
- `merge.json` comes last, so a folder with no `merge.json` is no save. A save is never replaced: a
  new one gets a number. The same work gives the same save, so a kill before the abort makes no
  second one.
- A conflict file comes back only when its three Git stages are the same. Another file comes back
  only when its entries in both merge parents are the same. Each other file is named (`left`).
- Nothing is restored over an open merge that can hold work. `epicsync` puts a save into the merge
  that it opened a moment ago itself (`put_saved`): that one holds no work.
- Only the newest save comes back. It gets the mark `restored`, and it does not come back again.
  A text for the fix model names each save that did not come back, until its commit is merged.
- `fresh`: the driver itself opened the merge a moment ago and it holds no work. No text names it.
- The caller holds the lock of the worktree: `git_lock` for the integration worktree, `publish_lock`
  for a story.

Layer: it imports `common`, `conductrec`, `epicstory`, `flows`, `gitlock`, `retry` and `steps`.
`epicmerge`, `epicsync`, `conductpush`, `conductend`, `conductepic`, `conductprogress` and
`conductstart` import it.
"""
import contextlib
import os
from pathlib import Path
import re
import stat
import subprocess

from . import common, conductrec, epicstory, flows, gitlock, retry, steps

EPIC = epicstory.EPIC_ID
BASE, STORY, OTHER = 'base', 'story', 'other'  # the kinds of an open merge
EVENT = 'merge-conflict'  # the fix cycle of the epic for which the story merges wait
FOLDER, RECORD = 'merges', 'merge.json'
PROBLEM = 'merge-save'  # the class of the problem of a failed save
GITLINK, SYMLINK = '160000', '120000'  # file modes of Git: a submodule has no content here
SHOWN = 5  # file names in an error
# what a broken repository, a full disk or a held lock raises (`FlowError` is a ValueError)
FAILURES = (OSError, ValueError, common.LockTimeout)
MARKER = re.compile(rb'^(<{7}|\|{7}|>{7}) .*$', re.M)  # its label names the commit in another way


class SaveFailed(flows.FlowError):
    """The work of an open merge is not safe, so the merge stays open."""


class MergeWaits(flows.FlowError):
    """The merge of the base into the integration branch must end before a story merges."""


# the state of an open merge ------------------------------------------------------------------

def git(wt, *argv, data=None, ok=(0,)):
    """The output of git in wt as bytes (a name or a content is no text). FlowError on another exit
    code than ok (None: each one is good)."""
    try:
        res = subprocess.run(['git', *argv], cwd=str(wt), input=data if data is not None else b'',
                             capture_output=True, timeout=300, **common.NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        raise flows.FlowError(f'git {argv[0]} did not run in {wt}: {exc}')
    if ok is not None and res.returncode not in ok:
        raise flows.FlowError(f'git {argv[0]} failed in {wt}: '
                              f"{steps.tail(res.stderr.decode('utf-8', 'replace'))}")
    return res.stdout


def names(raw):
    """The paths of an output with -z."""
    return [os.fsdecode(name) for name in raw.split(b'\0') if name]


def joined(paths):
    return b''.join(os.fsencode(path) + b'\0' for path in paths)


def merge_head(wt):
    """The commit that the open merge of the worktree takes, or None with no open merge."""
    code, out = steps.git(wt, 'rev-parse', '-q', '--verify', 'MERGE_HEAD')
    return out.split()[0] if code == 0 and out else None


def head_of(wt):
    return git(wt, 'rev-parse', 'HEAD').decode().strip()


def entries(raw):
    """{path: {stage: [mode, object]}} of `ls-files` with -s, -u or --resolve-undo."""
    found = {}
    for line in raw.split(b'\0'):
        if line:
            fields, _, name = line.partition(b'\t')
            mode, oid, stage = fields.decode().split()
            found.setdefault(os.fsdecode(name), {})[stage] = [mode, oid]
    return found


def conflicts(wt):
    """(open, resolved): the conflict files with their three stages."""
    return (entries(git(wt, 'ls-files', '-u', '-z')),
            entries(git(wt, 'ls-files', '--resolve-undo', '-z')))


def staged(wt):
    """{path: [mode, object]} of each merged entry of the index."""
    return {path: found['0'] for path, found in entries(git(wt, 'ls-files', '-s', '-z')).items()
            if '0' in found}


def blobs(wt, oids):
    """{object: its bytes}, with one process for all of them."""
    oids = sorted(set(oids))
    raw = git(wt, 'cat-file', '--batch', data=''.join(f'{oid}\n' for oid in oids).encode())
    found, at = {}, 0
    for oid in oids:
        end = raw.index(b'\n', at)
        size = int(raw[at:end].split()[2])
        found[oid] = raw[end + 1:end + 1 + size]
        at = end + 1 + size + 1
    return found


def on_disk(wt, path):
    """(mode, bytes) of a file of the worktree, or None when no file is there."""
    file = Path(wt) / path
    if file.is_symlink():
        return SYMLINK, os.fsencode(os.readlink(file))
    if not file.is_file():
        return None
    return ('100755' if file.stat().st_mode & stat.S_IXUSR else '100644'), file.read_bytes()


def read(wt):
    """(files, copies) of the open merge: the record of each path to save, and the bytes of each
    copy by its name in the save folder.

    files: {path: {open: the conflict is not resolved, stages: the three stages of a conflict or
    None, entry: [mode, object] of the staged file or None (a deletion, or `open`), staged: the name
    of its copy, work: the file of the worktree when it differs: {mode, copy}, or {gone: true}}}
    """
    git(wt, 'update-index', '-q', '--refresh', ok=None)  # only new times: no change of a file
    unsolved, solved = conflicts(wt)
    index = staged(wt)
    changed = names(git(wt, 'diff-index', '--cached', '--name-only', '--no-renames', '-z', 'HEAD'))
    edited = set(names(git(wt, 'diff-files', '--name-only', '--ignore-submodules', '-z')))
    paths = sorted({*changed, *solved, *unsolved})
    contents = blobs(wt, [index[p][1] for p in paths if p in index and index[p][0] != GITLINK])
    files, copies = {}, {}
    for number, path in enumerate(paths, 1):
        entry, is_open = index.get(path), path in unsolved
        base = re.sub(r'[^A-Za-z0-9._-]+', '-', path.rsplit('/', 1)[-1])[-60:]
        found = {'open': is_open, 'stages': unsolved.get(path) or solved.get(path),
                 'entry': entry, 'staged': None, 'work': None}
        if entry and entry[0] != GITLINK:
            found['staged'] = f'files/{number:04d}-{base}.staged'
            copies[found['staged']] = contents[entry[1]]
        disk = on_disk(wt, path)
        # a file that is staged as deleted and still there counts as edited: Git does not list it
        if is_open or path in edited or (entry is None and disk):
            found['work'] = {'gone': True}
            if disk:
                found['work'] = {'mode': disk[0], 'copy': f'files/{number:04d}-{base}.work'}
                copies[found['work']['copy']] = disk[1]
        files[path] = found
    return files, copies


# the kind of a merge, and who goes first -----------------------------------------------------

def open_base(info, owner, wt):
    """True while a merge of the kind `base` is open in the worktree of owner."""
    head = merge_head(wt) if wt and Path(wt).is_dir() else None
    return head is not None and kind_of(info, owner, wt, head) == BASE


def in_branch(wt, sha, branch, remote):
    """True when the branch has the commit sha, here or as the remote had it at the last fetch."""
    return bool(branch) and any(
        steps.git(wt, 'merge-base', '--is-ancestor', sha, ref)[0] == 0
        for ref in (f'refs/heads/{branch}', f'refs/remotes/{remote}/{branch}'))


def says_base(wt, base, remote, branch):
    """True when the message of the open merge names the base: `epicsync` and a fix model fetch the
    base with no ref that keeps its commit."""
    with contextlib.suppress(OSError, flows.FlowError):
        place = git(wt, 'rev-parse', '--git-path', 'MERGE_MSG').decode().rstrip('\n')
        text = (Path(wt) / place).read_text(encoding='utf-8', errors='replace')
        first = (text.splitlines() or [''])[0]
        return bool(base) and (first == base_message(base, branch) or first.startswith((
            f"Merge branch '{base}' of ", f"Merge remote-tracking branch '{remote}/{base}'")))
    return False


def base_message(base, branch):
    """The message of the merge of the base that the driver makes."""
    return f'Merge {base} into {branch}'


def kind_of(info, owner, wt, head):
    """The kind of the open merge of the commit head in the worktree of owner. For a story, `base`
    is a commit of the integration branch; for the epic, a commit of the base branch."""
    epic = info.get('epic') or {}
    remote, branch = epic.get('remote'), epic.get('branch')
    if not epicstory.is_epic(owner):
        return BASE if in_branch(wt, head, branch, remote) else OTHER
    stories = list((info.get('steps') or {}).values())
    if any(head in (step.get('merging_sha'), step.get('published_sha'),
                    flows.conflict_of(step).get('conflict_sha')) for step in stories):
        return STORY
    base = info.get('base_branch') or epic.get('base')
    if in_branch(wt, head, base, remote) or says_base(wt, base, remote, branch):
        return BASE
    return STORY if any(in_branch(wt, head, step.get('branch'), remote) for step in stories) \
        else OTHER


def base_first(flow, info=None):
    """True while the merge of the base into the integration branch goes before each story merge:
    the `merge-conflict` cycle of the epic is open (it has a used attempt and is not `exhausted`),
    also after its model committed the merge; or a base merge is open and that cycle can start. It
    needs a conductor with work: with none, nobody goes on with the merge."""
    rec = conductrec.read(flow)
    if rec is None or rec.get('state') in conductrec.FINAL or rec.get('refused'):
        return False
    entry = (conductrec.story(rec, EPIC)['fix'] or {}).get(EVENT) or {}
    if entry.get('exhausted'):
        return False
    if len(entry.get('refs') or ()) > (entry.get('base') or 0):
        return True
    info = info or flows.load_flow(flow) or {}
    return open_base(info, EPIC, epicstory.worktree_of(info))


# the rules -------------------------------------------------------------------------------------

def settle_epic(flow, info):
    """The rule of the integration worktree before a story merge: `MergeWaits` while the base goes
    first, else an open merge is saved and aborted. The caller holds `git_lock`."""
    epic = info.get('epic') or {}
    if base_first(flow, info):
        raise MergeWaits(
            f"the merge of the base into {epic.get('branch')} is not complete, and each story "
            'merge waits for it: the conductor goes on with it; merge the story again after that')
    save_and_abort(flow, info, EPIC, epic['worktree'])


def settle_story(flow, info, sid, wt):
    """The rule of a story worktree: a merge of the integration branch stays (its commit), and
    another one is saved and aborted (None). The caller holds `publish_lock`."""
    head = merge_head(wt)
    if head and kind_of(info, sid, wt, head) != BASE:
        save_and_abort(flow, info, sid, wt)
        return None
    return head


def settle_worktree(flow, sid, wt, keep=True):
    """The rule of the worktree of story sid before its publish: {} with no open merge left, else the
    merge of the integration branch that stays, as the conflict of the story (`conflicts`: its files,
    `conflict_sha`: the published commit). keep False: before new work, so each merge is saved and
    aborted. One of FAILURES: the merge is still open."""
    if not (wt and Path(wt).is_dir()) or merge_head(wt) is None:
        return {}
    with gitlock.publish_lock(flow, sid):
        info = flows.require_flow(flow)
        if not keep:
            save_and_abort(flow, info, sid, wt)
            return {}
        if settle_story(flow, info, sid, wt) is None:
            return {}
        unsolved, solved = conflicts(wt)
        return {'conflicts': shown(sorted({*unsolved, *solved})) or changed_paths(wt),
                'conflict_sha': steps.require_step(info, sid).get('published_sha') or head_of(wt)}


def save_and_abort(flow, info, owner, wt, fresh=False):
    """Save the work of the open merge of the worktree, verify the copy, then abort the merge: the
    save folder, or None with no open merge. `SaveFailed`: the merge is still open."""
    head = merge_head(wt)
    if head is None:
        return None
    folder, files = save(flow, owner, wt, head, kind_of(info, owner, wt, head), fresh)
    # Git refuses to abort over an edit of a staged file. The save has both texts of it
    edited = [path for path, found in files.items() if found['work'] and not found['open']]
    git(wt, 'checkout-index', '-f', '-u', '-z', '--stdin',
        data=joined(path for path in edited if files[path]['entry']))
    for path in edited:
        if not files[path]['entry']:
            (Path(wt) / path).unlink()
    code, out = steps.git(wt, 'merge', '--abort')
    if code != 0 or merge_head(wt):
        raise flows.FlowError(f'git merge --abort failed in {wt}: {steps.tail(out)}; the work of '
                              f'the merge is saved in {folder}')
    if not fresh:
        note(flow, f'the driver saved and aborted the open merge of {head[:12]} in {wt}',
             f'the work is in {folder}')
    return folder


# the save --------------------------------------------------------------------------------------

def note(flow, text, reason):
    common.log_decision(common.flow_dir(flow), kind='note', by='autopilot', text=text,
                        reason=reason)


def verified(folder, copies):
    """True when the save folder has each copy, byte for byte."""
    try:
        return all((folder / name).read_bytes() == raw for name, raw in copies.items())
    except OSError:
        return False


def save(flow, owner, wt, head, kind, fresh=False):
    """(folder, files) of the verified save of the open merge. `SaveFailed`, with a problem record
    that names the files, when it is not safe: nothing changed in the worktree."""
    cause, files = f'{head[:12]}', {}
    try:
        start = head_of(wt)
        cause = f'{start[:12]}-{head[:12]}'
        files, copies = read(wt)
        record = {'owner': owner, 'kind': kind, 'worktree': str(wt), 'start': start, 'head': head,
                  't': common.now(), 'fresh': fresh, 'files': files, 'restored': None}
        folder, number = common.flow_dir(flow) / FOLDER / f'{owner}-{cause}', 1
        while (folder / RECORD).exists():
            old = common.read_json(folder / RECORD) or {}
            if {**record, 't': old.get('t'), 'fresh': old.get('fresh')} == old \
                    and verified(folder, copies):
                return folder, files  # a kill came before the abort: the same work is safe
            number += 1
            folder = folder.with_name(f'{owner}-{cause}-{number}')
        for name, raw in copies.items():
            common.atomic_write(folder / name, raw)
        if not verified(folder, copies):
            raise ValueError('a copy is not the same as its file')
        common.write_json(folder / RECORD, record)
        if common.read_json(folder / RECORD) != record or read(wt) != (files, copies):
            raise ValueError('the record or the worktree changed during the save')
    except FAILURES as exc:
        why = common.one_line(exc)
        paths = shown(files) or changed_paths(wt)
        with contextlib.suppress(*FAILURES):  # the same full disk can refuse this record too
            retry.problem(flow, PROBLEM, owner, cause,
                          f'the work of an open merge is not saved: {why}', names=paths,
                          skipped='the abort of the merge',
                          action=f'correct the cause; the merge is open in {wt}')
        some = ', '.join(paths[:SHOWN]) + (', ...' if len(paths) > SHOWN else '')
        raise SaveFailed(f'cannot save the open merge of {head[:12]} in {wt}, so it stays open '
                         f'({some or "no file is known"}): {why}')
    with contextlib.suppress(*FAILURES):
        retry.solved(flow, f'{PROBLEM}:{owner}:{cause}', f'the save {folder.name}')
    return folder, files


def shown(paths):
    """The paths as plain text: a name of a file can have bytes that are no text."""
    return [os.fsencode(path).decode('utf-8', 'replace') for path in paths]


def changed_paths(wt):
    """The changed files of the worktree for a text, also when `read` failed."""
    with contextlib.suppress(flows.FlowError):
        return shown(sorted(set(names(git(wt, 'diff', '--name-only', '-z', 'HEAD')))))
    return []


def saves(flow, owner):
    """[(folder, record)] of the saves of owner, the newest first."""
    root = common.flow_dir(flow) / FOLDER
    found = [(folder, common.read_json(folder / RECORD))
             for folder in (root.iterdir() if root.is_dir() else ())]
    found = [(folder, rec) for folder, rec in found
             if isinstance(rec, dict) and rec.get('owner') == owner and not rec.get('fresh')]
    return sorted(found, key=lambda item: (item[1]['t'], item[0].name), reverse=True)


# the restore -----------------------------------------------------------------------------------

def newest(flow, owner, kinds, wt):
    """(folder, record) of the newest save of these kinds when it can come back, else None: it is
    restored already, or its commit is in the branch."""
    for folder, rec in saves(flow, owner):
        if rec['kind'] in kinds:
            return None if rec.get('restored') or merged(wt, rec['head']) else (folder, rec)
    return None


def merged(wt, sha):
    """True when the branch of the worktree has the commit sha already."""
    return steps.git(wt, 'merge-base', '--is-ancestor', sha, 'HEAD')[0] == 0


def restore(flow, owner, wt, kinds):
    """Merge the head of the newest save of these kinds again and put its files back. The merge
    stays open, also with no conflict left. Nothing happens over an open merge."""
    found = None if merge_head(wt) else newest(flow, owner, kinds, wt)
    if not found:
        return
    folder, rec = found
    _, out = steps.git(wt, 'merge', '--no-ff', '--no-commit', '--no-edit', rec['head'], timeout=300)
    if merge_head(wt) is None:
        raise flows.FlowError(f"git merge of {rec['head'][:12]} failed in {wt}: {steps.tail(out)}")
    put_back(folder, rec, wt)


def put_saved(flow, wt):
    """Put the newest save of a base merge into the merge of the base that `epicsync` opened a
    moment ago. A failure is a note only: the merge is open all the same, and the save stays."""
    try:
        found = newest(flow, EPIC, (BASE,), wt)
        if found:
            put_back(*found, wt)
    except FAILURES as exc:
        note(flow, f'the driver could not put the saved work of a merge back in {wt}',
             common.one_line(exc))


def mark(folder, rec, wt, done, left):
    common.write_json(folder / RECORD, dict(rec, restored={
        't': common.now(), 'start': head_of(wt), 'head': merge_head(wt), 'files': done,
        'left': left}))


def moved(wt, old, new):
    """The paths whose entry differs between two commits; None when Git does not know one."""
    with contextlib.suppress(flows.FlowError):
        return set(names(git(wt, 'diff-tree', '-r', '--name-only', '--no-renames', '-z', old, new)))
    return None


def same_text(one, two):
    """True for two texts that differ at most in the labels of the conflict markers."""
    return MARKER.sub(rb'\1', one) == MARKER.sub(rb'\1', two)


def put_back(folder, rec, wt):
    """Put the files of a save into the open merge of the worktree and mark the save. A file comes
    back only when Git has the same entries for it as at the save. A file that the merge itself
    made equal again needs nothing and gets no name."""
    unsolved, solved = conflicts(wt)
    stages, index = {**solved, **unsolved}, staged(wt)
    parents = [moved(wt, rec['start'], 'HEAD'), moved(wt, rec['head'], merge_head(wt))]
    done, left = [], []
    for path, found in rec['files'].items():
        if found['stages']:
            same = stages.get(path) == found['stages']
        else:
            same = path not in stages and all(p is not None and path not in p for p in parents)
        if found['open']:
            disk, work = on_disk(wt, path), found['work']
            text = (folder / work['copy']).read_bytes() if work.get('copy') else None
            equal = path in unsolved and (disk is None) == (text is None) and (
                text is None or same_text(disk[1], text))
        else:
            equal = path not in unsolved and index.get(path) == found['entry'] \
                and not found['work']
        if equal:
            continue
        if same and (found['open'] or put_staged(folder, path, found, wt)):
            put_work(folder, path, found['work'], wt)
            done.append(path)
        else:
            left.append(path)
    mark(folder, rec, wt, done, left)


def put_staged(folder, path, found, wt):
    """Stage the saved content, mode or deletion of a file and write it into the worktree. False for
    a copy that is damaged."""
    if not found['entry']:
        git(wt, 'rm', '-q', '-f', '--cached', '--ignore-unmatch', '--', f':(literal){path}')
        with contextlib.suppress(FileNotFoundError):
            (Path(wt) / path).unlink()
        return True
    mode, oid = found['entry']
    if mode != GITLINK:
        made = git(wt, 'hash-object', '-w', '--stdin', data=(folder / found['staged']).read_bytes())
        if made.decode().strip() != oid:
            return False
    git(wt, 'update-index', '-z', '--index-info',
        data=f'{mode} {oid} 0\t'.encode() + joined([path]))
    if mode != GITLINK:
        git(wt, 'checkout-index', '-f', '-u', '-z', '--stdin', data=joined([path]))
    return True


def put_work(folder, path, work, wt):
    """Write the saved file of the worktree, when it differed from the staged one."""
    if not work:
        return
    file = Path(wt) / path
    if work.get('gone'):
        with contextlib.suppress(FileNotFoundError):
            file.unlink()
        return
    raw = (folder / work['copy']).read_bytes()
    if work['mode'] == SYMLINK:
        with contextlib.suppress(FileNotFoundError):
            file.unlink()
        os.symlink(os.fsdecode(raw), file)
        return
    common.atomic_write(file, raw)
    file.chmod(0o755 if work['mode'] == '100755' else 0o644)


# before a fix attempt ----------------------------------------------------------------------------

def epic_work(flow):
    """The integration worktree before a fix attempt of a conflict of the epic: the newest save of a
    `base` or an `other` merge comes back. The result: see `described`."""
    wt = epicstory.worktree_of(flows.load_flow(flow) or {})
    return prepared(flow, EPIC, wt, gitlock.git_lock(flow), (BASE, OTHER))


def story_work(flow, sid):
    """The worktree of a story before its next fix attempt: its newest save comes back. The result
    (`described`) also names the save of the story merge in the integration worktree, for the
    commit that conflicted."""
    step = ((flows.load_flow(flow) or {}).get('steps') or {}).get(sid) or {}
    work = prepared(flow, sid, step.get('worktree'), gitlock.publish_lock(flow, sid),
                    (BASE, OTHER))
    sha = flows.conflict_of(step).get('conflict_sha')
    for folder, rec in saves(flow, EPIC):
        if sha and (rec['kind'], rec['head']) == (STORY, sha):
            work['left'] += [path for path in rec['files'] if path not in work['left']]
            work['folders'].append(str(folder))
            break
    return work


def prepared(flow, owner, wt, lock, kinds):
    """`restore` under the lock of the worktree, then `described`. A failure is a note: the attempt
    starts all the same, and its text names the folder of the work that did not come back."""
    if wt and Path(wt).is_dir():
        try:
            with lock:
                restore(flow, owner, wt, kinds)
        except FAILURES as exc:
            note(flow, f'the driver could not put the saved work of a merge back in {wt}',
                 common.one_line(exc))
        with contextlib.suppress(flows.FlowError):  # a folder that Git cannot read
            return described(flow, owner, wt)
    return {'open': None, 'files': [], 'back': [], 'left': [], 'folders': []}


def described(flow, owner, wt):
    """What a fix model must know of its worktree:

        open     the commit of the open merge, or None
        files    its files that are not resolved
        back     the files that a restore put into this merge
        left     the saved files that are not in it
        folders  the saves to read
    """
    head = merge_head(wt)
    work = {'open': head, 'files': sorted(conflicts(wt)[0]), 'back': [], 'left': [], 'folders': []}
    for folder, rec in saves(flow, owner):
        back = rec.get('restored')
        if rec['kind'] == STORY or merged(wt, rec['head']) or back and (
                back['start'], back['head']) != (head_of(wt), head):
            continue  # its work is in the branch or in an earlier merge, or `story_work` names it
        work['back'] += back['files'] if back else []
        work['left'] += back['left'] if back else list(rec['files'])
        work['folders'].append(str(folder))
    return work

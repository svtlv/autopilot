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
| Story | `base` that changes no file | abort: a fix attempt has no conflict to take |
| Story | `other` | save, abort |
| Story, before a new plan | each kind | save, abort |
| Integration | A story merge (`story`) | save, abort: its journal runs the merge again |
| Integration | `base`, and the fix cycle can continue | keep: the story merge waits |
| Integration | `base` with no attempt left, or `other` | save, abort |
| Integration | each kind, and a push of the user ended the cause of the fix cycle | save, abort: the driver takes the push (`epicsync.take_push`) |

Rules:
- A save holds each path whose index entry differs from HEAD, each resolved conflict (also one that
  took the text of HEAD) and each open conflict. It holds the staged content with its mode, a
  deletion, and the text of the worktree when it differs from the staged one. An unstaged edit of a
  file that the merge did not change is not in it: `git merge --abort` keeps that edit. A file of
  `git add -N` has no staged content: it is saved as a file that is not staged.
- An untracked file in place of a folder of a saved path, or below a saved path, stops the save
  (`in_the_way`): the abort would delete it.
- `merge.json` comes last, so a folder with no `merge.json` is no save. A save is never replaced: a
  new one gets a number. The same work gives the same save, so a kill before the abort makes no
  second one, also when the abort had started to clean the worktree (`same_work`).
- A conflict file comes back only when its three Git stages are the same. Another file comes back
  only when its entries in both merge parents are the same. Each other file is named (`left`).
- Nothing is restored over an open merge that can hold work. `epicsync` puts a save into the merge
  that it opened a moment ago itself (`put_saved`): that one holds no work.
- Only the newest save comes back. It gets the mark `restored`, and it does not come back again.
  A text for the fix model names each save that did not come back, until its commit is merged.
- `fresh`: the merge holds no work: the driver itself opened it a moment ago, or it changes no file.
  No text names it.
- The caller holds the lock of the worktree: `git_lock` for the integration worktree, `publish_lock`
  for a story.

Layer: it imports `common`, `conductrec`, `epicstory`, `flows`, `gitlock`, `mergefiles` (what Git
says of an open merge), `retry` and `steps`.
`epicmerge`, `epicsync`, `conductpush`, `conductend`, `conductepic`, `conductprogress` and
`conductstart` import it.
"""
import contextlib
import json
import os
from pathlib import Path
import re

from . import common, conductrec, epicstory, flows, gitlock, retry, steps
from .mergefiles import (
    GITLINK, SYMLINK, conflicts, git, head_of, in_the_way, joined, merge_head, names, on_disk, read,
    remove, staged)

EPIC = epicstory.EPIC_ID
BASE, STORY, OTHER = 'base', 'story', 'other'  # the kinds of an open merge
EVENT = 'merge-conflict'  # the fix cycle of the epic for which the story merges wait
FOLDER, RECORD = 'merges', 'merge.json'
PROBLEM = 'merge-save'  # the class of the problem of a failed save
SHOWN = 5  # file names in an error
# what a broken repository, a full disk or a held lock raises (`FlowError` is a ValueError)
FAILURES = (OSError, ValueError, common.LockTimeout)
MARKER = re.compile(rb'^(<{7}|\|{7}|>{7}) .*$', re.M)  # its label names the commit in another way


class SaveFailed(flows.FlowError):
    """The work of an open merge is not safe, so the merge stays open."""


class MergeWaits(flows.FlowError):
    """The merge of the base into the integration branch must end before a story merges."""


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


def settle_worktree(flow, sid, wt, keep=True):
    """The rule of the worktree of story sid before its publish: {} with no open merge left, else the
    merge of the integration branch that stays, as the conflict of the story (`conflicts`: its files,
    `conflict_sha`: the published commit). keep False: before new work, so each merge is saved and
    aborted. One of FAILURES: the merge is still open."""
    if not (wt and Path(wt).is_dir()) or merge_head(wt) is None:
        return {}
    with gitlock.publish_lock(flow, sid):
        info, head = flows.require_flow(flow), merge_head(wt)
        if not head or not keep or kind_of(info, sid, wt, head) != BASE:
            save_and_abort(flow, info, sid, wt)
            return {}
        unsolved, solved = conflicts(wt)
        files = sorted({*unsolved, *solved}) or names(git(wt, 'diff', '--name-only', '-z', 'HEAD'))
        if not files:  # a conflict with no file is no conflict (`flowdone.conflicted`)
            save_and_abort(flow, info, sid, wt, fresh=True)
            note(flow, f'the driver aborted the open merge of {head[:12]} in {wt}',
                 'it changed no file, so it held no work')
            return {}
        return {'conflicts': shown(files),
                'conflict_sha': steps.require_step(info, sid).get('published_sha') or head_of(wt)}


def save_and_abort(flow, info, owner, wt, fresh=False):
    """Save the work of the open merge of the worktree, verify the copy, then abort the merge: the
    save folder, or None with no open merge. `SaveFailed`: the merge is still open."""
    head = merge_head(wt)
    if head is None:
        return None
    folder, files = save(flow, owner, wt, head, kind_of(info, owner, wt, head), fresh)
    # Git refuses to abort over an edit of a staged file and over `git add -N`. The save has them
    closed = {path: found for path, found in files.items() if not found['open']}
    git(wt, 'checkout-index', '-f', '-u', '-z', '--stdin',
        data=joined(path for path, found in closed.items() if found['entry'] and found['work']))
    gone = [path for path, found in closed.items() if not found['entry']]
    git(wt, 'update-index', '--force-remove', '-z', '--stdin', data=joined(gone))
    for path in gone:
        if closed[path]['work']:
            remove(wt, path)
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


def write_record(folder, record):
    """`merge.json` in ASCII: a file name can have bytes that are no text."""
    common.atomic_write(folder / RECORD, json.dumps(record, indent=1))


def same_work(folder, old, files, wt):
    """True when the worktree has the files of the save (old), or what the cleanup before the abort
    left of them after a kill or a refused abort: an edited file with its staged content."""
    for path, was in old.items():
        now = files.get(path)
        if now == was:
            continue
        if was['open'] or now and (now['work'] or dict(now, work=was['work']) != was):
            return False
        if now is None:  # a file of `git add -N` that left the index
            work, disk = was['work'], on_disk(wt, path)
            if was['entry'] or disk and (
                    not work or disk != (work['mode'], (folder / work['copy']).read_bytes())):
                return False
    return set(files) <= set(old)


def save(flow, owner, wt, head, kind, fresh=False):
    """(folder, files) of the verified save of the open merge. `SaveFailed`, with a problem record
    that names the files, when it is not safe: nothing changed in the worktree."""
    cause, files = f'{head[:12]}', {}
    try:
        start = head_of(wt)
        cause = f'{start[:12]}-{head[:12]}'
        files, copies = read(wt)
        blocking = shown(in_the_way(wt, files))
        if blocking:
            raise ValueError('move these untracked files away, the abort would delete them: '
                             + ', '.join(blocking[:SHOWN]))
        record = {'owner': owner, 'kind': kind, 'worktree': str(wt), 'start': start, 'head': head,
                  't': common.now(), 'fresh': fresh, 'files': files, 'restored': None}
        folder, number = common.flow_dir(flow) / FOLDER / f'{owner}-{cause}', 1
        while (folder / RECORD).exists():
            old = common.read_json(folder / RECORD) or {}
            if all(old.get(key) == record[key] for key in (
                    'owner', 'kind', 'worktree', 'start', 'head', 'restored')) \
                    and same_work(folder, old.get('files') or {}, files, wt) \
                    and verified(folder, copies):
                return folder, old['files']  # a kill came before the abort: the work is safe
            number += 1
            folder = folder.with_name(f'{owner}-{cause}-{number}')
        for name, raw in copies.items():
            common.atomic_write(folder / name, raw)
        if not verified(folder, copies):
            raise ValueError('a copy is not the same as its file')
        write_record(folder, record)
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


def restore(flow, owner, wt):
    """Merge the head of the newest save again (not one of a story merge: its journal runs it) and
    put its files back. The merge stays open, also with no conflict left. Nothing happens over an
    open merge."""
    found = None if merge_head(wt) else newest(flow, owner, (BASE, OTHER), wt)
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
    write_record(folder, dict(rec, restored={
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
    """Put the files of a save into the open merge of the worktree and mark the save. A file that
    cannot come back (a lost copy, a full disk) is named (`left`) and stops no other one."""
    unsolved, solved = conflicts(wt)
    stages, index = {**solved, **unsolved}, staged(wt)
    parents = [moved(wt, rec['start'], 'HEAD'), moved(wt, rec['head'], merge_head(wt))]

    def put(path, found):
        """True: the file came back. None: the merge itself made it equal again, so it needs
        nothing and gets no name. A file comes back only when Git has the same entries for it as
        at the save."""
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
            return None
        if not same or not (found['open'] or put_staged(folder, path, found, wt)):
            return False
        put_work(folder, path, found['work'], wt)
        return True

    done, left = [], []
    for path, found in rec['files'].items():
        try:
            back = put(path, found)
        except FAILURES:
            back = False
        if back is not None:
            (done if back else left).append(path)
    mark(folder, rec, wt, done, left)


def put_staged(folder, path, found, wt):
    """Stage the saved content, mode or deletion of a file and write it into the worktree. False for
    a copy that is damaged."""
    if not found['entry']:
        git(wt, 'rm', '-q', '-f', '--cached', '--ignore-unmatch', '--', f':(literal){path}')
        remove(wt, path)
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
    if work.get('gone'):
        remove(wt, path)
        return
    file = Path(wt) / path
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
    return prepared(flow, EPIC, wt, gitlock.git_lock(flow))


def story_work(flow, sid):
    """The worktree of a story before its next fix attempt: its newest save comes back. The result
    (`described`) also names the save of the story merge in the integration worktree, for the
    commit that conflicted."""
    step = ((flows.load_flow(flow) or {}).get('steps') or {}).get(sid) or {}
    work = prepared(flow, sid, step.get('worktree'), gitlock.publish_lock(flow, sid))
    sha = flows.conflict_of(step).get('conflict_sha')
    for folder, rec in saves(flow, EPIC):
        if sha and (rec['kind'], rec['head']) == (STORY, sha):
            work['left'] += [path for path in shown(rec['files']) if path not in work['left']]
            work['folders'].append(str(folder))
            break
    return work


def prepared(flow, owner, wt, lock):
    """`restore` under the lock of the worktree, then `described`. A failure is a note: the attempt
    starts all the same, and its text names the folder of the work that did not come back."""
    if wt and Path(wt).is_dir():
        try:
            with lock:
                restore(flow, owner, wt)
        except FAILURES as exc:
            note(flow, f'the driver could not put the saved work of a merge back in {wt}',
                 common.one_line(exc))
        with contextlib.suppress(flows.FlowError):  # a folder that Git cannot read
            return described(flow, owner, wt)
    return {'open': None, 'files': [], 'back': [], 'left': [], 'folders': []}


def described(flow, owner, wt):
    """What a fix model must know of its worktree (the names of files as plain text):

        open     the commit of the open merge, or None
        files    its files that are not resolved
        back     the files that a restore put into this merge
        left     the saved files that are not in it
        folders  the saves to read
    """
    head = merge_head(wt)
    work = {'open': head, 'files': shown(sorted(conflicts(wt)[0])), 'back': [], 'left': [],
            'folders': []}
    for folder, rec in saves(flow, owner):
        back = rec.get('restored')
        if rec['kind'] == STORY or merged(wt, rec['head']) or back and (
                back['start'], back['head']) != (head_of(wt), head):
            continue  # its work is in the branch or in an earlier merge, or `story_work` names it
        work['back'] += shown(back['files']) if back else []
        work['left'] += shown(back['left'] if back else rec['files'])
        work['folders'].append(str(folder))
    return work

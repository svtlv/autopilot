"""The removal of merged work: the worktree, the remote branch and the local branch that a flow made.
`cleanup` calls `remove_work` for a story, for the run of a simple flow and for a side task.

    read the host: the tips, the proofs ─► places.lock ─► look at the folder, its users and the tips
      again ─► read the targets again ─► save the proofs ─► worktree ─► remote branch
      ─► local branch    (each result at once)

Nothing goes that can hold work:
- Only what the flow made: a creation record says `made` (`creation`), and the branch has the owner
  mark of the flow. A remote branch also needs the fact `made` of its remote. The push URL must name a
  repository where the flow made the branch: else nothing goes, because nobody read the branch of the
  flow, and a branch that is not there is not `gone` either. With more than one push URL, the branches
  stay: a delete goes to each URL, and the checks read the first one only.
  One try reads the remote and deletes at the URL that it saw first, not at the name of the remote.
  With more than one such repository in the record, the branch stays until a try looked at each one.
  A branch that is gone is no longer `made`: a later one with this name stays. The record says that a
  delete began before Git runs. When nobody saw its end and the branch is there, it stays: somebody
  can have made it again.
- Only merged work: the local tip and the remote tip each have a proof (`mergeproof`). One tip with no
  proof keeps the worktree and both branches. The proof comes with no lock, so its target is read
  again under the locks. A saved proof counts only in the repository where it was made, and only
  while its target has the work, or is gone.
- What another clean-up removed since the read stays removed in the record.
- Only the recorded folder with the recorded branch in it. With the branch in another folder, all of
  it stays. The main checkout and the checkout of a flow never go.
- No folder with changes or untracked files (also an ignored config that somebody wrote), with a
  session that works, that another record uses
  (`placeuse`) or that this command runs in.

A folder with no file (empty, or with empty folders only) and the entry of a missing folder hold
nothing, so they go first, also when the branch stays. The worktree goes without --force. The remote branch goes with a lease, and the local one with
`git update-ref -d <ref> <tip>`: each stays when its tip moved. A kill between two of the parts is
finished by the same command, also when the target of the proof is gone: the entry of the creation
record keeps the proof and the tips.

`remove_work` never raises for a refusal. Its result has the reasons, the flow log gets one line, and
the entry has a fixed reason code for each part that stays.

Layer: it imports `common`, `creation`, `mergeproof`, `placeuse`, `backlog`, `flows`, `gitlock`, `ini`,
`layout`, `remotes`, `routerlog`, `steps` and `worktree`. `cleanup` imports it.
"""
import os
import stat
import subprocess
from pathlib import Path

from . import common, creation, mergeproof, placeuse
from .backlog import same_path
from .creation import GONE, MADE, REMOVED, REUSED
from .flows import require_flow
from .gitlock import places_lock
from .ini import router_log_path
from .layout import inside
from .placeuse import SESSION, UNREAD, USED  # noqa: F401  (the reason codes are all here)
from .remotes import push_place, push_urls, remote_sha, tracking_ref, untracked_target
from .routerlog import KEPT_LOG
from .steps import git, tail, untracked_configs
from .worktree import RUNNER_PROGRESS, branch_owner, porcelain_paths, worktrees

SHOWN = 5  # paths named in a reason
CLEANUP_POINTS = ('cleanup.removed', 'cleanup.pushed')  # test-only
PARTS = ('worktree', 'remote_branch', 'local_branch')  # in the order of their removal
TIPS = {'proof': 'local_tip', 'remote_proof': 'remote_tip'}  # each proof, and the tip that it proves
# the reason codes of a part that stays, beside REUSED (the flow did not make it) and the ones of
# `placeuse`: SESSION, USED and UNREAD (nobody can read it now)
NO_RECORD, OTHER_OWNER, CHECKOUT = 'no-record', 'other-owner', 'checkout'
ELSEWHERE, OTHER_BRANCH = 'elsewhere', 'other-branch'  # the branch, or the folder, is not as recorded
CHANGES, INSIDE = 'changes', 'inside'
UNMERGED, NO_TARGET, MOVED = 'unmerged', 'no-target', 'moved'
SEVERAL, REPOINTED, INTERRUPTED = 'push-urls', 'repointed', 'interrupted'
BUSY, FAILED = 'busy', 'failed'


def untracked(folder, name):
    return git(folder, 'ls-files', '--error-unmatch', '--', name)[0] != 0


def config_copies(source, folder, dirty):
    """The dirty files of folder that are untracked copies of a config of source, byte for byte:
    copy_configs made them, and they are no work of the story."""
    configs = set(untracked_configs(source))
    found = []
    for name in dirty:
        copy, original = Path(folder) / name, Path(source) / name
        if name in configs and untracked(folder, name) and copy.is_file() and copy.read_bytes() == original.read_bytes():
            found.append(name)
    return found


def changed_configs(source, folder):
    """The untracked configs of folder, also ignored ones, that are no byte copy of the one of
    source. Somebody wrote them, and `git worktree remove` deletes an ignored file with no word."""
    found = []
    for name in untracked_configs(folder):
        copy, original = Path(folder) / name, Path(source) / name
        if not (original.is_file() and copy.read_bytes() == original.read_bytes()):
            found.append(name)
    return found


def keep_router_logs(folder):
    """Copy the router log that lies inside folder to each session that wrote it: the removal of
    the worktree deletes the ignored log, and the report reads the models from it."""
    for sid, meta in placeuse.sessions_in(folder):
        log = router_log_path(meta['repo']) if meta and meta.get('repo') else None
        if log and log.is_file() and inside(log, folder):
            common.atomic_write(common.state_root() / 'sessions' / sid / KEPT_LOG,
                                log.read_bytes())


def drop_copies(folder, names):
    """Delete the config copies before `git worktree remove`; the text of the first failure, or
    None. A locked or read-only file is a reason to keep the folder, not a crash."""
    for name in names:  # git worktree remove refuses untracked files
        try:
            (Path(folder) / name).unlink()
        except OSError as exc:
            return f'cannot delete {name}: {exc.strerror or exc}'
    return None


def folder_blockers(repo, folder):
    """([(code, text)] of the reasons to keep the worktree folder, the files to delete before the
    removal: config copies and untracked runner logs)."""
    reasons = placeuse.busy(folder)
    try:
        here = os.getcwd()
    except OSError:
        here = None
    if here and inside(here, folder):
        reasons.append((INSIDE, 'this command runs inside it: run it from another folder'))
    try:
        dirty = porcelain_paths(str(folder), strict=True)
        changed = changed_configs(repo, folder)
        copies = config_copies(repo, folder, dirty)
    except (OSError, subprocess.SubprocessError):
        return [*reasons, (UNREAD, 'Git cannot read its changes')], []
    # a repository with no ignore rule for the runner logs: they are no work of the story
    copies += [p for p in dirty if p.startswith(RUNNER_PROGRESS) and untracked(folder, p)]
    left = list(dict.fromkeys([*(p for p in dirty if p not in copies), *changed]))
    if left:
        more = f' and {len(left) - SHOWN} more' if len(left) > SHOWN else ''
        reasons.append((CHANGES, f"it has changes or untracked files: {', '.join(left[:SHOWN])}"
                                 f'{more}'))
    return reasons, copies


def log_once(flow, kind, branch, text, reason):
    """One decision line of the clean-up of branch: a second try with the same result adds none."""
    folder = common.flow_dir(flow)
    if any(d.get('cleanup') == branch and d.get('text') == text
           for d in common.read_jsonl(folder / 'decisions.jsonl')):
        return
    common.log_decision(folder, kind=kind, by='autopilot', cleanup=branch, text=text,
                        reason=reason)


# the removal ---------------------------------------------------------------------------------

def real_folder(path):
    """True for a folder that is no link and no junction."""
    found = os.lstat(path)
    reparse = getattr(found, 'st_file_attributes', 0) & 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
    return stat.S_ISDIR(found.st_mode) and not reparse


def holds_no_file(folder):
    """True when the folder holds folders only, at any depth. A link counts as a file."""
    with os.scandir(folder) as found:
        inside = [entry.path for entry in found]
    # the files of this level first: a worktree has `.git` here, so no walk goes into its tree
    return all(map(real_folder, inside)) and all(map(holds_no_file, inside))


def remove_folders(folder):
    """Remove a folder that holds no file, with `rmdir` only: a file that comes now stays."""
    with os.scandir(folder) as found:
        inside = [entry.path for entry in found]
    for path in inside:
        if real_folder(path):
            remove_folders(path)
    os.rmdir(folder)


class Removal:
    """One try to remove the worktree and the branches of merged work: `read`, and then `run` under
    `places_lock`. The arguments: see `remove_work`. `results` has the code of each part."""

    def __init__(self, flow, repo, branch, label, recorded, remote, targets, request, start=None):
        self.flow, self.repo, self.branch, self.label = flow, str(repo), branch, label
        self.remote, self.request, self.start = remote, request, start or (None, None)
        self.targets = [name for name in dict.fromkeys(targets) if name and name != branch]
        self.record = creation.Record(flow, repo, branch)
        self.record.settle()  # a kill can have stopped the creation before its fact
        self.entry = self.record.entry() or {}
        self.saved = self.entry.get('cleanup') or {}  # what an earlier try left
        self.folder = self.entry.get('folder') or recorded
        self.local, self.tip = '', ''  # the local and the remote tip; None: nobody can read it
        # the recorded folder: its row of `git worktree list`, is it there (None: not known), ...
        self.row, self.there, self.empty = None, None, False
        self.proofs, self.reasons, self.results = {}, [], {}
        self.away = None  # (code, text) why the push URL is no place to read or delete the branch
        self.urls = None  # the push URLs that `read` saw
        self.url = self.place = None  # the first one, for each read and the delete; its repository
        self.others = []  # the repositories of the record that this URL does not name
        self.old = set()  # the names of the proofs that an earlier try saved

    def no(self, code, text, *parts):
        """A reason why the parts stay (with none given: all three)."""
        if text not in self.reasons:
            self.reasons.append(text)
        for part in parts or PARTS:
            self.results.setdefault(part, code)

    # the host and the proofs, with no lock of the places -------------------------------------

    def read(self):
        """Read the tips, and prove that each one is merged."""
        self.local, self.tip = None, None
        try:
            self.local = mergeproof.local_tip(self.repo, self.branch)
            self.tip = ''
            self.remote = mergeproof.remote_of(
                self.repo, (self.entry.get('remote') or {}).get('name') or self.remote)
            if self.remote:
                self.urls = push_urls(self.repo, self.remote)
                if self.urls:
                    self.url = self.urls[0]
                    self.place = push_place(self.url, self.repo)
                self.tip = mergeproof.host_tip(self.repo, self.remote, self.branch, self.url)
        except mergeproof.Unread as exc:
            self.tip = None
            self.no(UNREAD, str(exc))
            return
        if not self.entry:
            return
        if self.tip:  # it can be an own push that a kill stopped before its fact
            creation.on_remote(self.flow, self.repo, self.remote, self.branch, self.tip, self.url)
            self.entry = self.record.entry() or {}
        found, problem = mergeproof.targets(self.repo, self.remote, self.targets, self.url)
        for tip, name, what in (
                (self.local, 'proof', f'the branch {self.branch}'),
                (self.tip, 'remote_proof', f'the remote branch {self.remote}/{self.branch}')):
            if not tip:
                continue
            own = []  # a tip with no work of its own: the branch of the start holds it too
            if tip == self.start[0]:
                own, unread = mergeproof.targets(self.repo, self.remote, [self.start[1]], self.url)
                problem = problem or unread
            proof = mergeproof.prove(self.repo, tip, [*found, *own], self.request)
            if not proof:
                try:
                    proof = self.old_proof(name, tip)
                except mergeproof.Unread as exc:
                    problem = problem or str(exc)
            if proof:  # `place`: the target is a branch of this repository only
                self.proofs.update({name: {**proof, 'place': self.place}, TIPS[name]: tip})
            elif problem:
                self.no(UNREAD, problem)
            elif not self.targets:
                self.no(NO_TARGET, f'no record says where the work of {what} goes ({tip[:12]})')
            else:
                self.no(UNMERGED, f"{what} has commits that are not merged into "
                                  f"{' or '.join(self.targets)} ({tip[:12]})")

    def old_proof(self, name, tip):
        """The saved proof of the same tip when a removal began with it, or None. Its target can be
        gone since then. A target that is there must still have the work. A proof of another
        repository says nothing here. Unread: see `still_holds`."""
        proof = self.saved.get(name)
        began = any(self.saved.get(part, FAILED) in (None, REMOVED) for part in PARTS)
        if not proof or not began or self.saved.get(TIPS[name]) != tip \
                or proof.get('place') != self.place \
                or mergeproof.still_holds(self.repo, self.remote, proof, self.url) is False:
            return None
        self.old.add(name)
        return proof

    # the last look, under `places_lock` ------------------------------------------------------

    def confirm(self):
        """Read the target of each proof again: a force push can take the work out of it after
        `read`. Only the target of a saved proof can be gone. A proof that does not count any more
        goes with its tip: the record never gets a tip beside the proof of another one."""
        for name, tip in (('proof', self.local), ('remote_proof', self.tip)):
            if not tip:  # another clean-up removed it (`settled`), or it was never there
                continue
            proof = self.proofs[name]
            try:
                holds = mergeproof.still_holds(self.repo, self.remote, proof, self.url)
                code, why = UNMERGED, f"{proof['target']} lost the work since the check"
            except mergeproof.Unread as exc:
                holds, code, why = False, UNREAD, str(exc)
            if not (holds or holds is None and name in self.old):
                del self.proofs[name], self.proofs[TIPS[name]]
                self.no(code, why)

    def settled(self, saved):
        """Forget the tips that another clean-up removed since `read`: saved is what `read` saw."""
        done = [part for part in PARTS if self.saved.get(part) in (REMOVED, GONE)
                and saved.get(part) not in (REMOVED, GONE)]
        if 'local_branch' in done:
            self.local = ''
        if 'remote_branch' in done:
            self.tip = ''

    def look(self):
        """Read each fact again that can change while nobody holds the lock."""
        rows = worktrees(self.repo)
        if rows is None:
            self.no(UNREAD, f'Git cannot list the worktrees of {self.repo}')
            return
        holders = [path for path, branch in rows if branch == self.branch]
        self.there = bool(self.folder) and os.path.lexists(self.folder)
        if not self.entry:
            if self.local or self.tip or self.there or holders:
                self.no(NO_RECORD, 'no creation record says that this flow made it')
            return
        gone = self.saved.get('worktree') in (REMOVED, GONE)
        if gone:  # a folder with this name is a later one
            self.there = False
        else:
            self.row = next((row for row in rows if same_path(row[0], self.folder)), None)
        try:
            if self.local is not None and \
                    mergeproof.local_tip(self.repo, self.branch) != self.local:
                self.no(MOVED, f'the branch {self.branch} moved since the check')
        except mergeproof.Unread as exc:
            self.no(UNREAD, str(exc))
        owner = branch_owner(self.repo, self.branch)
        if owner != self.flow and (
                self.local or self.tip and self.own_remote() and not self.interrupted()):
            self.no(OTHER_OWNER, f'another flow owns the branch {self.branch}' if owner else
                    f'the branch {self.branch} has no owner mark of a flow')
        for path in holders:
            if gone or not same_path(path, self.folder):
                self.no(ELSEWHERE, f'{self.branch} is checked out in {path}')
        if self.there or self.row:
            self.look_at_folder(rows[0][0])

    def own_remote(self):
        return (self.entry.get('remote') or {}).get('state') == MADE

    def interrupted(self):
        """True when an earlier delete of the remote branch began, and nobody saw its end."""
        return self.place in ((self.entry.get('remote') or {}).get('deleting') or ())

    def wrong_place(self):
        """(code, text) why the push URL that `read` saw says nothing about the branch that the
        flow made, or None."""
        if not (self.remote and self.own_remote()) or self.urls is None or \
                self.saved.get('remote_branch') == REMOVED and not self.tip:
            return None
        if not self.urls:
            return UNREAD, f'Git cannot read the push URL of {self.remote}'
        made = creation.places_of(self.entry['remote'])
        if self.place not in made:
            return (REPOINTED, f"the flow made {self.branch} at {' and '.join(made) or 'no known URL'}, "
                               f'and {self.remote} pushes to {self.place} now')
        if len(self.urls) > 1:
            return (SEVERAL, f'the remote {self.remote} has {len(self.urls)} push URLs: a delete of '
                             f'{self.branch} goes to each one')
        self.others = [one for one in made if one != self.place]
        return None

    def look_at_folder(self, main):
        """The reasons to keep the recorded folder. main: the main checkout of the repository."""
        checkout = require_flow(self.flow)['repo']
        if any(same_path(self.folder, one) for one in (checkout, main, self.repo)):
            self.no(CHECKOUT, 'it is the checkout of the flow' if same_path(self.folder, checkout)
                    else 'it is the main checkout of the repository')
            return
        if self.entry['worktree_state'] != MADE:
            self.no(REUSED, 'the flow did not make the worktree')
            return
        try:
            self.empty = os.path.isdir(self.folder) and real_folder(self.folder) \
                and holds_no_file(self.folder)
        except OSError as exc:
            self.no(UNREAD, f'cannot read the folder: {exc.strerror or exc}')
            return
        if self.row[1] != self.branch if self.row else not self.empty:
            self.no(OTHER_BRANCH, f'the folder does not have {self.branch} checked out')
            return
        found = placeuse.claims(self.folder, self.flow, self.branch)
        if self.there and not self.empty:
            found += folder_blockers(checkout, self.folder)[0]
        for code, text in found:
            self.no(code, text)

    # the parts, under `places_lock` ----------------------------------------------------------

    def run(self, held=None):
        """The last look, and the removal of each part. It gives the output of `remove_work`. held:
        flow.json of a caller that holds `flow.lock` too (`gitlock.clean_locks`)."""
        self.record.held = held
        if self.entry:  # it can have changed since `read`, which proves nothing with no entry
            saved, self.entry = self.saved, self.record.entry() or {}
            self.saved = self.entry.get('cleanup') or {}
            self.folder = self.entry.get('folder') or self.folder
            self.settled(saved)
        self.away = self.wrong_place()
        if self.away and self.tip == '':
            self.tip = None  # no branch there is no proof that the one of the flow is gone
        if self.away and self.away[0] != SEVERAL:  # `read` proved a branch of another repository
            self.no(*self.away)
        unproved = len(self.reasons)
        self.look()
        if self.entry and not self.reasons:
            self.confirm()
        if not self.entry or len(self.reasons) > unproved:
            if not unproved:  # the work stays, but it is merged: the report says so
                self.record.cleaned(**self.proofs)
            return self.result()
        if unproved:  # the branches stay, and so does a folder that holds something
            if self.empty or not self.there:
                self.drop_worktree()
            return self.result()
        # the proofs first: after a kill, None says that the removal of a part can have run
        self.record.cleaned(**self.proofs, **{
            part: None for part in PARTS if self.saved.get(part) not in (REMOVED, GONE)})
        if self.drop_worktree() and self.drop_remote():
            self.drop_local()
        return self.result()

    def gone(self, part, did):
        """The part is not there any more: save it at once. did: this call removed it."""
        name = (self.entry.get('remote') or {}).get('name')
        if part == 'remote_branch' and name:  # a later branch of this name is not of this push
            self.record.remote(name, lambda old: {'name': name, 'state': REUSED})
        old = self.saved.get(part, FAILED)  # None: a kill stopped its removal
        self.results[part] = REMOVED if did or old in (None, REMOVED) else GONE
        self.record.cleaned(**{part: self.results[part]})

    def drop_worktree(self):
        did, problem = self.there, None
        if self.there and self.empty:
            try:
                remove_folders(self.folder)
            except OSError as exc:
                problem = f'cannot delete the empty folder: {exc.strerror or exc}'
        elif self.there:
            keep_router_logs(self.folder)
            # a new look: the owner can change a file while `confirm` reads the host
            blockers, copies = folder_blockers(require_flow(self.flow)['repo'], self.folder)
            if blockers:
                for code, text in blockers:
                    self.no(code, text)
                return False
            problem = drop_copies(self.folder, copies)
        if self.row and not problem:  # also for a missing folder: it drops this one entry only
            code, msg = git(self.repo, 'worktree', 'remove', self.row[0], timeout=120)
            problem = None if code == 0 else f'git worktree remove failed: {tail(msg)}'
        if problem:
            self.no(FAILED, problem)
            return False
        common.crash_point('cleanup.removed')
        self.gone('worktree', did)
        return True

    def drop_remote(self):
        if self.tip and not self.own_remote():
            self.no(REUSED, f'the flow did not make the remote branch {self.remote}/{self.branch}',
                    'remote_branch')
            return True
        if self.away:  # the local branch stays too: its owner mark is needed for a later delete
            self.no(*self.away, 'remote_branch', 'local_branch')
            return False
        if self.tip and self.interrupted():
            self.no(INTERRUPTED, f'a delete of {self.remote}/{self.branch} was interrupted: the branch '
                    'that is there now can be a new one', 'remote_branch',
                    *(['local_branch'] if self.others else []))  # its owner mark is needed there
            return not self.others
        if self.tip and not self.delete_remote():
            return False
        common.crash_point('cleanup.pushed')
        if self.others:  # the flow made the branch there too: the record keeps them for a next try
            self.move(None)
            self.tip = None  # not gone: it can be at the other ones
            self.no(REPOINTED, f"the flow also made {self.branch} at {' and '.join(self.others)}, "
                               f'and {self.remote} does not push there now',
                    'remote_branch', 'local_branch')
            return False
        self.gone('remote_branch', bool(self.tip))
        return True

    def move(self, field):
        """Save the repository that this try looks at in this field of the remote (`creation.at`)."""
        self.record.remote(self.remote, lambda old: creation.at(old, self.remote, self.place,
                                                                field=field))

    def delete_remote(self):
        """Delete the remote branch at the URL that `read` saw: the name of the remote can mean
        another one now. False with the reason when the branch is still there."""
        target, env = untracked_target(self.url)
        self.move('deleting')  # a kill leaves this: then nobody knows if the delete arrived
        # the lease: a branch that moved since the check stays
        code, msg = git(self.repo, 'push', f'--force-with-lease=refs/heads/{self.branch}:'
                        f'{self.tip}', target, '--delete', f'refs/heads/{self.branch}',
                        timeout=300, env=env)
        now = remote_sha(self.repo, self.remote, self.branch, self.url) if code != 0 else ''
        if now != '':
            if now and code is not None:  # Git ended, and the branch is there: nothing deleted it
                self.move('urls')
            self.no(MOVED if now and now != self.tip else FAILED,
                    f'git push {self.remote} --delete {self.branch} failed: {tail(msg)}',
                    'remote_branch', 'local_branch')
            return False
        # this push leaves the tracking ref of the remote. It goes only when it is of this
        # repository, and only with the deleted commit
        ref = tracking_ref(self.repo, self.remote, self.branch, self.place)
        if ref:
            git(self.repo, 'update-ref', '-d', ref, self.tip)
        return True

    def drop_local(self):
        if self.local:
            rows = worktrees(self.repo)  # the push took time
            if self.entry['branch_state'] != MADE:
                why = (REUSED, f'the branch {self.branch} was there before the flow')
            elif rows is None or any(branch == self.branch for _, branch in rows):
                why = (ELSEWHERE, f'{self.branch} is checked out in another folder now')
            else:
                # the lease: Git deletes the branch only while its tip is the proved commit
                code, msg = git(self.repo, 'update-ref', '-d', f'refs/heads/{self.branch}',
                                self.local)
                why = code != 0 and self.not_deleted(msg)
            if why:
                self.no(*why, 'local_branch')
                return
        if branch_owner(self.repo, self.branch) == self.flow:  # update-ref leaves the settings
            git(self.repo, 'config', '--remove-section', f'branch.{self.branch}')
        self.gone('local_branch', bool(self.local))

    def not_deleted(self, msg):
        """(code, text) after a failed `update-ref -d`, or None when the branch is not there."""
        try:
            if not mergeproof.local_tip(self.repo, self.branch):
                return None
        except mergeproof.Unread as exc:
            return UNREAD, str(exc)
        return MOVED, f'the branch {self.branch} moved since the check: {tail(msg)}'

    # the result ------------------------------------------------------------------------------

    def result(self):
        """The output, with a reason code of each part that stays in the creation record. A part
        that was never there does not stay."""
        for part, here in (('worktree', self.there is not False or self.row),
                           ('remote_branch', self.tip != '' or self.others),
                           ('local_branch', self.local != '')):
            if not here and self.results.get(part) != REMOVED:
                self.gone(part, False)
        self.record.cleaned(**self.results)
        stays = [part for part in PARTS if self.results[part] not in (REMOVED, GONE)]
        if self.reasons:
            what = [f'the worktree {self.folder}'] if 'worktree' in stays else []
            what += ['the branch'] if 'local_branch' in stays else \
                ['the remote branch'] if 'remote_branch' in stays else []
            log_once(self.flow, 'recovery', self.branch,
                     f"Kept {' and '.join(what)} {self.branch} of {self.label}: "
                     f"{'; '.join(self.reasons)}", 'the clean-up removes nothing that can hold '
                     'work; fix the cause, then run the same command again')
        words = {part: 'kept' if part in stays else
                 'deleted' if self.results[part] == REMOVED else 'gone' for part in PARTS}
        return {'removed': 'worktree' not in stays, 'done': not stays, 'worktree': self.folder,
                'branch': self.branch, 'remote_branch': words['remote_branch'],
                'local_branch': words['local_branch'], 'kept': self.reasons}


def remove_work(flow, repo, branch, label, recorded, remote, targets, start=None):
    """Remove the worktree, the remote branch and the local branch of merged work of the flow.

    label: the name of the work in the flow log. recorded: its folder, for a flow with no creation
    record. remote: the remote of the record, or None for the one of the repository. targets: the
    branches that can hold the work. start: (commit, branch) where the work began: a tip that is still
    this commit is also merged when that branch holds it.

    Returns {removed (the worktree is gone), done (nothing is left), worktree, branch,
    remote_branch, local_branch ('deleted', 'gone' or 'kept'), kept: [reasons]}. It never
    raises for a refusal. The caller holds git_lock.
    """
    job = Removal(flow, repo, branch, label, recorded, remote, targets, None, start)
    job.read()
    try:
        with places_lock():
            return job.run()
    except common.LockTimeout as exc:
        job.no(BUSY, f'another command changes the work places now: {exc}')
        job.tip = job.tip or None  # no last look: a branch that `read` did not find is not `gone`
        return job.result()

"""The creation records of a flow: which branch, worktree and remote branch the flow made itself.

    intent ─► git worktree add, or git push ─► fact        (a kill can stop it at each arrow)

The clean-up of merged work deletes only what has a record here. The list `made` of flow.json has
one entry for each repository and branch:

    kind, id        `epic`, `story`, `run` or `side`, and the id of the epic, story, run or task
    repo, git_dir   the checkout that Git ran in, and its common Git folder: it names the repository
    branch          the name of the branch
    branch_state    `made` (this flow made it) or `reused` (it was there)
    folder          the folder of the worktree
    worktree_state  `made` or `reused`
    intent          True from the intent to the fact. After a kill, nobody knows yet if Git ran
    remote          {name, state, urls, open, deleting}: the branch on the remote `name`, after the
                    first push of this flow. The name of a remote is no proof: its URL can change.
                    So a `made` one names each repository (`remotes.push_place`) in one of three
                    fields, until the clean-up looked there. `urls`: a push made the branch there.
                    `open`: {repository: commit} of each push that nobody saw end. `deleting`: the
                    clean-up began to delete it, and nobody saw the end
    cleanup         the removal of the merged work (`cleanup`), after its first try:
                    {proof, remote_proof, local_tip, remote_tip} (the merge proof of each tip), and
                    the result of `worktree`, `remote_branch` and `local_branch`, each apart:
                    `removed`, `gone` (it was not there), the reason code why it stays, or None
                    while the removal runs. `keep` says why no try comes now, and `sessions` has the
                    live sessions that hold the worktree (`flowclean`)

Rules:
- `made` stays `made`: a rerun after a kill finds the worktree of its own intent in the same folder.
  A worktree in another folder is another one: `reused`. Its branch then keeps `made` only when the
  fact was there before.
- A worktree that is made again from its branch is `made`. The state of its branch does not change.
- A worktree that is made again starts with no `cleanup`, and it forgets a remote branch that the
  clean-up removed.
- A failed `git worktree add` that left no branch and no folder takes its intent back.
- The remote branch is `made` only when a push of this flow made it (`git push --porcelain`), in the
  repository that the output of this push names: the URL can change after the intent. After a kill,
  an open push is `made` only when the tip in its repository is the commit of that push, and only at
  the first push URL: nobody read the other ones. An equal tip with no open push proves nothing:
  `reused`.
- An open push stays open until somebody reads its own repository. A look at another one, or a later
  push to it, keeps `urls` and `open`. A failed push reads its repository at once: with no branch
  there, it made nothing.
- A branch that is there after an open delete can be a new one of somebody else. So it stays.
- After the clean-up saw that the branch is gone from each repository, it is `reused`: a later
  branch of this name needs a new push of this flow.
- A branch with no entry gets none at a push: nobody knows who made it, so it stays. A flow of an
  older version has no entry, and neither has a branch that the runner made in the main checkout.
- `flow rebuild` makes the epic worktree before flow.json is there. Its entries go into the file
  `made-intent.json` of the flow folder first (`draft`), and then into the new flow.json.

A flow with no flow.json, or a run with no flow, has no record: each function then does nothing.

Layer: it imports `backlog`, `common`, `flows`, `place`, `remotes` and `worktree`. `steps`, `sideplace`,
`designstart`, `epicmerge`, `publish`, `runcmd`, `rebuild`, `cleanwatch` and the supervisor import it.
"""
import contextlib
import re
from pathlib import Path

from . import common
from .backlog import same_path
from .flows import FlowError, edit_flow, flow_file, load_flow
from .place import has_local_branch
from .remotes import push_place, push_places, push_urls, remote_sha, shown_url
from .worktree import branch_owner, owner_key

FIELD = 'made'  # of flow.json and of the draft file
DRAFT = 'made-intent.json'  # in the flow folder of a `flow rebuild` that has no flow.json yet
MADE, REUSED = 'made', 'reused'
REMOVED, GONE = 'removed', 'gone'  # the results of `cleanup` of a part that is not there any more
KEEP, DELIVERABLE = 'keep', 'deliverable'  # of `cleanup`: no try, and the work is the result of the flow
SESSIONS = 'sessions'  # of `cleanup`: the ids of the live sessions in a worktree with merged work
EPIC, STORY, RUN, SIDE = 'epic', 'story', 'run', 'side'
KEYS = ('kind', 'id', 'git_dir', 'branch', 'branch_state', 'folder', 'worktree_state')
IDS = {EPIC: 'epic', RUN: 'simple'}  # the ids of conductor.json: `EPIC_ID` and `SIMPLE_ID`
CREATION_POINTS = ('creation.intent', 'creation.made', 'creation.pushing',
                   'creation.pushed')  # test-only


# the entries ---------------------------------------------------------------------------------

def entries(info):
    """The entries of flow.json or of the draft file. A damaged one is left out."""
    found = info.get(FIELD) if isinstance(info, dict) else None
    return [e for e in found if isinstance(e, dict) and all(e.get(key) for key in KEYS)] \
        if isinstance(found, list) else []


def repository(folder):
    """The name of the repository around folder in an entry: its common Git folder, or ''."""
    return str(common.git_common_dir(folder) or '')


def find(info, git_dir, branch):
    """The entry of the branch in the repository git_dir, or None."""
    return next((e for e in entries(info)
                 if (e['git_dir'], e['branch']) == (git_dir, branch)), None)


def result(entry, part):
    """The saved result of the clean-up of a part (`worktree`, `remote_branch`, `local_branch`)."""
    return (entry.get('cleanup') or {}).get(part)


def made_parts(entry):
    """The parts of the entry that the flow made and that the clean-up did not remove."""
    states = {'worktree': entry['worktree_state'], 'local_branch': entry['branch_state'],
              'remote_branch': (entry.get('remote') or {}).get('state')}
    return [part for part, state in states.items()
            if state == MADE and result(entry, part) not in (REMOVED, GONE)]


def is_removed(entry):
    """True when the clean-up removed the worktree of the entry, or found none."""
    return result(entry, 'worktree') in (REMOVED, GONE)


def has_moved(info, folder, branch):
    """True when another flow took over the folder with branch from the flow of info (`moved`)."""
    return bool(info.get('taken_over')) and any(
        isinstance(row, dict) and row.get('branch') == branch and same_path(row.get('folder'), folder)
        for row in info.get('moved') or ())


def subject(info, branch):
    """(kind, id) of a branch that flow.json records; each other one is of a run."""
    if ((info or {}).get('epic') or {}).get('branch') == branch:
        return EPIC, IDS[EPIC]
    for sid, step in ((info or {}).get('steps') or {}).items():
        if step.get('branch') == branch:
            return STORY, sid
    return RUN, IDS[RUN]


def save(info):
    """Write flow.json for a caller that holds its lock: `edit_flow` would wait for this lock."""
    info['updated'] = common.now()
    common.write_json(flow_file(info['flow']), info)


@contextlib.contextmanager
def _edit(flow, draft, held=None):
    """The record that holds the entries, for a change: flow.json under the flow lock, or the
    draft file (`flow rebuild` holds the epic lock). held: see `Record`."""
    if held is not None:
        yield held
        save(held)
        return
    if not draft:
        with edit_flow(flow) as info:
            yield info
        return
    info = {FIELD: read_draft(flow)}
    yield info
    common.write_json(common.flow_dir(flow, create=True) / DRAFT, info)


class Record:
    """The entry of one branch of a flow. kind and sid: what the branch is for; with no kind, the
    entry or flow.json says it (`subject`). draft: the entry goes into the draft file.

    A caller that holds `flow.lock` puts its flow.json into `held`: each change goes into it, and it
    is saved at once."""

    held = None

    def __init__(self, flow, repo, branch, kind=None, sid=None, draft=False):
        self.flow, self.repo, self.branch, self.draft = flow, str(repo), branch, draft
        self.kind, self.sid = kind, sid or IDS.get(kind)
        self.git_dir = repository(repo) if flow and (draft or load_flow(flow) is not None) else ''

    def entry(self):
        """The saved entry, or None."""
        if not self.git_dir:
            return None
        info = self.held if self.held is not None else \
            {FIELD: read_draft(self.flow)} if self.draft else load_flow(self.flow)
        return find(info, self.git_dir, self.branch)

    def _put(self, change):
        """Save change(the entry, or None) in place of the entry; None removes it."""
        if not self.git_dir:
            return
        with _edit(self.flow, self.draft, self.held) as info:
            rows, old = entries(info), find(info, self.git_dir, self.branch)
            new = change(old, info)
            info[FIELD] = [e for e in (new if e is old else e for e in rows) if e] \
                + ([new] if new and old is None else [])

    def _new(self, old, info, folder, branch_state, worktree_state, **more):
        """A new entry. It takes only the remote branch from the old one."""
        kind, sid = (self.kind, self.sid) if self.kind else \
            (old['kind'], old['id']) if old else subject(info, self.branch)
        remote = {'remote': old['remote']} if old and old.get('remote') \
            and result(old, 'remote_branch') not in (REMOVED, GONE) else {}
        return {'kind': kind, 'id': sid, 'repo': self.repo, 'git_dir': self.git_dir,
                'branch': self.branch, 'branch_state': branch_state, 'folder': str(folder),
                'worktree_state': worktree_state, **remote, **more}

    @contextlib.contextmanager
    def adding(self, folder, new):
        """Around the `git worktree add` of the branch in folder: the intent before it, the fact
        after it. new: the command makes the branch too, so it gets the owner mark first."""
        before = self.entry()
        self._put(lambda old, info: self._new(
            old, info, folder, MADE if new else old['branch_state'] if old else REUSED, MADE,
            intent=True))
        common.crash_point('creation.intent')
        try:
            with owner_mark(self.flow, self.repo, self.branch) if new and self.git_dir \
                    else contextlib.nullcontext():
                yield
        except BaseException:  # also the SystemExit of `die`
            if not (new and has_local_branch(self.repo, self.branch) or Path(folder).exists()):
                with contextlib.suppress(FlowError, OSError):  # the first error counts
                    self._put(lambda old, info: before)
            raise
        common.crash_point('creation.made')
        self.found(folder)

    def found(self, folder):
        """The branch is checked out in folder: the fact of an own intent, or a reuse."""
        def fact(old, info):
            if old and same_path(old['folder'], folder):
                return {k: v for k, v in old.items() if k != 'intent'}
            known = old and not old.get('intent')
            return self._new(old, info, folder, old['branch_state'] if known else REUSED, REUSED)

        old = self.entry()
        if old is None or old.get('intent') or not same_path(old['folder'], folder):
            self._put(fact)

    def settle(self):
        """Close an open intent when its worktree is there; it makes no entry."""
        old = self.entry()
        if old and old.get('intent') and Path(old['folder']).is_dir():
            self.found(old['folder'])

    def remote(self, name, change):
        """Save change(the record of the branch on the remote `name`, or None). A branch with no
        entry gets none."""
        def new(old):
            had = old.get('remote') or {}
            return change(had if had.get('name') == name else None)

        old = self.entry()
        if old and new(old) != old.get('remote'):
            self._put(lambda old, info: old and {**old, 'remote': new(old)})

    def cleaned(self, **fields):
        """Save fields of the clean-up of the entry, which ends `keep`; it makes no entry."""
        def new(old):
            return {**{key: value for key, value in (old.get('cleanup') or {}).items()
                       if key != KEEP}, **fields}

        old = self.entry()
        if old and new(old) != old.get('cleanup'):
            self._put(lambda old, info: old and {**old, 'cleanup': new(old)})


def on_borrowed_branch(flow, repo, branch):
    """True for a run on a branch that the flow did not make: another flow can own that branch."""
    entry = Record(flow, repo, branch).entry() or {}
    return entry.get('kind') == RUN and entry.get('branch_state') == REUSED


@contextlib.contextmanager
def owner_mark(flow, repo, branch):
    """Around the command that makes branch: the owner is recorded before the branch.

    So a failed or interrupted start never leaves a branch that no flow owns. An error that leaves
    no branch takes a new mark away again.
    """
    owned = branch_owner(repo, branch) == flow
    if not owned:
        code, out = common.run_quiet(['git', 'config', owner_key(branch), flow], cwd=str(repo))
        if code != 0:
            raise FlowError(f'git config failed in {repo}: {common.one_line(out)[-300:]}')
    try:
        yield
    except BaseException:
        if not owned and not has_local_branch(repo, branch):
            common.run_quiet(['git', 'config', '--unset', owner_key(branch)], cwd=str(repo))
        raise


# the branch on the remote --------------------------------------------------------------------

def _remote(name, urls=(), pushes=None, deleting=()):
    """The record of the remote branch. It is `made` while one repository can have it of this flow."""
    places = {'urls': list(dict.fromkeys(urls)), 'open': dict(pushes or {}),
              'deleting': list(deleting)}
    places = {key: value for key, value in places.items() if value}
    return {'name': name, 'state': MADE if places else REUSED, **places}


def places_of(remote):
    """Each repository of the record remote that can have the branch of this flow."""
    remote = remote or {}
    return list(dict.fromkeys([*(remote.get('urls') or ()), *(remote.get('open') or ()),
                               *(remote.get('deleting') or ())]))


def at(old, name, *places, field=None, sha=None):
    """The record old with these repositories in one field only: `urls`, `deleting` or `open` (a push
    of the commit sha). With no field, it forgets them."""
    old = old or {}
    urls, deleting = ([one for one in old.get(key) or () if one not in places]
                      for key in ('urls', 'deleting'))
    pushes = {one: tip for one, tip in (old.get('open') or {}).items() if one not in places}
    if field == 'open':
        pushes.update(dict.fromkeys(places, sha))
    elif field:
        {'urls': urls, 'deleting': deleting}[field].extend(places)
    return _remote(name, urls, pushes, deleting)


def _seen(old, name, tip, place):
    """The record of a branch that is in the repository place with the commit tip, before a push. It
    says nothing about an open push to another repository."""
    pushes = (old or {}).get('open') or {}
    if place not in pushes:
        return old or _remote(name)
    return at(old, name, place, field='urls' if pushes[place] == tip else None)


def _made_by_push(out, branch):
    """The URLs, as Git shows them, where `git push --porcelain` made the branch. [] when one of them
    had the branch: that leaves no proof of the owner."""
    flag, url, found = re.compile(rf'(.)\t[^\t]*:refs/heads/{re.escape(branch)}\t'), None, []
    for line in (out or '').splitlines():
        row = flag.match(line)
        if row:
            found.append((url, row.group(1)))
        elif line.startswith('To '):
            url = line[3:]
    return [url for url, _ in found] if all(url and new == '*' for url, new in found) else []


def _made_at(folder, name, urls, shown):
    """The repositories of the URLs shown (`_made_by_push`): of urls, which name had before the push,
    or of the ones of now. [] when none fits, or when both fit and are not the same."""
    found = {tuple(push_place(url, folder) for url in known)
             for known in {tuple(urls), tuple(push_urls(folder, name))}
             if [shown_url(url) for url in known] == [shown_url(url) for url in shown]}
    return found.pop() if shown and len(found) == 1 else ()


def on_remote(flow, folder, name, branch, tip, url=None):
    """The remote has the commit tip already, and this command pushes nothing: the fact of an own
    push that a kill stopped before its fact, or a branch that was there. url: the push URL where
    tip was read, else the first one of now."""
    here = [push_place(url, folder)] if url else push_places(folder, name)
    Record(flow, folder, branch).remote(
        name, lambda old: _seen(old, name, tip, next(iter(here), None)))


def push(flow, folder, name, branch, source, sha, there, label=None):
    """`git push -u` of source (it names the commit sha) to branch on the remote `name`, never
    forced, with its record: (exit code, output). there: the tip of the branch on the remote
    before the push, '' for no such branch, None when nobody could read it. A failed push stays
    open, because the remote can have the commit: the next look says it. Only when Git ended and the
    branch is not there, the push made nothing.

    The push goes to the name of the remote, not to a pinned URL: `-u` and the hook `pre-push` (Git
    LFS) need the name. So the output of Git says where the branch was made."""
    record, urls = Record(flow, folder, branch), push_urls(folder, name)
    place = push_place(urls[0], folder) if urls else None

    def intent(old):
        if there:
            return _seen(old, name, there, place)
        if there is None or not place:
            return old or _remote(name)
        # the branch is not there, so an older fact about this repository is over
        return at(old, name, place, field='open', sha=sha)

    def fact(old):
        if place in ((old or {}).get('open') or {}):
            old = at(old, name, place)
        return at(old, name, *made, field='urls') if made else old or _remote(name)

    record.remote(name, intent)
    common.crash_point('creation.pushing')
    code, out = common.run_quiet(
        ['git', 'push', '--porcelain', '-u', name, f'{source}:refs/heads/{branch}'],
        cwd=str(folder), timeout=300, label=label)
    if code == 0:
        common.crash_point('creation.pushed')
        made = _made_at(folder, name, urls, _made_by_push(out, branch))
        record.remote(name, fact)
    elif code is not None and place and there == '' \
            and remote_sha(folder, name, branch, urls[0]) == '':
        record.remote(name, lambda old: at(old, name, place))
    return code, out


# the draft of `flow rebuild`, and its takeover ------------------------------------------------

def read_draft(flow):
    """The entries of the draft file of the flow; [] with no file."""
    return entries(common.read_json(common.flow_dir(flow) / DRAFT))


def drop_draft(flow):
    """The new flow.json has the entries: delete the draft file."""
    with contextlib.suppress(FileNotFoundError):
        (common.flow_dir(flow) / DRAFT).unlink()


def adopt(flow, repo, old, branches):
    """Copy the entries of the branches from the record old of another flow into the draft file of
    flow. An entry that a killed `flow rebuild` left there stays: it is newer."""
    git_dir = repository(repo)
    with _edit(flow, draft=True) as info:
        copies = [find(old, git_dir, branch) for branch in branches
                  if not find(info, git_dir, branch)]
        info[FIELD] += [dict(entry, repo=str(repo)) for entry in copies if entry]

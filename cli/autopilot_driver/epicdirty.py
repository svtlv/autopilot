"""The epic worktree with changes that are not committed (step `worktree` of `retry`).

`conductepic.base` calls `look` in each pass, before the base comes in and before a publish:

    look ──► clean, or an open merge ─────────────────────────────► None: the gate goes on
      │
      ▼ dirty
    record `epic.dirty` + one note ──► a look counts one try ──► WAIT
                                             └─ no try left ──► problem ──► SPENT

Note: after `SPENT`, the gate asks `epic-publish`. Nothing here changes the worktree.

Rules:
- The driver keeps each file: it makes no commit, stash or restore. An open merge is no such
  case: it goes to the fix cycle `merge-conflict` (`epicsync`).
- The record field `epic.dirty` of `conductor.json` holds the exact files and the stage of the
  gate that they hold. It is also the mark that the conductor waits.
- A look counts a try only after `worktree_retry_delay`. The cause is the one of the final
  publish (`publishretry.epic_cause`), so a restart keeps the count.
- A clean worktree renews the tries, solves the problem and then removes `epic.dirty`, so a kill
  between these steps repeats them.

Layer: it imports `conductprompt`, `conductrec`, `epicstory`, `epicsync`, `publishretry` and
`retry`. `conductepic` imports it.
"""
from pathlib import Path

from . import conductprompt, conductrec, epicstory, epicsync, publishretry, retry

STEP = 'worktree'  # the step of the retry rule, and the class of its problem
STAGE = 'base'  # the step of the gate that the files hold
WAIT, SPENT = 'wait', 'spent'
WAITING = 'the conductor waits for a clean epic worktree'  # the note: no file name is in it


def key(flow, info):
    """The entry of the retry rule for the dirty epic worktree."""
    return flow, STEP, epicstory.EPIC_ID, publishretry.epic_cause(info)


def saved(flow):
    """The record field `epic.dirty`, or None."""
    return ((conductrec.read(flow) or {}).get('epic') or {}).get('dirty')


def save(flow, dirty):
    """Set the record field `epic.dirty`; None removes it."""
    with conductrec.edit(flow) as rec:
        epic = {'pr': None, 'ask': None, **(rec.get('epic') or {}), 'dirty': dirty}
        if dirty is None:
            del epic['dirty']
        rec['epic'] = epic


def renew(flow, info):
    """New tries: the worktree is clean, or the answer is `Try again`."""
    retry.renew(*key(flow, info))


def look(flow, info):
    """None when no file holds the gate, else WAIT or SPENT."""
    wt = epicstory.worktree_of(info)
    if not wt or not Path(wt).is_dir() or epicsync.merge_open(wt):
        return None  # `epicsync` says what is wrong with the worktree, or gives the conflict
    files = sorted(epicsync.dirty_files(wt))
    old = saved(flow)
    if not files:
        if old:
            renew(flow, info)
            publishretry.solve(flow, epicstory.EPIC_ID, STEP, 'the epic worktree is clean')
            save(flow, None)
        return None
    found = {'files': files, 'stage': STAGE}
    if old != found:
        save(flow, found)
    if not old:
        conductprompt.note(flow, WAITING, f'files with changes that are not committed: '
                                          f'{len(files)}')
    view = retry.check(*key(flow, info))
    if view['state'] in ('new', 'ready'):
        view = retry.failed(*key(flow, info), f"try-{view['used'] + 1}")
    if view['state'] != 'spent':
        return WAIT
    retry.problem(*key(flow, info), 'the epic worktree has changes that are not committed',
                  names=files, tries=view['tries'],
                  skipped='the final pull request and the end of the flow',
                  action=f'commit or remove the files in {wt}, then answer `Try again`')
    return SPENT

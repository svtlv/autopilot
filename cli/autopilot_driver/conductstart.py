"""The start of a story in the conductor: its first record, its worktree and its requeue (Story 4).

`conductstory` calls `begin` for each story that is ready or that the user queued again, and then
`worktree` in each pass until the story leaves this stage. A story or a SIMPLE flow that has work
and no worktree folder gets it again (`folder_again`):

    ready, or queued again ──► begin ──► stage `worktree` ──► open_step ──► ready_worktree
                                 │                                               │
              its newest run is done, and it has each change?                    │
                 no  ──► `resume` false ────── each open merge is saved ─────────┼──► `plan`
                 yes ──► `resume` true ─────── no open merge, or it is saved ────┼──► `ran`
                                        └───── a merge of the epic branch stays ─┴──► `merge`

Note: with `resume`, the story keeps its plan and its done run. No plan and no run starts, and the
end stages (`conductend`) do only the work that is left.

Rules:
- A story that is queued again (`requeued`: also from `planning`, or with no pass in its end state)
  first ends its old work: each session that still runs, the run-step journal, the fix model and the
  open question. The timer can then give one extra fix attempt for each event again (`allowance`).
- A story that is queued again goes on with its newest run when that run is done and no change
  request is missing in it (`done_run`): the field `resume` of its record is true in the stage
  `worktree`, and then the story is `running` in the stage `ran`, with no new plan and no new
  run. A change that comes before that moment starts new work (`late_change`).
- `ready_worktree` looks for an open merge before the next stage. A resume keeps a merge of the
  integration branch: the story gets its conflict and the stage `merge`, so a `merge-conflict`
  attempt finishes it and nothing is published before. Each other merge, and each merge before a new
  plan, is saved and aborted (`openmerge`). A failed save asks the question `worktree`.
- A rebuilt story is a story of `steps` with no `plan_session`: `flow rebuild` wrote its record.
  It gets the stage `run` with no plan session when it is `running`, or when its plan is usable
  (`continues`). `conductstory.start_run` checks its plan before the run.
- The record comes after `flow.json`, so a kill between two writes repeats the step: the open
  worktree is used again, and the state `running` is set again.
- A removed worktree comes from its branch (`steps.revive_worktree`), at the same path. A branch
  that is gone gives one driver question `branch-gone`.

Layer: it imports `changes`, `common`, `conductend`, `conductfail`, `conductheal`, `conductover`,
`conductprompt`, `conductrec`, `decide`, `flows`, `guard`, `openmerge`, `plancheck`, `readiness`,
`rebuild`, `simplestory`, `steps` and `uncommitted`. `conductstory` and `conductsimple` import it, and they give the question
function (`ask`).
"""
import contextlib
import io
import os
from pathlib import Path
import sys

from . import (
    changes, common, conductend, conductfail, conductheal, conductover, conductprompt,
    conductrec, decide, flows, guard, openmerge, plancheck, readiness, rebuild, steps,
    uncommitted)
from .simplestory import name_of

# the stages of a story that left `queued` in flow.json
AFTER_WORKTREE = ('plan', 'run', 'ran', 'ci', 'merge')
USABLE = ('ready', 'warnings')  # the verdicts of `plan check` that the runner can run

note, problem_of = conductprompt.note, conductprompt.problem_of


def requeued(step, story):
    """True when the user queued the story again (`design step <id> --state queued`) and no pass
    saw an end state between: from `planning`, or from `failed` or `blocked` while no conductor
    ran. Its record keeps a stage of the old work, which a queued story never has."""
    return (step.get('state') or 'queued') == 'queued' and story['stage'] in AFTER_WORKTREE


def starts_again(flow, sid, step, story):
    """True when a story that the conductor knows starts from its first stage again."""
    return requeued(step, story) or late_change(flow, sid, step, story)


def late_change(flow, sid, step, story):
    """True when a change request came for a story that waits to go on with its done run: it starts
    new work, because the run does not have the change."""
    return story['resume'] and story['stage'] == 'worktree' \
        and step.get('state') in ('queued', 'planning') \
        and changes.missed(flow, sid, started(story['run_session']))


def started(run):
    """The start time of the run session."""
    return guard.age_key(run, guard.session_metas().get(run))[0]


def done_run(flow, sid, step, story):
    """The run that a story queued again goes on with, or None when it needs new work: its newest
    run (`conductheal.completed_run`) has each change request, and its commits are still here."""
    run = conductheal.completed_run(flow, sid, story)
    if run is None or changes.missed(flow, sid, started(run)):
        return None
    wt, branch = step.get('worktree'), step.get('branch')
    here = wt and Path(wt).is_dir() or branch and readiness.branch_tip(
        (flows.load_flow(flow) or {}).get('repo') or '.', branch)
    return run if here else None


def begin(flow, sid, step, story, again, ready=True):
    """Write the story record of a ready story before its first step. A story that is queued
    again goes on with its done run (`done_run`), or starts with a new plan session (the old one is
    superseded). When not ready, it waits in the stage `worktree` for its slot. None when an old
    session could not be stopped: the next pass tries again."""
    olds = conductheal.old_plans(flow, sid, story, again)
    runs = [story['run_session'], *(conductheal.old_runs(flow, sid) if again else ())]
    if not all([conductheal.stop_old(flow, sid, s) for s in dict.fromkeys((*olds, *runs))]):
        return None
    # the fix model and the open question are of the old work: none of them blocks the new one
    if again and not (conductheal.drop_run_journal(flow, sid, runs) and conductend.release(
            flow, sid, story, f'story {sid} is queued again: its old work is superseded')):
        return None
    run = done_run(flow, sid, step, story) if again else None
    work = {'run_session': run} if run else {
        'plan_session': None, 'plan_file': None, 'run_session': None,
        'superseded': story['superseded'] + [s for s in olds if s not in story['superseded']]}
    story = conductrec.update_story(flow, sid, stage='worktree', resume=bool(run), ask=None,
                                    decision=None, limit_rule=None, review_only=False,
                                    allowance={}, rebuilt=False, **work,
                                    **conductend.renewed(story))
    note(flow, f'the conductor starts story {sid}' + (' again' if again else ''),
         ('the story is ready: its dependencies are done and a slot is free' if ready
          else 'the story is queued again: it waits for its dependencies and a free slot')
         + (f'; it goes on with its done run {run}' if run else ''))
    return story


# the worktree ----------------------------------------------------------------------------------

def folder_gone(step, story):
    """True for a story that has work, no open driver question and no end in flow.json, and whose
    worktree folder is gone."""
    wt = step.get('worktree')
    return bool(not story['ask'] and (step.get('state') or 'queued') != 'queued'
                and not conductover.ended(step) and wt and step.get('branch')
                and not os.path.isdir(wt))


def folder_again(flow, sid, folder, branch, ask):
    """Make the removed worktree folder of the story sid again from its branch: (True, None) when
    it is there, else (False, what ask gives). ask(why, error): the driver question of the story,
    `branch-gone` when the branch is gone, else `worktree`."""
    repo = (flows.load_flow(flow) or {}).get('repo')
    try:
        steps.revive_worktree(flow, repo, folder, branch)
    except (flows.FlowError, common.LockTimeout, OSError) as exc:
        problem = common.one_line(exc)
        note(flow, f'the conductor could not make the worktree {folder} again', problem)
        return False, ask('branch-gone' if isinstance(exc, steps.BranchGone) else 'worktree',
                          error=problem)
    note(flow, f'the conductor made the worktree {folder} of {name_of(sid)} again',
         f'from the branch {branch}')
    return True, None

def worktree(flow, sid, step, story, ready, ask):
    """`design worktree` of the story (journaled: a second call reuses the open worktree), then
    `ready_worktree`. ask(error): the driver question `worktree` of the story. None, or the result of
    ask."""
    state = step.get('state') or 'queued'
    if state != 'queued' and step.get('worktree'):  # planning: the worktree is open
        # a rebuilt story has a saved path that no `design worktree` of this flow record proved
        other = None if story['plan_session'] else wrong_folder(flow, sid, step['worktree'])
        if other:  # before an open merge in it: that would be the merge of another branch
            note(flow, f'the conductor could not prepare the worktree of story {sid}', other)
            return ask(error=other)
        return ready_worktree(flow, sid, step['worktree'], story, ask)
    if state == 'queued' and sid not in ready:
        return None  # no free slot now: the next pass tries again
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            made = steps.open_step(flow, sid)
    except flows.SlotsFull:  # the limit became lower after the ready list: not a failed start
        return None
    except conductheal.FAILED_STARTS as exc:
        sys.stdout.write(out.getvalue())
        problem = problem_of(exc, out.getvalue())
        note(flow, f'the conductor could not open the worktree of story {sid}', problem)
        return ask(error=problem)
    sys.stdout.write(out.getvalue())
    note(flow, f"the conductor opened the worktree of story {sid}: {made.get('worktree')}",
         'design worktree' + (' (reused)' if made.get('reused') else ''))
    return ready_worktree(flow, sid, made.get('worktree'), story, ask)


def plan_verdict(wt, path):
    """The verdict of `plan check` for the plan file path in the folder wt, or why there is none."""
    try:
        if path is not None and path.is_file():
            with decide.in_folder(wt):  # plan check reads the folder of the plans from Git
                return plancheck.check_plan(path)['verdict']
    except OSError:  # a plan that nobody can read (a right): the same driver question
        return 'the plan file cannot be read'
    return 'no plan file'


def continues(flow, sid, wt, story):
    """True for a story that goes to its run with no plan stage: it is `running`, or it is rebuilt
    and its branch has ticked work, several plans or a usable plan. The branch is read now, with
    the rule of `flow rebuild`: the owner can restore a plan after the rebuild. `rebuilt_run`
    then checks the run."""
    if story['plan_session']:
        return False
    info = flows.load_flow(flow) or {}
    step = (info.get('steps') or {}).get(sid) or {}
    if step.get('state') == 'running':
        return True
    if not story['rebuilt']:
        return False
    try:
        found, started, several = rebuild.story_plan(info['repo'], info['epic']['branch'],
                                                     step['branch'], wt)
    except (flows.FlowError, OSError):
        return True  # no new plan over work that nobody can read: the run checks say why
    rel = conductheal.inside(wt, found)
    return bool(started or several) \
        or rel is not None and plan_verdict(wt, Path(wt) / rel) in USABLE


def wrong_folder(flow, sid, wt):
    """Why the folder wt is not the worktree of the branch of the story, or None. After a kill,
    another branch can be in the saved path: no work starts there, and no merge is touched."""
    info = flows.load_flow(flow) or {}
    branch = ((info.get('steps') or {}).get(sid) or {}).get('branch')
    if not branch or rebuild.holds(info['repo'], wt, branch):
        return None
    return (f'the folder {wt} is not the worktree of the branch {branch}: switch it back to the '
            'branch, or remove that folder')


def ready_worktree(flow, sid, wt, story, ask):
    """The step after the worktree opened: the rule of an open merge in it, then the stage `plan`,
    or `run` for a rebuilt story that goes on (`continues`). A story that goes on with its done run gets the state `running` and the stage `ran`, or `merge`
    with the conflict of a merge that stays. The record comes last, so a kill repeats the step. A
    run that somebody started meanwhile works in the worktree: `conductend.follow_run` takes it."""
    run = story['run_session'] if story['resume'] else None
    newer = conductfail.newer_run(flow, sid, run) if run else None
    try:
        kept = {} if newer else openmerge.settle_worktree(flow, sid, wt, keep=bool(run))
        if run:
            flows.set_step(flow, sid, 'running', session=newer or run, extra=kept,
                           reason=f'the story goes on with its done run {run}')
    except openmerge.FAILURES as exc:
        problem = problem_of(exc, '')
        note(flow, f'the conductor could not prepare the worktree of story {sid}', problem)
        return ask(error=problem)
    if run:
        stage = 'merge' if kept else 'ran'
    else:
        stage = 'run' if continues(flow, sid, wt, story) else 'plan'
    conductrec.update_story(flow, sid, resume=False, stage=stage)
    if stage == 'run':
        note(flow, f'story {sid} is rebuilt: it goes to its run with no new plan',
             'it has no plan session, and it is running or its branch has ticked work, several '
             'plans or a usable plan')
    if run:
        note(flow, f'story {sid} goes on with its done run {run}: no new plan and no new run',
             'a merge of the epic branch is open in its worktree: a fix attempt finishes it first'
             if kept else 'its publish comes next')
    return None


def rebuilt_run(flow, sid, step, story, info, wt, again):
    """The checks of the run of a rebuilt story (again: the answer that reads it again): (plan path, True when only the reviews are left,
    None), or (None, False, why no run starts). A plan path that the branch gives is saved."""
    other = wrong_folder(flow, sid, wt)
    if other:
        return None, False, f'{other}, then answer {again}.'
    try:  # before each run: a second plan can come after the saved one
        found, _, several = rebuild.story_plan(info['repo'], info['epic']['branch'],
                                               step['branch'], wt)
    except (flows.FlowError, OSError) as exc:
        return None, False, f'the plans of the branch cannot be read: {common.one_line(exc)}'
    if several:
        return None, False, (f"the branch {step['branch']} has several plans of the story: "
                             f"{', '.join(several)}. Keep only the plan of the work, commit "
                             f'that, then answer {again}.')
    # never the saved plan alone: it can be back at its old text, which is no plan of the story
    if found is None:
        return None, False, f"the branch {step['branch']} has no plan of the story"
    rel = conductheal.inside(wt, found)
    verdict = plan_verdict(wt, Path(wt) / rel if rel else None)
    if rel and rel != conductheal.inside(wt, story['plan_file']):
        conductrec.update_story(flow, sid, plan_file=rel)
    if verdict not in USABLE:
        return None, False, f'the plan {found} is not usable: plan check: {verdict}'
    block = uncommitted.resume_block({'kind': 'run', 'repo': wt, 'target': rel, 'flow': flow})
    if block:  # no session exists, so the text must not name `AP resume`
        lines = block.removeprefix(uncommitted.RESUME_LOST).split('\n')
        lines = [line for line in lines if line != uncommitted.RESUME_AGAIN]
        return None, False, '\n'.join([*lines, f'Then answer {again}.'])
    text = (Path(wt) / rel).read_text(encoding='utf-8', errors='replace')
    return rel, not uncommitted.open_boxes(text), None

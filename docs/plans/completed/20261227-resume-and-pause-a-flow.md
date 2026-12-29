# Resume and pause a flow

## Overview

This plan adds two commands: `flow pause` and `flow resume`. `flow resume` continues a paused or stopped flow. The flow keeps its ID, epic, branches, worktrees, plans, sessions and decision log.

This is Story 1 of `docs/designs/completed/20261227-resume-a-stopped-flow-with-one-final-pull-request.md`.

```
flow pause ─► pausing ─► paused ──┐
                                  ├─► flow resume ─► reopen ─► sessions ─► conductor
flow stop ──► stopping ─► stopped ┘        (owner only)
```

Note: a paused or stopped flow keeps its files. Only `flow resume` opens it. The driver continues the sessions before it starts the conductor.

## Open question of the epic (settled)

Question 1: How does a paused flow differ from a stopped one? The plan takes the proposed default.

| Item | Pause | Stop (as today) |
|---|---|---|
| Runners | Each one finishes its current task | Stop at once, or after the task with `--after-task` |
| Open questions | Stay open, with no timer | Cancelled |
| Change requests and batches | Stay, the batch goes on after resume | SIMPLE flow refuses them |
| Side tasks | Stay, `side done` works | Marked `stopped` |
| Views | `paused` | `stopped` |
| Who continues | Only the owner, with `flow resume` | Only the owner, with `flow resume` |

## Decisions of this plan (check them)

| Decision | Reason |
|---|---|
| A pause stops a runner at the next task boundary, prompt or wait (limit, login, network), whichever comes first | A runner that waits does no work. Without this rule, the flow can stay `pausing` for days |
| A prompt that stops a runner keeps its question. The resumed session asks it again | The question rebind does this, from the saved `held_prompt` |
| A decision model finishes its one attempt during a pause | It is not a runner with tasks |
| `flow resume` does not resume the session of a `failed` or `blocked` story | These stories need a requeue, as today |
| `flow resume` does not resume a run that a change batch owns | The batch resumes it itself |
| `flow resume` refuses a flow that is still `pausing` or `stopping` | A runner or a Git command still works |
| `flow stop` works on a paused flow and keeps its session list | The owner can turn a pause into a stop |

## Context

- Files involved (all in `cli/autopilot_driver/`):
  - State and commands: `flows.py`, `flowcmd.py`, `cli.py`, `conductrec.py`, `flowreopen.py`, new `flowresume.py`
  - Questions: `questions.py`, `askdeadline.py`, `delivery.py`, `conductprompt.py`, `conductor.py`, `endpass.py`, `decidelost.py`, `decideask.py`, `decide.py`, `decidejob.py`, `simpledecide.py`
  - Sessions: `supervisor/core.py`, `supervisor/prompts.py`, `supervisor/restore.py`, `supervisor/login.py`, `loginwait.py`, `sessions.py`, `control.py`, `guard.py`, `mirror.py`, `conductentry.py`, `conductlaunch.py`
  - Stories: `conductstory.py`, `conductstart.py`, `simplestory.py`, `steps.py`
- Related patterns:
  - `flowreopen.MARK`: a kill-safe mark in `flow.json` that the next command finishes
  - `control.resume_session`: the journaled resume, with `guard.newest` for the resume chain
  - `conductrec.edit` and `flows.edit_flow`: locked writes
- Size limit: a driver module has at most 600 lines. `flows.py` (598), `control.py` (596), `prompts.py` (595), `questions.py` (594) and `decide.py` (589) are near the limit. Put new logic in other modules.
- Dependencies: none.

## Development Approach

- Testing approach: regular (code first, then tests).
- Complete each task before the next one.
- Each task: a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Each test module imports `tests/autopilot_fence.py`. A test file that starts real processes goes into `INTEGRATION` in `scripts/run_tests.py`.
- Fix a small issue in scope. Record any other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- Every task includes new or updated tests. The tests must pass before the next task.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Paused states, continuation point and `flow pause`

**Files:**
- Modify: `cli/autopilot_driver/flows.py`, `flowcmd.py`, `cli.py`, `conductrec.py`, `conductor.py`, `endpass.py`, `askdeadline.py`
- Modify (state readers): `delivery.py`, `watchdog.py`, `wakeplan.py`, `flowdone.py`, `finalpr.py`, `epicdirty.py`, `flowreopen.py`, `supervisor/login.py`, `questions.py`, `qnudge.py`, `changeapply.py`, `flowlist.py`, `flowwatch.py`, `recover.py`, `termwatch.py`, `sideplace.py`
- Create: `tests/test_autopilot_flow_pause.py`

- [x] Add `PAUSE_STATES = ('pausing', 'paused')` and `HELD_STATES` (stop and pause states) to `flows.py`. Add the pause states to `QUIET_STATES`.
- [x] Change each reader of `STOP_STATES` that must also hold a paused flow to `HELD_STATES`. Keep `publish.py:402` as it is, so a fix model can finish its task.
- [x] Add `conductrec.save_point`: the record field `halt_point` with the stage, step and state of the flow and the stage of each story. Do not overwrite a point with a record whose step is already `stop`.
- [x] Call `save_point` before each write of the step `stop` (`Conductor.stop`, `endpass.stop_on_answer`) and in `flow stop` and `flow pause`.
- [x] Add `flow pause --flow F [--by] [--reason]`. It writes `pausing` and `halt` (`kind`, `t`, `by`, `reason`, ids of the live non-decision sessions) in `flow.json`. It sends `stop --after-task` with the pause mark to these sessions, with sender `autopilot`.
- [x] Make `flow stop` write the same `halt.sessions` list, joined with the list of an earlier pause.
- [x] Generalize `settle_stop`: a `pausing` flow becomes `paused` with no live session, no held Git lock and no orphan child. It cancels no question, marks no side task and refuses no change. `flow status`, `flow next` and the conductor call it.
- [x] A kill can come after the `pausing` write and before the stop requests. So `settle_stop` sends each missing request again.
- [x] A request is missing when a live non-decision session has no queued stop, in `state.json` or in its inbox. Add such a session to `halt.sessions`.
- [x] In a paused flow: `questions.sweep` settles no deadline, `qnudge` sends no reminder, and `changeapply.route` leaves each batch at its phase.
- [x] `askdeadline.expire` can cancel or answer a question without `questions.sweep`. Read the flow state again under the queue lock before each expiry. End nothing in a held flow.
- [x] `flow pause` writes `pausing` while it holds the queue lock. So a conductor pass that read `active` before the pause expires nothing.
- [x] Show `paused` in `flow list`, `flow recover`, the terminal watch (which ends with the report) and the report.
- [x] Write tests: states, refusals (done, stopped, paused already), no new runner, story or side task, no requeue, timers that do not run, batch kept, side task kept, continuation point saved.
- [x] Write tests: a kill between the `pausing` write and the stop requests, then `flow status` sends them. A pause between the conductor pass and the expiry ends no question.
- [x] Run `python3 -m unittest tests.test_autopilot_flow_pause tests.test_autopilot_flows tests.test_autopilot_conductor_stop` - must pass.

### Task 2: Supervisor pause and the owner stop mark

**Files:**
- Modify: `cli/autopilot_driver/supervisor/core.py`, `supervisor/prompts.py`, `supervisor/restore.py`, `supervisor/login.py`, `loginwait.py`, `control.py`, `guard.py`, `mirror.py`
- Modify: `tests/test_autopilot_flow_pause.py`
- Create: `tests/test_autopilot_flow_resume_proc.py` (add to `INTEGRATION`)

- [x] An inbox message `stop_after_task` with `pause` sets `stop_after = 'pause'`.
- [x] With this value, the supervisor stops at the task boundary, or at once when it waits (prompt, limit, login, network, restart delay). It sets `stopped_after`, so a change batch sees a stop after a task.
- [x] A restored session of a flow that is not held drops `stop_after = 'pause'`.
- [x] Before a pause stops a runner at a prompt, save the whole prompt (the `waiting` record) as `held_prompt` in `state.json`. This keeps its prompt key. Keep also a `restored_prompt` that the runner did not ask again.
- [x] A pause during a login wait keeps the login question. `login_pause` keeps `login` in `state.json` and does not call `loginwait.release` for this session.
- [x] `loginwait.waiters` counts a session that a pause ended, until a session resumes it. So another session does not cancel the question.
- [x] Give `control.stop_session` an `owner` argument. Only `control.cmd_stop` with `--by user` sets it. `flow stop` and `flow pause` do not set it.
- [x] `stop_session` can follow an account switch or a restart to another session. So it writes `owner-stop.json` in the folder of the session that it stops.
- [x] Write the mark under the move lock of that session, before the stop request. A kill after the stop then keeps the source. `--cancel` removes the mark under the same lock. Add the file to `mirror.MIRRORED`.
- [x] Write tests with the fake runner: pause during a task, pause at a plan prompt (the question stays open), the owner mark of `AP stop` and its removal. After `flow stop` and after `flow pause`, no session has `owner-stop.json`.
- [x] Write tests: a pause at a prompt saves `held_prompt`. A pause during a login wait keeps the login question. `AP stop` on a moved session marks the new session, also after a kill before the stop.
- [x] Run `python3 -m unittest tests.test_autopilot_flow_pause tests.test_autopilot_flow_resume_proc tests.test_autopilot_flowcmd` - must pass.

### Task 3: Superseded answers and obsolete question ids

**Files:**
- Modify: `cli/autopilot_driver/conductrec.py`, `conductprompt.py`, `conductor.py`, `endpass.py`, `decidelost.py`, `decideask.py`, `decide.py`, `decidejob.py`, `simpledecide.py`, `flowcmd.py`
- Create: `tests/test_autopilot_flow_resume.py`

- [x] Add `conductrec.superseded(flow)`: the question ids in `flow.json` field `superseded`.
- [x] Add the rule that selects these ids. It selects a question with the state `cancelled`. It also selects a question with the state `answered` and one of these answers: a stop answer (each stop word), a draft `reject`, or a design review answer that is not `yes`.
- [x] The rule never selects an open question. An open question of a paused flow, also an open design review, stays valid with the same id.
- [x] `conductprompt.find_question` gives a superseded question as cancelled, with no answer.
- [x] `endpass.stop_answer`, `decidelost.stop_answer`, `find_review`, `draft_rejected`, `decideask.asked_before` and `simpledecide.asked_before` skip superseded ids.
- [x] Add `decideask.reask`: a settled `gave-up` decision of a story that is not ended gets its driver question again when the old one is superseded. Do the same for the question id in the pointer of a lost decision.
- [x] `decideask.reask` also covers a settled decision with the outcome `asked` whose model question (`qid`) is superseded. Do this when its story is not ended and the conductor record still names its ref.
- [x] For such a decision, add the same question again, with the sender `decision-<ref>` and a new id. Save the new id as `qid` of the decision record. A rerun finds it and adds no second one.
- [x] So `simpledecide.asked` reads an open question, and it does not drop the change request.
- [x] While the owner holds the flow, `decide.launch` and `decide.after_end` keep the decision open. They do not settle it as `gave-up`.
- [x] A conductor can first read a stopped decision session after the resume. So `flow stop` records the ids of the decision sessions that it stops in `halt.models` of `flow.json`.
- [x] Write `halt.models` before the stop calls, joined with the old list. `flow pause` and `flow resume` keep it.
- [x] `decidelost.stopped` also reads `halt.models`. Such a start with no result gets `decidelost.STOPPED`, not `session-stopped`, so the conductor retries the decision.
- [x] `decidejob.flow_rules` skips each log entry whose `qid` is superseded, when it prepares a job. So a new model gets no old stop answer or rejection.
- [x] Do not change an old question, its answer or the decision log.
- [x] Write tests: each reader skips the old answer, a new stop answer still stops, a new question gets a new id, a decision model that a stop ended starts again. A paused flow with an open question and an open design review: the rule selects neither, and `review_qid` stays.
- [x] Write tests: a resume asks a settled `asked` question again, and the change request stays. The conductor first reads a stopped model after the resume and retries it. A new job has no superseded answer.
- [x] Run `python3 -m unittest tests.test_autopilot_flow_resume tests.test_autopilot_decide tests.test_autopilot_end_pass tests.test_autopilot_conductor_stop` - must pass.

### Task 4: `flow resume` opens the flow

**Files:**
- Create: `cli/autopilot_driver/flowresume.py`
- Modify: `flowcmd.py`, `cli.py`, `conductlaunch.py`, `flowreopen.py`
- Modify: `tests/test_autopilot_flow_resume.py`, `tests/test_autopilot_upgrade.py` (new record fields)

- [x] Add `flow resume --flow F`. It settles first. It refuses a flow that is `done`, `pausing`, `stopping` or not held (see the `resuming` mark below), a merged final request and a lost integration branch (the text names the branch). A refusal writes nothing.
- [x] `flow stop` refuses a `done` flow and writes nothing (`flowcmd.stop_flow`). So `flow resume` cannot open completed work.
- [x] The `resuming` mark is the unfinished resume record. Remove it last, after the conductor start.
- [x] `flow resume` accepts an `active` flow that has this mark. It writes steps 1 to 5 no second time, and it does the remaining work. When a live conductor holds the lock, report that the conductor finishes it.
- [x] Hold the conductor process lock during the resume, so no conductor starts in the middle.
- [x] Write in this order, so a rerun after a kill repeats each step:
  - Note from Task 3: `conductrec.obsolete` selects the ids of step 1. `decideask.reask` reads
    `superseded` and the conductor record, so it runs after the writes of steps 1 and 2.
  1. `flow.json`: `superseded` (joined with the old list) and `resuming` (the sessions of `halt`).
  2. `conductor.json`: restore `halt_point`; set `running`; clear `refused`, `restarts`, `given_up`, `taken` and `stop_reason`; drop each superseded `ask`, `review_qid`, epic question, revision question and `handled` entry.
  3. Decision records (`decideask.reask`) and the restart entries of `retry`.
  4. Each open question gets a new time: the last deadline and a shown timer count from now.
  5. Start the watchdog (`watchdogjob.session_start`). Then write `flow.json`: `active`, `reopened`; remove `stop` and `result`. The watchdog can end during a long pause, and it then restarts no conductor.
- [x] A record that an older version stopped has no `halt_point`: derive the step from the record and the steps of the flow.
- [x] Report each refused change request and each `stopped` side task. Start none of them again.
- [x] Start the conductor (`--by flow-resume`) after the lock is free. A pending flow gets no conductor.
- [x] Keep `flowreopen` closed for held flows: only `flowresume` opens them.
- [x] Write tests: a stop answer, a resume and then a lost conductor (the flow stays active); a resume after a rejected design review asks a new question; a kill after each write; new question times; the watchdog, a wake-up, a requeue and a timer do not start a held flow.
- [x] Write tests: a kill after the `active` write, then a second `flow resume` starts the conductor. The watchdog starts before the `active` write. On a `done` flow, `flow stop` and then `flow resume` both refuse.
- [x] Run `python3 -m unittest tests.test_autopilot_flow_resume tests.test_autopilot_conductor_record tests.test_autopilot_upgrade` - must pass.

### Task 5: Resume continues sessions and worktrees

**Files:**
- Modify: `cli/autopilot_driver/flowresume.py`, `flowcmd.py`, `steps.py`, `conductentry.py`, `conductstart.py`, `conductstory.py`, `delivery.py`, `simplestory.py`, `sessions.py`, `supervisor/restore.py`
- Modify: `tests/test_autopilot_flow_resume.py`, `tests/test_autopilot_flow_resume_proc.py`

- Note from Task 4: `flowresume.mark` writes `halt.sessions` into `resuming`: use `halt_sessions`
  there. `resume_flow` calls `open_flow` under the conductor process lock. Call `finish` there, for
  each resume with the mark. `conductentry.conduct` calls `flowresume.drop_mark` under the same
  lock: call `finish` before it.
- [x] Add `flowresume.halt_sessions`. It returns `halt.sessions`. A flow that an older version stopped has no such list, so derive it from saved records. Take each non-decision session of the flow that is `stopped` with an end time (`ended` of `state.json`) at or after the stop time. Do not take a session that ended before the stop or has no end time.
- [x] The stop time is `stop.t` of `flow.json`. A second `flow stop` overwrites it, so an earlier `flow stop` note of the flow log wins. Use `halt_sessions` in step 1 of the reopen (Task 4) and in `flow stop`, so a second stop keeps the derived list.
- [x] Add `flowresume.finish`: it handles each session of the `resuming` mark one time. `flow resume` calls it. A starting conductor calls it too when a kill left the mark. The mark goes after the conductor start (Task 4).
- [x] A session is eligible when all of these are true: it is in the list, it is `stopped` or lost, it is the newest of its resume chain (or has an open resume journal), it has no owner stop mark, it is not a decision model, its story is not ended and no change batch owns it.
- [x] Resume with `control.resume_session`, so each check of `control.check_work` stays. Report a refusal and change no file of the run folder.
- [x] `control.resume_session` changes the working folder of the process. Run each call inside `decide.in_folder(os.getcwd())`, as `changeresume.start` does. So the conductor does not continue in a story worktree.
- [x] `control.check_work` accepts a worktree on another branch. So check each existing worktree before its session starts. It must belong to the repository of the flow and be on the recorded branch (story, epic or run record). Else report it, skip the session and change nothing.
- [x] While the mark names a session, `open_prompt_of` keeps its question pending, not stale.
- [x] A stopped session with `held_prompt` keeps the identity of its question. `delivery` (`open_prompt_of`, `unsent`, `move`) reads `held_prompt` as the prompt of a lost session. So `move` saves `rebound_prompt`.
- [x] `supervisor.restore.prior_state` skips a stopped source. For a source with `held_prompt` or a kept `login`, take only these two values. So the new runner asks the same prompt, and the question keeps its id and pending answer.
  - Note from Task 2: a pause before the new runner asked leaves `restored_prompt` and no `held_prompt`. Take `restored_prompt` from such a source too. A session that a pause ended has `paused` in `state.json`.
- [x] A changed setting applies after the resume. `sessions.resumed_command` reuses the old arguments. For a source in `halt.sessions`, drop each `--external-review-tool=none` that the driver added.
- [x] The driver added the flag when it is in `argv` but not in `cli_args`. It also added it for the run that `limit_rule` of the story record names. Then apply the reviewer rule of `new_command` with the configs of now. A flag of the user stays.
- [x] Before a session resumes, make its removed worktree again from its branch, at the same path, with the repository configs (story, epic and SIMPLE run worktrees). Check the owner mark of the branch.
- [x] In the conductor, a story that is not ended and has no worktree folder gets it again. When the branch is gone, ask one question `branch-gone` (`Stop the flow`, `Try again`) that names the story. Skip its session.
- [x] List in the output each worktree with uncommitted or untracked changes. Discard and overwrite nothing.
- [x] Write tests: a SIMPLE flow and an epic with two runs (each run continues one time, also after a kill in the resume); a stop during a task, during a review and with an open merge; uncommitted changes; a removed worktree; a lost branch; queued stories; ticked work with no commit (refused and reported); `AP stop` sessions stay; a pause during a plan change and during side work.
- [x] Write tests: after `flow stop`, `flow resume` continues the sessions that `flow stop` ended. A stopped flow record of an older version (no `halt`): its sessions resume, and a session that ended before the stop does not.
- [x] Write tests: a pause at a prompt, an answer during the pause, then `flow resume`. The question keeps its id and the runner gets the answer. A login question survives too.
- [x] Write tests: the working folder is the same after `finish`. A checkout that changed branches during the pause is reported and starts no session. A new reviewer setting gives a new run with no old `none` flag.
- [x] Run `python3 -m unittest tests.test_autopilot_flow_resume tests.test_autopilot_flow_resume_proc tests.test_autopilot_conductor_story tests.test_autopilot_resume` - must pass.

### Task 6: `Keep the flow paused` after a paused run

**Files:**
- Modify: `cli/autopilot_driver/conductstory.py`, `conductprompt.py`, `simplestory.py`, `questions.py`
- Modify: `tests/test_autopilot_conductor_story.py`, `tests/test_autopilot_conductor_simple.py`, `tests/test_autopilot_conductor_stop.py`, `tests/test_autopilot_answer_wait.py`

- [x] Give the `run-stopped` question of a story and of a SIMPLE flow a third option: `Keep the flow paused`.
- [x] The question has no recommended option and no timer. `askdeadline.held` keeps a question with `never`.
- [x] Give `questions.add` a `never` argument, and save `never=True` when it creates this question. A later write is too late: a kill before it lets `askdeadline.expire` cancel the question.
- [x] Say in the question text that a stopped flow can continue later with `flow resume`. Keep the option text `Stop the flow`.
- [x] Only an answer of the owner pauses: clear the saved question, then run `flow pause` for the whole flow. With another sender, ask again.
- [x] Write tests: the question beside an active story after its time (no block, no pause, the other story goes on); the owner answer pauses all runners; after a resume the driver asks a new question for the run that `AP stop` ended.
- [x] Write a test: a kill right after `questions.add`, then the time passes. `askdeadline.expire` keeps the question.
- [x] Update `test_autopilot_conductor_stop.test_a_stopped_run_names_the_resume`. It expects a timer to block the story. Now the question stays open and the story is not blocked.
- [x] In `test_autopilot_answer_wait`, update the `NoReply.NONE` cases: `run-stopped` stays open. The other case (`run-budget`) still ends.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_story tests.test_autopilot_conductor_simple tests.test_autopilot_conductor_stop tests.test_autopilot_answer_wait` - must pass.

### Task 7: Verify acceptance criteria

- [x] Check each test of the Story 1 test list of the epic against a test in this plan.
- [x] Check that `flow resume` keeps the flow ID, epic, branches, worktrees, plans, sessions and decision log, and makes no second epic or integration branch.
- [x] Check that no other path opens a held flow, and that no old answer stops it again.
- [x] Run the unit run: `python3 scripts/run_tests.py`.
- [x] Run each changed integration test file by itself. Do not run `--all`: CI runs it.
- [x] Run `python3 scripts/validate_plugins.py`.

### Task 8: Update documentation

**Files:**
- Modify: `AGENTS.md`, `plugin/skills/autopilot/references/driver.md`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `README.md`, `plugin/README.md`

- Note from Task 6: `conductrec.obsolete` also selects the answer `Keep the flow paused`, and
  `questions.add(never=True)` saves `no_end`, so `question extend` gives the question no end. The
  texts of the story questions are now `conductasks.stage_text`.
- [x] `AGENTS.md`: held states; only `flow resume` opens them; the `run-stopped` question has no recommended option and no timer; a new saved question id gets its drop rule in `flowresume`; a new reader of a stop answer skips superseded ids.
- [x] `driver.md`: add `flowresume.py` to the Code Layout diagram and table, and update the row of the `run-stopped` question. Story 7 writes the command documents.
- [x] Raise the plugin version to the next free number (now 2.15.0) in both manifests, each `SKILL.md`, the table of `README.md` and the status line of `plugin/README.md`.
  - Note: the plugin is 2.16.0. Story 6 took 2.15.0 on the epic branch after this plan was written.
- [x] Keep the CLI `VERSION` and `cli-versions.json`: Story 7 sets 1.3.0. Remove no backlog item: Story 7 removes the P1 item.
- [x] Run `python3 -m unittest tests.test_plugin_contract tests.test_autopilot_layout` - must pass.

## Post-Completion

- CI must pass on the pull request before the merge.
- Manual check for the owner: pause a real flow, close the chat, then run `flow resume` from a new chat.

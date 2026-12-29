# Rebuilt flow, rejected design and stopped report

## Overview

This is Story 4 of `docs/designs/completed/20261227-resume-a-stopped-flow-with-one-final-pull-request.md`. It closes three backlog items.

- `flow rebuild` writes a conductor record and starts the conductor. The conductor continues each story.
- The end pass of a lost conductor stops the flow after a rejected design review.
- The report of a stopped flow asks only for actions that the owner can do.

```
flow rebuild ─► flow.json ─► conductor.json ─► conductor
                               │
      done ──────────────► ended
      running, planning ─► worktree ─► run (no plan session) ─► publish ─► ci ─► merge
      queued ────────────► no record: starts when ready
```

**Note:** the diagram shows the record stage that each rebuilt story state gets.

### Decisions in this plan

| Case | Behaviour |
|---|---|
| `running` story, plan has open tasks | New run. It skips the ticked tasks. |
| `running` story, plan is complete | New run with the runner flag `--review`. |
| `running` story, ticked work with no commit | No run. The `run-start` question, with the refusal text in the flow log. |
| `running` story, no usable plan | No run and no new plan. The `run-start` question. `Try again` reads the branch again. |
| `planning` story with a usable plan | Run with that plan. No second plan. |
| `planning` story with no usable plan | Normal plan stage. No work can be lost there. |
| Report of a stopped flow | The action of each open problem becomes `AP flow resume`. Missing approvals stay. |
| Rejected design *draft* with a lost conductor | Not in scope. One new backlog item. |

## Context

- Files involved:
  - `cli/autopilot_driver/rebuild.py`: the rebuild. Today it writes no `conductor.json`.
  - `cli/autopilot_driver/conductstart.py`, `conductstory.py`: the story stages.
  - `cli/autopilot_driver/conductlaunch.py`: the list `BY`.
  - `cli/autopilot_driver/endpass.py`: `stops_flow`.
  - `cli/autopilot_driver/reportfacts.py`: the problem rows and the owner actions.
  - `plugin/skills/autopilot/references/recovery.md`, `orchestrator.md`, `driver.md`, `report.md`, `plugin/README.md`.
- Related patterns:
  - `flowcmd.start_conductor` starts a conductor (record, watchdog, launch).
  - `conductstart.folder_again` makes a removed worktree again from its branch.
  - `uncommitted.resume_block` is the text of the refusal of `control.check_work`.
  - `conductstory.plan_verdict` runs `plan check`.
- Dependencies: Story 1 (merged). The runner flag `--review` skips the tasks and does not move the plan.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before the next task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue in scope. Record each other real issue as one file in `docs/backlog/` with one index line, and do not fix it.
- Follow "Autopilot Test Isolation" of `AGENTS.md`.
- Run only the test files of the changed modules after each task. Do not run `--all` locally.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before the next task starts.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Stop the flow for a rejected design review in the end pass

**Files:**
- Modify: `cli/autopilot_driver/endpass.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_end_pass.py`
- Delete: `docs/backlog/20261225-autopilot-design-rejection-after-a-lost-conductor.md`
- Modify: `docs/backlog/README.md`
- Create: `docs/backlog/<date>-autopilot-draft-rejection-after-a-lost-conductor.md`

- [x] Rule for this task: each test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- [x] In `stops_flow`, count a question with `design_review`: the answer is by `user` and is not `conductrec.YES`. Keep the skip of superseded ids.
- [x] Update the docstring of `endpass` and "The end pass" in `driver.md`.
- [x] Add tests: a `no` of the user stops the flow; a timer answer does not; an approved design does not; a superseded `no` does not.
- [x] Add the backlog item for the rejected design draft (`conductor.draft_rejected` against `endpass.stop_answer`). Confirm the gap in the code first.
- [x] Remove the fixed item and its index line.
- [x] Run `python3 -m unittest tests.test_autopilot_end_pass`.
- [x] Commit.

### Task 2: Give a stopped flow only actions that the owner can do

**Files:**
- Modify: `cli/autopilot_driver/reportfacts.py`
- Modify: `tests/test_autopilot_report.py`
- Modify: `tests/test_autopilot_recovery_flows.py` (only if an assertion reads the old action)
- Modify: `plugin/skills/autopilot/references/report.md`, `driver.md`
- Delete: `docs/backlog/20261225-autopilot-stopped-flow-actions-need-a-live-flow.md`
- Modify: `docs/backlog/README.md`

- [x] Rule for this task: each test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- [x] In `facts`, when the flow state is in `flows.STOP_STATES`, set the action of each open problem row to `when the flow is stopped, continue it: AP flow resume --flow <flow>`. The text says when, because `flow resume` refuses a `stopping` flow (`flowresume.WAIT_STATES`).
- [x] Keep the problem facts and the approval lines. `owner_actions` then shows the resume line one time.
- [x] Add tests: a `stopping` flow gets the same action line, with the words `when the flow is stopped`.
- [x] Add tests: a stopped flow has no `Try again` and no `design step` command; a `done` `incomplete` flow keeps its requeue command.
- [x] Describe the rule in `report.md` and in the `report` row of `driver.md`.
- [x] Remove the fixed item and its index line.
- [x] Run `python3 -m unittest tests.test_autopilot_report tests.test_autopilot_recovery_flows`.
- [x] Commit.

### Task 3: Write the conductor record in `flow rebuild` and start the conductor

**Files:**
- Modify: `cli/autopilot_driver/rebuild.py`
- Modify: `cli/autopilot_driver/conductlaunch.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_mirror.py` (class `Rebuild`)

- [x] Rule for this task: each test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- [x] In `story_record`, give a `running` or `planning` story with no worktree the path of `step_names`. The conductor then makes the worktree from the branch.
- [x] After `start_flow`, write the record: `state` `running`, `stage` and `step` `stories`.
- [x] Write these fields and all story records in one `conductrec.edit` (one atomic write of `conductor.json`). Never write one story at a time: `conductstory.advance` skips a `running` or `planning` story with no record, so the flow never ends.
- [x] Story records: `done` gets `stage` `ended`. `running` and `planning` get `stage` `worktree` and `plan_file`. `queued` gets no record.
- [x] Start the conductor with `flowcmd.start_conductor(flow, 'complex', 'flow-rebuild')`, after the epic lock is free. Add `flow-rebuild` to `conductlaunch.BY`. Return the result as `conductor`.
- [x] Finish a stopped rebuild: when the flow is `active` and has `rebuilt`, a second call writes the record if there is none.
- [x] The second call also starts the conductor when the record is not final (`conductrec.FINAL`) and no conductor is live (`conductrec.alive`, `conductrec.locked`). A second start is harmless.
- [x] In `driver.md`, move `rebuild` in the Code Layout diagram to its new import level above `flowcmd`, which it now imports. Add `flow-rebuild` to the `--by` list in the `flow conduct` row.
- [x] Change the subprocess call of the existing test so that it starts no real conductor.
- [x] Add tests with a fake `conductlaunch.start` and no mirror: the record matches the story states; one start; `flow recover` gives no worker item.
- [x] Add kill tests: a kill between `flow.json` and the record; a kill at the record write (no record stays, and the second call writes it with all stories); a kill after the record write and before `flowcmd.start_conductor` (the second call starts the conductor).
- [x] Run `python3 -m unittest tests.test_autopilot_mirror`.
- [x] Commit.

### Task 4: Continue a rebuilt story in the conductor

**Files:**
- Modify: `cli/autopilot_driver/conductstart.py`
- Modify: `cli/autopilot_driver/conductstory.py`
- Create: `tests/test_autopilot_rebuild_flow.py`
- Modify: `scripts/run_tests.py` (add the file to `INTEGRATION` with its reason)

- [x] Rule for this task: each test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- [x] A rebuilt story is a story of `steps` with no `plan_session`. Change nothing for other stories or for a SIMPLE flow.
- [x] In `ready_worktree` (after `settle_worktree`), set the stage `run` for a rebuilt story that is `running`, or has a usable plan. Else keep the stage `plan`.
- [x] In `start_run`, check a rebuilt story first. Skip the checks when an open run-step journal gives the plan.
- [x] Check 1: the plan is in the worktree and `plan_verdict` is in `USABLE`. Else write a note and ask `run-start`.
- [x] When `plan_file` is null or its plan is not usable, check 1 first reads the branch again with `rebuild.story_plan` and saves the found path as `plan_file`. So `Try again` finds a plan that the owner committed. Add `rebuild` to the imports in the layer text of `conductstory`.
- [x] Check 2: `uncommitted.resume_block` gives no text. No session exists, so build its meta: `kind` `run`, `repo` the story worktree, `target` the plan path, `flow` the flow id.
- [x] If check 2 gives a text, remove the `uncommitted.RESUME_LOST` prefix and the `uncommitted.RESUME_AGAIN` line. Add `Then answer Try again.` Put this text in the flow log note and ask `run-start`.
- [x] When `uncommitted.open_boxes` is empty, add `--review` to the runner flags.
- [x] Add whole tests on the `EndGitCase` harness: open tasks, a completed plan in `docs/plans/completed/` and a missing worktree each reach the merge of the story.
- [x] Assert in them: no plan session and no design session; `--review` only for the completed plan.
- [x] Add tests: ticked work with no commit starts no run, and the note names `Try again` and not `AP resume`; a missing plan asks one question; a `planning` story with a usable plan starts no plan session.
- [x] Test `Try again` for a story with no plan: with no new plan, the same question comes again; after a committed plan, the run starts with it.
- [x] Run `python3 -m unittest tests.test_autopilot_rebuild_flow tests.test_autopilot_conductor_story tests.test_autopilot_conductor_resume`.
- [x] Commit.

### Task 5: Documents, plugin version and the rebuild item

**Files:**
- Modify: `plugin/skills/autopilot/references/recovery.md`, `orchestrator.md`, `driver.md`
- Modify: `plugin/README.md`, `README.md`, `AGENTS.md`
- Modify: `cli/autopilot_driver/recover.py` (docstring only)
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, the five `SKILL.md`
- Modify: `tests/test_plugin_contract.py` (only for a new command use)
- Delete: `docs/backlog/20261211-autopilot-rebuild-has-no-conductor.md`
- Modify: `docs/backlog/README.md`

- [x] Rule for this task: each test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- [x] In `recovery.md`, check `AP --version` first. For 1.3.0 or newer: run `flow rebuild`, then watch with `AP flow next`. Give no manual step.
- [x] In `recovery.md`, keep the manual steps for an older CLI, with the upgrade step of `install.md`.
- [x] Update the two rebuild texts of `orchestrator.md`, the `flow rebuild` and `flow recover` rows of `driver.md`, `plugin/README.md` and the `recover.py` docstring.
- [x] Add one `AGENTS.md` rule: a story of `steps` with no `plan_session` is rebuilt, and `start_run` checks its plan.
- [x] Raise the plugin version to the next free number (now 2.17.0) in both manifests, each `SKILL.md` and `README.md`.
- [x] In `plugin/README.md`, add the section `## What Is New in 2.17.0` and update the version in the `Status` line.
- [x] In `README.md`, update the version in the diagram too, not only in the tables.
- [x] Remove the fixed item and its index line.
- [x] Run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_plugin_contract`.
- [x] Commit.
  - Note: `rebuild.py` also gives a story with no worktree its path on a second call. CLI 1.2.0 wrote no such path. One test in `tests/test_autopilot_mirror.py`.
  - Note: `tests/test_plugin_contract.py` got the missing entry `flow resume` (the command use of Task 2).

### Task 6: Verify acceptance criteria

- [x] Rule for this task: each test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- [x] Confirm that each criterion of the three items has a passing test or its document text.
- [x] Confirm that the three items and their index lines are gone.
- [x] Run `python3 scripts/run_tests.py`.
- [x] Run `python3 scripts/validate_plugins.py`.
  - Note: the unit run had 2230 tests, 2 skipped (Windows only) and no failure.
  - Note: `docs/backlog/README.md` kept one description line of a removed item, and the new item was at the end of the file. Both are corrected.

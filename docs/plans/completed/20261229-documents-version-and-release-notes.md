# Story 7: documents, version and release notes

## Overview

This plan documents the pause, the resume, the one final request and the clean-up of merged work. Both final reports put each work that stays in "Problems" and get one "what is left" line. It sets CLI 1.3.0 and plugin 2.21.0, and writes the release notes. It removes the P1 backlog item.

## Context

- Design: `docs/designs/completed/20261227-resume-a-stopped-flow-with-one-final-pull-request.md`, "### Story 7".
- Plugin documents: `plugin/skills/autopilot/SKILL.md`, and `control.md`, `orchestrator.md`, `driver.md`, `report.md`, `recovery.md` in its `references/`.
- Code: `termreport.py`, `cleanfacts.py`, `reportfacts.py` and `data/VERSION` in `cli/autopilot_driver/`.
- Tests: `tests/test_autopilot_report.py`, `tests/test_autopilot_mergeproof.py`, `tests/test_plugin_contract.py`, `tests/test_plugin_find_cli.py`.
- Gaps found:
  - `driver.md` has no command rows for `flow pause` and `flow resume`. Story 1 left them for this story.
  - `control.md` still says that a stopped flow does not start again.
  - `report.md` gives `AP flow cleanup` for an epic also with an older CLI, which refuses it.
  - `cleanfacts.needs_owner` leaves some work that stays out of "Problems", such as a story that waits for a requeue.
- Story 3 and Story 4 already added the version checks for `flow cleanup`, `flow rebuild` and `--take-over`.
- The CLI range in `plugin/scripts/cli-versions.json` does not change.
- Decision of the user: the terminal report gets the "what is left" line too.

## Development Approach

- **Testing approach**: Regular (code or documents first, then tests).
- Complete each task fully before the next task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue in scope. Record any other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- After each task, run only the test files of the changed modules. Run the unit run one time, in Task 7. Do not run `--all` locally.
- Each new command in a plugin document gets its `CONTRACT` entry in the same commit.
- Write the document text in Simplified Technical English.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: What is left, in the report data and the terminal report

**Files:**
- Modify: `cli/autopilot_driver/cleanfacts.py`
- Modify: `cli/autopilot_driver/reportfacts.py`
- Modify: `cli/autopilot_driver/termreport.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_report.py`
- Modify (only if a test fails): `tests/test_autopilot_mergeproof.py`

- [x] Make `cleanfacts.problems` give one row for each worktree or branch that stays in a `done` flow, with its reason and the step of the owner. This includes a story that waits for a requeue and the result of a `push` or `off` flow.
- [x] Keep one exception, the expected final work: `is_final`, the code `flowclean.REQUEST`, a recorded final request and not `flowreopen.saw_merge`.
- [x] Give a `stopped` or `stopping` flow these rows too. In `reportfacts.facts`, add them before the rewrite to the `RESUME` action. A paused or active flow gets none.
- [x] Add a step text for each new case: a story that waits (`AP design step <id> --flow <flow> --state queued`), a final branch with no request, and a result branch. After a merge of the final request, give no requeue command. Each command must be one that the driver or Git accepts.
- [x] Update the rules in the docstring of `cleanfacts.py` and the table of "The Clean-up in the Report" in `driver.md`.
- [x] In the terminal clean-up block, list the removed rows and the removed parts of kept rows. Use `left` to find them: a part in `left` is not removed. Do not call a remote branch removed only because `left` does not name it.
- [x] In that block, give why each one was made (`made_for`). Keep a kept row there only when it has no problem row. Never show an unknown merge status as merged or not merged.
- [x] Add one line below the owner actions. It names the final pull request and its worktree, and says that nothing else of the flow is left.
- [x] Print the line only when all of these are true: `result` is `complete`, `pull_request` is set, the request is not merged, and no problem has the class `cleanup`.
- [x] Also require one `cleanup` row only that is not `removed`: the subject `epic` or `simple`, the branch of the final request, and `worktree` in `left`.
- [x] Print no line when `cleanup` is empty or absent.
- [x] Add tests with the line: the good case for an epic and for a SIMPLE flow.
- [x] Add tests with no line: a kept story or side row, an `incomplete` result, no pull request, a removed final worktree, and a retained epic worktree after a merge.
- [x] Add or correct tests for the problem rows: a story that waits for a requeue, a result branch, a stopped flow, a kept row with only the remote branch left, and an unknown merge status.
- [x] Run `python3 -m unittest tests.test_autopilot_report tests.test_autopilot_termwatch tests.test_autopilot_mergeproof tests.test_autopilot_layout`. It must pass.

### Task 2: Pause, resume and "continue" in the chat documents

**Files:**
- Modify: `plugin/skills/autopilot/SKILL.md`
- Modify: `plugin/skills/autopilot/references/control.md`
- Modify: `plugin/skills/autopilot/references/orchestrator.md`
- Modify: `tests/test_plugin_contract.py`

- [x] Add a "Pause and Resume a Flow" part to `control.md`. It covers `AP flow pause`, `AP flow resume`, the states, and what each one keeps. It also covers the sessions that a resume continues.
- [x] Put a version rule in that part: run `AP --version` first. With a CLI older than 1.3.0 (1.1.0 and 1.2.0), show the upgrade step of `install.md`. Give no fallback for a pause of the whole flow: `AP stop <session> --after-task` lets the conductor start other stories.
- [x] Change the "Mid-Run Requests" rows:
  - "continue" for a paused or stopped flow uses `flow resume`.
  - "continue" for one stopped run of an active flow uses `AP resume <session>`.
  - "pause" for the whole flow uses `flow pause`.
- [x] Remove the text that a stopped flow does not start again. A new flow starts only when the owner asks.
- [x] Say the same rule in "Step 0" and "Step 5" of `SKILL.md`, with the version check.
- [x] In Step 0, use `AP flow list` without `--active` to find paused and stopped flows by `state`. In `flowlist.py`, `flow_activity` excludes a paused flow and ignores the unfinished stories of a held flow.
- [x] In "Watch the Flow" of `orchestrator.md`, make `FLOW ... → paused` an end of the watch: do not run `flow next` again. After the owner resumes the flow with `flow resume`, start the watch again.
- [x] Add the one-final-request rule to `control.md`. The owner merges only the final request into the base branch. The driver merges each story request into `epic/<slug>`.
- [x] Add the clean-up sequence to `control.md`, from "Clean-up of Merged Work" in `driver.md`, with a diagram and a **Note:**. It says when the driver removes story work, side work and epic work (or the run of a SIMPLE flow). Give the version check, and no epic clean-up command for an older CLI.
- [x] Update "Stop the Flow" and "Reattach" in `orchestrator.md`, with the version check.
- [x] Add the `CONTRACT` entry for `flow pause`. Add a run step if the sandbox can run it, else a parse entry with its reason.
- [x] Keep `SKILL.md` lean.
- [x] Run `python3 -m unittest tests.test_plugin_contract` and `python3 scripts/validate_plugins.py`. Both must pass.

### Task 3: The driver reference

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify (only if the check finds an error): `plugin/skills/autopilot/references/recovery.md`

- [x] Add the command rows `flow pause` and `flow resume`. Each row says that it needs CLI 1.3.0.
- [x] Add one short section on pause and resume, from the code of `flowcmd.pause_flow` and `flowresume.py`. Include a diagram with a **Note:**.
- [x] Check that "The Final Pull Request" and "Clean-up of Merged Work" match the code. Link them to the new section.
- [x] Check the manual merge rule of `design merge` against `epicmerge.py` (Story 5).
- [x] Check the rebuild text of `recovery.md` against `rebuild.py` (Story 4).
- [x] Run `python3 -m unittest tests.test_plugin_contract tests.test_autopilot_layout`. It must pass.

### Task 4: The final report documents and the backlog

**Files:**
- Modify: `plugin/skills/autopilot/references/report.md`
- Modify: `plugin/skills/autopilot/references/orchestrator.md`
- Modify: `docs/backlog/README.md`
- Delete: `docs/backlog/20261227-autopilot-resume-a-stopped-flow.md`
- Delete: `docs/backlog/20261225-autopilot-report-reference-names-log-dir.md`

- [x] In `report.md` and in "End the Flow" of `orchestrator.md`, document the "what is left" line. Use the same conditions as in Task 1.
- [x] Make the clean-up part short. Its columns are Work, Made for, Removed, Merged and State.
- [x] The part lists each removed worktree and branch, with why the flow made it and whether it was merged.
- [x] For a `kept` row, use `cleanup.left`: the parts in `left` remain, and the other parts are removed. A row can have only a remote branch left. Do not call a remote branch removed only because `left` does not name it.
- [x] Write an unknown merge status (`merged` is null) as "not known".
- [x] Each worktree or branch that stays is in "Problems", with its reason and the step of the owner. The only exception is the expected final work of Task 1.
- [x] Correct the **Worktree** line for a report with no `cleanup` field. A SIMPLE flow keeps `AP flow cleanup`. An epic gets the upgrade step and no clean-up command.
- [x] Add the `AP --version` check to each instruction there that needs 1.3.0.
- [x] Name only two causes of `router_log.found` false: no agrouter, or no log file.
- [x] Before you delete the P1 item, check each of its criteria against a test or a document text. Fix each small gap in scope, with its test.
- [x] When a gap is too large for this story, record it as one backlog item, keep the P1 item and tell the owner. (Not needed: the one gap was small, a folder with only empty folders.)
- [x] When all criteria are complete, remove the P1 file with `git rm` and its index line, in the commit that satisfies its last criterion.
- [x] Remove the log-dir backlog file and its index line in the commit of this task.
- [x] Run `python3 -m unittest tests.test_plugin_contract tests.test_autopilot_layout`, and the test file of each module that a gap fix changes. They must pass.

### Task 5: The test for an older accepted CLI

**Files:**
- Modify: `tests/test_plugin_find_cli.py`
- Modify: `plugin/skills/autopilot/references/recovery.md`
- Modify (only if the test finds a gap): the other documents of `plugin/skills/`

- [x] Add 1.2.0 to the test of a CLI inside the range. The finder must accept 1.1.0 and 1.2.0.
- [x] Add a test that reads each section of each `.md` file in `plugin/skills/` and finds each instruction in order: `flow pause`, `flow resume`, `flow cleanup`, `flow rebuild` and `--take-over`.
- [x] Find each one with or without `AP`, also when a line break splits the command.
- [x] `AP --version` and `1.3.0` must stand before the instruction in the same section. A check after the command does not count.
- [x] Test the test: a check after the command fails, a wrapped command is found and a bare `flow resume` is found.
- [x] For 1.1.0 and 1.2.0, check that each version rule covers that version, and that the upgrade step (`install.md`) is there.
- [x] For both versions, check that `recovery.md` keeps "A CLI Older Than 1.3.0" with the manual rebuild steps, and that no text gives an epic clean-up command for an older CLI.
- [x] Give the test a small exception table for text that is no instruction, with one reason for each entry. An entry names the file, the section and the command. Examples: `driver.md` is the command reference, and `report.md` quotes a driver action.
- [x] Make the test fail on an exception entry that no instruction uses.
- [x] Add the version check before each bare `flow resume` instruction of `recovery.md`, and correct each other instruction that the test finds.
- [x] Run `python3 -m unittest tests.test_plugin_find_cli tests.test_plugin_contract`. It must pass.

### Task 6: Versions and release notes

**Files:**
- Modify: `cli/autopilot_driver/data/VERSION`
- Create: `docs/releases/v1.3.0.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`
- Modify: `README.md`, `plugin/README.md`

- [x] Set `VERSION` to 1.3.0.
- [x] Write `docs/releases/v1.3.0.md` in the form of `v1.2.0.md`. Use `git log v1.2.0..HEAD` for the changes that matter to a user. Use absolute links only.
- [x] The notes cover: pause and resume, one final request, the takeover, the clean-up and its report, the rebuild, the publish fixes and the merge check.
- [x] Raise the plugin version to the next free number (now 2.21.0) in both manifests, each `SKILL.md` and the table of `README.md`.
- [x] Add "What Is New in 2.21.0" to `plugin/README.md`.
- [x] Change the current CLI version to 1.3.0 in `README.md` and `plugin/README.md`. Keep the history text.
- [x] Do not push a tag and do not make a release.
- [x] Run `python3 -m unittest tests.test_autopilot_version tests.test_plugin_find_cli tests.test_validate_plugins` and `python3 scripts/validate_plugins.py`. They must pass.

### Task 7: Verify the acceptance criteria

- [x] Check each point of "### Story 7" and the change c2 against the files.
- [x] Check that the P1 item and its index line are gone, as Task 4 says.
- [x] Run `python3 scripts/run_tests.py`. It must pass.
- [x] Run `python3 scripts/validate_plugins.py` and `claude plugin validate ./plugin`. Both must pass.
- [x] Check `AGENTS.md`. Change it only if a repository rule changed.

## Post-Completion

- CI runs `--all` on the pull request.
- The owner does the tag `v1.3.0` and the release, with "Release Steps of the Owner" in `AGENTS.md`.

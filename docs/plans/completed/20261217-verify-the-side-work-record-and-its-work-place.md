# Verify the side-work record and its work place (Story 3)

## Overview
The code of Story 3 is finished on this branch, with a Windows test fix in commit 8f3814d. Only the macOS CI job did not run, because no GitHub machine was free. This plan checks the branch against the acceptance criteria of Story 3 in the epic and corrects only a gap that it finds. It does not write the story again. It does not edit the completed plan docs/plans/completed/20261217-the-side-work-record-and-its-work-place.md.

Answers to the two open questions of the story. Record them in the check; change code only if the branch differs:
- Q2: a branch is safe to delete when no commit exists that no other branch holds and the folder is clean. Otherwise keep it and list it.
- Q3: a running task has no sign of life after the limit of the flow wait setting. The cut length of side show is 4,000 characters.

## Context
- Epic: docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md, section "### Story 3" and the sections "Work place, worktree and clean-up" and "Security".
- Changed modules: the side modules of cli/autopilot_driver/, cleanup.py, mirror.py, the flow stop code, plugin/skills/autopilot/references/driver.md.
- Changed tests: tests/test_autopilot_side.py, tests/test_autopilot_side_clean.py, tests/test_autopilot_side_place.py, tests/test_autopilot_side_scenario.py, tests/test_plugin_contract.py, tests/test_autopilot_layout.py, tests/test_autopilot_mirror.py, tests/test_autopilot_flowcmd.py.
- Rule for every task: a test uses its own new folder from mktemp -d and never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver uses the isolation variables of "Autopilot Test Isolation" in AGENTS.md.
- Rule for side findings: fix a small issue inside the scope of this plan now. Record any other real issue as one file in docs/backlog/ with one index line in docs/backlog/README.md, and do not fix it.

## Development Approach
- **Testing approach**: Regular. This plan verifies finished code; it adds a test only for a gap that it finds.
- Complete each task fully before the next task.
- **CRITICAL: a gap that is fixed gets a test; a plan with no gap needs no new test**
- **CRITICAL: all tests must pass before the plan ends**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Compare the branch with the acceptance criteria of Story 3

**Files:**
- Modify: only a file that has a found gap (code, test or driver.md)

- [x] read "### Story 3" and the sections "Work place, worktree and clean-up" and "Security" of the epic
- [x] check the commands side start, show, done, list and clean, and that side.json holds no free text
- [x] check that start with no work place makes no worktree and no branch, and that --worktree (with --base and --repo) makes the branch side/<flow>-<id> in a sibling folder
- [x] check that --dir refuses a run worktree and the checkout of the flow, and that clean never touches a --dir folder
- [x] check that show scans a result, does not print a secret and cuts at 4,000 characters, and that done keeps a worktree
- [x] check that clean and cleanup.clean_flow use cleanup.folder_blockers, and keep a dirty or unmerged worktree
- [x] check that flow stop marks a running task stopped, and that start and done give the advisory status warning
- [x] check that side.json is in mirror.MIRRORED, with common.on_removed and common.on_missing calls, and that state writes use the common helpers only
- [x] check that driver.md has the layout rows and the CONTRACT entries for each AP side command that it names
- [x] check that tests/test_autopilot_side_scenario.py covers the four-task scenario of "Done when" (no work place, --worktree --base, --worktree --repo, --dir outside Git)
- [x] correct only a gap that is found, with a test for it; record any larger issue in docs/backlog/ (no gap found: the branch matches each criterion, so no code, test or backlog change)

Result of the check (Task 1):
- Q2 holds in code: cleanup.remove_side keeps a worktree or branch when folder_blockers lists a reason or sideplace.unique_commits is not 0. It deletes the branch with a lease on its tip.
- Q3 holds in code: side.STALE_S is 6900 and equals the default of flow next --timeout (a test pins them). side.SHOW_CHARS is 4000.
- The four-task scenario (none, --worktree --base, --worktree --repo, --dir outside Git) is in tests/test_autopilot_side_scenario.py. A stopped flow is cleaned in tests/test_autopilot_side_clean.py.

### Task 2: Run the checks

- [x] run python3 -m unittest tests.test_autopilot_side tests.test_autopilot_side_clean tests.test_autopilot_side_place tests.test_autopilot_side_scenario (110 tests, OK)
- [x] run python3 -m unittest tests.test_plugin_contract tests.test_autopilot_layout tests.test_autopilot_mirror tests.test_autopilot_flowcmd (188 tests, OK)
- [x] run python3 scripts/run_tests.py (the unit run) and make it pass (two full runs on a machine with load average 20 to 35: each run had one different failed file, test_run_tests and test_plugin_calls_cli; both files pass alone and together, and the Hook failure also happens on the commit before Story 1, so the cause is load, not the branch; it is in docs/backlog/20261217-hook-test-fails-under-load.md)
- [x] run python3 scripts/validate_plugins.py and make it pass
- [x] if a check fails, fix the cause inside the scope of this plan, or record it in docs/backlog/ (no code fault found: the failures were load timeouts that pass on a re-run, so no code change; the Hook failure already has the backlog item above)

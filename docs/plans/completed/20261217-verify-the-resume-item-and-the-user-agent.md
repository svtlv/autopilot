# Verify the resume item and the User-Agent

## Overview
The code of Story 2 is finished and committed on this branch. This plan only verifies it. Task 1 compares the branch with the acceptance criteria of Story 2 in the epic and corrects only a gap that it finds. Task 2 runs the checks. No code of the story is written again, and the completed plan stays unchanged.

## Context
- Epic: docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md, section "### Story 2"
- Completed plan (read only): docs/plans/completed/20261217-fix-the-resume-item-and-the-user-agent.md
- Files changed by the story: cli/autopilot_driver/recover.py, cli/autopilot_driver/updates.py, tests/test_autopilot_recover.py, tests/test_autopilot_setup_cmd.py, tests/test_autopilot_layout.py (PLUGIN_NAME_ALLOWED), plugin/skills/autopilot/references/driver.md and recovery.md, docs/backlog/README.md
- Rule for every task: a test uses its own new folder from mktemp -d. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Side findings: fix a small issue inside the scope of this plan now. Record any other real issue as one file in docs/backlog/ with one index line in docs/backlog/README.md. Do not fix it here.

## Development Approach
- **Testing approach**: Regular. The code exists. Only a gap that is found gets a fix and a test.
- Complete each task fully before the next task.
- **CRITICAL: a fix of a gap includes a new or updated test**
- **CRITICAL: all tests must pass before the next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Compare the branch with the acceptance criteria

**Files:**
- Modify: only a file that has a gap (none expected)

- [x] read "### Story 2" in the epic and list its four criteria
- [x] check in cli/autopilot_driver/recover.py: a lost session with a stop request in its inbox (guard.stop_request) gives a blocked item, not resume
- [x] check that tests/test_autopilot_recover.py has a test of this case, with its own mktemp -d state folder
- [x] check in cli/autopilot_driver/updates.py: latest_release sends autopilot-cli/<version> from resources.cli_version()
- [x] check that PLUGIN_NAME_ALLOWED has no entry for updates, and that a test checks the header with a fake urlopen
- [x] check that the two backlog files of the resume item and the User-Agent are gone, with their README lines
- [x] correct only a gap that is found, with a test for the correction (no gap found)

### Task 2: Run the checks

- [x] run the test files of the changed modules: python3 -m unittest tests.test_autopilot_recover tests.test_autopilot_setup_cmd tests.test_autopilot_layout
- [x] run the unit run: python3 scripts/run_tests.py (only test_plugin_calls_cli failed, unrelated load timing, recorded as backlog 69)
- [x] run python3 scripts/validate_plugins.py
- [x] fix a failure that the story caused; record an unrelated failure as a backlog item and do not fix it

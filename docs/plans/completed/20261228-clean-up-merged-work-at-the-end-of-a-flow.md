# Clean up merged work at the end of a flow (Story 3)

## Overview

The driver removes each merged worktree and branch that the flow made. It does this before the final request opens and at each end of a flow. Only the final request stays, with its branch and worktree. After the owner merges it, the driver removes these and all that is left.

```
story or side work merged ──► before the final request ──► end of the flow
                                                                │
                                       request + epic branch + epic worktree stay
                                                                │ owner merges
                                                                ▼
                               watchdog check or `flow cleanup` ──► remove the rest
```
**Note:** each removal needs a creation record, the owner mark and a merge proof. Without them, the resource stays and the report names it.

## Context

- Epic: `docs/designs/completed/20261227-resume-a-stopped-flow-with-one-final-pull-request.md`, "Story 3", sections 3, 5 and 7.
- Files involved: `cli/autopilot_driver/cleanup.py`, `steps.py`, `designstart.py`, `runcmd.py`, `side.py`, `sideplace.py`, `supervisor/launch.py`, `rebuild.py`, `epicmerge.py`, `conductepic.py`, `conductsimple.py`, `flowend.py`, `flowdone.py`, `flowreopen.py`, `flowresume.py`, `publish.py`, `prhost.py`, `epicdirty.py`, `endpass.py`, `conductgiveup.py`, `gitlock.py`, `watchdog.py`, `retrykeys.py`, `retry.py`, `reportfacts.py`, `termreport.py`, the plugin documents, `AGENTS.md`.
- Related patterns: `remove_work` and `remove_side` (checks first, then removal), `git_lock`, `steps.owner_problem`, `prhost.proof`, `sessionstop.stop`, the watchdog child command.
- Size limit: a module has at most 600 lines. `flows.py`, `steps.py`, `watchdog.py`, `conductor.py` and `cli.py` are near it. Put new code in new modules.
- Dependencies: Story 2 is merged. Story 4 runs in parallel and can touch `rebuild.py` and the report. Merge the epic branch before task 7.

### Answers to the open questions

| # | Answer |
|---|---|
| 3 | The check reads each 1 hour for 14 days, then once a day, until the clean-up is complete. Keys `final_check_wait` (`336h`, range 1m to 720h) and `final_check_retry_delay` (`1h`) in `[limits]`. |
| 4 | Yes. The driver deletes the kept remote branch after the merge proof of its exact tip, with a lease. |
| 5 | Side work is merged when each commit of its branch is in the target, or has the same patch ID there. The target is the epic branch, the run branch or the base. In another repository, it is the target branch that the task recorded at its start. An uncertain target keeps the work. |
| 6 | The driver waits first. It ends a session only when the result is saved, `agent_exit_wait` passed and no runner of it works. |
| 7 | Fixed text: `side task <id> (<work kind>)`. Never the brief. |

### Decisions of this plan

- A kept resource does not change the flow result. A `complete` flow stays `complete`, and its request is no draft. The entries live in the clean-up record, not in `retry` problems. So `finalpr` never reads them.
- `side clean` uses the new target proof. A side branch that is merged only into some other branch now stays.
- A closed request removes nothing. The check reads it until `final_check_wait` ends, then stops. `flow cleanup` still works by hand.
- A paused or stopped flow gets no automatic clean-up, and `flow cleanup` refuses it. `side clean` stays as today, because the owner asks for it.
- A branch that the runner made in the main checkout has no creation record. It stays, and the report names it.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next one.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests of the changed modules must pass before the next task.**
- **Test rule for every task:** a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Run only the test files of the changed modules after each task. Do not run `--all`.
- Add each new module to the Code Layout diagram and table of `driver.md` in the same task.
- Add a slow new test file to `INTEGRATION` of `scripts/run_tests.py`, with its reason.
- Fix a small issue inside the scope. Record each other real issue as one file in `docs/backlog/` with its index line. Do not fix it.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Creation records

**Files:**
- Create: `cli/autopilot_driver/creation.py`, `tests/test_autopilot_creation.py`
- Modify: `cli/autopilot_driver/steps.py`, `designstart.py`, `runcmd.py`, `side.py`, `sideplace.py`, `supervisor/launch.py`, `rebuild.py`, `publish.py`, `epicmerge.py`, `epicsync.py`, `plugin/skills/autopilot/references/driver.md`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] Add the field `made` of `flow.json`: one entry for each (repository, branch). It holds the kind, the subject id, the folder, and `made` or `reused` for the branch and for the worktree.
- [x] Write the intent before each `git worktree add`: epic, story, run, side, revive and the runner revive of `launch.py`. Write the fact after it.
- [x] Record a reuse as a reuse. A rerun after a kill never changes `made` to `reused`.
- [x] Record the remote branch too: the remote name, and `made` or `reused`. Do this before and after each push of `publish.push_run` and of each caller of `steps.push_branch`.
- [x] Save the remote fact as `made` only when this push made the branch (`git push --porcelain`). After a kill, an intent `made` stays `made` only when the remote tip is the intended commit. A matching tip and a lease are no proof of ownership.
- [x] In `rebuild.from_branches`, `flow.json` does not exist when the epic worktree is made. Save the intent first in `made-intent.json` of the new flow folder.
- [x] Give these entries to `start_flow` in `record`, then delete the file. After a crash, the next `flow rebuild` reads the file first, so `made` stays `made`. A lost file gives uncertain ownership.
- [x] Set the owner mark `branch.<branch>.autopilotflow` for a new run branch and a new side branch.
- [x] In a takeover of `flow rebuild`, copy the entries of the moved branches from the old record.
- [x] In `mark_taken`, save `moved` in the old record: each folder and branch that the new owner takes.
- [x] Write tests: each creation path, a reuse, a kill between intent and fact, a takeover, a new and an existing remote branch for each push path, a kill of `flow rebuild` before `start_flow`.
- [x] Run the tests of the changed modules. They must pass before task 2.

### Task 2: Merge proof and safe removal

**Files:**
- Create: `cli/autopilot_driver/mergeproof.py`, `tests/test_autopilot_mergeproof.py`
- Modify: `cli/autopilot_driver/cleanup.py`, `epicmerge.py`, `prhost.py`, `side.py`, `sideplace.py`, `gitlock.py`, `tests/test_autopilot_side_clean.py`, `plugin/skills/autopilot/references/driver.md`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] Write the proof for one exact tip. The tip is in a target as fetched from the host, or in the head of the merged request. Else each other commit has its patch ID in the target (`git cherry`).
- [x] Before the head of a merged request counts, read the whole request (`prhost.request_of`). Its URL is the recorded one, its repository is the one of the recorded remote, and it is no fork request. Its target branch is the recorded base.
- [x] `git cherry` skips merge commits, so list each merge commit outside the target (`git rev-list --merges`). Each needs its own proof: the automatic merge of its parents is clean and gives the same tree. No proof for an octopus merge or an old Git.
- [x] Use the local branch as the target only for a repository with no remote. A checkout `HEAD` and a stale local base are no proof.
- [x] Check the local tip and the remote tip before the first removal. One failed proof keeps the worktree and both branches.
- [x] Remove only a resource with a `made` entry and the owner mark of the flow. A remote branch also needs the remote fact `made`.
- [x] Remove a worktree only when the recorded folder has the recorded branch checked out. Do not use the current checkout of the branch instead. When another folder has the branch, keep the folder and both branches.
- [x] Before each removal, read all flow records, all side-task records and all live sessions. Keep a folder that another record uses, also through `--dir` or `--repo`.
- [x] A claim of a taken-over flow on a folder and branch of its `moved` list does not count. Its other folders, its side tasks and its live sessions still count.
- [x] Add one lock for work places (`places.lock` of the state root, in `gitlock.py`). `side.start` holds it from the check of `--dir` or `--repo` until it saves the task. The clean-up holds it from its last scan to the end of the removal.
- [x] At the start of a side task, save `work.target`: the branch of its base. For `HEAD`, save the branch that `HEAD` names now. A commit, a tag or a detached `HEAD` gives no target, so the work stays.
- [x] Never touch the main checkout, the checkout of the flow or a `--dir` folder.
- [x] Resolve blockers first. End an own finished session after `agent_exit_wait` (`sessionstop.stop`), remove an empty folder and prune a missing one.
- [x] `sessionstop.stop` can stop a live runner, so read again after the wait: the saved result, the session identity (newest of its resume chain, same process tokens) and the process state. Keep the worktree when the runner child lives or a read is not clear.
- [x] Delete the local branch with `git update-ref -d <ref> <tip>`, then remove its `branch.<name>` config section. Delete the remote branch with a lease. Remove each use of `git branch -d`.
- [x] Save in the `made` entry, each apart: the merge proof with its target, the checked local and remote tips, and the result of each removal (worktree, remote branch, local branch): removed, gone, or a fixed reason code.
- [x] Save the proof and the tips before the first removal, and each result at once. A retry finishes the job after the remote branch is gone.
- [x] Use these rules in `clean_story` and `remove_side`. A side task takes its target from answer 5.
- [x] Write tests: merge commit, squash merge with a stale local base, local commit that is not on the remote, cherry-picked side branch, side branch with only a remote copy, worktree with changes, reused worktree, older flow with no record, `--dir` use by another flow, finished session, kill between the removals, a request merged into another base, a merge commit with its own conflict resolution, a replacement worktree on the same branch, a remote branch that the driver did not make, a retry after the remote branch is gone, another repository whose `HEAD` moved, a runner that works after the wait, a claim of a taken-over flow, `--dir` registration before and during a removal.
- [x] Update `test_a_branch_merged_into_another_branch_is_removed` of `tests/test_autopilot_side_clean.py`: a merge into an unrelated branch now keeps the side branch.
- [x] Run the tests of the changed modules. They must pass before task 3.

### Task 3: Clean-up of one whole flow

**Files:**
- Create: `cli/autopilot_driver/flowclean.py`, `tests/test_autopilot_flowclean.py`
- Modify: `cli/autopilot_driver/cleanup.py`, `sideplace.py`, `flowcmd.py`, `tests/test_autopilot_steps.py`, `plugin/skills/autopilot/references/driver.md`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] Add one function that cleans a flow and is safe to run again. It takes each `made` entry, and it names each resource of the flow that has no entry.
- [x] Before the final merge, remove only `done` stories, `done` side tasks and older merged run branches. Keep the epic branch and worktree (SIMPLE: the current run).
- [x] After the final merge, remove the epic or run worktree and branches, and all other merged work. Work that is not merged stays.
- [x] An `incomplete` flow keeps each story that is not done, for a requeue. A closed request removes nothing.
- [x] A SIMPLE flow with the publish choice `push` or `off` keeps the branch and worktree of its current run. Save them as the deliverable, not as a clean-up failure.
- [x] Do the reads of the host, the waits and the session stops first. Then take `git_lock`, `places.lock` and `flow.lock`, in this order.
- [x] Inside these locks, check the flow state, `owner_problem` and the proof again, and do the removal. `flowreopen.reopen` and `flowdone.reopen` use `flow.lock`, so no requeue and no new question can come between.
- [x] Remove nothing from a held flow, from a flow with the `reopening` mark, or from a flow whose state or `ends` count changed since the start. The function never raises for a refusal.
- [x] `flow.lock` is not reentrant: write `flow.json` inside the held block, not with `edit_flow`. Record the lock order in `driver.md`.
- [x] Make `flow cleanup` use this function, also for a complex flow. Keep the output fields of a SIMPLE flow.
- [x] Make `--dir` and `--repo` also refuse the worktrees of stopped, paused and `done` flows that have a clean-up left.
- [x] Write tests: end of an epic with merged stories and side work, `incomplete` flow before and after its merge, closed request, stopped flow, SIMPLE flow, `--dir` of a `done` flow worktree, a SIMPLE flow with `push` and with `off`, a requeue and a new question during a removal, the `reopening` mark.
- [x] Update `test_flow_cleanup_refuses_what_has_nothing_to_remove` of `tests/test_autopilot_steps.py`: `flow cleanup` now accepts a complex flow.
- [x] Run the tests of the changed modules. They must pass before task 4.

### Task 4: Run the clean-up in the flow

**Files:**
- Modify: `cli/autopilot_driver/conductepic.py`, `conductsimple.py`, `flowend.py`, `publish.py`, `steps.py`, `flowdone.py`, `flowcmd.py`, `epicdirty.py`, `endpass.py`, `conductgiveup.py`
- Modify: `tests/test_autopilot_conductor_end_git.py`, `tests/test_autopilot_flowclean.py`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] Run the clean-up before the final request opens: the conductor gate, the SIMPLE publish, and `design publish` and `publish` by hand.
- [x] `epicdirty.pushed_request` opens the final request for a dirty epic worktree and for a conductor that gives up. Run the clean-up before this call too, outside its `git_lock`.
- [x] Run it at each end: `flowend.settle` for the conductor and the end pass, and `flow done` and the manual close. Call it outside `flow.lock`.
- [x] `endpass.end_here` and `conductgiveup.end` can call `flowdone.close` without `flowend.settle`. Run the clean-up on these exits too.
- [x] The last end pass makes no host call. Its clean-up removes nothing that needs a host read, and it saves this as the reason.
- [x] A blocked or failed clean-up never stops the request and never makes it a draft. A stop answer and `flow stop` start no clean-up.
- [x] A driver process leaves a folder before it removes it.
- [x] Write tests: a successful epic leaves only the request, the epic branch and the epic worktree. A dirty story worktree stays, and the request is ready.
- [x] Write tests: the request from the pushed commits, the last end pass with no host call, an end of the design stage, `flow done`.
- [x] Run the tests of the changed modules. They must pass before task 5.

### Task 5: Find a later merge with no chat

**Files:**
- Create: `cli/autopilot_driver/cleanwatch.py`, `tests/test_autopilot_cleanwatch.py`
- Modify: `cli/autopilot_driver/flowdone.py`, `flowreopen.py`, `flowresume.py`, `flowclean.py`, `watchdog.py`, `retrykeys.py`, `retry.py`, `AGENTS.md`, `tests/test_autopilot_retry.py`, `plugin/skills/autopilot/references/driver.md`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] When a flow becomes `done`, save `cleanup` in `flow.json` in the same write if it has a final request or a `made` resource that is not removed. It holds the request (or none), base, remote, start time and next read. Start the watchdog.
- [x] When a live session holds merged work, also save its id in `cleanup`, with or without a request. The record is due when this session ends.
- [x] A requeue, a resume, a new run or a new question removes `cleanup` in the write that opens the flow.
- [x] Add a watchdog pass. A due record sets its next read first, then runs `AP flow cleanup` as a child. A pending record counts as work. The pass never resumes a flow.
- [x] Remove the record when nothing is left that a later try can remove. A resource with uncertain ownership does not hold it.
- [x] `flow cleanup` by hand does the same, and writes a missing record.
- [x] Add the step `final_check` to `retrykeys.py`, with the shipped wait `336h` and delay `1h`. The common `wait` range ends at 168h, so give `final_check_wait` its own range, 1m to 720h, and its reason text. `retry.parse` uses it.
- [x] Add the two keys to `EFFECTIVE` and `ABOUT`. Update both limit tables: the table of `driver.md` and the list of `AGENTS.md`.
- [x] Write tests: a merge with no chat, a merge after day 14 with a new watchdog, a requeue between the merge check and the removal, a `--dir` use while the check waits, a closed request, a flow with no request whose session ends later, the range of `final_check_wait`.
- [x] Run the tests of the changed modules. They must pass before task 6.

### Task 6: Report

**Files:**
- Create: `cli/autopilot_driver/cleanfacts.py`
- Modify: `cli/autopilot_driver/reportfacts.py`, `termreport.py`, `termwatch.py`, `flowclean.py`, `removal.py`, `epicstory.py`, `plugin/skills/autopilot/references/report.md`, `plugin/skills/autopilot/references/driver.md`, `tests/test_autopilot_report.py`, `tests/test_autopilot_flowclean.py`, `tests/test_autopilot_termwatch.py`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] Add the field `cleanup` to the report: subject, why it was made, branch, worktree, merged, removed or kept, reason.
- [x] For each kept resource, add a row to `problems` (class `cleanup`): what it is, the reason and the exact step of the owner. The step goes to `owner_actions`. A later removal ends the row.
- [x] Give no row for the request branch and worktree while the request is not merged, or for work that a requeue needs. A flow that did not end gives no row.
- [x] The clean-up saves that the final request is merged. After the merge, give a row for the final branch or worktree that stays, with the reason and the exact step of the owner.
- [x] Show the deliverable of a `push` or `off` flow in the field `cleanup` as the deliverable. Give it no problem row.
- [x] Give each action a command that the driver or Git accepts. Side work shows ids and fixed text only.
- [x] Show the part in the terminal report. Name side subjects as side tasks, not as stories.
- [x] Before the clean-up removes the epic branch, save the result of `reportfacts.epic_has` for the conflict commit. `conflict_rows` reads this result. A removed branch alone does not resolve a conflict.
- [x] Write tests: a kept worktree is in the problems and in the owner actions, the request is no draft and the result is `complete`. Removed items are listed. No brief appears.
- [x] Write tests: a removal of the final branch or worktree that fails after the merge, an epic conflict that stays unresolved after the clean-up, the deliverable of a `push` flow.
- [x] Check that `flow status`, `flow next` and `report` work after the final clean-up.
- [x] Run the tests of the changed modules. They must pass before task 7.

### Task 7: Update documentation and versions

**Files:**
- Modify: `AGENTS.md`, `README.md`, `plugin/README.md`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `plugin/skills/autopilot/references/orchestrator.md`, `plugin/skills/autopilot/references/report.md`, `plugin/skills/autopilot/references/driver.md`, `cli/autopilot_driver/flowend.py`, `tests/test_plugin_contract.py`
- Merge of the epic branch (Story 4): `cli/autopilot_driver/rebuild.py`, `reportfacts.py`, `worktree.py`, `tests/test_autopilot_creation.py`, `tests/test_autopilot_mergeproof.py`

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] In `AGENTS.md`, replace the rule of no check after the end of a flow. Add the rules of the creation record, the merge proof and `update-ref`. Change the side rule of `unique_commits`. Change the module texts of `flowend` and `reportfacts` too.
- [x] In `orchestrator.md`, give `flow cleanup` of an epic with a CLI version check first: `AP --version`, 1.3.0 or later. For an older CLI, give the upgrade step.
- [x] Correct the `**Worktree:**` line of `report.md` and the clean-up rows of `plugin/README.md`.
- [x] Update the `CONTRACT` entry of `flow cleanup`.
- [x] Raise the plugin version to the next free number in both manifests, each `SKILL.md` and the table of `README.md`. It is 2.20.0: the branch of Story 5 has 2.19.0.
- [x] Run `python3 -m unittest tests.test_plugin_contract tests.test_autopilot_layout` and `python3 scripts/validate_plugins.py`. They must pass before task 8.

### Task 8: Verify acceptance criteria

Test rule: use a new folder from `mktemp -d`. Never write the state folder, a flow file or another worktree.

- [x] Compare each test of "Story 3" in the epic with a test. Add each missing one.
- [x] Run the unit run: `python3 scripts/run_tests.py`.
- [x] Run each new or changed file of `INTEGRATION` by itself with `python3 -m unittest`.
- [x] Run `python3 scripts/validate_plugins.py`.

## Post-Completion

- CI runs `--all` on three systems for the pull request.
- Story 7 sets CLI 1.3.0 and writes the release notes.

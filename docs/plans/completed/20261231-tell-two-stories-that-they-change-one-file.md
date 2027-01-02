# Story 2: Tell two stories that they change one file

## Overview

**Goal.**

- The driver tells two live stories of one repository when they change the same file.
- A flow no longer takes the files that another open flow recorded.

**Non-goals.**

- No agent reads the message in this story. Story 3 adds the agent commands. Until then, the owner reads it with `AP bus`.
- No side tasks and no facts of decision models (story 4). No hook (story 5).
- No message limits (story 3). No lock, and no story waits or stops.

**True today.**

- Autopilot finds an overlap only at the merge.
- The first flow that moves takes each new file of the checkout, also the files of another flow.

**True after the change.**

- The supervisor reads the changed files of its story while a session works.
- The conductor reads them at each stage change.
- With a common file, each of the two stories gets one `overlap` message from `driver`.
- `design start` and a new run worktree leave the files of another open flow in the checkout.

```
supervisor (each 60 s) ──┐
conductor (stage change) ┴─► read Git ─► live record ─► compare with the live records
                                                          │ common file
                                                          ▼
                                     overlap.json (told files) ─► bus: one message to each story
```
**Note:** each process reads the files of its own story. It compares them with the saved records of the other stories.

**Risks.**

| Risk | Effect | What limits it |
|---|---|---|
| The runner wrote a plan but did not report it yet | Another flow can take this file | The time is short. The flow log names the file |
| Git is slow | The supervisor answers its inbox later | One read each 60 seconds, 30 seconds at most for each command |
| A new common file comes in the quiet hour, then nothing works | No second message | The end fact names all files |
| Two stories work in one folder | No message for this pair | Git cannot tell which story wrote a file |
| Story 3 changes the same modules and the plugin version | Merge conflicts | The overlap logic is in its own module |

## Answers to the open questions

| # | Question | Answer |
|---|---|---|
| 5 | How does the driver limit overlap noise? | One message for each pair of stories. A new common file gives one more, at most one in an hour. Plan files (the plans folder) and runner folders (`worktree.RUNNER_DIRS`) do not count. A story that starts again is a new story for this rule. |
| 7 | Which flow takes a file that no flow recorded? | The flow that moves first, as today. The flow log names the file. |

## Context

- Files involved:
  - New: `cli/autopilot_driver/busoverlap.py`, `otherflows.py`.
  - Changed: `busstore.py`, `busfacts.py`, `supervisor/progress.py`, `supervisor/core.py`, `supervisor/decision.py`.
  - Changed: `worktree.py`, `place.py`, `runcmd.py`, `designstart.py`, `simpledecide.py`, `backlog.py`.
- Story 1 gives the live record with the first-seen time of each file (`busfacts._live_record`).
- Related patterns: `busstore.post` with a `key`, `common.file_lock`, `common.crash_point`, `designstart.log_lists`.
- Module limit: 600 lines. `cli.py` and `common.py` have 600 lines, so they must not grow. `supervisor/core.py` has 576.
- Each new module gets its row in "Code Layout" of `plugin/skills/autopilot/references/driver.md` in the same task.
- Dependencies: none. Standard library only, Python 3.9.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue inside this scope now. Record each other real issue as one item in `docs/backlog/`, with one index line. Do not fix it.
- A new test file that starts real processes goes into `INTEGRATION` of `scripts/run_tests.py`.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The overlap rules and the message

**Files:**
- Create: `cli/autopilot_driver/busoverlap.py`, `tests/test_autopilot_busoverlap.py`
- Modify: `cli/autopilot_driver/busstore.py`, `tests/test_autopilot_busstore.py`, `plugin/skills/autopilot/references/driver.md`

- [x] `busstore`: add the kind `overlap`. It has the fields `files` and `more`. Its secret rule is the rule of a fact (`[hidden]`, no refusal).
- [x] `busstore`: add `safe_names(names, repo)`, which gives `[hidden]` for a name with a secret. Then a secret name does not hide the whole text.
- [x] `busstore`: add `pair_marks()`, a context over `overlap.json` of the bus folder under `overlap.lock`. Only `busstore` writes this file.
- [x] `busoverlap.counted(names, plans)`: leave out the files below the plans folder.
- [x] `busoverlap.tell(mine, theirs, channel, repo)`. Each side has `address`, `started` and `files` (name and first-seen time).
- [x] Order: the story that got a common file first. With equal times, the story that started first, then the address. Keep the first answer in the mark.
- [x] Noise: send for a new pair. Send again only for a new common file, 3600 seconds or more after the last message.
- [x] Post two messages, `to` each address, author `driver`. The text names the two addresses (the first one first) and 10 files at most.
- [x] The key of a post holds the `to` address, the two addresses, their start times and the message number. So a kill posts nothing two times.
- [x] Add the crash point `bus.overlap` before the save of the mark. Remove the marks of stories that have no live record.
- [x] Add `busoverlap.py` to "Code Layout".
- [x] Tests: the order rules, one message for each story, no second message for the same files, the hour limit, a new cycle, a plan file, a secret file name, a kill between the two posts, a read-only bus.
- [x] Run `python3 scripts/run_tests.py`: it must pass before task 2.

### Task 2: The check at each stage change

**Files:**
- Modify: `cli/autopilot_driver/busfacts.py`, `tests/test_autopilot_busfacts.py`, `plugin/skills/autopilot/references/driver.md`

- [x] `_live_record` also tells whether the Git read worked. With a failed read, do not compare.
- [x] After `sync` posts and releases the flow lock, compare each live story that got a new read.
- [x] The other side: each live record of the same channel with a common counted file.
- [x] The flow record is the truth (`find`): skip an ended or stopped story.
- [x] Skip a story that works in the same folder.
- [x] A fault of the compare raises nothing (`_fault`).
- [x] Update the module docstring, the "Code Layout" row and "The Message Bus" of `driver.md` (kind `overlap`, `--kind overlap`, the rules).
- [x] Tests with records: an ended story, another repository, the same folder, a failed Git read.
- [x] Test with a real repository: two stories with one common file get one overlap message each. A second stage change sends nothing.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot_busfacts`: they must pass before task 3.

### Task 3: The check while a session works

**Files:**
- Modify: `cli/autopilot_driver/busfacts.py`, `supervisor/progress.py`, `supervisor/core.py`, `supervisor/decision.py`, `tests/test_autopilot_busfacts.py`
- Modify: `plugin/skills/autopilot/references/driver.md`, `docs/releases/v1.5.0.md`

- [x] `busfacts.refresh(flow, sid)`: call `sync`, then read the files of the live story again, write its live record and compare. It raises nothing.
- [x] `refresh` writes the live record under the bus lock of the flow (`busfacts.LOCK`). With this lock, it reads the records and `bus.json` again. It writes only for a live story.
- [x] A decision model session has no `step` in its meta (`decidelaunch.DROPPED`): its story is `meta['story']`. For each other session, the story is `step`, else `simple` in a SIMPLE flow, else none.
- [x] `check_overlap(force=False)` in the progress mixin calls `refresh` at most one time in 60 seconds.
- [x] Call it from `track_progress` and from the wait loop of a decision model. Force it at the end of an attempt.
- [x] A report model and a session with no flow do nothing.
- [x] Tests: a file that appears during a session gives the message with no stage change. Also test the interval, the report model, a story that is not live and a fix model of an epic story.
- [x] The live files now change while a session works. Update "The Message Bus" in `driver.md`, which says that the live record is written only at the start, at each stage and when the work place changes.
- [x] Update the `busfacts` docstring for the same rule.
- [x] Update the line of `docs/releases/v1.5.0.md` which says that `who` shows the files of the last stage change.
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot`: they must pass before task 4.

### Task 4: Leave the files of another open flow

**Files:**
- Create: `cli/autopilot_driver/otherflows.py`, `tests/test_autopilot_otherflows.py`
- Modify: `cli/autopilot_driver/worktree.py`, `place.py`, `runcmd.py`, `designstart.py`, `simpledecide.py`, `backlog.py`, `plugin/skills/autopilot/references/driver.md`

- [x] `otherflows.left(flow, repo)`: the files that other flows of this checkout recorded, with the owner flow. An open flow is each flow that is not `done` and not taken over (`taken_over`, as in `busfacts.result_of`).
- [x] A record is: the input plan and the plan of the SIMPLE story, `plan_file` and `epic_file` of a session of this checkout, and the design paths of `flow.json`.
- [x] A record is also a backlog item of the flow that is a file in this checkout.
- [x] A file that this flow recorded too is not left. The plan of the run and the epic of `design start` always go.
- [x] `session_changes(repo, baseline, leave)` takes these files out of `move` and `keep`.
- [x] Use it in `design start`, in `worktree_plan` and in `implementation_place` (the implement question and `AP place`).
- [x] `docs/backlog/README.md` stays when another open flow has an item in this checkout.
- [x] Then the new worktree gets the lines of this flow through `write_pending(..., source=repo)`.
- [x] After the move, remove these lines from the checkout README (`backlog.drop_lines`, safe to run again).
- [x] The flow log names the moved files of a new run worktree, one time for each operation. It also names the left files with their flow. `design start` lists a left file as `stayed`.
- [x] Add `otherflows.py` to "Code Layout". Update the rows of `run --new-worktree` and `design start`.
- [x] Tests: each record source, an own record, a `done` flow, a taken-over flow, another checkout, the README lines in the two places, and a rerun after a kill before the restore step.
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_steps tests.test_autopilot_simple_run tests.test_autopilot_simple_explain`: they must pass before task 5.

### Task 5: Two flows of one checkout, both answer orders

**Files:**
- Modify: `tests/test_autopilot_relay_scenario.py`
- Delete: `docs/backlog/20261231-autopilot-parallel-flows-move-files.md`
- Modify: `docs/backlog/README.md`

- [x] Start the epic flow and the SIMPLE flow before a session writes a file. Let the two flows wait at the start question and at the implement question.
- [x] Answer the start question first in one test, and the implement question first in the other test. Both flows end `done` and `complete`.
- [x] Check that the implement question does not list the epic file as a file that moves.
- [x] Remove the old note from the module docstring.
- [x] Delete the backlog item and its index line.
- [x] Run `python3 -m unittest tests.test_autopilot_relay_scenario`, then `python3 scripts/run_tests.py`: they must pass before task 6.

### Task 6: Documents and version

**Files:**
- Modify: `AGENTS.md`, `README.md`, `plugin/README.md`, `docs/releases/v1.5.0.md`
- Modify: the two `plugin.json` files, `metadata.version` of each `SKILL.md`

- [x] `AGENTS.md`: only `busoverlap` posts overlap messages. A new move of checkout files passes `otherflows.left`. A new kind of flow file record goes into `otherflows`.
- [x] Describe the overlap message and the file rule in `docs/releases/v1.5.0.md`, and in the READMEs where they describe the bus and parallel flows.
- [x] Raise the plugin version by one minor number above the version of the branch.
- [x] Replace the old plugin version (2.28.0 now) also in the two tables of `README.md`, and in the table, the text and the diagram of `docs/releases/v1.5.0.md`. `scripts/validate_plugins.py` checks only the two manifests.
- [x] Run `python3 scripts/validate_plugins.py` and `python3 scripts/run_tests.py`: they must pass before task 7.

### Task 7: Verify acceptance criteria

- [x] Check that a test gives two stories with one common file one overlap message each.
- [x] Check that two flows of one checkout end `done` in both answer orders.
- [x] Run `python3 scripts/run_tests.py --all`. Fix a failure and run only its file again.

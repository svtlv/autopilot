# Give each long wait of a session an end

## Overview

Story 7 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

- The waits for a usage limit, a login and a lost network end after `usage_wait`, `login_wait` and `network_wait`.
- The supervisor itself resumes at a known usage reset, with no chat and no model.
- After a wait ends, the driver writes a problem record and takes the question of today.
- The supervisor ends an agent process that hangs.

## Context

- Files involved:
  - `cli/autopilot_driver/supervisor/`: `core.py`, `limits.py`, `login.py`, `network.py`, `progress.py`, `restore.py`, `__init__.py`
  - `cli/autopilot_driver/`: `retry.py`, `conductpush.py`, `conductepic.py`, `epicsync.py`, `conductstory.py`, `conductor.py`, `wakeplan.py`, `wakecmd.py`, `flowtext.py`, `events.py`, `sessioncarry.py`, `procinfo.py`
  - `plugin/skills/autopilot/references/`: `driver.md`, `limits.md`, `recovery.md`, `monitoring.md`, `orchestrator.md`, `reviews.md`
  - `plugin/README.md`
- Related patterns: `retry.limit` and `retry.problem`, the `network` record in `state.json`, the fake clock in `tests/test_autopilot_netwait.py`, `LoginMixin.leave_login`, `wakeplan.disk_reset` (the disk record of the CLI).
- Dependencies: Story 1 (merged). Standard library only.
- Size limit: a module has at most 600 lines. Now `common.py` has 600, `conductstory.py` 600, `conductor.py` 597, `core.py` 594 and `retry.py` 592.
  - Task 1 moves code out of `core.py` and `retry.py` first.
  - No task changes `common.py` or `conductend.py` (600 lines). `conductstory.py` and `conductor.py` only lose lines.
  - Put new logic in new modules.

## Decisions

| Point | Decision |
|---|---|
| Tries (answer of the agent) | Only the restart after a hung agent and the resume at a known reset use one try. The 15-minute checks, network waits and login waits use none. |
| Who resumes at the reset | The supervisor waits. The session does not fail, so the conductor and the chat do nothing. |
| Runner that waits in place (`wait_on_limit`) | It keeps its own retries. The supervisor only ends it at `usage_wait`. Its retries use no try. |
| Chat during a usage wait | The chat never asks and never resumes such a session. The 6-hour question of the chat (`LONG LIMIT`) goes. The wake-up of the chat at the reset stays, because the chat can have the same limit. |
| Reset time that is only a text | The supervisor reads the disk record of the CLI (`wakeplan.disk_reset`). With no record, the reset is not known. |
| Start of a wait | The first loss. A new supervisor keeps it. The entry clears when the work goes on (next table). |
| Sleep of the machine | It does not count in the network wait, as today. |
| After the wait | The session is `failed`. The driver writes a problem record. The question of today follows. |
| Plan question after a used wait | The recommended option of today stays. For a story it is the stop answer: the timer blocks this story only and starts no new plan. |
| `rule: skip-review` | A change of behavior: a reset 6 hours or more away, but inside `usage_wait`, now waits. The review is skipped only for a reset after `usage_wait`. |
| `usage_retries`, `login_retries`, `network_retries` | They stay with no effect. |

Signs that clear the start of a wait:

| Wait | Signs that clear it |
|---|---|
| Network | The signs of today in `supervisor/network.py` (`PROGRESS`, `note_progress`): a second section of one attempt, `task-done`, `task-waiting`, `commit`, `done`, `limit`, `login`, `waiting`. |
| Usage, login | A prompt (`waiting`) that is not the login prompt of the pause, a second section of one attempt, a finished task, a commit, `done`. |

The start of a runner, its first section and one more error of the same kind never clear it. So the 15-minute checks keep the first time.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next task.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**
- Run only the test files of the changed modules after each task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test uses a fake agent, a fake runner, a fake host and a fake clock. It never ends a real process that it did not start.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: One end for the waits of a session

**Files:**
- Create: `cli/autopilot_driver/supervisor/launch.py`, `cli/autopilot_driver/retrykeys.py`, `cli/autopilot_driver/supervisor/waits.py`, `tests/test_autopilot_waits.py`
- Modify: `cli/autopilot_driver/supervisor/network.py`, `cli/autopilot_driver/supervisor/login.py`, `cli/autopilot_driver/supervisor/restore.py`, `cli/autopilot_driver/supervisor/__init__.py`, `cli/autopilot_driver/supervisor/core.py`, `cli/autopilot_driver/retry.py`
- Modify: `tests/test_autopilot_layout.py`, `plugin/skills/autopilot/references/driver.md`, `plugin/README.md`

- [x] First, with no change of behavior, move `ResumeBlocked`, `worktree_mode`, `run_branch` and `launch` from `core.py` to a mixin in `supervisor/launch.py`. `core.py` imports `ResumeBlocked` from there.
- [x] Move the key tables of `retry.py` (`STEPS` to `ABOUT`) to `retrykeys.py`. `retry.py` imports each name, so `retry.EFFECTIVE` and the others stay.
- [x] Add the two modules to "Code Layout" in `driver.md` and `plugin/README.md`. Add the moved methods to `SUPERVISOR_METHODS`. Run `python3 -m unittest tests.test_autopilot_layout tests.test_autopilot_retry tests.test_autopilot`.
- [x] Add a mixin that keeps `state.json` `lost = {usage|login|network: since}`, set at the first loss.
- [x] Clear `lost.network` on the signs of today (`PROGRESS` and `note_progress`).
- [x] Clear `lost.usage` and `lost.login` when the work goes on: a `waiting` prompt that is not the login prompt of the pause, a second section of one attempt, a finished task, a commit or `done`.
- [x] Never clear an entry on the start of a runner, its first section or one more error of the same kind.
- [x] Add `lost` to `RESTORED_KEYS` and `ENDED_KEYS`. Drop the usage and login entries for another account.
- [x] Read `network_wait` and `login_wait` with `retry.lookup` and `retry.repo_of(flow, meta)`, as `restart_limit` does. So a session with no flow uses the config of its repository. Remove `LONGEST_WAIT_S`.
- [x] End the login pause at `login_wait`: call `leave_login`, which releases the question only for this session. Set `failed` with the category `login`, and start no runner.
- [x] Write the problem record with `retry.problem`: class = the kind of wait, subject = story id, `design` or `flow`, cause = session id. The action is the login command, or `AP resume <session>`. A session with no flow writes none.
- [x] Solve the open wait problems of the same subject when a session ends `done`.
- [x] Add `network_wait` and `login_wait` to `EFFECTIVE` in `retrykeys.py`.
- [x] Write tests: a login and a network that do not come back, a restart that keeps the start time, the problem record and its `solved` note.
- [x] Write a test: a plan session recovers from a loss, goes on to a prompt, and gets a second loss after the wait time. The second loss has a new start time.
- [x] Write a test: one more failed check or one more error of the same kind keeps the old start time.
- [x] Run `python3 -m unittest tests.test_autopilot_waits tests.test_autopilot_netwait tests.test_autopilot_login tests.test_autopilot_restore tests.test_autopilot_retry`. They must pass before task 2.

### Task 2: Resume at the reset of a usage limit

**Files:**
- Modify: `cli/autopilot_driver/supervisor/limits.py`, `cli/autopilot_driver/supervisor/core.py`, `cli/autopilot_driver/supervisor/waits.py`, `cli/autopilot_driver/retrykeys.py`
- Modify: `cli/autopilot_driver/wakeplan.py`, `cli/autopilot_driver/wakecmd.py`, `cli/autopilot_driver/flowtext.py`
- Modify: `tests/test_autopilot_waits.py`, `tests/test_autopilot_resume_kill.py`, `tests/test_autopilot_restore.py`, `tests/test_autopilot.py`, `tests/test_autopilot_wake.py`

- [x] In `wait_out_limit`, replace the 6-hour limit and `AUTOPILOT_MAX_LIMIT_WAIT` with `usage_wait`, counted from `lost.usage`.
- [x] When the episode has no `resets_at` (a text such as `resets 3pm`), get it with `wakeplan.disk_reset` and keep it in the episode. With no disk record, the reset is not known.
- [x] Known reset inside `usage_wait`: wait until the reset plus the margin, then start. Record the restart with the category `limit-reset`, which uses one try.
- [x] Known reset after `usage_wait`: do not wait. Fail at once with `handled_by = agent`.
- [x] Unknown reset: try each 15 minutes with no try used, until `usage_wait` ends.
- [x] With no try left for a known reset, fail at once with the same record.
- [x] End a runner that waits in place when `usage_wait` ends, or when its known reset is after that end.
- [x] Write the problem record with the reset time and `AP resume <session>`. Add `usage_wait` to `EFFECTIVE` in `retrykeys.py`.
- [x] Remove the 6-hour question of the chat: `LONG_S`, `ASK_LONG` and the two `LONG LIMIT` lines. The JSON field `long` stays and is always false, because a released plugin can read it.
- [x] Write tests: a resume at the reset, a reset after `usage_wait`, an unknown reset until the end, the try count, a restored wait, a runner that waits in place.
- [x] Write a test: a plan session recovers from a usage limit, goes on to a prompt, and gets a second limit after `usage_wait`. The second limit has a new start time.
- [x] Write a test: a failed 15-minute check keeps the old start time, also after the start of the runner and its first section.
- [x] Write a test with a text reset: with a disk record, the supervisor resumes at the reset or does not wait. With no record, it checks each 15 minutes.
- [x] Write a test: the supervisor waits for a reset 10 hours away. `flow next` gives `LIMIT` and no `LONG LIMIT`. The plan of `flow wake --fire` resumes nothing.
- [x] Run the changed test files. They must pass before task 3.

### Task 3: The conductor and the network of a publish and a merge

**Files:**
- Modify: `cli/autopilot_driver/conductpush.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/epicsync.py`, `cli/autopilot_driver/conductstory.py`, `cli/autopilot_driver/conductor.py`, `cli/autopilot_driver/retry.py`
- Modify: `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_conductor_story.py`, `tests/test_autopilot_conductor.py`, `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_epic_sync.py`

- [x] In `conductpush.no_network`, keep the time of the first loss in `retry.json` (step `network`), so a new conductor keeps it.
- [x] After `network_wait`, write the problem record with the publish or merge command and return False. The question of today follows.
- [x] Clear the `network` entries of the flow after a publish, a merge or a base sync that worked: in `conductpush.py`, `epicsync.py` and, for the epic publish, `conductepic.py`. Add a small `clear` function to `retry.py`.
- [x] Clear them also when `no_network` finds the network on. So a step that fails for another reason keeps no old start time.
- [x] Remove the branch in `conductstory.plan_session` that waits on `handled_by = agent`. A failed plan session gets the `plan` question with the default recommendation of today.
- [x] Remove the same branch for the design session in `conductor.py`. It gets the `recovery` question.
- [x] Keep the run path: `conductfail` handles it as today, also the rule `skip-review`.
- [x] Write tests: a publish and a merge with a network that does not come back, a restart that keeps the time, a second loss after a success, the plan and design questions.
- [x] Write a test: the network comes back and the step fails for another reason. A later loss has a new start time.
- [x] Run the changed test files. They must pass before task 4.

### Task 4: Tell the three cases of an agent process apart

**Files:**
- Create: `cli/autopilot_driver/agentproc.py`, `tests/test_autopilot_hang.py`
- Modify: `cli/autopilot_driver/supervisor/progress.py`

```
agent process under the runner
   │
   ├─ last entry = end of session, no shell command, quiet for agent_exit_wait ─▶ ENDED
   ├─ new output or new transcript entry inside agent_wait ────────────────────▶ WORKS
   └─ no new output and no new entry for agent_wait, also in a long command ───▶ SILENT
```
**Note:** only ENDED and SILENT lead to an action. Each doubt gives WORKS.

- [x] Read the pid, the parent pid and the program name of each process in one call: `ps -A -o pid=,ppid=,comm=`, on Windows `Get-CimInstance Win32_Process`.
- [x] Find the agent process: the nearest process below the runner with the program name `claude` or `codex` (`.exe` on Windows). Never match text of a command line, so a wrapper (`agrouter`, `codex-agrouter.sh`) does not match.
- [x] Read the cwd of the agent process: `/proc/<pid>/cwd` on Linux, `lsof` on macOS. When it cannot be read (Windows), use the run folder, `resumed_in` and `<repo>/.ralphex/worktrees/<branch>`.
- [x] Move the transcript search from `agent_activity_age` to `agentproc`. Claude: search the project folder of each such cwd. Codex: search each date folder from the day of the process start to today.
- [x] Connect one transcript to the process:
  - A session id in its command line (`--session-id`, `--resume`, `resume <id>`) names the transcript.
  - Else take the transcripts with the same recorded cwd (`sessioncarry.rollout_cwd` for Codex), with a first entry not older than the process.
  - Read the process start with `ps -o etime=`, on Windows with `procinfo.win_start_time`.
- [x] Count the subagent transcripts of this session too.
- [x] Read the last entry of this transcript. Claude: the last assistant turn is `end_turn`, with only hook or system entries after it. Codex: `task_complete`. An unknown form is not an end.
- [x] Return ENDED, WORKS or SILENT as a pure function of the clock, the output age, the transcript age, the entry, the child processes and the slept time.
- [x] Return WORKS when the process table cannot be read, or when the agent process or its transcript is not sure (no match, or two).
- [x] Add a cheap first check that reads no process: the age of the output and of the newest transcript of the candidate folders.
- [x] Write tests with a fake process table, fake transcripts and a fake clock: each case, a long command before `agent_wait`, a background command after `end_turn`.
- [x] Write tests for the match: a wrapper above the agent, two sessions (the `end_turn` of the other one gives no ENDED, two matches give WORKS), a `--worktree` cwd, a Codex rollout of yesterday.
- [x] Run `python3 -m unittest tests.test_autopilot_hang tests.test_autopilot`. They must pass before task 5.

### Task 5: End the agent process that hangs

**Files:**
- Create: `cli/autopilot_driver/supervisor/hang.py`, `tests/test_autopilot_hang_proc.py`
- Modify: `cli/autopilot_driver/supervisor/core.py`, `cli/autopilot_driver/supervisor/__init__.py`, `cli/autopilot_driver/events.py`, `cli/autopilot_driver/retrykeys.py`, `scripts/run_tests.py`, `tests/test_autopilot_gate.py`

- [x] Check the agent each few seconds in the attempt loop. Skip it while a prompt, a limit, a login or a network wait is open.
- [x] Read the process table only after the output and the transcript are quiet for `agent_exit_wait`. `ps` or PowerShell can block this loop, which also serves prompts and the inbox.
- [x] Measure the sleep of the machine as `network.py` does: a gap of more than 120 s between two checks is sleep. New output or a new entry sets the slept time to zero.
- [x] ENDED: end only the agent process (SIGTERM, then SIGKILL; `taskkill` with no `/T` on Windows).
- [x] SILENT: end the agent process and all processes below it. Never end the runner.
- [x] Count one try at each end, with the category `hang`. Do not count the runner exit that follows a second time, and do not count it in the "same error" streak.
- [x] With no try left, still end the agent. Then fail the session when the runner exits, and write the problem record (class `agent`).
- [x] Write one decision line and one event `agent-ended`.
- [x] Add `agent_wait` and `agent_exit_wait` to `EFFECTIVE` in `retrykeys.py`. In `test_autopilot_gate.py`, use `usage_retries` as the key with no effect.
- [x] Add the test-only variables `AUTOPILOT_AGENT_WAIT_S` and `AUTOPILOT_AGENT_EXIT_WAIT_S` (seconds). `[limits]` accepts no wait below 1 minute.
- [x] Write a real-process test with a fake runner and fake agents: one does not exit after its session, one has a hung command. Use the two test-only variables. The fake agent has the program name `claude` (a link to the Python interpreter); skip the test on Windows. Check that the runner stays and goes on. Add the file to `INTEGRATION`.
- [x] Run the two hang test files, `tests.test_autopilot_gate` and `tests.test_autopilot`. They must pass before task 6.

### Task 6: Verify acceptance criteria

- [x] Check that a test covers each case: a resume at the reset, a reset after `usage_wait`, an unknown reset, a login and a network that do not come back, a process that does not exit, a long command before `agent_wait`, a hung command.
- [x] Run `python3 scripts/run_tests.py`. It must pass.

### Task 7: Update documentation

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/skills/autopilot/references/limits.md`, `plugin/skills/autopilot/references/recovery.md`
- Modify: `plugin/skills/autopilot/references/monitoring.md`, `plugin/skills/autopilot/references/orchestrator.md`, `plugin/skills/autopilot/references/reviews.md`, `plugin/README.md`
- Modify: `AGENTS.md`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `README.md`, `tests/test_autopilot_layout.py`
- Delete: two files of `docs/backlog/`

- [x] `driver.md`, new limits: update "The Expired Login", "The Lost Network", "The Retry Limits", "Restart Policy" (the `network` and `limit` rows) and "The `wait` Report" (`no network for 24 hours`).
- [x] `driver.md`, other places: update the `flow next` and `flow wake` rows (`LONG LIMIT`), the `skip-review` row and "Test-Only Hooks". Add "The Hung Agent". Add `agentproc`, `waits` and `hang` to "Code Layout".
- [x] `limits.md`: update the diagram, the `6 h` row, "Wake the Chat at the Reset" and "Long Limits". The chat asks nothing for a long reset.
- [x] Update each link to "Long Limits": `orchestrator.md`, `monitoring.md`, `recovery.md`, `reviews.md`, `driver.md`, `autopilot-run/SKILL.md`.
- [x] `plugin/README.md`: update "How It Works" (the `Usage limit` row), "The Watchdog" (6 hours) and "Sleep and Network Loss" (24 hours).
- [x] `monitoring.md`: update the `network` row of "Failure Triage", add a row for `agent-ended`, and remove `LONG LIMIT` from "Monitoring a Flow".
- [x] `orchestrator.md`: update "Watch the Flow" and "The Wake Path". Also update `LONG LIMIT` in `autopilot/SKILL.md` and the 24 hours in `autopilot-run/SKILL.md` and `recovery.md`.
- [x] Update the checks of these texts in `tests/test_autopilot_layout.py` (the `LONG LIMIT` row and the 24-hour network texts).
- [x] Update the list of limits in force in `AGENTS.md`.
- [x] Delete `20261213-autopilot-agent-hangs-after-its-session.md` and `20261210-autopilot-conductor-resume-limit-at-reset.md`. Remove their index lines and the links to them.
- [x] Raise the plugin version in each place that `AGENTS.md` names.
- [x] Run `python3 scripts/run_tests.py` and `python3 scripts/validate_plugins.py`. They must pass.

## Post-Completion

- CI runs the full suite on Linux, macOS and Windows for the pull request.
- Check the end-of-session forms against a real Claude and Codex transcript after the first real run.

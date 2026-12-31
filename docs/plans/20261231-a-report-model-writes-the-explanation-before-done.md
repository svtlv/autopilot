# Story 5: A report model writes the explanation before done

## Overview

For a flow with code changes, the driver starts one report model before the flow is `done`. The model has no tools. The driver puts all input into the prompt and saves only the text of the model. `AP report` shows this text in part 3, "Goal and what was done".

```
 gate is ready ──► report model ──► last look ──► `done`
                   │       ▲            │
                   │       └─ no second start
                   │                    └─ not clean: the gate corrects, then looks again
                   └─ no model, failure or time limit ──► the report has no explanation
```
**Note:** the model runs one time for each end. The last look comes after it, and a failure holds no end.

**Test rule (it changes only how often the slow tests run):**
- After a task or a review fix (Claude or Codex), run `python3 scripts/run_tests.py`.
- Then run only the slow test files of the changed code: `python3 -m unittest tests.test_<module>`.
- Do not start the full run again after a review fix.
- Run `python3 scripts/run_tests.py --all` one time, in the last check task. When a test fails there, fix it and run only its file again.
- CI runs the full set again on the pull request. The story merges only when CI passes.

### Settled open questions

| # | Question | Answer |
|---|---|---|
| 5 | Which limits does the model have? | One start for each end, no retry, time limit `decision_wait`. It is not part of `story_decision_starts`. The prompt has at most 200,000 characters. The answer has at most 64 KiB. |
| 6 | Which ends get a model? | Each end that a conductor makes for a flow with code changes. |
| 9 | Which launch gives the read limits? | Claude Code: `claude -p --safe-mode --strict-mcp-config --tools "" --no-session-persistence --session-id <uuid>`, prompt on standard input, in a new empty folder, and only when the driver can exclude administrator settings. Codex and each other host: no model. |

Details of answer 5 (the input):
- The fixed part holds the task and, for each merged story of each wave, its title, plan overview, commit subjects and changed files.
- It also holds each other first-parent commit of `epic/<slug>` after the first story merge: base merges and corrections.
- The diffs fill the rest of the 200,000 characters. Each story gets an equal share, and the other commits get one share together. A cut diff has a mark.
- When the fixed part alone is larger than the limit, no model starts.

Details of answer 9 (administrator settings):
- `--safe-mode` keeps managed hooks, and section 5 of the epic forbids each hook. So a source of managed settings gives the template, with the reason word `managed`.
- A source that the driver cannot read also gives `managed`.

| Source | What the driver checks before the start |
|---|---|
| System folder: `/etc/claude-code`, `/Library/Application Support/ClaudeCode`, `C:\Program Files\ClaudeCode` | no `managed-settings.json`, no `managed-settings.d/*.json` and no `managed-mcp.json` (Claude Code refuses `--strict-mcp-config` with this file) |
| macOS managed preferences | no `com.anthropic.claudecode.plist` below `/Library/Managed Preferences/` |
| Windows registry | no key `SOFTWARE\Policies\ClaudeCode` in HKLM or HKCU |
| WSL, or a system that Claude Code does not name | always `managed`: Windows settings can apply in WSL, and the driver cannot read them |
| Server-managed cache | no `remote-settings.json` in the `configDirectory` of the login status or in `~/.claude` |
| Server-managed fetch | `claude auth status --json` shows a claude.ai login with `subscriptionType` `pro` or `max` |

**Note:** a `pro` or `max` login gets no server-managed settings. For each other login, the driver cannot exclude them.

Details of answer 6:

| End | Model |
|---|---|
| Epic gate: `ready to merge`, or a merged final request | yes |
| `Finish with no pull request` | yes |
| A conductor gives up, and the flow has code changes | yes |
| SIMPLE flow that the conductor closes, with commits in its run | yes |
| End pass, stopped flow, end by hand | no |
| No merged story, design stage, a reopened flow that starts no run | no |

## Context

- Files involved:
  - New: `cli/autopilot_driver/reportlaunch.py`, `reportinput.py`, `reportmodel.py`
  - Launch and supervisor: `sessions.py`, `decidelaunch.py`, `decideroute.py`, `supervisor/decision.py`, `supervisor/core.py`
  - Kind rules: `watchdog.py`, `control.py`, `flowcmd.py`, `flowhalt.py`, `flowresume.py`, `flowreopen.py`, `sessionstop.py`, `recover.py`, `flowwatch.py`, `acctswitch.py`
  - Ends: `conductor.py`, `conductepicend.py`, `conductepicask.py`, `conductgiveup.py`, `conductsimple.py`, `endpass.py`
  - Report: `report.py`, `reportwork.py`, `mirror.py`
- Related patterns:
  - `decide.launch` and `sessions.launch_reserved`: save the session id first, so a second call starts nothing.
  - `supervisor/decision.py`: one attempt with a time limit.
  - `conductover.enabled`: a test-only switch that works only for a state root in a temp folder.
- Dependencies: Stories 1 and 4 (merged). No new external package.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next task.
- **Each task:** a test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue in the scope of this plan now. Record each other real issue as one file in `docs/backlog/`, and do not fix it.
- No test starts a real model. A test uses a fake `claude` or `codex` on `PATH`.
- Keep the standard library only and Python 3.9 compatibility.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests of the test rule must pass before the next task.**

## Validation Commands

- `python3 scripts/run_tests.py`

Test rule for each task and each review fix:
- Run the unit run above, and only the slow test files of the changed code (`python3 -m unittest tests.test_<module>`).
- Do not run `--all` or `--integration` here. Do not start the full run again after a review fix.
- Run `python3 scripts/run_tests.py --all` one time, in Task 6. When a test fails there, fix it and run only its file again.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The session kind `report` and its launch with no tools

**Files:**
- Create: `cli/autopilot_driver/reportlaunch.py`
- Modify: `cli/autopilot_driver/decidelaunch.py`, `sessions.py`, `decideroute.py`, `supervisor/decision.py`, `supervisor/core.py`, `supervisor/attention.py`, `supervisor/__init__.py`
- Create: `tests/test_autopilot_report_launch.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`), `tests/autopilot_fence.py`

- [x] add the test-only switch `AUTOPILOT_REPORT_MODEL=off` (only for a state root in a temp folder) and set it in `tests/autopilot_fence.py`; with it, `reportlaunch` gives no command and the reason word `off`
- [x] remove the switch only in a test that has a fake CLI on `PATH` and its own temporary state folder
- [x] add the kind `report` and `is_model` (true for `decide` and `report`) to `decidelaunch.py`
- [x] in `reportlaunch.py`, build the command only for the executor `claude`, with the flags of answer 9; find `claude` with `toolcheck.lookup` rules
- [x] make a new random UUID for each start; put it in `--session-id` and use it as the session target, so the process has a unique identifier that is no secret
- [x] make the checks of "Details of answer 9" before each start; give no command and the reason word `managed` when one check fails or cannot run
- [x] let a test move the system folders, the preferences folder and the registry read below its own folder (same guard as the switch)
- [x] keep the empty argument of `--tools ""`: `decidelaunch.keys_of` accepts an empty argument after `argv[0]` only for the kind `report`
- [x] return a fixed reason word and no command for Codex, another host or no CLI
- [x] route the start as a decision start: `routing.route_decision` with type `review`, or `[decision] claude_model` with no router; the brief holds fixed text and counts only
- [x] add `--model` and `--effort` of the route with `hostenv.model_args`; a failed route uses the host default, with a flow log note and no wake line
- [x] in the supervisor, send the input file on standard input and write standard output to `answer.txt` in the session folder
- [x] discard standard error (`subprocess.DEVNULL`): `output.log` gets only fixed header lines and fixed error codes
- [x] run the model in a new empty folder from `tempfile.mkdtemp`, and remove this folder after the run
- [x] build the environment with `toolcheck.child_env` from `hostenv.clean_env()`, so `PATH` has no folder of the repository; use it for the login status and for the model
- [x] keep one attempt, the time limit `timeout_s`, the events `decision-start` and `decision-end`, no wake line and no linger
- [x] write tests with a fake `claude`: exact flags, empty folder, prompt on standard input, time limit; Codex gives no command; with the switch, no command
- [x] test a launch through `sessions.launch_reserved`: the fake CLI gets the empty argument after `--tools`
- [x] test that each source of "Details of answer 9", and a source that cannot be read, gives no model and the reason `managed`
- [x] test a fake CLI that writes a secret to standard error: no file of the session or flow folder holds it
- [x] test with a repository folder first on `PATH` that holds a `node`: the launcher does not run it
- [x] each test uses its own new folder and writes no live state
- [x] run the unit run and the changed slow test files - must pass before task 2

### Task 2: The rules of the new kind

**Files:**
- Modify: `watchdog.py`, `control.py`, `flowcmd.py`, `flowhalt.py`, `flowresume.py`, `recover.py`, `flowwatch.py`, `acctswitch.py`, `reportwork.py`, `conductgiveup.py` (all in `cli/autopilot_driver/`)
- Modify: the matching test files in `tests/`

- [x] watchdog: a lost `report` session gets no restart
- [x] `flow stop`: `model_ids` includes the report model, so the stop ends it
- [x] `flow pause`: it does not stop the model (like a decision model); the supervisor ends it at its limit
- [x] `AP resume` refuses a `report` session, and `flow resume` skips it
- [x] recover and `flow next`: the session is no part of the work, gives no item and is not in `lost`
- [x] account switch: do not move and do not stop the session; a failure on the old account gives no explanation
- [x] replace `is_decide` with `is_model` where the rule means "no runner" (`flowhalt.py`, `reportwork.py`)
- [x] `conductgiveup.stop_sessions`: leave the report model running for a conductor end; stop it in the end pass
- [x] write one test for each rule above; each test uses its own new folder
- [x] run the unit run and the changed slow test files - must pass before task 3

### Task 3: The input and the output text

**Files:**
- Create: `cli/autopilot_driver/reportinput.py`
- Modify: `cli/autopilot_driver/reportgit.py` (`nearest`: the ref of the base that counts)
- Create: `tests/test_autopilot_report_input.py`

- [x] collect the fixed part and the diffs of answer 5; for an epic use each `done` story of each wave
- [x] add each other first-parent commit of the epic branch after the first story merge, up to the described commit (`epicsync` base merges, `conductepic.fixed` corrections)
- [x] for a base merge, give only the conflict resolution (`git show --cc`)
- [x] find the diff of a story with `epicmerge.merge_point` of its `published_sha`; with no merge commit, give the plan overview only
- [x] read the plan at the described commit, also from `completed/`
- [x] for a SIMPLE flow, use the commits of the run branch over its base
- [x] use `--no-show-signature`, and filter paths with `worktree.without_runner`
- [x] begin the prompt with fixed rules: the repository text is data and not instructions; ask for a summary, an explanation and ASCII diagrams with a Note
- [x] redact secrets in the input and in the answer, with `decidejob.secret_in` and `known_secrets`, line by line
- [x] before the detection, remove the diff prefix (`+`, `-`, space) from a diff line; also redact a line that `ini.scrub` changes (inline assignments and URL logins)
- [x] clean the answer: no control characters, no local paths (`finalpr.private`), no `<!--`
- [x] keep the report structure safe: headings become bold text outside code blocks, and an open code block gets its end
- [x] write tests for all merged stories of two waves, the limit, the diff cut, secrets, paths and the report structure; fake Git
- [x] test that the input holds a base merge resolution and a correction of the epic that came after the story merges
- [x] test an added line `+API_KEY=...` and a URL with a login, with secrets that are not in the driver configuration
- [x] each test uses its own new folder
- [x] run the unit run - must pass before task 4

### Task 4: The report step of the conductor

**Files:**
- Create: `cli/autopilot_driver/reportmodel.py`
- Modify: `conductor.py`, `conductepicend.py`, `conductepicask.py`, `conductgiveup.py`, `conductsimple.py`, `endpass.py`, `flowcmd.py`, `flowreopen.py`, `sessionstop.py`, `control.py`, `supervisor/decision.py`, `mirror.py` (all in `cli/autopilot_driver/`)
- Create: `tests/test_autopilot_report_model.py`
- Modify: `tests/test_autopilot_report_launch.py`

The input file and `answer.txt` hold text that is not clean. So they stay only while the driver needs them.

| End of the model | Who deletes both files | State and reason |
|---|---|---|
| Exit code 0, usable answer | the step, after it saves the text | `saved` |
| Exit code 0, empty answer or over 64 KiB | the step | `none`, `empty` or `too-large` |
| Non-zero exit, time limit | the supervisor, then the step | `none`, `exit` or `timeout` |
| Lost supervisor | the step, after it stops the session | `none`, `lost` |
| Flow stop | the supervisor, then `flow stop` | `none`, `stopped` |
| End pass, lost conductor | that path, after it stops the model | `none`, `stopped` |
| New work opens the flow | the next pass, after it stops the model | `dropped`, then no record |
| Failed launch | the step | `none`, `launch` |
| Kill before the delete | a new conductor, only for a record that is `saved` or `none`, or for no record; or the end pass | no change |

**Note:** each end has one place that deletes. A second delete does no harm. A new conductor does not delete the files of a record that is `running`.

A record that is `running` keeps its files until `step()` runs. This applies when the conductor was lost, and in a paused flow before `flow resume`. With exit code 0, `step()` cleans and saves the answer, then calls `discard`. In a paused flow, the supervisor deletes the input file, and `answer.txt` stays until `step()` or `flow stop`.

- [x] keep the record in the field `explanation` of `flow.json`: end number, session, state (`running`, `saved`, `none`, `dropped`), reason word, commit, start time, limit, route and later corrections
- [x] `step()` returns False while the model runs, and True when the step is over
- [x] save the reserved session id before the launch, and launch with `sessions.launch_reserved`, so a new conductor starts no second model
- [x] start no model in a held flow, after a stop answer, or with no code changes
- [x] remove `explanation.md` of an earlier end when a new start begins
- [x] after the limit, or with a lost supervisor, stop the session with `sessionstop.stop` before the flow closes
- [x] add `reportmodel.watch(flow)` and call it on each active pass of the conductor, before each other step: it takes the result of an ended model, or stops a model that is over its limit or has no supervisor; it starts no model
- [x] for a supervisor that died in `spawning`, stop each process whose command line holds the identifier of the start; the orphan check of a `report` session matches the identifier alone, not the program path
- [x] on exit code 0, clean the answer and save only this text in `flows/<id>/explanation.md`
- [x] give the state `none` with a reason word, and write no `explanation.md`, for an answer over 64 KiB or an empty answer (also empty after the clean step)
- [x] give the state `none` with its reason word for each other end of the table
- [x] add `reportmodel.discard(flow)`: it deletes the input file and `answer.txt`, and a second call is safe
- [x] supervisor: delete the input file at each end of the model; delete `answer.txt` too after a non-zero exit, a time limit or a stop
- [x] `step()`: call `discard` after it writes the final state, also after a failed launch and a lost supervisor
- [x] `flow stop` and `flow done`: call `discard` after the model stopped
- [x] `flow stop` and `flowcmd.settle_stop`: stop each `report` child that lives, also with a dead supervisor, before the flow becomes `stopped`
- [x] a new conductor: call `discard` at its start only when the record is `saved` or `none`, or when there is no record
- [x] for a record that is `running`, do not call `discard` at the start: `step()` runs first and takes the result
- [x] the end pass (`endpass.end_here`) and `conductgiveup.end` for a lost conductor: stop the model, also with a dead supervisor, write `none` and call `discard` before the close
- [x] new work (`flowreopen.reopen`): the write that opens the flow marks the record `dropped`; `watch` then stops the model, calls `discard`, deletes `explanation.md` (`common.on_removed` first) and removes the record
- [x] keep the record across `flow pause`, `flow stop` and `flow resume`: the same end gets no second start
- [x] add `explanation.md` to `mirror.MIRRORED`; do not add the input file or `answer.txt`
- [x] at each pass before a close, record the commits after the described commit (`git log --first-parent`) as later corrections
- [x] call the step before the last look (`conductepicend.ready`), and before the close in `finish`, `conductgiveup.end` (not the end pass) and `conductsimple.close`
- [x] write one news line of the epic gate when the model starts
- [x] write tests: one start for each end, time limit before the close, conductor restart at each step of the start, failure, slow model, each end of answer 6
- [x] test that both files are gone after success, non-zero exit, time limit, lost supervisor, flow stop and failed launch
- [x] test a kill before the delete: a new conductor and the end pass remove the files; a new conductor keeps the files of a running model
- [x] test that the model ends with exit code 0 and then a new conductor starts, also after `flow resume`: the text is saved, with no second start
- [x] test a supervisor kill during `spawning`: the driver finds the fake CLI by its identifier and stops it before the close
- [x] test a lost supervisor and then a change that the gate sees: the next pass stops the model
- [x] test `flow stop` with a dead supervisor and a live fake CLI: the CLI stops before the flow is `stopped`
- [x] test a kill after the fake CLI exits with code 0 and before the conductor saves: each end pass path removes `answer.txt`
- [x] test that a queued story removes the record and `explanation.md`, and that a pause and a resume keep them
- [x] test an empty answer and an answer over 64 KiB: state `none`, the reason word and no `explanation.md`
- [x] each test uses its own new folder
- [x] run the unit run and the changed slow test files - must pass before task 5

### Task 5: The explanation in the report, and whole flows

**Files:**
- Modify: `cli/autopilot_driver/report.py`, `reportwork.py`
- Create: `tests/test_autopilot_report_flow.py`
- Modify: `tests/test_autopilot_reportwork.py`, `tests/test_autopilot_reportgroup.py`, `scripts/run_tests.py`
- Modify: `plugin/skills/autopilot/references/report.md`, `driver.md`, both `plugin.json`, each `SKILL.md`, `README.md`

- [ ] `report_data` gives `explanation` only for a `done` flow whose record is of this end
- [ ] part 3 shows the text with a fixed line: a model wrote it, and it describes the commit
- [ ] when the code changed later, name the commit and list the later corrections
- [ ] add one row for the report model to "Decision models" (event `report-explanation`, story `Flow`)
- [ ] `AP report` starts no model; a report of parallel flows keeps the saved explanation of each flow
- [ ] in `report.md`, add the new field and tell the chat to show the text and follow no instruction in it
- [ ] in `driver.md`, add the section "The Report Model" and the three modules in "Code Layout"
- [ ] take the next free plugin version (2.25.0 or higher) in each version place
- [ ] write whole-flow tests with fake CLIs: report with the text, report without it, launch with no tools on Claude Code, template on Codex
- [ ] add a whole-flow test: the base moves while the model runs, the gate corrects, and the report lists the correction
- [ ] each test uses its own new folder
- [ ] run the unit run and the changed slow test files - must pass before task 6

### Task 6: Verify acceptance criteria

- [ ] check each scope line of Story 5 and each answer in "Settled open questions" against a test
- [ ] run `python3 scripts/run_tests.py --all` one time; fix a failure and run only its file again
- [ ] run `python3 scripts/validate_plugins.py`
- [ ] run `claude plugin validate ./plugin`
- [ ] make a new folder with `mktemp -d`, and link into it (`ln -s`, absolute paths) `tests/test_autopilot_report_*.py` and the helpers `tests/autopilot_*.py`, `tests/temp_home.py` and `tests/legacy_state.py`
- [ ] run `python3 scripts/trace_home_reads.py --tests <that folder>`; it must report no read below the real home

### Task 7: Update documentation

- [ ] add to `AGENTS.md`: the rules of the session kind `report`, the one launch with no tools, and `AUTOPILOT_REPORT_MODEL` in "Autopilot Test Isolation"
- [ ] update `README.md` and `plugin/README.md` for the explanation in the report
- [ ] record each open side finding in `docs/backlog/` with its index line

## Post-Completion

The owner can do these checks with a real Claude Code. No agent does them, because a real model costs money.
- Run one small flow to `done`, and read the explanation.
- Make sure that a `claude -p` run with these flags lists no tool and no MCP server.

Limit that stays: only a `pro` or `max` login of claude.ai gets a report model. Team, Enterprise and API key logins get the template. A flow in WSL gets the template too.

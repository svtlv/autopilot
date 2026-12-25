# Report each problem and prove the recovery with whole flows

## Overview

This is Story 9 of the epic `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

- Correct two faults of story 8 first (change c9).
- Show each problem and each owner action in the final report, in the chat and in the terminal.
- Prove the recovery with five whole flows.
- Prepare CLI 1.2.0 and plugin 2.14.0.
- Set the `[limits]` defaults from the evidence of this flow (changes c2 and c8), as the last work.

Open questions of the epic:

| # | Question | Answer |
|---|---|---|
| 10 | Where do the problems stand in the report? | The owner actions stand directly under the result line. The problems are a table after "Decided without you". |
| 11 | Does the new plugin need CLI 1.2.0 as its minimum? | No. `cli-versions.json` stays `>=1.1.0,<2.0.0`. A report with no problem list says that the CLI is older. |

```
AP report ──► Result ──► Owner actions ──► 1. Decided without you ──► 2. Problems
                                                                          │
           4. Open items ◄── 3. Goal and what was done ◄──────────────────┘
                              (stories, draft state, conflicts, CI retries, checks)
```
**Note:** this is the new order of the final report. The terminal and the chat use the same order.

## Context

- Files involved:
  - `cli/autopilot_driver/`: `finalpr.py`, `conductanswer.py`, `conductgiveup.py`, `endpass.py`, `ciwait.py`, `cicommit.py`, `cihost.py`, `conductrec.py`, `conductasks.py`, `report.py`, `termreport.py`, `retry.py`, `retrykeys.py`, `templates.py`
  - `plugin/skills/autopilot/references/`: `driver.md`, `report.md`, `orchestrator.md`, `limits.md`
  - `tests/`, `scripts/run_tests.py`, `docs/releases/`, `docs/backlog/`, `README.md`, the version files
- Related patterns:
  - `retry.problems(flow)` already joins the notes of one id, and the newest number wins.
  - `report.check_rows` reads the CI record of each commit.
  - `tests/test_autopilot_conductor_end_git.py` (`EndGitCase`) runs whole flows with real Git, fake programs and a fake `gh`.
- Limits of the code:
  - A driver module has at most 600 lines. `retry.py` (586) and `conductor.py` (561) are near this limit.
  - A new module goes into "Code Layout" of `driver.md`. A new state key goes into `tests/test_autopilot_upgrade.py`.
- Dependencies: none. Story 8 is merged.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next task.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before the next task starts.**
- After each task, run only the test files of the changed modules. Run the unit run one time, in the verify task.
- Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test uses a fake host and a fake runner. It starts no real CI job and opens no real pull request.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Keep private local data out of the final pull request (c9, fault 1)

**Files:**
- Modify: `cli/autopilot_driver/finalpr.py`, `cli/autopilot_driver/retry.py`, `cli/autopilot_driver/epicdirty.py`, `cli/autopilot_driver/conductgiveup.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_flow_end.py`, `tests/test_autopilot_retry.py`, `tests/test_autopilot_upgrade.py`

- [x] Save the number of dirty files in its own field of the worktree problem. `epicdirty.report` also puts the backlog and design items of `left_out()` into `names`, so do not count `names`.
- [x] For a problem of the class `worktree`, write only fixed words and this number of files into the request text.
- [x] Use this action: "commit or remove the files in the epic worktree (the report of the flow lists them)".
- [x] Add one function in `finalpr.py` that replaces each absolute local path with `<local path>`. Cover the state folder, the home folder, the repository, each worktree and Windows paths. Keep URLs and relative paths. Do not put it in `retry.py` (586 of 600 lines).
- [x] Apply this function to `what`, `names` and `action` of each other class.
- [x] Keep the full values in the local problem record and in the local report.
- [x] Give each action one limit of 600 characters. Today `clean` can cut a command that follows a long worktree path.
- [x] Use this limit in each place: `retry.problem`, `retry.act`, the comparison in `conductgiveup.write_problem` and the action in the request text (`finalpr.code` cuts at 200 today). With two limits, each end pass solves the problem and writes it again.
- [x] Write tests: the body of the final request holds no worktree path, no home folder and no name of a dirty file. The number counts the files only. A long action keeps its command in the record and in the request. A second end pass writes no new note.
- [x] Update `driver.md`.
- [x] Run `test_autopilot_flow_end`, `test_autopilot_retry`, `test_autopilot_upgrade` and `test_autopilot_layout`.

### Task 2: Obey a stop answer after the watchdog gave up the conductor (c9, fault 2)

**Files:**
- Modify: `cli/autopilot_driver/conductrec.py`, `cli/autopilot_driver/conductanswer.py`, `cli/autopilot_driver/conductgiveup.py`, `cli/autopilot_driver/endpass.py`, `cli/autopilot_driver/conductentry.py`, `cli/autopilot_driver/conductwatch.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_end_pass.py`

- [x] Move `STOPS`, `by_of`, `summary_of`, `is_stop` and `user_stops` from `conductanswer.py` to `conductrec.py`. `conductanswer.py` imports them from there. `endpass` cannot import `conductanswer`, because `conductanswer → watch → watchdog → conductwatch → endpass` makes a cycle.
- [x] Add one helper in `endpass.py` that scans `flows.flow_questions` for a user stop with no `session` field, as `decidelost.stop_answer` does. `conductor.json` does not name the questions of the decisions.
- [x] Call it in `endpass.begin`, in `endpass.end_here`, and in `conductgiveup.end` before the writes on the host and before the close.
- [x] In `endpass`, when it finds one: set the conductor record to `stopped` with `conductrec.update`, then run `AP flow stop --by autopilot` as a subprocess (like `stop_session`). Do not import `flowcmd`: `flowcmd` imports `endpass`, and `end_here` has no `Conductor`.
- [x] Give `begin` three results: `True` (do the end), `False` (the flow is not due, and the conductor goes on) and a new value `STOPPED`. On `STOPPED`, `conductentry.conduct` runs no `Conductor` and returns the answer `idle` with the reason.
- [x] Give `end_here` the result `(STOPPED, why)` for a stop. `last_end` and `go_on` pass it on, and `conductwatch` treats it like `ENDED`.
- [x] In `conductgiveup.end`, call `conductor.stop` and return its result.
- [x] Write nothing on the host in each stop path.
- [x] Count only an answer of the user. A timer answer or a recommended answer does not count.
- [x] Write test (a): a refused conductor, the user answers "Stop the flow", then the end pass. The state is `stopped`, and no request is made.
- [x] Write test (b): the same with no try of the end pass left (`end_here`).
- [x] Write test (c): the timer answers. The flow still ends `done` with the draft request.
- [x] Update `driver.md`.
- [x] Run `test_autopilot_end_pass`, `test_autopilot_layout` and the tests of each changed module.

### Task 3: Record the facts that the report needs

**Files:**
- Modify: `cli/autopilot_driver/ciwait.py`, `cli/autopilot_driver/cicommit.py`, `cli/autopilot_driver/cihost.py`, `cli/autopilot_driver/conductrec.py`, `cli/autopilot_driver/conductasks.py`
- Modify: `tests/test_autopilot_ciwait.py`, `tests/test_autopilot_cihost.py`, `tests/test_autopilot_cicommit.py`, `tests/autopilot_fakegh.py`, `tests/test_autopilot_upgrade.py`

- [x] Add the lists `passed` and `failures` (the failed checks) to `ciwait.Outcome` and to the CI record. Each entry is `{name, required}`, as in the other lists. Keep the count `failed`.
- [x] Save the cleaned job name and the job result (`passed` or `failed`) in the runner record of a job (`cicommit.JOB`). Today the record sets only `done`.
- [x] Keep the name, the result and the earlier tries of each job through `Try again`. `cicommit.new_record` replaces each job with `JOB` today. Copy the tries into the job record before a reset removes them.
- [x] Read from the host if an approval is missing. GitHub: `reviewDecision`. GitLab: `detailed_merge_status`. Save one flag `review` in the CI record.
- [x] Keep the approval read small: `cihost.py` has 589 of 600 lines.
- [x] Give the fake host in `tests/autopilot_fakegh.py` the new fields.
- [x] Keep the rule of story 8: a missing approval is no problem and makes no draft.
- [x] Put the names of the failed checks into the problem of a commit with no proof.
- [x] Read an old record with no new field as empty.
- [x] Write tests for both hosts: passed names, failed names, the job name, result and earlier tries after `Try again`, a missing approval, and an old record.
- [x] Run the test files of the changed modules and `test_autopilot_layout`.

### Task 4: Give `AP report` the problems and the new lists

**Files:**
- Create: `cli/autopilot_driver/reportfacts.py`
- Modify: `cli/autopilot_driver/report.py`, `cli/autopilot_driver/termreport.py`, `plugin/skills/autopilot/references/driver.md` (Code Layout)
- Modify: `tests/test_autopilot_report.py`, `tests/test_autopilot_termwatch.py`

- [x] Add `problems`: one row for each problem id with its newest state. Give what happened, the tries with their times and number, the skipped work, the action and `solved_by`.
- [x] Add `owner_actions`: one line for each open action with its command or link, with no duplicate. Add a line for a missing approval.
- [x] Add `result` and `pull_request`: the URL, the draft state, and the reason (open problems, a run or user draft, a host with no drafts, a person marked it ready).
- [x] Take the draft state from `final` of `flow.json` and also from the publish record (`publish` of a SIMPLE flow, `published_waiting` of `epic`). `final` does not show each draft: `finalpr.clear` removes it and keeps a user or run draft, and `finalpr.apply` returns early with no problem.
- [x] Add `conflicts`: each story or epic that had a conflict, and if it is resolved. Read them from `progress.conflict` of each story record in `conductor.json`, also of the epic. `epicmerge.finish_merge` removes `conflicts`, `conflict_sha` and `saved_conflict` of the step at the merge.
- [x] Mark a story conflict as resolved when its step is `done`. Mark the epic conflict as resolved when `epic/<slug>` holds the base commit of `progress.conflict`.
- [x] Add `ci_retries`: each job with more than one try, with its story, commit, name, tries and result.
- [x] Extend `checks` with the states `passed` and `failed`. The states `unavailable` and `unfinished` are the runs that the driver stopped waiting for.
- [x] In `check_rows`, read the state `failed` from the new list `failures`. `entry['failed']` is a count, and a loop over it raises `TypeError`.
- [x] Add the two states to `termreport.CHECKS`, or `check_line` raises `KeyError`. Change the section title "Checks that did not pass" to "Checks".
- [x] Update `tests/test_autopilot_termwatch.py`: the new title, and only the state `passed` says "passed".
- [x] Add `required_left`: the required checks and approvals that are still missing on a request with no merge.
- [x] For a SIMPLE flow, say that the driver did not read the checks.
- [x] Keep each timer choice in `without_user` and out of `problems`. Cover the answers of `answer_wait` too.
- [x] Write tests: two notes of one id give one row, a solved problem shows as solved, a skipped check is never `passed`, and each new field has a case.
- [x] Run `test_autopilot_report`, `test_autopilot_termwatch` and `test_autopilot_layout`.

### Task 5: Show the new content in the terminal and in the chat

**Files:**
- Modify: `cli/autopilot_driver/termreport.py`
- Modify: `plugin/skills/autopilot/references/report.md`, `plugin/skills/autopilot/references/orchestrator.md`
- Modify: `tests/test_autopilot_report.py`, `tests/test_autopilot_layout.py`, `tests/test_autopilot_termwatch.py`

- [x] Terminal: print the result line, then the owner actions, then "Decided without you", then a problem table, then the work.
- [x] Terminal: add the draft state with its reason, the resolved conflicts, the CI retries, the checks and the required items. Pass each repository text through `plain`.
- [x] `report.md`: add **Owner actions** under **Result**, add "## 2. Problems", and change the next section numbers.
- [x] `report.md`: describe the new fields. Say that a report with no `problems` field comes from an older CLI.
- [x] `orchestrator.md`: update the update lines and "End the Flow". Use `problems` and `owner_actions`.
- [x] Update `FINAL_REPORT` and the other report tables of the layout test.
- [x] Write tests: the order of the sections, one line for each action, the draft reason, and safe terminal text.
- [x] Update the exact report texts `SIMPLE_TEXT` and `EPIC_TEXT` in `tests/test_autopilot_termwatch.py`.
- [x] Run `test_autopilot_report`, `test_autopilot_termwatch`, `test_autopilot_layout` and `test_plugin_contract`.

### Task 6: Prove the recovery with five whole flows

**Files:**
- Create: `tests/test_autopilot_recovery_flows.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`, with the reason), `tests/autopilot_fakegh.py`

- [x] Use the harness of `EndGitCase`: a real `design start`, real supervisors and a fake `gh`.
- [x] Extend the fake `gh` for flows 2 and 3: `CHECKED_GH` has no CI job URL, job list, cancel or rerun. `FakeCI` of `tests/autopilot_fakegh.py` has them, but only for one request and one fixed commit.
- [x] Add to `tests/autopilot_fakegh.py` a fake program with the answers of `FakeCI` for each request and its head commit. Keep the job states in a JSON file in the temporary folder of the test. The program answers the job URLs, the job list, `cancel` and `rerun`.
- [x] Set short runner limits with `autopilot_fence.limits`: `runner_retries` 2, `runner_retry_delay` 0s, `runner_wait` 0s and a short `ci_wait`. Make sure that the child processes get this `AUTOPILOT_CONFIG`. (The config takes `runner_wait` 1m at least: flow 2 patches this limit to 0 in the test.)
- [x] Flow 1, a conflict: the driver resolves it, opens the final request and lists the conflict.
- [x] Flow 2, two runner retries: the report shows the three tries, and the flow reaches its final request.
- [x] Flow 3, a canceled run: the driver stops the wait, records the problem with its action, and other work goes on.
- [x] Flow 4, a requeue after the end of the conductor: the conductor starts again, and the flow ends `complete`.
- [x] Flow 5, a stop answer of the owner: the state is `stopped`, and no request opens.
- [x] In each flow, check the report: each problem has its tries and its owner action.
- [x] Correct each driver fault that these tests find, inside the scope of the epic.
- [x] Run `test_autopilot_recovery_flows`.

### Task 7: Prepare CLI 1.2.0 and plugin 2.14.0

**Files:**
- Modify: `cli/autopilot_driver/data/VERSION`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `README.md`, `tests/test_release_versions.py`
- Create: `docs/releases/v1.2.0.md`
- Delete: `docs/backlog/20261211-autopilot-requeue-after-the-conductor-ended.md`

- [x] Set CLI 1.2.0 and plugin 2.14.0 in each place that `AGENTS.md` names. Push no tag.
- [x] Write the release notes for a user: the retry rule and `[limits]`, the end of a flow, the draft request and the new report.
- [x] Remove the backlog item of the epic and its index line. Correct each link and text that names it.
- [x] c3: check `router_log_path` in `cli/autopilot_driver/ini.py`. With the default folder there, correct `report.md` to "no agrouter, or no log file". Without it, do not copy the fix: record the open point as one backlog item. (This branch has no default folder: one backlog item.)
- [x] c8, point 5: check the case of a Codex reset later than `usage_wait`. When the flow does not go on with a Claude review by itself, record one backlog item. (It goes on only with `rule: skip-review`: one backlog item.)
- [x] Update the version tests.
- [x] Run `test_release_versions`, `test_agents_md`, the backlog tests and `python3 scripts/validate_plugins.py`.

### Task 8: Set the `[limits]` defaults from the evidence of this flow (c2, c8)

**Files:**
- Modify: `cli/autopilot_driver/retrykeys.py`, `cli/autopilot_driver/templates.py` (only when its comments name a value)
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/skills/autopilot/references/limits.md`, `plugin/README.md`, `docs/releases/v1.2.0.md`
- Modify: `.autopilot/config` (only when a value is good for this repository only)
- Modify: `tests/test_autopilot_retry.py` and each test that holds a changed default

- [x] Read `~/.local/state/autopilot/flows/flow-20261223-101804-4b42` and its session folders. Use this explicit path. Change nothing there.
- [x] Read the CI runs of the story pull requests with read-only `gh` commands.
- [x] For each step, find the number of tries, the longest successful try, the longest wait and the tries that a short limit ended.
- [x] Use the values of c8 when a record cannot be read.
- [x] Set the shipped `runner` `retry_delay` to 30m, when the records agree with c8. A shipped step value then wins over a common `retry_delay` of the user.
- [x] Set the shipped `decision` `wait` to 60m, when the records agree. Keep `decision_retries` 1, because each start costs money.
- [x] Keep `ci_wait` 4h, `agent_wait` 4h, `usage_wait` 24h and each value with no evidence.
- [x] Write the table (key, old value, measured value, new value, reason) into the section `## Limit measurement` of this plan file.
- [x] Put the changed defaults into the release notes. Keep the config template and `driver.md` in step.
- [x] Give the changed `[limits]` defaults in the 2.14.0 news of `plugin/README.md`.
- [x] Write a test: the shipped `ci_wait` holds all runner tries and delays, plus 35 minutes of test time.
- [x] Keep fixed fake values in the tests. No test reads the live state folder.
- [x] Run `test_autopilot_retry`, `test_autopilot_layout` and the tests that use the changed values.

### Task 9: Verify acceptance criteria

- [x] Confirm that the five recovery tests pass.
- [x] Confirm that each flow except the stopped one reaches its final request or reports a problem for the owner.
- [x] Confirm that each report shows each problem with its tries and its owner action.
- [x] Run `python3 scripts/run_tests.py` (the unit run). (2423 tests under a high load: 3 files failed. One failure was a fault of this story, the guard list of `test_autopilot_launcher.py`, now fixed. The other 2 passed in a new run.)
- [x] Run `python3 scripts/validate_plugins.py` and `claude plugin validate ./plugin`.
- [x] Keep the tests at about 90% coverage of the autopilot code: each new branch has a test. (Each new driver line runs. The unit run and 8 slow files run 86.4% of the driver lines; CI runs the other slow files.)

### Task 10: Update documentation

- [x] Update `README.md` when the report change affects its text.
- [x] Update `AGENTS.md` with the new rules: no local path in the request text, and a stop answer wins over a lost conductor.
- [x] Move this plan to `docs/plans/completed/`.

## Limit measurement

The source is the records of `flow-20261223-101804-4b42` (77 sessions, 52 decisions) and the CI
runs of its story pull requests. The flow ran with the CLI 1.1.0, so its limit of one decision
start was 20 min. "Old value" is the value of this branch before this task. Most times are upper
values, because three stories ran in parallel on 4 cores.

| Key | Old value | Measured value | New value | Reason |
|---|---|---|---|---|
| `decision_wait` | 40m | 6 of 57 starts ended at the limit of 20 min. Longest good start: 18 min. A large conflict needed 38 min in 2 starts | 60m | 40 min leaves almost no margin for one start that does all the work |
| `decision_retries` | 1 | 5 decisions needed a second start. 1 used both, because its base moved | 1 | Each start costs money |
| `decision_retry_delay` | 5m | No record: the CLI of the flow had no delay | 5m | No evidence |
| `runner_retry_delay` | 5m (common) | 11 macOS tries got no runner. 3 tries in 51 min all failed. A try after a wait of 30 min got a runner | 30m | A short delay is not enough |
| `runner_retries` | 2 (common) | The third try got a runner on one commit | 2 | It fits with the longer delay |
| `runner_wait` | 30m (common) | Longest good wait for a runner: 10 min. GitHub ends a job with no runner after 15 min | 30m | It has a margin |
| `ci_wait` | 4h | Ubuntu 5 to 8 min, macOS 11 to 19 min, Windows 15 to 33 min | 4h | 3 tries, 2 delays and 35 min of tests take 185 min |
| `no_checks_wait` | 5m | No record of a late first check | 5m | No evidence |
| `fix_retries`, `fix_retry_delay` | 2, 0s | At most 2 attempts in one cycle | 2, 0s | No reason to change |
| `plan_retries`, `design_retries`, `run_retries` | 2, 2, 5 | No restart in 20 plan and run sessions | 2, 2, 5 | No evidence |
| `agent_wait` | 4h | Longest task: 110 min. Longest silent time in a run log: 33 min | 4h | It has a margin |
| `agent_exit_wait` | 10m | No record | 10m | No evidence |
| `usage_wait` | 24h | Longest wait that ended: 111 min. One weekly limit of 54 h | 24h | The owner wants a Claude review, not a longer wait |
| `answer_wait` | 24h | Longest time to a reply: 47 min | 24h | It has a margin |
| `story_decision_starts` | 40 | At most 8 starts for one story | 40 | It has a margin |
| `conductor_retries`, `conductor_retry_delay` | 5, 5m | No restart of the conductor | 5, 5m | No evidence |
| `login_wait`, `network_wait` | 24h | No lost login and no lost network | 24h | No evidence |
| `host_*`, `publish_*`, `worktree_*`, `record_*` | shipped or common | No record of such a failure | no change | No evidence |

No value is good only for this repository, so `.autopilot/config` does not change.
`limits.md` names no changed value, so it does not change.

## Post-Completion

- Copy the table of `## Limit measurement` into the pull request of this story (c2, point 5). The driver gives a story request a fixed text.
- CI runs `--all` on three systems on the pull request.
- The owner pushes the tag `v1.2.0` with the steps of "Release Steps of the Owner" in `AGENTS.md`.

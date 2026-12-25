# Build one retry rule with its limits in the config

## Overview

This plan is Story 1 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`. It adds one module, `cli/autopilot_driver/retry.py`. The module reads `[limits]`, counts tries, keeps times in the flow folder and writes problem records. The limits that are constants today come from this module.

```
step key in config -> shipped step value -> common key in config -> common default
```
**Note:** this is the search order for one value. The first value that exists wins.

## Context

- New: `cli/autopilot_driver/retry.py`, `tests/test_autopilot_retry.py`
- Config: `timing.autopilot_config_paths`, `ini.read_config`, `ini.ini_active`, `templates.py`, `doctor.py`
- Decisions: `decidejob.py`, `decidebudget.py`, `decide.py`, `decidecli.py`, `supervisor/decision.py`, `conductfail.py`, `conductor.py`
- Fix, CI, conductor: `conductfix.py`, `ciwait.py`, `conductci.py`, `epicready.py`, `conductepic.py`, `decidecheck.py`, `conductrec.py`, `conductwatch.py`
- Sessions: `cli.py`, `plancmd.py`, `runcmd.py`, `designsession.py`, `conductor.py`, `control.py`, `sessions.py`, `supervisor/core.py`
- Records and report: `mirror.py`, `report.py`, `termreport.py`
- Dependencies: none (standard library only, Python 3.9)

## Decisions of this plan

Open questions of the epic:

| # | Question | Answer |
|---|---|---|
| 1 | Do the values fit the evidence? | Yes. Four conflict jobs reached 20 minutes, so `decision_wait` is 40m. A job in `tests.yml` can take 75 minutes, so `ci_wait` is 4h. |
| 2 | Decision starts of one story? | 40. The normal starts are 30 with 3 fix attempts. |
| 3 | Ranges? | Retries 0 to 50. Delays 0 to 24h. Waits 1m to 168h. `story_decision_starts` 1 to 200. |

Other decisions:

- A shipped step value wins over a common key of the user (owner answer).
- First merge the user file and the repository file key by key. The repository file wins. Then apply the search order.
- `fix_retry_delay` ships as 0, because the epic says "no delay".
- `retries` counts the new tries after the first try. So a limit of N retries permits N + 1 tries.
- The counters that exist stay where they are (`conductor.json`, session state). They only get their maximum from `retry`.
- The decision retries go through the rule: `retry` keeps the tries and the next try time. The decision record keeps its starts for the history and the story budget.
- In this story, only the `decision` step writes problem records. No later story owns that step. Stories 3, 4, 7 and 8 own the success path of the other steps, so they add those records.
- A retry of a decision start waits `decision_retry_delay` (common default 5m).
- `watchdog.MAX_RESTARTS` (restarts of a lost session chain) stays a constant. The scope does not name it.

Behavior that changes with the new defaults:

| Limit | Today | New |
|---|---|---|
| Time of one decision start | 20m | 40m |
| Delay before a decision retry | 0 | 5m |
| Decision starts of one story | 30 | 40 |
| Fix attempts of one cycle | 2 | 3 |
| CI lookup errors in a row | 10 | 31 (30 retries) |
| Watchdog starts of a conductor | 3 | 5 |

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before the next task.
- A test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test imports `tests/autopilot_fence.py`. It uses a fake host and a fake runner. It starts no real CI job and opens no real pull request.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, and do not fix it.
- After each task, run only the test files of the changed modules.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all these tests must pass before the next task.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Read the limits

**Files:**
- Create: `cli/autopilot_driver/retry.py`, `tests/test_autopilot_retry.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout diagram and table), `plugin/README.md` (Code Layout table)

- [x] Define the steps of the epic table, the three common keys, `story_decision_starts`, the defaults, the shipped step values and the ranges.
- [x] Add a function that returns the value and the source (`default`, `user file`, `repository file`, `shipped`) of one step and one field.
- [x] Check the complete value with a full match before `timing.parse_duration`: that function accepts `-5m` and `5mwrong`. `never`, a bad value and a value outside the range give the default.
- [x] Return a list of bad and unknown keys: the key, the file and a fixed reason. Never keep the raw value. Cut an unknown key to one short line and remove secrets (`ini.redact`). Never raise for a config that the driver cannot read.
- [x] Add `repo_of(flow, meta)`: the `repo` of `flow.json`. With no flow, use `source_repo`, else the main checkout of the session. Never use the current folder.
- [x] With a flow, write one note to the flow log for each key, file and reason. Read the notes of `decisions.jsonl` under a file lock first, so a later check or a restart writes no second note. The note holds no raw value.
- [x] Put the module above `timing` in the Code Layout of `driver.md`. Add `retry` to the Code Layout table of `plugin/README.md` in this task: `test_autopilot_layout` needs it.
- [x] Test: a common key changes each step with no value of its own; a step key wins; a shipped value wins over a common key; the repository file wins; a missing, bad or unknown key gives the default with one note; `-5m` and `5mwrong` give the default; two checks in two processes give one note with no raw value; a story worktree file has no effect.
- [x] Run `python3 -m unittest tests.test_autopilot_retry tests.test_autopilot_layout`.

### Task 2: Count the tries and write the problem record

**Files:**
- Modify: `cli/autopilot_driver/retry.py`, `cli/autopilot_driver/mirror.py`, `cli/autopilot_driver/conductor.py`, `tests/test_autopilot_retry.py`

- [x] Keep `flows/<flow>/retry.json`: for each step, subject and cause, the start time, the try times and the next try time. Write it with `common.write_json` under a file lock.
- [x] Use a stable cause ID in the key: a commit, a session id, a decision id or a question id. Never use a time or a pid. So two decisions of one story have two counts.
- [x] Give each try an id, so a second call after a kill counts nothing twice.
- [x] Add `retry.json` to `mirror.MIRRORED`. Call `common.on_missing` before a read.
- [x] `common.on_missing` restores nothing while `flow.json` exists. Add a function to `mirror` that restores one lost mirrored file, under the restore lock. Call it before a read when `retry.json` is missing.
- [x] Add the operations: start a try, record a failed try (again with a time, or spent), a `fatal` failure with no more tries, check the end of `wait`, record a success.
- [x] Apply a new count or time at the next check. Keep the used count and the start time.
- [x] Add the problem record of the epic: a note in `decisions.jsonl` with the key `problem`, the id `<class>:<subject>:<cause>`, the number, the fields and the state `open` or `solved`.
- [x] Write no note when the newest note of the id has the same state and tries. Cut each name to one line and remove secrets.
- [x] Save the problem in this order: write `retry.json` with the note fields and a pending mark, append the note, then remove the mark.
- [x] Add `retry.flush(flow)`: it completes each pending note, with no second copy. Each `retry` operation and each conductor pass calls it.
- [x] Test: a second process reads the same count and times; two causes of one story count apart; the last try writes one problem record, also after a repeat; a kill before and after the log write gives one record after `flush`; `solved` gets the next number; a lost `retry.json` comes back from the mirror while `flow.json` exists.
- [x] Run `python3 -m unittest tests.test_autopilot_retry` and the mirror test files.

### Task 3: Move the decision limits to the rule

**Files:**
- Modify: `decidejob.py`, `decidebudget.py`, `decide.py`, `decidecli.py`, `supervisor/decision.py`, `conductfail.py`, `conductfix.py`
- Modify: the decision test files in `tests/`, `tests/test_autopilot_conductor_prompt.py`
- Also modify these tests, which name the old constants: `tests/test_release_notes.py`, `tests/test_autopilot_conductor_fix.py`, `tests/test_autopilot_conductor_end_git.py`, `tests/test_autopilot_epic_scenario.py`

- [x] First change `tests/test_autopilot_conductor_prompt.py`: it reads `decidejob.MAX_STORY_STARTS` at import (`NoStartCase.MAX`). Use the default of `retry` there.
- [x] Replace `MAX_STARTS`, `MAX_STORY_STARTS` and `START_TIMEOUT_S` with `decision_retries`, `story_decision_starts` and `decision_wait`.
- [x] Give each start its own `timeout_s`. Keep `--timeout` as a flag of the record that wins.
- [x] Read an old start with no `timeout_s`: use the value of the record, else the default.
- [x] In `decide.new_start`, record the try in `retry` (step `decision`, cause: the decision id, try id: the session id). With no retry record for an open decision, take the used tries from `counted_starts`.
- [x] In `decide.after_end`, record the failed try in `retry` and let it decide: a new try or no try left.
- [x] Wait `decision_retry_delay` before a retry. Keep the next time in `retry.json`, so a restart keeps it. Until that time, `after_end` leaves the decision open and changes no result file.
- [x] Keep the retry of a `legacy-job` repair with no delay.
- [x] In `conductfail`, keep a minimum of one `Try the decision again`.
- [x] Write the `decision` problem when a decision has no start left.
- [x] Also write it for an immediate failure that ends a decision before it uses all its tries: each `NO_RETRY` reason, such as `no-cli` and `no-folder`. Use the `fatal` operation. Write none for `session-stopped` and `quiet`: they come from a stop.
- [x] Write `solved` with the id of the open problem when a later decision of the same event and subject succeeds.
- [x] In the decision tests, set `decision_retry_delay = 0s` in the test config.
- [x] Test: the configured starts and time; a new time applies at the next start only; an old record; one problem record; a `no-cli` and a `no-folder` record.
- [x] Test actual decision retries across conductor restarts: stop the conductor after a failed start and start it again. It keeps the count and the next time, and it makes one new start.
- [x] Run the changed decision test files and `tests.test_autopilot_conductor_fail`.

### Task 4: Move the fix, CI and conductor limits

**Files:**
- Modify: `conductfix.py`, `ciwait.py`, `conductci.py`, `epicready.py`, `conductepic.py`, `decidecheck.py`, `conductrec.py`, `conductwatch.py`
- Modify: the matching test files in `tests/`

- [x] Use `1 + fix_retries` for the attempts of one fix cycle, also in the event texts.
- [x] Give `ciwait.advance` and `ciwait.poll_due` the limits as parameters (`ciwait` stays below `retry`).
- [x] Use `host_retries` for the errors in a row and `host_retry_delay` between two reads after an error.
- [x] `epicready.read` gets the epic worktree and no flow ID. Give it the limits as a parameter. In `conductepic.checks`, read them for the flow and pass them.
- [x] Use `no_checks_wait` for the first check. Keep `AUTOPILOT_CI_NONE_S` and `AUTOPILOT_CI_POLL_S` as test overrides that win.
- [x] Use `conductor_retries` in `conductrec.count_restart` and in its texts.
- [x] Keep `decidejob.CHECK_WAIT_S`: Story 3 replaces it with `ci_wait`.
- [x] Test: each configured limit, the defaults and a restart that keeps the used tries.
- [x] Run the CI wait, epic ready, fix cycle and watchdog test files.

### Task 5: Move the session restarts

**Files:**
- Modify: `cli.py`, `plancmd.py`, `runcmd.py`, `designsession.py`, `conductor.py`, `control.py`, `sessions.py`, `retry.py`, `supervisor/core.py`
- Modify: the matching test files in `tests/`

- [x] Make `--max-restarts` default to none.
- [x] With no flag, keep the retry step (`plan`, `run` or `design`) in a new field `retry_step` of `session.json`. Do not use `step`: it identifies the story. A flag keeps its number in `max_restarts` and wins.
- [x] Keep the flag in both run journals (`run --step`, `run --new-worktree`). A rerun with no session yet uses the stored number.
- [x] Keep the repository of the limits in a new field `limits_repo` of `session.json`. `control.resume_extra` removes `source_repo` but keeps this field. `retry.repo_of` reads it first for a session with no flow.
- [x] Let the supervisor read `<step>_retries` at each check. Keep the used restarts.
- [x] Keep the number of an old session with no `retry_step` field. Keep the same rule for a resume.
- [x] Test: defaults 2, 5 and 2; a config value; the flag wins; a new value applies to a live session; an old `session.json`; the story `step` stays; a conductor restart before the session exists keeps the flag; a resumed standalone run in a new worktree reads the limits of its source checkout.
- [x] Run the changed session test files.

### Task 6: Show the limits in the template, `doctor` and `report`

**Files:**
- Modify: `templates.py`, `doctor.py`, `report.py`, `termreport.py`
- Modify: the matching test files in `tests/`

- [x] Add `[limits]` to `autopilot_template` with each key as a comment and its reason.
- [x] Change the texts that say autopilot reads only `[timeouts]` and `[decision]`.
- [x] In `doctor`, add one warning line for each bad or unknown key. A warning does not block new work.
- [x] In `doctor`, say "has no effect yet" for each set key that no code reads. Keep the list of effective keys in `retry`.
- [x] Keys with an effect now: `retries`, `retry_delay`, `decision_retries`, `decision_retry_delay`, `decision_wait`, `fix_retries`, `no_checks_wait`, `host_retries`, `host_retry_delay`, `plan_retries`, `design_retries`, `run_retries`, `conductor_retries`, `story_decision_starts`.
- [x] In `report`, add each value and its source to the data and to the terminal report.
- [x] Test: the template parses; the two `doctor` lines; the report rows and sources.
- [x] Run the template, doctor and report test files.

### Task 7: Verify acceptance criteria

- [x] Check the "Done when" list of Story 1: common key, step key, missing or bad value, restart, one problem record.
- [x] Search `cli/` for the old constant names and remove each leftover. Keep `decidejob.CHECK_WAIT_S` and `watchdog.MAX_RESTARTS`.
- [x] Run `python3 scripts/run_tests.py` once.
- [x] Run `python3 scripts/trace_home_reads.py`, because a config reader changed (`AGENTS.md`). It must exit 0.
- [x] Run `python3 scripts/validate_plugins.py`.

### Task 8: Update documentation

**Files:**
- Modify: `AGENTS.md`, `README.md`, `plugin/README.md`, `driver.md`, `report.md`
- Modify: `plugin/skills/autopilot-setup/references/repo-config.md`, `plugin/skills/autopilot-setup/references/config-recipes.md`
- Modify: `tests/test_release_versions.py`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`
- Create: `docs/backlog/` items
- Modify: `docs/backlog/README.md`

- [x] In `AGENTS.md`, replace the constant names with `[limits]` keys. Add the rule: a new limit goes through `retry`.
- [x] In `driver.md`, update "The Decision Model", the fix cycle, the CI wait, the restart text, the module table and add the list of keys.
- [x] In `report.md`, name the limits section.
- [x] In `repo-config.md` and `config-recipes.md`, add `[limits]`: both name only the two sections `[timeouts]` and `[decision]`.
- [x] Raise the plugin version to 2.5.0 in each place that `AGENTS.md` names. Do not change the CLI version (Story 9).
- [x] Set `PLUGIN_VERSION` to `2.5.0` in `tests/test_release_versions.py`: the test requires 2.4.0 now.
- [x] Add a backlog item: a SIMPLE run in the flow checkout can edit the repository limits.
- [x] Add a backlog item: the restart limit of a lost session chain is not a setting.
- [x] Run `python3 -m unittest tests.test_autopilot_layout tests.test_release_versions tests.test_agents_md`.

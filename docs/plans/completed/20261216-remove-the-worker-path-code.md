# Remove the worker-path code (Story 4 of the move epic)

## Overview
The conductor (`AP flow conduct`) runs each flow by default. Only the value `off` of `driver_steps` keeps the old chat-worker path, and only the tests of the old path use it. This plan removes that path from the driver, its docs and its tests.

The plan removes these things:
- the chat worker claims (`flow claim`, `flow release`) and the restart count of a lost worker
- `handoff.py` and `flow handoff`
- the worker briefs and worker items of `flow recover`
- the `WORKER NEEDED` line, and the `NO WORKER` and `QUIET WORKER` lines when only a chat worker can cause them
- the value `off` of `timing.driver_steps` and its idle reasons
- each use of `autopilot_ready.driver_off` and the tests of the old path

The plan keeps these things:
- `AP route-agent` (`routing.py`, `cli.py`) and its test `tests/test_autopilot_routing.py`
- the conductor claim `driver` (`conductrec.LABEL`), its lease (`conductlease.py`) and its watchdog restart (`conductwatch`)
- the recovery items that `recoverchat.py` gives to the chat: account switch, `flow wake`, the question queue and a lost decision model
- `ciwait.py`, because `conductci.py` uses it

The backlog item `20261211-autopilot-remove-the-worker-path-code` is in the `cc-stuff` repository, not in `docs/backlog/` here. So no `git rm` of an item is needed.

## Context
- Files involved (driver, in `cli/autopilot_driver/`): `handoff.py`, `waitcli.py`, `waiting.py`, `flowwatch.py`, `flowtext.py`, `flows.py`, `flowcmd.py`, `cli.py`, `recover.py`, `recoverbrief.py`, `recoverchat.py`, `recovertext.py`, `switchreport.py`, `idlewake.py`, `ciwait.py`, `conductci.py`, `conductrec.py`, `conductlease.py`, `conductwatch.py`, `conductor.py`, `simplestory.py`, `changes.py`, `changecli.py`, `epicmerge.py`, `timing.py`, `questions.py`, `watch.py`, `hooks.py`.
- Files involved (docs): `plugin/skills/autopilot/references/driver.md` (Code Layout diagram and table, command table, "The Conductor" text), `orchestrator.md`, `recovery.md`, `monitoring.md`, `plugin/README.md`, `AGENTS.md`, `docs/backlog/20261216-autopilot-tests-read-the-repository-config.md`.
- Files involved (tests and helpers): `tests/autopilot_ready.py` (`driver_off`), `tests/autopilot_fence.py`, `tests/test_autopilot_handoff.py`, `test_autopilot_recover.py`, `test_autopilot_flowwatch.py`, `test_autopilot_e2e.py`, `test_autopilot_account.py`, `test_autopilot_mirror.py`, `test_autopilot_kill.py`, `test_autopilot_resume_kill.py`, `test_autopilot_conductor*.py`, `test_autopilot_simple_scenario.py`, `test_autopilot_wake_e2e.py`, `test_autopilot_layout.py`, `test_autopilot_release.py`, `test_autopilot_setupcheck.py`, `test_autopilot_gate.py`, `scripts/run_tests.py` (`INTEGRATION`), and the other test files that name `driver_steps`.
- Shared test helpers in the old-path files (they must move before the files go): `FAKE_CHECKS` and `run_check` (the fake `gh`) live in `tests/test_autopilot_handoff.py`. `test_autopilot_conductor_end.py` (as `handoff_tests`) and `test_autopilot_conductor_kill.py` import them. The class `EndToEnd` lives in `tests/test_autopilot_e2e.py`. `test_autopilot_conductor_end_git.py` and `test_autopilot_simple_scenario.py` import it. All tests of that file are on the old path (`WorkerFlow` and its subclasses).
- Related patterns: `AGENTS.md` driver rules. A new path of `flow recover` or the watchdog checks `conductrec` first. Each module that goes leaves the Code Layout diagram and table of `driver.md`. A layout test (`tests/test_autopilot_layout.py`) checks them against the imports, and it checks the text of `recovery.md`, `orchestrator.md` and `driver.md`. So each task edits the docs of its own code (see "Development Approach").
- Dependencies: story 2 is merged (`AGENTS.md`, `CLAUDE.md`).
- `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` is the spec of this story. It names `off` as the thing to remove, so it is outside the check "no document names `off`".

## Development Approach
- **Testing approach**: Regular. Remove code, then remove or update its tests, then add one test only where a kept behavior has no test now.
- Complete each task fully before the next. The order goes from the leaves (helpers, handoff, briefs, lines) to the switch (`off`).
- Each task deletes the tests of the old path that use the code that the task removes, in the same task. A test file that still runs must pass at the end of each task. So no old-path test waits for a later task. When a task removes a command (`flow handoff`, `flow claim`, `flow release`, the action `new-worker`), run `grep -rn` for it in `tests/` and settle each hit in that task, in the unit files and in the integration files.
- Each task edits the docs and the layout asserts that name its removed code, in the same task, so `tests.test_autopilot_layout` passes at the end of each task. This covers the Code Layout diagram and table and the command table of `driver.md`, `recovery.md`, `orchestrator.md`, `monitoring.md`, `plugin/README.md`, `AGENTS.md` and the asserts of `test_autopilot_layout.py`.
- Test rule for EVERY task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Side findings rule for EVERY task: fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line in that README, and do not fix it.
- Before each commit run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`), and `tests.test_autopilot_layout`. Also run an integration file when it is the only test of the changed code. Run the unit run once in the last task.
- Keep the suite small. Remove a test of the old path. Do not replace it with a test of each branch.
- **CRITICAL: every task MUST include new or updated tests (a removal task updates or removes the tests of the removed code)**
- **CRITICAL: all tests of the changed modules must pass before the next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Move the shared test helpers out of the old-path test files

**Files:**
- Create: `tests/autopilot_fakegh.py`, `tests/autopilot_endtoend.py`
- Modify: `tests/test_autopilot_handoff.py`, `tests/test_autopilot_e2e.py`, `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_conductor_kill.py`, `tests/test_autopilot_conductor_end_git.py`, `tests/test_autopilot_simple_scenario.py`, `scripts/run_tests.py` (only if a check needs it)

- [x] move `FAKE_CHECKS` and `run_check` from `tests/test_autopilot_handoff.py` to the new helper `tests/autopilot_fakegh.py` (a helper, not a `test_*.py` file, so no test runs from it). Keep the code as it is; copy each import that the two names need
- [x] move the class `EndToEnd` and each helper that only it uses from `tests/test_autopilot_e2e.py` to the new helper `tests/autopilot_endtoend.py`. It imports `autopilot_fence` first, like the test modules. Remove the comment "(it has no test of its own)" at the importers
- [x] change the imports in `test_autopilot_conductor_end.py` (`handoff_tests.FAKE_CHECKS`, `handoff_tests.run_check`), `test_autopilot_conductor_kill.py` (line 53), `test_autopilot_conductor_end_git.py` and `test_autopilot_simple_scenario.py` (`EndToEnd`) to the new helpers
- [x] keep `test_autopilot_handoff.py` and `test_autopilot_e2e.py` as they are for now, except for the moved code; their other tests go in Task 2 with the code that they test
- [x] run `grep -rn "test_autopilot_handoff\|test_autopilot_e2e" tests scripts`: the only hits are the files themselves and the lists of `scripts/run_tests.py` (extra hits: `tests/test_autopilot_wake_e2e.py` imports `WorkerFlow`; Task 2 handles it)
- [x] run `python3 -m unittest` for `tests.test_autopilot_handoff`, `tests.test_autopilot_conductor_end`, `tests.test_autopilot_conductor_kill`, `tests.test_autopilot_conductor_end_git` and `tests.test_autopilot_simple_scenario`, and `tests.test_autopilot_layout`

### Task 2: Remove `flow handoff`, `handoff.py` and the old-path end-to-end tests

**Files:**
- Delete: `cli/autopilot_driver/handoff.py`, `tests/test_autopilot_handoff.py`, `tests/test_autopilot_e2e.py`
- Modify: `cli/autopilot_driver/waitcli.py`, `waiting.py`, `flowwatch.py`, `idlewake.py`, `flows.py`, `recover.py`, `ciwait.py`, `conductci.py`, `conductrec.py`, `tests/test_autopilot_wake_e2e.py` (or delete it), `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot_recover.py`, `tests/test_autopilot_layout.py`, `scripts/run_tests.py`, `plugin/skills/autopilot/references/driver.md`, `recovery.md`, `orchestrator.md`

- [x] list each caller of `handoff` (`grep -rn "handoff" cli tests plugin scripts`) and each helper that another module imports from `handoff.py` (`step_ended`, `flow_metas`, `due`, `needed`, `poll_checks`, `driver_waits`, `resuming`, `held`)
- [x] remove the `flow handoff` parser and command from `waitcli.py`; keep the other commands of that module
- [x] remove `handoff.needed`, `handoff.poll_checks` and `handoff.driver_waits` from `flowwatch.py` (the `needed` field of the watch result, the CI poll about once a minute, the `driven` test)
- [x] remove the `handoff` record handling from `waiting.py` (`held_claims`), `idlewake.py`, `flows.claim` (the `handed` and `released` branch, `mine.pop('handoff')`) and `flows.lapsed_workers`
- [x] in `recover.py`, remove `self.handed`, `self.due`, `while_driver_waits` and the handoff note of the item. Keep `step_ended` only if a kept caller needs it: move that one function to its caller module, not to a new module
- [x] fix the docstrings of `ciwait.py`, `conductci.py` and `conductrec.py` that name `flow handoff`. Keep `ciwait.py`
- [x] delete `tests/test_autopilot_handoff.py` and `tests/test_autopilot_e2e.py` (all its tests are the old-path classes `WorkerFlow`, `SimpleFlow`, `ComplexFlow` and `DecisionsBeforeAnyRunner`; the conductor path has its own tests in `test_autopilot_conductor_end_git.py`, `test_autopilot_simple_scenario.py` and `test_autopilot_epic_scenario.py`). `EndToEnd` is now in `tests/autopilot_endtoend.py` (Task 1)
- [x] `tests/test_autopilot_wake_e2e.py` imports `WorkerFlow` and `handoff`, and `StoryWithHosts` and `SameEndState` play the orchestrator and its workers: delete both classes. For `QuietRun` (a limit wait, the watchdog and the wake line): remove its `flows.claim` and `handoff.record` lines and its asserts on `needed`, `lapsed` and `unwatched`, and keep it only if it passes and still tests a kept path (`flow next`, the watchdog, the wake line). Otherwise delete the whole file. Update the docstring of the file (or delete it) so it no longer names the orchestrator and workers (kept: `QuietRun` passes with `flowwatch.conducted` patched, as the conductor runs the session; the file left `INTEGRATION` because it starts no real process now)
- [x] in `scripts/run_tests.py`, remove `test_autopilot_e2e` from `INTEGRATION` and its comment (and `test_autopilot_wake_e2e` when the file is deleted; fix the comment "like test_autopilot_e2e" of `test_autopilot_simple_scenario`). Run `grep -rn "test_autopilot_e2e\|test_autopilot_wake_e2e" scripts tests AGENTS.md plugin .github docs/backlog`: no hit may name a deleted file
- [x] update the other tests that set a `handoff` record on a claim or call `flow handoff` (`test_autopilot_flowwatch.py`, `test_autopilot_recover.py`): remove those cases; keep the cases of the kept lines (no case in these two files set a handoff, so nothing to remove)
- [x] docs of this task: remove `handoff.py` from the Code Layout diagram and table of `driver.md` at its import level, remove the command `flow handoff` and its text from `driver.md`, `orchestrator.md` and `recovery.md`, and update the layout asserts of `test_autopilot_layout.py` that name them
- [x] run `python3 -m unittest` for each changed test file and for `tests.test_autopilot_layout`, `tests.test_autopilot_conductor_end` and `tests.test_autopilot_conductor_kill`. If `test_autopilot_wake_e2e.py` stays, run it too

### Task 3: Remove the worker briefs and the worker items of `flow recover`

**Files:**
- Modify: `cli/autopilot_driver/recover.py`, `recovertext.py`, `recoverbrief.py` (delete it if nothing is left), `recoverchat.py` (only if it imports from the brief), `tests/test_autopilot_recover.py`, `tests/test_autopilot_layout.py`, `plugin/skills/autopilot/references/recovery.md`, `driver.md`

- [x] read `recover.py` and `recovertext.py` and list the items: `finish-op`, `watch`, `resume`, `continue`, `new-worker`
- [x] remove the items that go to a chat worker: `new-worker`, the worker `watch` and `continue`, the brief (`recoverbrief.brief`), `ORCHESTRATOR`, `MAX_ROUNDS` (it did not exist) and the claim-restart logic (`Part` reads no claim now; the stage steps of a simple or complex flow with no conductor are gone: such a flow gets the text `no conductor runs it`, `NO_CONDUCTOR`; the triage of a `pending` flow stays as `continue`)
- [x] in `recovertext.py`, remove the code that reads the worker keys of an item: `i['restarts']`, `MAX_RESTARTS`, the "start no new worker" text and its import of `ORCHESTRATOR`. The text of `flow recover` must not raise `KeyError` for an item without these keys; test it with the item types that stay
- [x] keep these items: the chat items of `recoverchat.py` (account switch, `flow wake`, the question queue, a lost decision model) and the `finish-op` and `resume` actions that a user or the chat runs for a done, stopped or quiet flow. A flow that the conductor owns (`conductrec.owns`) keeps its rule: no item for its parts
- [x] keep `is_draft` and `session_label` if a kept module imports them (done: `session_label` moved into `recover.py`, `is_draft` had no kept caller, `recoverbrief.py` is deleted); delete the rest of `recoverbrief.py`, or the whole file when it is empty. Remove a deleted module from the Code Layout diagram and table of `driver.md`
- [x] update `tests/test_autopilot_layout.py`: remove `'new-worker'` from `RECOVER_ACTIONS`, remove `WORKER_ACTIONS` and the branch that uses it (the comment names `driver_steps = off`), and delete `test_the_brief_names_no_reference_and_no_agent` (it imports `recoverbrief.brief`) when `brief` goes. Keep `WORKER_WORDS` as a negative guard list
- [x] update the module docstring of `recover.py` and the text of `recovery.md` and `driver.md`
- [x] if the removal leaves a gap that the user must know (for example a flow with a dead conductor, which story 6 handles), do not fix it here: add one backlog file only when no item of `docs/backlog/` names it (no new gap: a dead conductor still gets only the reason, which story 6 extends, and a flow with no conductor record had the same order "tell the user" in `orchestrator.md`; no backlog file)
- [x] update `tests/test_autopilot_recover.py`: remove the worker-item tests, keep the tests of the chat items, the done and quiet cases and the conductor-owned case. Search the other test files for `new-worker`, `recoverbrief` and `ORCHESTRATOR` (`grep -rn`) and settle each hit
- [x] run `python3 -m unittest tests.test_autopilot_recover` (and each `tests.test_autopilot_recover_*` file that exists) and `tests.test_autopilot_layout`

### Task 4: Remove the `WORKER NEEDED`, `NO WORKER` and `QUIET WORKER` lines

**Files:**
- Modify: `cli/autopilot_driver/flowtext.py`, `flowwatch.py`, `plugin/skills/autopilot/references/monitoring.md`, `orchestrator.md`, `driver.md`, `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot_simple_scenario.py`, `tests/test_autopilot_layout.py`

- [x] remove the `WORKER NEEDED` line and the `needed` field from `flowtext.py` and `flowwatch.py` (the `needed` field of `flowwatch.py` went in Task 2; the line of `flowtext.py` goes now)
- [x] for the `lapsed` (`QUIET WORKER`) and `unwatched` (`NO WORKER`) lines: remove each one whose only source is a chat worker. Keep a line that the conductor claim `driver` can cause, and check `conductrec` before it (a lost conductor is restarted by `conductwatch`, so no chat worker starts for it) (done: `NO WORKER` and the `unwatched` field and cursor key are gone, with `flowwatch.conducted`; `QUIET WORKER` stays for the claim `driver` only, through `flowwatch.lost_conductor`; `worker_quiet` stays for `recover.py`)
- [x] keep the `LOST` line
- [x] in `test_autopilot_layout.py`, remove `'driver_steps = off'` from `WORKER_PHRASES` (the tuple stays for the other phrases). Keep `GUARDED` as it is: no guarded doc names the old worker path, and a text that says a thing "no longer exists" does not count
- [x] update the docs: `monitoring.md`, `orchestrator.md` and `driver.md` name no removed line, except the one sentence that `WORKER NEEDED` no longer exists, where the layout test or the README needs it
- [x] update the tests: remove the cases that expect a removed line; keep the case that no flow text holds those marks (`test_autopilot_simple_scenario.py`) (done in `test_autopilot_flowwatch.py`, `test_autopilot_simple_scenario.py`, `test_autopilot_grouped.py`, `test_autopilot_wake_e2e.py` and the asserts of `test_autopilot_layout.py`)
- [x] run the changed test files and `tests.test_autopilot_layout`

### Task 5: Remove the chat worker claims, restarts and `--worker` labels

**Files:**
- Modify: `cli/autopilot_driver/cli.py`, `flowcmd.py`, `flows.py`, `flowwatch.py`, `recover.py`, `recovertext.py`, `switchreport.py`, `questions.py`, `watch.py`, `conductlease.py`, `hooks.py`, `idlewake.py`, `plugin/skills/autopilot/references/driver.md`, `recovery.md`, `orchestrator.md`, tests that call `flow claim` or `flow release`, `tests/test_autopilot_layout.py`

- [x] list each caller of `flows.release`, `flows.claim`, `lease_time`, `claim_key` and `restarts` (`grep -rn "release\|lease_time\|claim_key\|restarts" cli tests`) before any change. `conductlease.py` calls `flows.release`: keep what it needs for the label `driver` (done: `flows.release` has one kept caller, `conductlease.Leases.release`; `lease_time` has two, `flows.lapsed_workers` and `switchreport`; `claim_key` and the `restarts` of `flow.json` only `flows.claim` and `flows.status`)
- [x] remove the commands `flow claim` and `flow release` (`cli.py` parsers, `cmd_flow_claim`, `cmd_flow_release`). Remove `flows.release` only if `conductlease.py` and each kept caller no longer call it; else keep one small function for the claim `driver` and rename its docstring (done: the parsers, `cmd_flow_claim` and `cmd_flow_release` are gone; `flows.release` stays for the claim `driver`, with a new docstring)
- [x] reduce `flows.claim` to what `conductlease.py` needs for the label `driver`: no `replaced`, no `lost`, no `released`, no restart count (`restarts` of `flow.json`, `claim_key`, `restarts[key]`). Remove `lapsed_workers` and the `lapsed` code in `flowwatch.py` and `recover.py` if no kept caller needs them (done: `claim_key`, `replaced`, `lost` and the restart count are gone, with `restarts` of `flow.json` and of `flow status`; `lapsed_workers` stays, as `flowwatch.lost_conductor` gives the `QUIET WORKER driver` line with it)
- [x] `switchreport.py` imports `lease_time` and has `FlowSwitch.silent`, which `recover.py` and `recovertext.py` use for worker claims ("was silent since the account change"). Remove `silent` and its callers. Remove `lease_time` from `flows.py` only when no kept caller imports it (done: `FlowSwitch.silent` had no caller and is gone, with the imports of `lease_file` and `lease_time`; `lease_time` stays in `flows.py` for `lapsed_workers`)
- [x] remove the `workers` handling in `flowcmd.settle_stop` and `flow stop` only where it serves a chat worker; keep it for the claim `driver` (done: nothing to remove: `settle_stop` and `stop_flow` read the claims by label and serve the claim `driver`; only the docstring changed)
- [x] keep `worker_lease`, `renew_lease` and `with_lease` for the conductor and the kept commands. Remove a `--worker` flag only when no conductor, decision-model or kept path passes it. If a flag stays for a kept path, record one backlog item for the rest and do not fix it here (done: the flags `--worker` stay on `next`, `wait`, `question wait`, `design *`, `publish` and `backlog add`, as `with_lease` and `route-agent --type watch` still name them; one backlog item `20261216-remove-the-worker-flags-of-the-chat-commands.md` holds the rest)
- [x] update the docs: `flow status` output and the `flow.json` field list in `driver.md` (`workers`, `restarts`), the commands `flow claim` and `flow release` in `driver.md`, `orchestrator.md` and `recovery.md`, and the layout asserts that name them (`WORKER_WORDS` keeps `flow release` as a negative guard) (done: `driver.md` rows, `flow status` fields, `flow.json` list and module table; `plugin/README.md` row; the layout test for `route-agent` and `test_autopilot_release.py` lose the legacy rows)
- [x] remove the tests that start a chat worker claim (`grep -rn "flow.*claim\|flow.*release\|flows.claim\|flows.release" tests`); keep the test of the conductor claim, its lease and its restart by the watchdog (`tests/test_autopilot_conductor_kill.py` and the watchdog tests) (done: the class `KeyOff` of `test_autopilot_simple_scenario.py` and the worker-role helpers of `tests/autopilot_endtoend.py` are gone; the tests that call `flows.claim` as a helper stay)
- [x] run `tests.test_autopilot_flows*`, `tests.test_autopilot_conductor`, `tests.test_autopilot_conductor_kill`, `tests.test_autopilot_watchdog`, `tests.test_autopilot_questions*`, `tests.test_autopilot_recover`, `tests.test_autopilot_flowwatch` and `tests.test_autopilot_layout` (done: all pass, including the integration files `conductor_kill`, `conductor_end_git`, `simple_scenario` and `epic_scenario`)

### Task 6: Remove the value `off` of `driver_steps` and `driver_off`

**Files:**
- Modify: `cli/autopilot_driver/timing.py`, `simplestory.py`, `conductor.py`, `conductrec.py`, `conductwatch.py`, `flowcmd.py`, `epicmerge.py`, `changes.py`, `changecli.py`, `tests/autopilot_ready.py`, `tests/autopilot_fence.py`, `AGENTS.md`, `plugin/README.md`, `plugin/skills/autopilot/references/driver.md`, `docs/backlog/20261216-autopilot-tests-read-the-repository-config.md`, and the test files `test_autopilot_{account,mirror,kill,resume_kill,setupcheck,gate,release,conductor,conductor_end_git,conductor_simple_proc,conductor_kill,conductor_record,change_record,change_apply,simple_changes,simple_scenario,epic_scenario,watchdog,recover,layout}.py`

- [x] remove `timing.driver_steps`. Each caller takes the driver path: remove the `if not timing.driver_steps(...)` branches in `changes.py`, `flowcmd.py`, `conductwatch.py`, `epicmerge.py` and `conductrec.owns`, and the idle reason `driver_steps is off` in `simplestory.idle_reason` and `conductor.idle_reason` (done: `timing.driver_steps` is gone; `timing` left the imports of `changes`, `conductrec`, `conductwatch`, `epicmerge`, `flowcmd` and `simplestory`; `epicmerge.no_request` takes only the step now; the test `test_the_key_off_conductor_exits_with_no_work` and the `off` cases of `conductor_record` are gone)
- [x] fix the docstrings and help text that name `driver_steps` (`conductor.py`, `simplestory.py`, `flowcmd.py`, `changecli.py`, `epicmerge.py`, `conductwatch.py`)
- [x] remove `autopilot_ready.driver_off` (done)
- [x] for each test that calls `driver_off` (`test_autopilot_account.py`, `test_autopilot_mirror.py` two places, `test_autopilot_kill.py` two places, `test_autopilot_resume_kill.py`): try first to start the flow without `--kind` (kind `pending`, no conductor) or to fake `conductlaunch.start` in process. Only when a subprocess test needs `--kind` and cannot fake the launch, add one test-only variable `AUTOPILOT_CONDUCTOR=off` that `conductlaunch.start` reads; set it in the env of that test only, not in the fence, and name it in the fence docstring and in `AGENTS.md` like `AUTOPILOT_WATCHDOG=off` (done with no new variable: `account`, `kill` (`Harness`) start the flow with no kind; `mirror` `LiveLoss`, `kill` `RunNewWorktree`, `resume_kill` need a kind for `run --flow` and a subprocess cannot fake the launch, so they call the new helper `autopilot_ready.record_kind`, which writes the triage result into `flow.json` with no conductor; `AGENTS.md` names it)
- [x] fix the test comments that say "driver_steps is on by default" (`test_autopilot_gate.py`, `test_autopilot_setupcheck.py`)
- [x] update `test_autopilot_release.py` and `test_autopilot_layout.py` where they assert the text `driver_steps`: in `DriverDocs`, replace the assert "The top-level key `driver_steps` is on by default" and the test name with an assert that the intro of `driver.md` says that the driver runs each flow itself with no worker of the chat; in `GONE` of `DriverDocs`, remove `'driver_steps = on'` and `'the key off'` and add `'driver_steps'`, so the guard says the key no longer exists (done: the test is now `test_the_conductor_runs_each_flow_with_no_worker_of_the_chat`; the intro of `driver.md` says "Autopilot has one path: the driver runs each flow itself, with no worker of the chat"; `test_autopilot_release.py` no longer asks for `driver_steps` in the part of the release)
- [x] `driver.md`: remove the key `driver_steps` from the intro and from the `flow start` and `flow conduct` rows. `plugin/README.md`: remove the `driver_steps` mention in the table row "Driver runs the steps"; keep the sentence that `WORKER NEEDED` no longer exists, if the layout test needs it
- [x] `AGENTS.md`: remove the sentence about "a test of the old worker path sets `driver_steps = off`". Say that the driver always runs the steps of a flow, so `flow start --kind` and `flow kind` start a real conductor, and name the way a test avoids it: fake `conductlaunch.start` in process, or the test-only variable if this task added one
- [x] `docs/backlog/20261216-autopilot-tests-read-the-repository-config.md` names `driver_steps` three times, and the edit is required: in the Evidence, replace `timing.driver_steps` with the other readers (`timing.load_policy`); remove the example "`driver_steps = off`" from the paragraph that starts "Today the file holds only comments"; in the second acceptance criterion keep only "a `[timeouts]` value". Keep the other text of the item
- [x] run each changed test file. Run the integration files that changed: `tests.test_autopilot_kill`, `tests.test_autopilot_resume_kill`, `tests.test_autopilot_mirror`, `tests.test_autopilot_conductor_kill`, `tests.test_autopilot_conductor_end_git`, `tests.test_autopilot_simple_scenario`, `tests.test_autopilot_epic_scenario`
- [x] run `python3 -m unittest tests.test_autopilot_layout tests.test_agents_md tests.test_autopilot_release` and `python3 scripts/validate_plugins.py`
- [x] run `grep -rn "driver_off" cli plugin tests scripts AGENTS.md` and `grep -rn "driver_steps" cli plugin tests scripts AGENTS.md README.md docs/backlog`: each hit must be gone, except the one negative guard entry `'driver_steps'` in `tests/test_autopilot_layout.py` (done: the hits left are the two guard lists of `test_autopilot_layout.py`: the design skill list and `DriverDocs.GONE`)

### Task 7: Verify acceptance criteria

- [x] run `grep -rniE "driver_steps|driver_off|flow handoff|flow claim|flow release|WORKER NEEDED" cli plugin tests scripts AGENTS.md README.md docs/backlog`. No hit may name the value `off` (`driver_steps = off`, `the key off`). A hit that says a thing "no longer exists" is allowed. A hit in a negative guard list of `tests/test_autopilot_layout.py` (`WORKER_WORDS`, `WORKER_PHRASES`, `GONE` and the `gone` lists, for example `AP flow release`, `flow release`, `'driver_steps'`) is allowed. Read each hit and decide (done: every hit is a "no longer exists" sentence, a negative guard list or the backlog item that names the removed commands; no hit names the value `off`)
- [x] confirm `route-agent` works: `python3 -m unittest tests.test_autopilot_routing` and the `route-agent` checks of `tests.test_autopilot_layout` (done: `tests.test_autopilot_routing` and `tests.test_autopilot_layout` pass)
- [x] run `python3 scripts/run_tests.py` (the unit run) in a shell with the isolation variables of "Autopilot Test Isolation": it must pass (done: 595 tests in 70 files, 0 failed)
- [x] run the integration files that the plan changed, one by one (`python3 -m unittest tests.test_autopilot_<name>`): they must pass. The deleted files (`test_autopilot_handoff`, `test_autopilot_e2e`, and `test_autopilot_wake_e2e` if deleted) are in no list of `scripts/run_tests.py` (done: account, flowwatch, recover, flowcmd, mirror, kill, conductor_kill, conductor_end_git, simple_scenario, epic_scenario, watchdog_kill, conductor_simple_kill, decision_kill and resume_kill pass; the deleted files are in no list)
- [x] run `python3 scripts/validate_plugins.py` (done: 5 skills validated for both hosts)
- [x] check that no module imports a deleted module (import `autopilot_driver.cli` from `cli/` in a new `mktemp -d` folder with the test isolation variables) (done: all 136 modules of `autopilot_driver` import; no `handoff` or `recoverbrief` import is left)

### Task 8: Update documentation

- [x] update `README.md` only if it names a removed command or the key `driver_steps` (done: `README.md` names none, so no change)
- [x] check `AGENTS.md`: the Repository Layout and each driver rule name no removed module (`handoff.py`, `recoverbrief.py`) and no old test file; its text about `driver_steps` went in Task 6 (done: no removed module or old test file is named; the `conductrec` rule no longer says "lost chat worker", to match "The claim readers" of `driver.md`)
- [x] check that `tests/test_agents_md.py` passes: each path that `AGENTS.md` names exists (done: `tests.test_agents_md` and `tests.test_autopilot_layout` pass, 129 tests; each named path exists)

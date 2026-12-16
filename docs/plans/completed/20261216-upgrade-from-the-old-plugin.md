# Story 13: Upgrade From the Old Plugin

## Overview
Make an upgrade from the 2.2.1 plugin safe. The user keeps the state folder. A chat may still run the 2.2.1 plugin while the new CLI runs. This story adds:

- A fixture: a state folder that the real 2.2.1 driver (cc-stuff at 05cea83) made.
- One watchdog for both generations, with no replace loop.
- A recovery for a pending decision whose job names an old plugin path that is gone.
- Recovery steps for legacy flows and pending decisions.

Open question 14 ("How is the 2.2.1 fixture made?") is settled here. The 05cea83 driver runs once, in a new `mktemp -d` folder, with fake CLIs. A script, `scripts/make_legacy_fixture.py`, does it and makes the result path-independent. The result is committed in `tests/fixtures/legacy_221/`. The proposed default holds. The script is the addition: a later reader can rebuild the fixture.

Rules this plan settles:

| Topic | Decision |
|---|---|
| The `version` field of `job.json` | The 2.2.1 `watchdogjob.outdated` replaces a job when `version` is lower than its plugin version (2.2.1). CLI 1.0.0 is lower, so a plain `version` would start a replace loop. So a job of the CLI keeps `version` = `LEGACY_VERSION` (`'2.2.1'`, the last version of the old plugin line). A 2.2.1 driver keeps it, because the versions are equal. The real CLI version goes in a new key, `cli`. |
| When the CLI replaces a job | `outdated(job)` is true when the job is missing, a path is gone, the job has no `cli` key (a 2.2.1 job), or `cli` is lower than the own CLI version. So the first new call replaces a 2.2.1 job. A job of CLI 1.0.1 stays when CLI 1.0.0 calls. A job of CLI 1.0.0 is replaced by CLI 1.0.1. |
| Loop check | 2.2.1 replaces nothing that has `version` 2.2.1. The CLI replaces nothing that has `cli` equal to or newer than its own. So the two never replace each other while the watchdog lives. One watchdog serves the state folder. |
| The restart path of a 2.2.1 chat | The real 2.2.1 `save_job` writes only `python`, `driver`, `version`, `method` and `refused`. When a 2.2.1 chat restarts a dead watchdog (no owner, job not outdated), it rewrites `job.json` with no `cli` key. The next CLI call then replaces the job once more. This extra replace is accepted: it needs a dead watchdog and a 2.2.1 restart, so it cannot loop. A test covers it. |
| Formats and places | The files of `watchdog/` keep their names. `job.json` gets one more key (`cli`) and keeps all others. Each other state file is unchanged. |
| The 2.2.1 `outdated` in tests | `tests/fixtures/legacy_221/check_221.py` holds `version_key`, `outdated` and `needs_ensure` of 05cea83 as source text, with each helper that they call by module name (`read_job`, `owner`, `JOB_PATHS`, `own_job` and `save_job` of 2.2.1). The script `make_legacy_fixture.py` cuts each function out of the commit (`ast.get_source_segment`), so the text is word for word. The names that the old module took from its package (`plugin_version`, the state root) are module attributes of `check_221`: a test sets them, and the function text stays unchanged. A header names the commit and the source file. A test of the fixture checks the header. |
| Pending decision recovery | One repair, `decide.legacy_repair(rec)`, under `decide.record_lock`. It touches a decision only when its `job.md` has the 2.2.1 form and a path in it is gone (`decidelegacy.stale`). It writes a new `job.md` from the stored event text, with `decidejob.build_job` (installed command, packaged decision model), updates `job_sha`, ends the old lost session, and starts the job again with `new_start`. `flow recover` calls it for each open decision before it builds the plan. It is the one place where `flow recover` writes. |
| Who sees a stale job | Four callers. (1) `flow recover` repairs it. (2) Each `decide.advance` caller (the conductor, the change batch, `conductfix`, `conductfail`) repairs it: `decide.step` calls the repair first. The conductor path may run before any chat runs `flow recover`. (3) The watchdog repairs nothing. It skips a lost decision session whose job is stale (`legacy job: AP flow recover`), so it never runs the old `job.md` with its gone paths. (4) A chat that runs `AP resume <session>` of a stale decision session by hand starts the old job. The model ends with a failure, and `decide.step` then repairs it. The recovery steps tell the user to run `flow recover` first. |
| The old session | The repair ends the old lost session with the function that the driver already uses to end a lost session (the task finds it with grep and names it): status `stopped`, `last_error` a fixed text. A watchdog resume (`restore_from`) then skips it, because an ended session is skipped. The old start of the decision record gets `problem: legacy-job` and `end` set. Only the new start is live. |
| The budget of a repair | A repair is no failed model start. The start that the repair replaces (the last start, which is lost) does not count against `MAX_STARTS`: a decision that already had its retry (2 starts) gets one new start, not `gave-up`. A helper `decide.counted_starts(rec)` counts the starts with no `legacy-job` problem, and `after_end` uses it for `MAX_STARTS`. The flow budget (`flow_starts`, `MAX_FLOW_STARTS`) still counts every real start, because it bounds the cost. A repair of a flow whose budget is spent settles `gave-up` (`budget`). |
| A job that cannot start | `new_start` fails or the flow budget is spent: `settle` gives `gave-up`, and `decide.ask` adds the driver question with the recommended answer. The question timer takes that answer after its deadline, as for any question. |
| A live decision model | It is left alone. When it ends, the next `decide.step` or `flow recover` finds the stale job. |
| Recovery steps | A new file, `docs/upgrade-from-2.2.1.md`. Story 14 copies it into `docs/releases/v1.0.0.md`. |

```
2.2.1 chat/plugin                         new CLI 1.0.0
  job.json {version 2.2.1}  ---- first new call ---->  no "cli" key -> replace
  (version equal -> keep)   <--- new job.json -------   {version 2.2.1, cli 1.0.0}
  later CLI 1.0.1:                                      cli 1.0.0 < 1.0.1 -> replace
```
**Note:** the old driver keeps a job with `version` 2.2.1. The new CLI replaces a job with no `cli` key or a lower `cli`. So only the CLI ever replaces a job.

## Context
- Files involved:
  - `cli/autopilot_driver/watchdogjob.py` (`own_job`, `read_job`, `outdated`, `needs_ensure`, `save_job`, `ensure`), `watchdog.py` (reads `job.json` for its status; `watchdog.py:101` decides the restart of a lost decision session), `recovertext.py` (`cmd_flow_recover`), `recover.py`, `recoverchat.py` (`decision_items`)
  - `cli/autopilot_driver/decide.py` (`after_end`, `new_start`, `record_lock`, `read_record`, `ask`), `decidejob.py` (`build_job`, `flow_rules`, `secret_in`), `decideroute.py` (`event_text`), `flows.py` (`QUIET_STATES`), `common.py` (`atomic_write`, `on_removed`)
  - `plugin/skills/autopilot/references/driver.md` (Code Layout, the watchdog job record, `flow recover`), `recovery.md:41`, `orchestrator.md:323`, `plugin/README.md:124` and `:658`, `tests/test_autopilot_layout.py:698`
  - `tests/test_autopilot_watchdog_job.py` (`JobCase`, the fake job manager), `tests/test_autopilot_decision.py`, `test_autopilot_decision_job.py`, `tests/test_autopilot_watchdog.py`, `test_autopilot_recover.py`, `tests/autopilot_endtoend.py`, `tests/autopilot_fence.py`, `tests/autopilot_ready.py`, `tests/autopilot_route.py`, `tests/test_autopilot_layout.py`, `scripts/run_tests.py`
  - `AGENTS.md`
- New files: `scripts/make_legacy_fixture.py`, `tests/fixtures/legacy_221/` (the state, `check_221.py`, `README.md` with the source commit and the rebuild command), `tests/fixtures/legacy_221/MANIFEST.json` (path and sha256 of each fixture file), `tests/legacy_state.py` (the loader), `cli/autopilot_driver/decidelegacy.py`, `tests/test_autopilot_upgrade.py`, `tests/test_autopilot_upgrade_watchdog.py`, `tests/test_autopilot_upgrade_decision.py`, `docs/upgrade-from-2.2.1.md`
- Related patterns:
  - Standard library only, Python 3.9 syntax, no import cycles.
  - Write state only through the `common` helpers.
  - Add each new driver module to the Code Layout of `driver.md` at its import level.
  - Each test imports `tests/autopilot_fence.py`. A test that starts a real process sets `AUTOPILOT_LAUNCH_METHOD=popen` and goes into `INTEGRATION` of `scripts/run_tests.py` with its reason.
  - Tests patch a name in the module that looks it up.
- Dependencies: story 7 (standalone CLI) is merged. A checkout of `svtlv/cc-stuff` at 05cea83 is needed only to rebuild the fixture, never to run a test. The script reads it with `git archive` and never writes it.
- Rule for every task: a test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs a driver also runs in a new `mktemp -d` folder, with the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Side issues: fix a small one inside the scope now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line. Do not fix it.

## Development Approach
- **Testing approach**: Regular (code first, then tests). The fixture comes first, because the next tasks test against it.
- Complete each task fully before moving to the next.
- After each task run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run (`python3 scripts/run_tests.py`) once, in the last task. Do not run `--all` or `--integration` unless the user asks.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The 2.2.1 fixture and its loader

**Files:**
- Create: `scripts/make_legacy_fixture.py`
- Create: `tests/fixtures/legacy_221/` (state, `check_221.py`, `README.md`, `MANIFEST.json`)
- Create: `tests/legacy_state.py`
- Create: `tests/test_autopilot_upgrade_fixture.py`
- Modify: `AGENTS.md` (layout lines)

- [x] write `scripts/make_legacy_fixture.py --source <cc-stuff checkout> --out <new folder>`. It runs `git -C <source> archive 05cea83 autopilot` into a `mktemp -d` folder and never writes the source. It sets the isolation variables (`HOME`, `USERPROFILE`, `CODEX_HOME`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG`, `AUTOPILOT_STATE_DIR`, `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_WAKE=off`, `AUTOPILOT_NET_CHECK=on`, `AUTOPILOT_LAUNCH_METHOD=popen`) and puts fake `claude`, `ralphex` and `gh` on `PATH` (follow `tests/autopilot_endtoend.py` of this repository)
- [x] make three things with the old driver: a finished flow (`state: done`, a report), an active flow (a conductor record, a session whose supervisor is gone, an open question) and a pending decision of an active flow (a real `decide.start` call of the old package with a fake `claude` that never writes `result.json`; the decision model session is lost)
- [x] make the result path-independent: replace the absolute paths of the temp base with the tokens `@STATE@`, `@REPO@` and `@OLD_PLUGIN@`; drop live pids and process tokens into fixed dead values; keep every key and file name as the old driver wrote it
- [x] add a `watchdog/job.json` of the 2.2.1 form (`python`, `driver`, `version` 2.2.1, `method`, `refused`) made by the old `watchdogjob.save_job`, with the real `run.lock` file format of a dead watchdog
- [x] commit the result in `tests/fixtures/legacy_221/`, plus `check_221.py` (made by the script, with a header that names the commit and the source file) and a `README.md` (source commit, the rebuild command, the tokens)
- [x] write `check_221.py` with the script, not by hand: the script cuts `version_key`, `outdated` and `needs_ensure` out of `autopilot/.../watchdogjob.py` of the commit with `ast.get_source_segment`, and also each helper that they call by module name (`read_job`, `owner`, `JOB_PATHS`, `own_job` and `save_job` of 2.2.1). A name that the old module took from its package (`plugin_version`, the state root) stays a module attribute of `check_221`; the test sets it (`check_221.plugin_version = lambda: '2.2.1'`), so no function text changes
- [x] commit with `git add -f tests/fixtures/legacy_221`: `.gitignore` ignores `*.log` and `*.pid` (for example `watchdog/output.log` and run logs), and a plain `git add` drops them without a message. The script also writes `MANIFEST.json` (the relative path and the sha256 of each file that it made, with the ignored ones). `tests/test_autopilot_upgrade_fixture.py` compares the manifest with the files of the folder: no file missing, none extra, equal hashes, so a dropped `.log` or `.pid` fails the test
- [x] write `tests/legacy_state.py`: `restore(dest)` copies the fixture into a new folder, makes a Git repository for `@REPO@`, replaces the tokens, and makes no `@OLD_PLUGIN@` folder (the old plugin is absent); it returns the paths and the flow ids
- [x] write `tests/test_autopilot_upgrade_fixture.py`: the fixture holds one finished flow, one active flow and one pending decision; each JSON file parses; no token is left after `restore`; `check_221.py` has the commit header and defines the five functions; the manifest matches the folder (see above); the fixture holds no real home path
- [x] add the fixture folder and the script to the layout list of `AGENTS.md` (`tests/test_agents_md.py` checks each named path)
- [x] run `python3 -m unittest tests.test_autopilot_upgrade_fixture tests.test_agents_md tests.test_autopilot_layout` - must pass before task 2

### Task 2: One watchdog for the 2.2.1 plugin and the CLI

**Files:**
- Modify: `cli/autopilot_driver/watchdogjob.py`, `cli/autopilot_driver/watchdog.py` (only if it reads the `version` key)
- Modify: `tests/test_autopilot_watchdog_job.py` (`JobCase.record()` and the `version` assertions), `tests/test_autopilot_standalone.py`, `tests/test_autopilot_launcher.py` (the checks of `own_job()['version']`), `tests/test_autopilot_watchdog.py` if it reads `job.json`
- Create: `tests/test_autopilot_upgrade_watchdog.py`

- [x] add `LEGACY_VERSION = '2.2.1'` with a comment: why it is the floor of the old plugin line and why no other code compares a CLI version with it
- [x] `own_job()` gives `version` = `LEGACY_VERSION` and `cli` = `cli_version()`; `save_job` keeps both; `read_job` still needs only `python` and `driver`
- [x] `outdated(job)`: true for no job, a missing path, a job with no `cli` key, or `version_key(cli)` lower than the own CLI version. Update the module docstring and the docstrings of `outdated` and `needs_ensure`
- [x] grep each reader of `job.json` or `own_job` (`watchdog.py` status, `doctor`) and keep their output valid with the new key
- [x] update the existing tests. (a) The assertions `own_job()['version'] == cli_version()` (`test_autopilot_watchdog_job.py:267`, `test_autopilot_standalone.py`, `test_autopilot_launcher.py`) now check `version == LEGACY_VERSION` and `cli == cli_version()`. (b) `JobCase.record()` (`test_autopilot_watchdog_job.py:130`) writes `version` 2.1.0 and no `cli`, so every test "the job of an equal or newer CLI stays" would see an outdated job. Add `cli` to `record()`: default `cli_version()` of the fake (the `self.version` patch), `version` `LEGACY_VERSION`, and a field in `**fields` overrides each. The tests that need an older job pass `cli='2.0.0'`, and a test of a job with no `cli` (a 2.2.1 job) passes `cli=None` and the helper then drops the key. (c) Grep `tests/` for each other writer or reader of `job.json` (`test_autopilot_watchdog.py`, the wake tests) and list each change in the task commit message; a test that does not write `job.json` stays
- [x] write `tests/test_autopilot_upgrade_watchdog.py` on `JobCase` (fake job manager, fake Popen, fake `os.kill`, temporary home and state root; the fence opens only there). Cases: (1) the fixture job of 2.2.1: the first `ensure` of CLI 1.0.0 stops the old job and starts one new job; `job.json` then has `version` 2.2.1 and `cli` 1.0.0; (2) the real 2.2.1 `outdated` and `needs_ensure` of `check_221.py` (plugin version 2.2.1) keep that new job; (3) ten alternating calls of the 2.2.1 check and `ensure` give one start in all; (4) the 2.2.1 job with its old driver path gone is replaced; (5) CLI 1.0.0 to 1.0.1 replaces the job once, and CLI 1.0.0 keeps a job of 1.0.1; (6) the restart path of a 2.2.1 chat: the CLI job is there, its watchdog is dead, the 2.2.1 check (`needs_ensure` of `check_221.py`) says to start, the 2.2.1 `save_job` of `check_221.py` rewrites `job.json` with no `cli` key; the next CLI `ensure` replaces the job once (the accepted extra replace); then ten alternating calls of the 2.2.1 check and `ensure` give no further replace while the new watchdog lives; (7) both directions on each of the three job managers (`darwin`, `linux`, `windows`)
- [x] run `python3 -m unittest tests.test_autopilot_upgrade_watchdog tests.test_autopilot_watchdog_job tests.test_autopilot_watchdog tests.test_autopilot_standalone tests.test_autopilot_launcher` - must pass before task 3

### Task 3: Resume the active flow from the fixture

**Files:**
- Create: `tests/test_autopilot_upgrade.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`, with its reason)
- Modify: a driver module only for a small issue that the test finds

- [x] `tests/test_autopilot_upgrade.py`: `restore` the fixture into a new folder; run the entry file of this checkout as a subprocess with the isolation variables, a fake runner and `AUTOPILOT_LAUNCH_METHOD=popen`
- [x] finished flow: `flow status`, `flow recover` (no item, `why` says done or finished) and `report` read it and write nothing
- [x] active flow: `flow recover --flow ID` gives the same kind of items as before (a lost conductor gives `AP flow conduct`; a lost session gives `resume`); then run the item (`flow conduct` or `resume`) with the fake runner until the session ends
- [x] check "formats and places did not change": before and after the run, (a) every file path of the fixture still exists; (b) every JSON file keeps all its keys with the same JSON type (a new key is allowed only where a table in the test lists it, with the reason); (c) each new file name matches a name that the fixture or `driver.md` lists for the 2.2.1 layout (a table in the test)
- [x] put the test in `INTEGRATION` of `scripts/run_tests.py` (reason: real processes with the fake runner)
- [x] a small issue that the test finds: fix it in this task. Any other real issue: one file in `docs/backlog/` and one index line
- [x] run `python3 -m unittest tests.test_autopilot_upgrade tests.test_run_tests` - must pass before task 4

### Task 4: Recover a pending decision whose old plugin is absent

**Files:**
- Create: `cli/autopilot_driver/decidelegacy.py` (below `decide`: `stale`, `rewrite_job`; it imports `decidejob` and `decideroute`, not `decide`)
- Modify: `cli/autopilot_driver/decide.py` (`legacy_repair`, `repair_flow`, `counted_starts`, the call at the start of `step`, the `MAX_STARTS` test of `after_end`)
- Modify: `cli/autopilot_driver/watchdog.py` (the decision rule at line 101: skip a stale job), `cli/autopilot_driver/recovertext.py` (`cmd_flow_recover` calls `decide.repair_flow`), `cli/autopilot_driver/recover.py` (docstring: "changes nothing" gets the exception)
- Modify (the "changes nothing" text; each gets the exception "except that a decision model whose job names a gone plugin path gets a new `job.md` and starts again"): `plugin/skills/autopilot/references/orchestrator.md:323`, `plugin/README.md:124` and `:658` (and `:378` if it says the same), `plugin/skills/autopilot/references/recovery.md:41`, `plugin/skills/autopilot/references/driver.md` (the `flow recover` row at line 74, Code Layout row)
- Modify: `tests/test_autopilot_layout.py:698` (the assertion `reads the state and changes nothing` takes the new orchestrator text in the same task; keep the other assertions of that test)
- Added during the work: `cli/autopilot_driver/decidecommand.py` (the command and the rights of a start, moved out of `decide.py` because of its line limit) and `control.end_replaced` (it ends the replaced sessions under their locks, with `end_lost` and `stop_orphan_runner`)
- Create: `tests/test_autopilot_upgrade_decision.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`, with its reason), `tests/test_autopilot_layout.py` if it lists modules

- [x] `decidelegacy.stale(rec)`: true when `job.md` has the 2.2.1 form (the section "The Skill Text" with an absolute path, and commands that start with `"<python>" "<driver>"`) and the skill-text path or the driver path is not a file. A job in the new form, or a job whose paths exist, is never stale. `decidelegacy.rewrite_job(rec)`: rebuild the text with `decidejob.build_job` from the stored event, subject, `flow_rules` and the saved event text (`decideroute.event_text`); refuse it on a secret (`decidejob.secret_in`, the same check as `first_start`); write it with `common.atomic_write`; return the new sha. No raise: a fixed reason class on failure
- [x] `decide.legacy_repair(rec)` (the caller holds `record_lock`): skip a `settled` decision, a quiet flow (`flow_quiet`) and a live session; for a stale job call `rewrite_job`, set `job_sha`, end the old lost session with the existing function of the driver that ends a lost session (grep for it: the task names it in its commit message; status `stopped`, `last_error` a fixed text), set `problem: legacy-job` and `end` on the old start, log one flow note (fixed text and ids only), and call `new_start`. On a failed rewrite settle `gave-up` with the reason class (`no-skill` or `secret`; add `legacy-job` to the lists of `decide` if it keeps one). `decide.repair_flow(flow)` runs it for each open decision of the flow, each under its own `record_lock`, and never raises into `flow recover`
- [x] the budget (decision of the overview table): `decide.counted_starts(rec)` counts the starts with no `legacy-job` problem; `after_end` compares `counted_starts` with `MAX_STARTS`; the flow budget still counts every start. So a decision with 2 starts (its retry used) gets one new start after the repair and settles `gave-up` only when that start fails. Add a unit test for this case
- [x] callers: `decide.step` calls `legacy_repair` first, so each `decide.advance` caller (the conductor, `changerun`, `conductfix`, `conductfail`, `conductprompt`) repairs a stale job before it reads the session. `cmd_flow_recover` calls `repair_flow` first and then builds the plan, so a repaired decision shows no `resume` item (`recoverchat.decision_items` sees the new live session). The watchdog rule at line 101 returns SKIP (`legacy job: AP flow recover`) for a lost decision session whose job is stale, and never rewrites a job. A flow with no stale decision gets exactly the old output and no write
- [x] document the one write: the docstring of `recover.py`, each doc place that the file list names (the same exception in each, one sentence), and the layout assertion at `tests/test_autopilot_layout.py:698`. Add `decidelegacy` to the Code Layout diagram and table of `driver.md` at its import level (below `decide`). Run `python3 -m unittest tests.test_autopilot_layout` after the text change: it must pass before the next bullet
- [x] `tests/test_autopilot_upgrade_decision.py` (fake `claude`, `AUTOPILOT_LAUNCH_METHOD=popen`, `tests/autopilot_route.py`, its own state folder, the fixture restored with no old plugin folder): (1) before: the fixture `job.md` names paths that do not exist; (2) after `flow recover`: the new `job.md` names the installed command (`common.SCRIPT`) and holds the text of the packaged decision model, and names no old path; a new decision session starts and the fake model reads the new job; the old session is `stopped` and the watchdog check gives SKIP for it; (3) the formats and places of the decision folder are unchanged (`decision.json` keys, `out/`, `event.txt`); (4) a decision with 2 starts (its retry used) gets a new start and does not settle `gave-up`; when that start fails too, it settles `gave-up` and adds one driver question; (5) with no `claude` on `PATH` the start fails, the driver question has the recommended option, and after the deadline (fake clock, as in `test_autopilot_decision.py`) the queue takes that answer (`by: auto`); (6) a job whose paths exist is not touched; (7) a quiet or `done` flow is not touched; (8) a job with a secret is refused and not stored; (9) a second `flow recover` is a no-op; (10) the other callers: `decide.advance(ref)` (the conductor path) repairs the stale job with no `flow recover`, and the watchdog restart decision (the function that holds line 101 of `watchdog.py`, called with the real session files) skips a stale lost session and starts nothing
- [x] the test file goes into `INTEGRATION` of `scripts/run_tests.py` with its reason: it uses `AUTOPILOT_LAUNCH_METHOD=popen` and a real launch (`launch_reserved`) of a fake `claude`, so it starts a real supervisor and waits for it. This is not optional
- [x] run `python3 -m unittest tests.test_autopilot_upgrade_decision tests.test_autopilot_decision tests.test_autopilot_decision_job tests.test_autopilot_recover tests.test_autopilot_watchdog tests.test_autopilot_layout` - must pass before task 5

### Task 5: The recovery steps

**Files:**
- Create: `docs/upgrade-from-2.2.1.md`
- Create: `tests/test_upgrade_doc.py`
- Modify: `AGENTS.md`, `plugin/skills/autopilot/references/driver.md` (the watchdog job record: the keys `version` and `cli`)

- [x] write `docs/upgrade-from-2.2.1.md` in ASD-STE100 English, from the behavior that tasks 2 to 4 test. Sections: (1) before the upgrade: stop nothing, the state folder stays; (2) install the CLI and check `autopilot --version`; (3) the one-watchdog rule (what the user sees: one job, replaced once; a chat that still runs 2.2.1 does not replace it); (4) a legacy flow: `autopilot flow list`, `autopilot flow recover --flow ID`, then the command of each item (`flow conduct`, `resume`), and the case "no conductor runs it" (a flow with a chat worker claim of 2.2.1: run `flow conduct` by hand, or stop the flow; for an epic the document names no `flow conduct`, because a conductor with no record can start a second design: backlog item `20261212-autopilot-adopt-a-flow-from-2-1-0.md`); (5) a pending decision: `autopilot flow recover --flow ID` rewrites the job and starts it again; when it cannot start, the question takes its recommended answer after its deadline, or the user answers it; (6) what stays unchanged: the state folder, the mirror, their formats
- [x] each command in the file uses only a command that exists (`tests/test_upgrade_doc.py` extracts the `autopilot ...` lines and checks the first two words against the parser of `cli.py`)
- [x] describe the `job.json` keys in `driver.md`; add the rule to `AGENTS.md`: "A watchdog job of the CLI keeps `version` at `watchdogjob.LEGACY_VERSION`; the CLI version is `cli`. No other code compares a CLI version with a version of the old plugin line"
- [x] add `docs/upgrade-from-2.2.1.md` to the layout list of `AGENTS.md`, and the note that story 14 copies it into the release notes
- [x] run `python3 -m unittest tests.test_upgrade_doc tests.test_agents_md tests.test_autopilot_layout` - must pass before task 6

### Task 6: Verify acceptance criteria

- [x] confirm: the resume test (task 3), the one-watchdog test (task 2) and the pending-decision recovery test with the old plugin absent (task 4) pass with the fixture
- [x] confirm that the recovery steps for legacy flows and pending decisions exist in `docs/upgrade-from-2.2.1.md`
- [x] run the unit run: `python3 scripts/run_tests.py` (done: 995 tests, 0 failed. The first run failed in `tests/test_autopilot_import.py`: it refuses the name `cc-stuff` outside `docs/`, and the fixture names its source on purpose. The test now has a table of three exact files with their reasons, `NAMES_THE_SOURCE`)
- [x] run `python3 -m unittest tests.test_autopilot_upgrade tests.test_autopilot_upgrade_decision` (the integration files of this story)
- [x] run `python3 scripts/validate_plugins.py`
- [x] check that no test wrote the real state folder, a flow file or another worktree (`git status` shows only the files of this plan) (done: the changes in the real state folder during the tests come from live flows of the installed 2.2.1 plugin; `watchdog/job.json` is unchanged)
- [x] check that each side finding is fixed in scope or recorded in `docs/backlog/` with one index line (done: one record, `20261216-decision-job-names-the-old-cli-after-an-upgrade.md`)

## Post-Completion
- Story 14 copies `docs/upgrade-from-2.2.1.md` into `docs/releases/v1.0.0.md`.
- The owner may run the upgrade by hand on a real 2.2.1 state folder after the 1.0.0 release.

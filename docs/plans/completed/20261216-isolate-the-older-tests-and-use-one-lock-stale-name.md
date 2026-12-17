# Isolate the older tests and use one lock stale name

## Overview
Story 5 of the epic `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md`. It has three parts.

1. The driver reads one variable for the lock stale time: `AUTOPILOT_LOCK_STALE`. The variable `AUTOPILOT_LOCK_STALE_S` goes away. A caller that gives a stale time keeps it.
2. Each autopilot test module gets its own `HOME`, `USERPROFILE`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG` and `CODEX_HOME`, through `tests/autopilot_fence.py`.
3. A script runs the full suite under a trace. It fails when a test or a child process opens a file below the real home folder.

Done when: the traced `run_tests.py --all` opens no config of the real home, one lock variable remains, and the lock and kill tests pass.

The two backlog items of the story (`20261207-autopilot-older-tests-read-user-configs`, `20261206-autopilot-lock-stale-hook-names`) are not in `docs/backlog/` of this repository. The earlier move plan left them out because this story fixes them. So no backlog file needs removal.

## Context
- Files involved:
  - `cli/autopilot_driver/common.py` (`LOCK_STALE_S` line 60, `file_lock` lines 535-548)
  - `plugin/skills/autopilot/references/driver.md` ("Test-Only Hooks", line about `AUTOPILOT_LOCK_STALE`)
  - `tests/temp_home.py`, `tests/autopilot_fence.py`
  - `tests/test_autopilot_layout.py` (`TEST_ONLY_HOOKS`, the test-isolation checks)
  - lock and kill tests: `tests/test_autopilot_kill.py`, `test_autopilot_durable.py`, `test_autopilot_guard.py`, `test_autopilot_watchdog_job.py`, `test_autopilot_conductor_simple_kill.py`, `test_autopilot_conductor_kill.py`, `test_autopilot_watchdog_kill.py`, `test_autopilot_decision_kill.py`
  - `tests/test_autopilot_hosts.py` and `tests/test_autopilot_simple_run.py` (they get the fence only through the modules that they import)
  - `scripts/run_tests.py` (the child runs inherit the environment), `AGENTS.md` ("Autopilot Test Isolation", "Running the Tests")
- Create: `scripts/trace_home_reads.py`, `tests/test_trace_home_reads.py`
- Related patterns: the Story 1 audit used `sys.addaudithook` on `open` over the whole `--all` set. `tests/test_autopilot_import.py` lists `.autopilot/config` of the checkout in `OUTSIDE_READS`; the backlog item `20261216-autopilot-tests-read-the-repository-config` covers it and stays open (the checkout is not the real home config, and the trace excludes the checkout).
- Dependencies: none. Python 3.9 syntax for helper scripts.

Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver also runs in a new `mktemp -d` folder, with `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_NET_CHECK=on`, `AUTOPILOT_WAKE=off` and the isolation variables of "Autopilot Test Isolation". Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it.

## Development Approach
- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before moving to the next
- After each task run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run once, in the verify task.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Read one variable for the lock stale time

**Files:**
- Modify: `cli/autopilot_driver/common.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_conductor_simple_kill.py`, `tests/test_autopilot_durable.py`, `tests/test_autopilot_layout.py` (and the kill tests, if a run shows a need)

- [x] in `common.py`: make `LOCK_STALE_S` a plain default of 60 that reads no variable at import
- [x] in `file_lock`: when `stale` is None, read `AUTOPILOT_LOCK_STALE` at each call (fall back to `LOCK_STALE_S`). When the caller gives `stale` (for example `stale=0` in `conductor`, `watchdog`, `control`, `watchdogjob`), keep it. Update the docstring. Note: `file_lock` already reads `AUTOPILOT_LOCK_STALE` (`common.py:547`), and today the variable overrides a caller's `stale=0`. After this change, the kill tests that set the variable no longer change a `stale=0` caller; such a caller takes over the lock of a dead owner at once
- [x] read each kill test (`test_autopilot_kill`, `test_autopilot_conductor_kill`, `test_autopilot_watchdog_kill`, `test_autopilot_decision_kill`): they set `AUTOPILOT_LOCK_STALE` (`STALE_S`) for killed runs and relied on the override. Read each comment and each `STALE_S` use, and confirm that no test expects the delay of the stale time for a conductor, watchdog, control or watchdogjob lock. Where a test expects it, fix the test (not the rule) and say why in a comment
- [x] remove `AUTOPILOT_LOCK_STALE_S` from the driver and from the tests. In `test_autopilot_conductor_simple_kill.py`, the variable `AUTOPILOT_LOCK_STALE_S` is the only env hook of the subprocess today, and the patch of `common.LOCK_STALE_S` (line 111) sets the default of this process. Set `AUTOPILOT_LOCK_STALE` for the subprocess (the file comment says that it also changes the lock of the conductor: keep that comment true). Keep the `common.LOCK_STALE_S` patch: it is still the only way to set the in-process default of a call with no `stale`, now that `LOCK_STALE_S` reads no variable. Drop it only if a run shows that the in-process code reads `AUTOPILOT_LOCK_STALE` through `mock.patch.dict` already, and then say so in a comment
- [x] in `driver.md` ("Test-Only Hooks"): keep the row for `AUTOPILOT_LOCK_STALE`; add that a caller that gives a stale time keeps it, and that `AUTOPILOT_LOCK_STALE_S` is gone
- [x] tests (in `test_autopilot_durable.py` next to the other `file_lock` tests): the variable sets the stale time of a call with no `stale`; a call with `stale=0` keeps 0 when the variable is set; a lock of a dead owner is taken over after the variable time
- [x] test in `test_autopilot_layout.py`: a separate check, with its own pattern, finds the old name nowhere in `cli/`, `plugin/`, `tests/` or `scripts/` (build the name from two parts so the test file does not hold it). Do not extend the pattern of `TEST_ONLY_HOOKS`: its `\bAUTOPILOT_LOCK_STALE\b` does not match the old name, because `_` is a word character. `driver.md` names the one variable
- [x] run `tests.test_autopilot_durable`, `test_autopilot_guard`, `test_autopilot_layout`, `test_autopilot_watchdog_job`, `test_autopilot_conductor_simple_kill`, `test_autopilot_kill`, `test_autopilot_conductor_kill`, `test_autopilot_watchdog_kill` and `test_autopilot_decision_kill` (the last three are integration files that test this lock code, so run them here); if a kill test relied on the variable beating the stale time of a caller, fix the test (not the rule) and say why in a comment
- [x] run the files of the changed modules - must pass before task 2

### Task 2: Give each test module its own config folders

**Files:**
- Modify: `tests/temp_home.py`, `tests/autopilot_fence.py`
- Modify (optional, a direct import): `tests/test_autopilot_hosts.py`, `tests/test_autopilot_simple_run.py`
- Modify: `tests/test_autopilot_layout.py`
- Modify: tests that break when the new variables are set (found by running them)

- [x] in `temp_home.use()`: besides `HOME` and `USERPROFILE`, set `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG` and `CODEX_HOME` to folders and a file below the new home (`.config/agrouter`, `.config/ralphex`, `.config/autopilot/config`, `.codex`). Overwrite a value of the person. Take `CODEX_HOME` out of `REMOVED`. Keep the rule "a child that imports the module again changes nothing"
- [x] update the docstrings of `temp_home.py` and `autopilot_fence.py` (the fence imports `temp_home`, so each fenced module gets the six variables, also when it runs alone)
- [x] `test_autopilot_hosts.py` and `test_autopilot_simple_run.py` already get the fence through their imports (`test_autopilot_qnudge`, `test_autopilot_recover` and `test_autopilot_simple_decide` import it). Add `import autopilot_fence` to them only if a direct import is wanted; the layout rule below accepts the import through another module. The `test_*.py` files that are not `test_autopilot*` (`test_run_tests`, `test_validate_plugins`, `test_helper_script_layout`) are outside the layout test: do not touch them (done: no direct import added; both modules are fenced through their imports and the new layout check accepts that)
- [x] fix the tests that assumed an unset variable: they patch the variable they test with `mock.patch.dict`. Check these first, because `CODEX_HOME` is now set to `<home>/.codex`: then `account.codex_home` reports `default` (the value equals `~/.codex`), and `capabilities.py:68` and `hostenv.SESSION_ROOTS` read the variable too. Start with `test_autopilot_account` (lines 60, 107, 154 and 212 handle `CODEX_HOME`), then the `hostenv`, `capabilities`, `quota` and `watchdogjob` (line 63) tests. Then check the tests of `ini`, `setup`, `routing` and `wrapper` (done: all 57 files that name the variables or their readers passed with no change)
- [x] tests: a test in `test_autopilot_layout.py` checks that each `tests/test_autopilot*.py` imports `autopilot_fence` or `temp_home` (directly, or by a module that does), so a new module cannot skip the fence; a test checks that the six variables of a fenced process point below its `HOME`, even when the parent sets them to other paths (run a child with `env` set to fake "real" paths); the test also covers a child whose parent already set `AUTOPILOT_TEST_HOME` (`temp_home.use()` sets the variables only when `AUTOPILOT_TEST_HOME` differs from `HOME`, so that child must not move the variables)
- [x] run the test files that changed, and the files that name the six variables (`grep` in `tests/`) - must pass before task 3

### Task 3: Add the traced run script

**Files:**
- Create: `scripts/trace_home_reads.py`
- Create: `tests/test_trace_home_reads.py`

- [x] the script records the real home (`Path.home()`), makes a temp folder with a `sitecustomize.py` that installs `sys.addaudithook` for the `open` event, and puts that folder first in `PYTHONPATH`. The `sitecustomize.py` chains to any other `sitecustomize` that the venv or pyenv installs: it removes its own folder from `sys.path`, imports the next `sitecustomize` (ignore `ImportError`), and restores `sys.path`. Each Python process (the test files, the driver, fake runners that run Python) appends one line per hit to a log file named by an environment variable (`AUTOPILOT_TRACE_LOG`; the real home is in `AUTOPILOT_TRACE_HOME`)
- [x] a hit is an `open` of a path below the real home, except the checkout, `sys.prefix`, `sys.base_prefix` and `sys.exec_prefix` (the code and the Python install). Keep the exceptions in one named constant. Also exclude `site.USER_SITE` (`~/.local/lib`, `~/Library/Python`) and the `~/.pyenv` shims and `pip` or `.python-version` lookups that Python and the launcher do below the real home before any fence loads: they are not reads of a test. Name each such exclusion in the constant with a short reason (done: also `sys.pycache_prefix`, found by the baseline run: the Apple Python caches bytecode in `~/Library/Caches`)
- [x] a child can bypass the hook: it runs with `-I`, `-S` or `-E`, with a clean `env`, or with its own `PYTHONPATH`. The trace cannot see such a child. Say so in the script docstring. Let the hook write one `start` line per process, and let the script print the count of processes that logged a start. Task 4 fixes a child that loses the fence in its own way (read the test code for `env=` and `-I`); the trace sees only a child that keeps the hook
- [x] baseline: run the trace once on an empty fake suite (a `mktemp -d` test folder with no test, or one test that reads nothing) and prove that it prints no hit. A hit there is a false hit: add it to the named exclusions with a reason, before Task 4 starts
- [x] the script runs `scripts/run_tests.py` with the arguments it gets, passed through unchanged (default `--all`, so the unit set and the integration set both run; `--tests DIR` of `run_tests.py` works the same way), then prints each hit (path, mode, process arguments) and exits 1 when there is one, also when the run itself fails. The hook uses the standard library only and works on Python 3.9. The script must not break the `--child` mode of `run_tests.py`: the children re-run `run_tests.py` itself, so the script adds nothing to the arguments and only sets the environment
- [x] tests: a child Python with the hook reads a file in a fake "real home" folder and the hit is logged; a read in the checkout, a read below the temp home and a read of a Python module are not logged; the script exits 1 for a run that reads the fake home and 0 for a clean run (both use a tiny fake test folder through `--tests DIR` of `run_tests.py` and a `mktemp -d` home; no real suite runs in the test)
- [x] add `test_trace_home_reads` to `INTEGRATION` in `scripts/run_tests.py` only if it starts a real `run_tests.py` process and a run shows it is slow (with the reason in a comment); keep it small (done: not added; the file runs in under 1 s)
- [x] run `tests.test_trace_home_reads` and `tests.test_run_tests` - must pass before task 4

### Task 4: Run the trace and close the reads that it finds

**Files:**
- Modify: the test files and test helpers that the trace names
- Create (only for an issue that is not small and not in scope): one file in `docs/backlog/` per issue, with its index line

- [x] run the trace once per set while the hits are fixed: `python3 scripts/trace_home_reads.py` with the arguments of the unit run, then with `--integration` (AGENTS.md says not to run `--all` or `--integration` locally unless the user asks; this story asks for the traced `--all` run, so the one whole `--all` run is the acceptance command of Task 5, and a run per set here is the explicit work of this task). Run it in a shell that sets the isolation variables of the rules above and a `mktemp -d` folder for `TMPDIR`; read the list of hits (done: the script has no unit-only mode, so one traced `--all` run covered both sets: 4244 processes, 0 hits)
- [x] for each hit, fix the cause: a test that builds a path from `Path.home()` of the real process, a child that gets a clean `env` and loses the fence, a helper that resolves a config before the fence loads. Give the test its own temp folder; never point it at the real home (done: no hit; the Task 2 fence already covers each test module. The run found one bug in the hook: two nested hooks chained to each other without end, so `test_trace_home_reads` failed under the trace. The chain now looks only at the `sys.path` entries after its own folder)
- [x] a hit that comes from code outside the scope (a driver read that no test can avoid) becomes one backlog file and one index line; do not fix it here (done: no hit, so no backlog file)
- [x] run the traced run of each set again until it prints no hit; keep the list of the exceptions of Task 3 as short as it can be (done: the second `--all` run: 4245 processes, 0 hits, 0 failed runs; the exclusions of Task 3 are unchanged)
- [x] tests: the fixed test files pass alone and in the unit run; add no test for a wording (done: new test `test_a_trace_inside_a_trace_does_not_loop`)
- [x] run the files of the fixed modules - must pass before task 5 (done: `tests.test_trace_home_reads`, `tests.test_run_tests`)

### Task 5: Verify acceptance criteria

- [x] run `python3 scripts/run_tests.py` (the unit run) once (done: 643 tests, 0 failed runs)
- [x] run `python3 scripts/trace_home_reads.py` (the whole `--all` set once; this is the explicit acceptance command of this story): no hit in the unit set and in the integration set, and the lock and kill tests pass (done: 935 tests in 94 files, 0 failed runs; 4249 processes, 0 reads below the real home)
- [x] `grep` shows one lock variable (`AUTOPILOT_LOCK_STALE`) in `cli/`, `plugin/`, `tests/` and `scripts/` (done: 17 uses, one name)
- [x] run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_agents_md tests.test_autopilot_layout tests.test_autopilot_import` (done: all pass)
- [x] the coverage of the changed code stays at its level (the project has no coverage gate; check that each changed branch has a test) (done: the lock tests of Task 1 cover the call with no stale, with stale=0 and the dead owner; the trace tests cover each hook branch)

### Task 6: Update documentation

- [x] `AGENTS.md` "Autopilot Test Isolation": say that the fence sets the six variables to folders of the temporary home, and name `scripts/trace_home_reads.py` as the check to run after a change of a config reader or a fence. Write new text that says that the trace is not part of the unit run (the current `AGENTS.md` has no such statement). Add `scripts/trace_home_reads.py` to the layout diagram of `AGENTS.md` (the `scripts/` line); `tests/test_agents_md.py` checks each path that the file names, so run it
- [x] `AGENTS.md` "Running the Tests": add the trace command to the list of commands
- [x] `plugin/skills/autopilot/references/driver.md`: confirm the one hook name and the "caller keeps its stale time" text from Task 1
- [x] update `README.md` only if it names a changed command (expected: no change) (done: README names no changed command)

# Story 1: Import the code and the tests, and run CI on three systems

## Overview

Move Autopilot from `cc-stuff` (commit 05cea83, version 2.2.1) into this repository as a snapshot. The driver goes to `cli/`, the plugin to `plugin/`, the tests to `tests/` and two scripts to `scripts/`. Change only paths and imports. Add a bridge so that the split of `cli/` and `plugin/` works inside a checkout. Add the few files outside the three folders that the imported tests read. Rewrite `validate_plugins.py`. Add CI on Ubuntu, macOS and Windows.

Settled question 1 (which reference documents stay in `plugin/`): all of them stay in `plugin/`, including `driver.md` and the plugin `README.md`. Installed skills refer to them, and a marketplace install takes only `plugin/`. No document moves to `docs/`, so no CLI command that prints a document is needed. Story 7 settles question 4 (messages without a plugin).

Rules for every task:
- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A command that writes to the current folder (for example `write_wrapper`, which writes `.ralphex/scripts`) runs with a temporary folder as its current folder.
- Side findings: fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) and do not fix it.

## Context

- Files involved:
  - Source (read only): `~/Projects/cc-stuff` at 05cea83.
  - Driver: `autopilot/skills/autopilot/scripts/autopilot.py` and `autopilot_driver/` (138 files).
  - Plugin: `autopilot/` (manifests, 5 skills, `hooks/hook.sh`, `hooks.json`, `README.md`).
  - Tests: 88 `tests/test_autopilot*.py` files, the fences `autopilot_fence.py`, `temp_home.py`, `autopilot_ready.py`, `autopilot_route.py`, and `tests/fixtures/`.
  - Scripts: `scripts/run_tests.py`, `scripts/validate_plugins.py`.
- Tests from `cc-stuff` that stay there: `test_push_wake.py`, `test_terminal_selection.py`, `test_host_compatibility.py` (they test `partner-agents`). Copy `test_run_tests.py` (it tests `run_tests.py`) and `test_helper_script_layout.py` (rewrite it, see Task 3).
- `common.SCRIPT` is `Path(__file__).resolve().parent.parent / 'autopilot.py'`. In `cli/` it still gives `cli/autopilot.py`, so it needs no change.
- Plugin resources that the driver reads, today by a parent count from `common.SCRIPT`:
  - `watchdogjob.plugin_version` reads `plugin.json` in `.claude-plugin` and `.codex-plugin` (`SCRIPT.parents[3]`).
  - `configchanges.MANIFEST` (`SCRIPT.parents[3]`) and `configchanges.SKILL` (`SCRIPT.parents[1]`).
  - `decidejob.plugin_roots` and `SKILL_TEXT` (`SCRIPT.resolve().parents[3]`).
  - `templates.write_wrapper` (`SCRIPT.parents[2] / 'autopilot-setup' / 'assets'`).
- Other users of the plugin path: `plugin/hooks/hook.sh` (`$root/skills/autopilot/scripts/autopilot.py`), the `Driver` rows of four `SKILL.md` files (`../autopilot/scripts/autopilot.py`), the `AP` definitions in `references/orchestrator.md`, `driver.md` and `windows.md`, and path text in `plugin/README.md`.
- Test paths to change: `ROOT / 'autopilot/skills/autopilot/scripts'` and `.../autopilot.py` (about 60 files), `ROOT / 'autopilot'` and `autopilot/README.md`, `FORMAT`, `SETUP`, `ASSETS` and `DRIVER_DOC` constants, `test_helper_script_layout.py`.
- Files outside `cli/`, `plugin/` and `tests/` that the tests read (found by search; Task 3 confirms them with a run):
  - `AGENTS.md`: sections `## Autopilot Test Isolation`, `## Large Helper Scripts`, `## Running the Tests` (`test_autopilot_layout`, `test_helper_script_layout`, `test_run_tests`).
  - `README.md`: the table row and the section for the plugin, with a `**Requires:**` line and the skill names for both hosts (`test_autopilot_release`).
  - `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json` (`test_autopilot_release`).
  - `.github/workflows/tests.yml` (`test_run_tests`: the line `run: python scripts/run_tests.py --all --retries 2`).
  - `docs/backlog/` items and `README.md`: the items `20261212-autopilot-adopt-a-flow-from-2-1-0.md`, `20261211-autopilot-remove-the-worker-path-code.md` (`BACKLOG_WORKER_CODE`) and `20261211-autopilot-requeue-after-the-conductor-ended.md`, the index tests of `BacklogAndConfig`, and `BacklogLinks`.
  - `scripts/validate_plugins.py` and `scripts/run_tests.py` themselves.
- Decisions of this plan:
  - Bridge module: `cli/autopilot_driver/bridge.py`. It is the one constants module. It holds `PLUGIN` (the `plugin/` folder next to `cli/`) and the paths of the manifests, `SKILL.md`, the decision model and the wrapper assets. Stories 7 and 8 delete it.
  - Driver path in the plugin: `../../../cli/autopilot.py` from a skill folder, and `<plugin folder>/../cli/autopilot.py` in `hook.sh`. No shim file in `plugin/`.
  - Marketplace name for both files: `svtlv-autopilot`. Plugin name `autopilot`, source `./plugin`. Story 8 finishes them.
  - Manifest `homepage` is `https://github.com/svtlv/autopilot/tree/master/plugin` and `repository` is `https://github.com/svtlv/autopilot`. This is the cheap prerequisite that `validate_plugins.py` and the rule "no moved file names `cc-stuff`" need.
  - `plugin/README.md` install lines use `svtlv/autopilot` and `autopilot@svtlv-autopilot`. Story 14 writes the final install guide.
  - Root `README.md` keeps the one-line description. The plugin row and section that the tests check go under it. Story 14 rewrites the file and its tests.
  - `.gitattributes` with `*.sh text eol=lf`. A Windows checkout would give `hook.sh` CRLF line ends, and the new hook test runs it with `bash`.
  - Backlog tests: remove each assertion that a named item exists. Remove each "list is not empty" assertion. Keep the checks of each item that exists (index line, links, numbers) and the assertions that an item is gone. These pass with an empty `docs/backlog/` and after story 3.
- Related patterns: fences (`tests/autopilot_fence.py`, `temp_home.py`) are imported by each test module. `scripts/run_tests.py` sets: unit, `--integration`, `--all`.
- Dependencies: Python 3.9+ for the driver (stdlib only), Python 3.13 for development (`.python-version`), `bash` for the hook test, `git`.

## Development Approach

- **Testing approach**: Regular. Copy and re-path first, then add the new tests (bridge, import, validate), then run the suites.
- Complete each task fully before the next one.
- Make mechanical edits with one `sed` or Python script per path pattern, and review `git diff --stat`. Do not hand-edit 98 files.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task** (in Tasks 1 and 2, "pass" means the test files that need only the files that exist at that point; Task 3 ends with the full unit set green).
- Run the full `--all` set once, in Task 6. Before that, run only the files of the changed modules (`python3 -m unittest tests.test_<module>`).
- No test or command touches the real state folder, `~/.config`, a real flow or another worktree.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Copy the snapshot and change paths and imports

**Files:**
- Create: `cli/` (from `autopilot/skills/autopilot/scripts/`), `plugin/` (from `autopilot/`, without `skills/autopilot/scripts/`), `tests/` (88 autopilot test files, 4 fences, `fixtures/`, `test_run_tests.py`, `test_helper_script_layout.py`), `scripts/run_tests.py`, `scripts/validate_plugins.py`, `.python-version`, `.gitattributes`

- [x] copy with `git -C ~/Projects/cc-stuff archive 05cea83 <paths>` into a `mktemp -d` folder, then move the files in (a snapshot of the commit, not of the working tree)
- [x] compare the number of copied files with `git -C ~/Projects/cc-stuff ls-tree -r 05cea83` for the same paths; run `git status` after `git add` to find a file that `.gitignore` hides (a file is missing when the counts differ) (done: 295 files in both; `cli/autopilot_driver/` has 149 files, not 138)
- [x] `.python-version` with `3.13`; `.gitattributes` with `*.sh text eol=lf`
- [x] rewrite test paths with a script: `autopilot/skills/autopilot/scripts` to `cli`, `autopilot/skills/<skill>` to `plugin/skills/<skill>`, `ROOT / 'autopilot'` and `autopilot/README.md` to `plugin`, the `PLUGIN` constant of `test_autopilot_release.py` to `ROOT / 'plugin'`; fix the `sys.path.insert` lines and the `DRIVER`, `SCRIPTS`, `SETUP`, `ASSETS`, `FORMAT`, `DRIVER_DOC` constants
- [x] rewrite path text in `plugin/` docs: `scripts/autopilot_driver/` to `cli/autopilot_driver/`, driver and `AP` text (see Task 2), and the same text in the tests that check it (for example `HOSTS in scripts/autopilot_driver/hostenv.py` in `test_autopilot_layout.py`)
- [x] in `plugin/README.md` and both manifests replace each `cc-stuff` name: install lines (`svtlv/autopilot`, `autopilot@svtlv-autopilot`), `homepage`, `repository`. Keep the version 2.2.1.
- [x] keep `scripts/run_tests.py` unchanged (sets, `INTEGRATION`, `SPLIT`, `ALONE`)
- [x] check: parse `cli/` with `ast.parse(..., feature_version=(3, 9))`; run `python3 -m unittest tests.test_autopilot_cli tests.test_autopilot_carry tests.test_autopilot_conductor_rules` (files that read nothing outside the three folders)
- [x] the commit message names the source: `Import Autopilot 2.2.1 from svtlv/cc-stuff at 05cea83`

### Task 2: Bridge between `cli/` and `plugin/`, and its test

**Files:**
- Create: `cli/autopilot_driver/bridge.py`, `tests/test_autopilot_bridge.py`
- Modify: `cli/autopilot_driver/watchdogjob.py`, `configchanges.py`, `decidejob.py`, `templates.py`, `plugin/hooks/hook.sh`, the `Driver` rows of `plugin/skills/{autopilot-design,autopilot-plan,autopilot-run,autopilot-setup}/SKILL.md`, `plugin/skills/autopilot/references/{orchestrator,driver,windows}.md`, `plugin/skills/autopilot/SKILL.md` where they define `AP`, `plugin/README.md` (Code Layout table), `tests/test_autopilot_watchdog_job.py`

- [x] `bridge.py`: `PLUGIN = common.SCRIPT.parent.parent / 'plugin'`, the manifest folder names, a function `manifest_path(folder)` that gives the manifest file in `PLUGIN`, and the relative paths of `SKILL.md`, the decision model and the wrapper assets. A comment says that stories 7 and 8 delete it and that it works only in a checkout.
- [x] `watchdogjob.plugin_version`, `configchanges.MANIFEST` and `SKILL`, `decidejob.plugin_roots` (environment roots first, then `bridge.PLUGIN`) and `SKILL_TEXT`, and `templates.write_wrapper` read their paths through `bridge`; remove the `parents[n]` counts
- [x] `tests/test_autopilot_watchdog_job.py`, class `Manifest`: it patches `common.SCRIPT` today. Patch the new lookup (`bridge.manifest_path` or `bridge.PLUGIN`) in the same way, so the test still reads its temporary manifest.
- [x] `hook.sh`: `script="$root/../cli/autopilot.py"`; keep the fail-open lines. In the docs, `AP` is `python3 <autopilot-skill-dir>/../../../cli/autopilot.py` and the `Driver` rows say `../../../cli/autopilot.py`
- [x] add `bridge.py` to the Code Layout diagram and table in `plugin/skills/autopilot/references/driver.md` and to the Code Layout table in `plugin/README.md`, at its import level (`test_autopilot_layout` requires every module in both places)
- [x] `tests/test_autopilot_bridge.py` (imports `autopilot_fence`; every folder from `tempfile.mkdtemp`):
  - the hook, fake driver: copy `hook.sh` to `<tmp>/plugin/hooks/`, put a fake `<tmp>/cli/autopilot.py` that records its argv, run the copy with `bash`, and check that the fake runs with `hook prompt`. Remove `PLUGIN_ROOT` and `CLAUDE_PLUGIN_ROOT` from the environment of each hook run, so the hook finds its own folder. Skip only when `bash` is missing.
  - the hook, real driver: `hook.sh` also exits with 0 and prints nothing when the driver fails, so an empty output proves nothing. Run the real `plugin/hooks/hook.sh prompt` in a temporary repository with a temporary state folder, with a fixture that makes the hook print (reuse the fixture of `tests/test_autopilot.py` that runs `hook prompt` for a live run that no chat watches). Check the expected output text. Run the same fixture with `cli/autopilot.py` directly and check that both outputs are equal.
  - one skill command: read the `Driver` path of `autopilot-run/SKILL.md`, resolve it from the skill folder, run one read-only command (for example `flow list --active`) in a temporary repository with a temporary state folder, and check the exit code and the JSON
  - each resource read: `common.SCRIPT` is `cli/autopilot.py`; `watchdogjob.plugin_version()` equals the manifest version `2.2.1`; `configchanges.MANIFEST` and `SKILL` are files in `plugin/`; `decidejob.skill_path()` returns the decision model in `plugin/`
  - both version reads: call `configchanges.autopilot_version()` with the checkout manifest and check `2.2.1`; then point the manifest path to a missing file in a temporary folder (patch `bridge`) so the code uses the fallback, and check that `SKILL.md` gives `2.2.1` (done: `configchanges.MANIFEST` is a module constant that the existing tests patch, so the test patches `configchanges.MANIFEST` and `SKILL`, and checks that both constants come from `bridge`)
  - `templates.write_wrapper` (run with a temporary current folder): it replaces placeholders and writes CRLF line ends for `.cmd` files, so a copy check fails. Compare each written file with the expected rendered file (the asset after the placeholder replacement, with CRLF for `.cmd`), built in the test from the asset and the same values.
- [x] run `tests.test_autopilot_bridge`, `tests.test_autopilot_layout`, `tests.test_autopilot_changes`, `tests.test_autopilot_wrapper`, `tests.test_autopilot_decision_job`, `tests.test_autopilot_watchdog`, `tests.test_autopilot_watchdog_job` (layout tests may still wait for Task 3 files; list those and finish them in Task 3) (done: 188 of 192 tests pass; the 4 that wait for Task 3 are `AccountSwitchDocs.test_no_test_replaces_the_sleep_of_the_time_module`, `AccountSwitchDocs.test_the_test_rules_name_the_temporary_home` and `AnyTerminalAndHost.test_the_repository_rules_have_the_host_table` (they read `AGENTS.md`), and `DriverDocs.test_the_key_is_on_by_default_and_the_conductor_runs_each_flow` (it needs the `is_file` assertion of the requeue item removed))

### Task 3: Files outside the three folders that the tests read

**Files:**
- Create: `AGENTS.md`, `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json`, `.github/workflows/tests.yml`, `tests/test_autopilot_import.py`
- Modify: `README.md`, `tests/test_autopilot_release.py`, `tests/test_autopilot_layout.py`, `tests/test_helper_script_layout.py`

- [x] create `.github/workflows/tests.yml` first (content as in Task 5): `test_run_tests` reads it, so the full unit set cannot pass without it. Task 5 then only checks it and extends the import test. (done: copied from the source at 05cea83; it names no `cc-stuff`, so Task 5 only checks it)
- [x] isolate the local runs: before each local run of a test set or of the audit, create a `mktemp -d` folder and point `AUTOPILOT_CONFIG`, `AGROUTER_CONFIG_DIR` and `RALPHEX_CONFIG_DIR` into it (`temp_home` does not reset them). Unset them afterwards. Use the same setting in Task 6. (done: each run used `mktemp -d` folders for the three variables)
- [x] list the reads: run the unit and integration sets once with a `sitecustomize.py` in a `mktemp -d` folder (on `PYTHONPATH`) that adds `sys.addaudithook` for `open`, `os.listdir`, `os.scandir` and `glob.glob`, and writes the paths below the repository and outside `cli/`, `plugin/` and `tests/` to a file in that folder. Add the existence checks that the audit cannot see (`grep -n "ROOT" tests`). Compare with the list in Context. The audit also records attempts to read files that a test wants to be absent (for example `no-plugin/plugin.json`). Sort these out by hand: they are not dependencies and stay out of `OUTSIDE_READS`. Keep a note of them for Task 6. (done: the audit hook is in `hook/sitecustomize.py` of the folder named in `/tmp/ap_story1_audit_dir.txt`; it needs `AUDIT_REPO`, `AUDIT_LOG` and `PYTHONPATH`. It also records the new entry `.autopilot/config`: `timing.autopilot_config` reads the repository config through the git root in many in-process tests. The relative names `docs`, `.ralphex`, `.autopilot`, `.agrouter` and `scripts` come from `shutil.rmtree` of temporary folders (`dir_fd` names), not from reads. Notes for Task 6: the attempts to read the absent files `no-plugin/plugin.json` and `no-plugin/SKILL.md` (`test_autopilot_changes`) stay out of `OUTSIDE_READS`; the tests also read `.autopilot/config` of the checkout, so a value that someone turns on there changes test results (a possible backlog item for Task 6))
- [x] `AGENTS.md` (first version): short intro; Repository Layout of this repository; Python Version (3.9 minimum, `.python-version`); Path Portability; Large Helper Scripts with one table row (`cli/autopilot.py` | `autopilot_driver/`) and the `autopilot_driver` rules with corrected paths; Autopilot Test Isolation; Running the Tests (keep the texts that `test_run_tests` checks); Testing a Plugin Locally (`claude --plugin-dir ./plugin`). Leave the marketplace, new-plugin, naming and optional-dependency sections out, and leave the skill conventions and the plan rules to story 2. Name no `cc-stuff` path.
- [x] both marketplace files: name `svtlv-autopilot`, one plugin `autopilot`, source `./plugin` (Claude: string; Codex: `local` with `path: ./plugin`, plus the policy and category fields)
- [x] `README.md`: keep the first line; add the table row `| [autopilot](./plugin/) | ... | 2.2.1 |`, the section `### [autopilot](./plugin/)` with the `**Requires:**` line (with `an epic needs v1.7.0-windows.7 or newer`), and the invocation lines for both hosts that name each skill. No word "worker".
- [x] `tests/test_autopilot_release.py`: change the row and section anchors from `./autopilot/` to `./plugin/`; backlog tests as in Context (no named item must exist; the lists may be empty; "gone" checks stay) (done: also the three "is a file" assertions of named items and the four "not empty" assertions are removed)
- [x] `tests/test_autopilot_layout.py`: the same for the requeue item (`is_file` assertion removed; the text assertions stay); `BacklogLinks` stays
- [x] `tests/test_helper_script_layout.py`: one row, package `autopilot_driver` only
- [x] `tests/test_autopilot_import.py`: (a) a table `OUTSIDE_READS` of the files outside the three folders that the tests need (actual dependencies from the audit, not attempted reads of files that a test wants absent) and a check that each exists; (b) no imported file names `cc-stuff`: scan `cli/`, `plugin/`, `tests/`, `scripts/`, `.github/`, both marketplace files, `README.md` and `AGENTS.md`, and do not scan `docs/` (the epic and the plans name `cc-stuff` on purpose); build the word as `'cc' + '-stuff'` so the test file passes; (c) the version `2.2.1` in both manifests and every skill (done: `OUTSIDE_READS` maps each file to its reason and has the extra entries `.autopilot/config` and `scripts/run_tests.py`)
- [x] run the unit set: `python3 scripts/run_tests.py`; fix each failure that comes from a path or an import; it must pass (done: 572 tests in 68 files pass; the `--all` audit runs passed too: 877 tests in 92 files)

### Task 4: Rewrite `validate_plugins.py` for this repository

**Files:**
- Modify: `scripts/validate_plugins.py`
- Create: `tests/test_validate_plugins.py`

- [x] check: both marketplace files exist, have the same name, list exactly one plugin `autopilot` with source `./plugin` inside the root (Claude: string; Codex: `local`, policy `AVAILABLE`/`ON_INSTALL`, a category) (done)
- [x] check: both manifests exist, share `name`, `version` (three numbers), `description`, `author`, `homepage`, `repository`, `license`, `keywords`; both `name` fields equal `autopilot`; `repository` is `https://github.com/svtlv/autopilot`; `homepage` equals it or starts with it followed by `/` (a plain prefix check also accepts `svtlv/autopilot-other`); the Codex manifest `skills` and `hooks` paths resolve inside `plugin/` (done)
- [x] check: each skill has a `SKILL.md` with `name` equal to its folder and a `description`; each hook command uses `${CLAUDE_PLUGIN_ROOT}` and names a file in `plugin/` (done)
- [x] keep `validate(root=ROOT)` returning a count; `main` prints it (done: `validate` returns the number of skills and raises `Invalid` on a broken rule; `main(root)` prints the count, or the message on stderr with exit code 1)
- [x] `tests/test_validate_plugins.py`: the real repository passes; in a `mktemp -d` copy of the small tree, each of these fails: a `cc-stuff` repository field, different names of the marketplaces, a wrong source path, a second plugin, a missing manifest, a differing version, a manifest name other than `autopilot`, a homepage of another repository such as `https://github.com/svtlv/autopilot-other` (done: 7 tests; 19 broken copies, each checked against its own message)
- [x] run `python3 scripts/validate_plugins.py` and `tests.test_validate_plugins` (done: 5 skills validated; 42 tests of the four related files pass)

### Task 5: CI on three systems

**Files:**
- Modify: `.github/workflows/tests.yml` (created in Task 3), `tests/test_autopilot_import.py`

- [x] check the workflow that Task 3 created from the workflow of the source; it keeps the jobs: matrix `ubuntu-latest`, `windows-latest`, `macos-latest`, `python-version-file: .python-version`, read-only permissions, the fast temp folder on Windows, the steps `python scripts/validate_plugins.py` and `python scripts/run_tests.py --all --retries 2` (the exact line that `test_run_tests` checks) (done: the file is equal to the source at 05cea83)
- [x] change only names that mention `cc-stuff` (done: the workflow names none, so it has no change)
- [x] extend `tests/test_autopilot_import.py`: parse the workflow as text and check the three systems, the two commands and the read-only permissions
- [x] run `tests.test_run_tests` and `tests.test_autopilot_import` (done: 38 tests pass; `validate_plugins.py` passes)

### Task 6: Verify acceptance criteria

- [x] run `python3 scripts/validate_plugins.py` (done: the plugin `autopilot` with 5 skills passes for both hosts)
- [x] run `python3 scripts/run_tests.py --all` once (the CI command; on a developer machine it takes long) with `AUTOPILOT_CONFIG`, `AGROUTER_CONFIG_DIR` and `RALPHEX_CONFIG_DIR` set into a `mktemp -d` folder; every set passes (done: 890 tests in 93 files, 0 failed runs, 1 skipped on purpose (only Windows blocks the removal of an open file); the run also had its own `AUTOPILOT_STATE_DIR` and `AUTOPILOT_MIRROR_FENCE` folders)
- [x] run the audit of Task 3 again, with the config variables set into a `mktemp -d` folder: no read of a file that this repository lacks, except the reads that a test makes on purpose to check an absent file (the notes of Task 3) (done: the `--all` set ran under the audit hook, 890 tests pass, 22 paths logged. The only missing paths are `no-plugin/plugin.json` and `no-plugin/SKILL.md`, the on-purpose reads of `test_autopilot_changes`. The audit found one file that `OUTSIDE_READS` lacked, `scripts/validate_plugins.py`; it is added)
- [x] `grep -rI "cc-stuff" cli plugin tests scripts .github .claude-plugin .agents README.md AGENTS.md` finds nothing (the test builds the word in two parts). Do not search `docs/`: the epic and the plans name `cc-stuff` on purpose. (done: no match, exit code 1)
- [x] run `git status`: nothing unwanted (no `__pycache__`, no `.ralphex/scripts` write from a test, no state folder in the repository); check that `~/.local/state/autopilot` and `~/.config` did not change in the run (done: `git status` shows only the files of this task; `.ralphex/scripts` holds only the tracked `codex-agrouter.sh`. `~/.config` is unchanged. In `~/.local/state/autopilot` no file was added or removed; only the live flows and the session of this run changed (lease renewals, the question q4 of the epic flow that waits for the user, the log of this session), so the tests did not cause them)
- [x] record each side finding as one file in `docs/backlog/`; fix only a small one that is inside this scope (done: one item, `20261216-autopilot-tests-read-the-repository-config.md`, for the reads of `.autopilot/config` of the checkout; the missing `scripts/validate_plugins.py` entry of `OUTSIDE_READS` was small and is fixed)
- [x] list each outside read (the `OUTSIDE_READS` table) in the description of the pull request (done as far as possible now: the pull request does not exist yet, so the list is in the commit message of this task; copy it into the description when the pull request opens)

### Task 7: Update documentation

- [x] `AGENTS.md`: check that every path it names exists (done: every file and folder path exists; the code names it lists (`common.on_removed`, `simplestory.step_of`, `conductrec.LABEL` and the others) exist in `cli/autopilot_driver/`)
- [x] `plugin/README.md` and `plugin/skills/autopilot/references/driver.md`: describe the bridge in one short paragraph and name the stories that remove it (7 for the driver, 8 for the plugin) (done: one paragraph in the `Install` part of the README and one in `Code Layout` of `driver.md`)
- [x] `plugin/README.md` install lines: a marketplace install takes only `plugin/`, so the driver in `cli/` is missing. Mark the marketplace commands (`svtlv/autopilot`, `autopilot@svtlv-autopilot`) as not yet available until story 8. Add checkout instructions: clone the repository and run `claude --plugin-dir ./plugin`, with the driver found at `../cli/autopilot.py`. Check that `test_autopilot_release` still passes. (done: the `Install` part has the status note, `Install from a checkout` with `claude --plugin-dir ./plugin`, and `Install from the marketplace (not yet available)`; the local development line names `./plugin`; 219 tests of the release, layout, import, bridge, validate and run_tests files pass)
- [x] mark story 1 in the step table of `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` only if the runner of the epic does not do it (skipped: the driver does it; `design merge` renders the story table with the story `done` and commits it)

## Post-Completion

- Open the pull request. CI must pass `scripts/validate_plugins.py` and `scripts/run_tests.py --all --retries 2` on Ubuntu, macOS and Windows. If a test fails only on one system (for example the hook test on Windows), fix the test or the path in a new commit.
- Check by hand that `claude --plugin-dir ./plugin` loads the plugin in a checkout (the bridge works only there). No tag and no release come from this story.

# Make the CLI run on its own (Story 7)

## Overview
Story 7 of the epic `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md`. After this story, `cli/` runs alone. The driver reads no file of `plugin/`. The bridge of story 1 (`cli/autopilot_driver/bridge.py`) goes away for the driver. The CLI has its own version file, its own launchers (`autopilot` and `autopilot.cmd`), and messages that name no plugin file.

Settled in this plan:

| Question | Answer |
|---|---|
| Epic question 4: which messages stay when no plugin exists? | Each message names a CLI command, or it carries its short text. No message names a plugin file or a skill. Long text prints from the CLI data with the new command `autopilot guide <topic>`. Topics: `decision-model` and `design-format`. |
| Epic question 5: does the launcher need its own override variable? | No. The launcher uses its own real path. It adds no variable. `AUTOPILOT_CLI` stays the runner override. |
| Where do the data files live? | In `cli/autopilot_driver/data/`, inside the package. A copy of `cli/` alone then holds them. |
| What are the "config templates"? | The Python-built `autopilot_template` and the runner and router templates (dumped by the tools) read no plugin file. The files that the driver reads from the plugin are only the decision model, the wrapper assets and the manifest and `SKILL.md` for the version. A test that runs from a copy of `cli/` proves this. |
| What does the decision job hold? | `job.md` holds the text of the decision model. The model needs no path outside its job. `design-format.md` also moves to the data. The job of each design event (`design-prompt`, `design-format`) holds its text in a section "The Design Format". The job gives no `guide` command to the model: the text is already in the job, so the model never reads it twice. `autopilot guide` is for users and for the plugin documents only. |
| What is the CLI version now? | The file `data/VERSION` holds `1.0.0`. Story 14 only checks it. No tag is pushed. |

## Context
- Files involved:
  - `cli/autopilot_driver/bridge.py` (removed), `common.py`, `decidejob.py`, `templates.py`, `configchanges.py`, `watchdogjob.py`, `hooks.py`, `cli.py`
  - the moved data: `plugin/skills/autopilot-design/references/decision-model.md`, `plugin/skills/autopilot-design/references/design-format.md`, `plugin/skills/autopilot-setup/assets/*`
  - the messages in `setupcli.py`, `tools.py`, `flowtext.py`, `recover.py`, `changes.py`, `resumematch.py`, `doctor.py`, `hooks.py`, `gate.py`, `runcmd.py`, `proberesume.py`, `sessions.py`, `templates.py`
  - the plugin documents that name the moved files (`plugin/skills/autopilot/SKILL.md` line 40, `autopilot-design/SKILL.md` lines 41, 62, 63, 137 and 160, `autopilot-setup/SKILL.md` line 52, `autopilot/references/plan-revision.md` line 108, `orchestrator.md`, `driver.md` lines 9, 1626, 2426, 2449 and 2662, `plugin/README.md`)
  - tests: `tests/test_autopilot_bridge.py`, `test_autopilot_layout.py` (`SKILL_PATH_RE` checks that each backticked `references/` path exists), `test_autopilot_wrapper.py`, `test_autopilot_decision_job.py`, `test_autopilot_changes.py`, `test_autopilot_watchdog_job.py`, `test_autopilot_import.py`, `scripts/run_tests.py`
- Related patterns: `AGENTS.md` ("Large Helper Scripts", "Autopilot Test Isolation", "Plan Rules"). `common.atomic_write` for state writes. The Code Layout diagram and table in `plugin/skills/autopilot/references/driver.md` list each new module.
- Dependencies: stories 5 and 6 (merged). Story 8 changes `plugin/hooks/hook.sh` and the `AP` rows of the skills. This story leaves them, and it keeps the plugin-side path tests.

## Development Approach
- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next one.
- **Plan rule for every task:** a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- **Side findings:** fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`), add one index line, and do not fix it.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task.** After each task run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run once in the verify task.
- The CLI keeps Python 3.9+ and the standard library only.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Package the data and remove the bridge

**Files:**
- Create: `cli/autopilot_driver/resources.py`, `cli/autopilot_driver/data/VERSION`
- Move (`git mv`): `plugin/skills/autopilot-design/references/decision-model.md` to `cli/autopilot_driver/data/decision-model.md`; `plugin/skills/autopilot-design/references/design-format.md` to `cli/autopilot_driver/data/design-format.md`; `plugin/skills/autopilot-setup/assets/*` to `cli/autopilot_driver/data/assets/`
- Modify: `decidejob.py`, `templates.py`, `configchanges.py`, `watchdogjob.py`
- Delete: `cli/autopilot_driver/bridge.py`
- Modify tests: `tests/test_autopilot_bridge.py` (rename the plugin-side classes `DriverPath` and `Hook` to `tests/test_autopilot_plugin_path.py`; story 8 removes it), `test_autopilot_wrapper.py`, `test_autopilot_decision_job.py`, `test_autopilot_changes.py`, `test_autopilot_watchdog_job.py`

- [x] add `resources.py`: it imports nothing from the package. It names `DATA`, `read_text(name)`, `asset(name)` and `cli_version()` (reads `data/VERSION`, one line, three numbers). Add it to the Code Layout of `driver.md` at the lowest import level
- [x] move the files with `git mv`; write `1.0.0` in `data/VERSION`
- [x] `decidejob`: `build_job` puts the decision-model text in the job, in the section "The Decision Model" (no path to read). A design event (`design-prompt`, `design-format`) also gets the text of `design-format.md` in the section "The Design Format". The command lists of the events stay as they are: no `guide` command (Task 3 relies on this). A missing data file gives the reason `no-skill` as now. Remove `plugin_roots`, `ROOT_VARS` and `skill_path`
- [x] `templates.write_wrapper` reads `resources.asset(...)`. `configchanges.autopilot_version` and the watchdog version read `resources.cli_version()`. Drop the manifest and `SKILL.md` readers (`MANIFEST`, `SKILL`, `SKILL_VERSION`). Rename `watchdogjob.plugin_version` to `cli_version`
- [x] check that the job text passes `decidejob.secret_in` (no secret-like line in the two texts)
- [x] update the tests: the wrapper, the decision job (the text is in `job.md`; a missing data file gives `no-skill`), the version reads, and the watchdog version patch. Keep the plugin-side hook and driver-path tests in the renamed file. Add a test that no module of `cli/` names `plugin` as a path
- [x] run the tests of the changed modules (done: the layout, wrapper, decision job, changes, watchdog job, plugin path, resources, import, agents md, release and validate tests pass; `tests.test_autopilot_resources` holds the moved wrapper tests and the no-plugin-path scan. The plugin docs that named the moved files now say "the decision-model text of the CLI" and "the design-format text of the CLI", with no `AP guide`: Task 3 adds the command and the final wording)

### Task 2: The CLI version and its agreement tests

**Files:**
- Modify: `cli/autopilot_driver/cli.py`, `tests/test_autopilot_import.py` (the two existing version tests)
- Create: `tests/test_autopilot_version.py`

- [x] add `autopilot --version`: it prints `autopilot <version>` from `resources.cli_version()` and exits 0 (document it in `driver.md`)
- [x] add a test that the version file has the form `N.N.N` and that `--version` prints it
- [x] add the tag test: a helper takes a tag `vN.N.N` and compares it with the CLI version. Unit cases use a Git repository in a `mkdtemp` folder (a matching tag, a different tag, a malformed tag). The real check reads `git tag --points-at HEAD --list 'v*'` (and `GITHUB_REF_NAME` when it starts with `v`) and is a pass when no such tag exists (done: `tests/test_autopilot_version.py`; it also skips `GITHUB_REF_NAME` when `GITHUB_REF_TYPE` is `branch`, so a branch named `v...` is no tag)
- [x] re-aim the two tests that exist in `tests/test_autopilot_import.py` (`test_both_manifests_have_the_version` and `test_every_skill_has_the_version`, now pinned to `VERSION = '2.2.1'`): they compare the two manifests and the `metadata.version` of the five skills with each other, with no fixed number. A plugin bump then needs no edit in the test. Add no second test and no skill check in `scripts/validate_plugins.py` (it checks only the manifests): the skill check stays in this one place. Remove the `VERSION` constant when no other test uses it
- [x] add one test that `resources.cli_version()` reads only `data/VERSION`: it holds no manifest path, and it returns the value of a `VERSION` file that the test writes in a copy of the data folder. No test compares the CLI version with the plugin version (the two lines stay separate); this is a rule of the design, with no scan of the test files
- [x] run the tests of the changed modules (`tests.test_autopilot_version`, `tests.test_autopilot_import`) (done: version, import, layout, resources, cli, agents md, release, run_tests, validate_plugins and watchdog job tests pass)

### Task 3: The `guide` command and the plugin reads the data through it

**Files:**
- Create: `cli/autopilot_driver/guide.py` (the topics and their print; it imports only `resources`)
- Modify: `cli/autopilot_driver/cli.py` (the command `guide`), `resources.py`
- Modify: `cli/autopilot_driver/data/decision-model.md` (its pointers to `design-format.md`, `driver.md` and `recovery.md`)
- Modify: `plugin/skills/autopilot/SKILL.md` (line 40), `plugin/skills/autopilot-design/SKILL.md` (lines 41, 62, 63, 137, 160), `plugin/skills/autopilot-setup/SKILL.md` (line 52), `plugin/skills/autopilot/references/plan-revision.md` (line 108), `orchestrator.md` (the job events: change any path to a moved file), `driver.md` (lines 9, 1626, 2426, 2449, 2662), `plugin/README.md`
- Modify tests: `tests/test_autopilot_layout.py`, `tests/test_autopilot_decision_job.py`

- [x] `guide.py` and `autopilot guide`: with no topic it lists the topics. `autopilot guide decision-model` and `autopilot guide design-format` print the data file. An unknown topic is an error with the list. The wrapper assets are no topic: `AP install-wrapper` installs them
- [x] decision-model pointers: the job already holds the design format (Task 1), so the command `guide` is not in any job command list. In the text, replace "`design-format.md` (the folder of this file)" (event `design-format`, and the conversion step of the event `design-prompt`) with "the section 'The Design Format' of this job". Replace the opening pointer to `driver.md` (line 9) with no pointer: the sentence describes the decision model, and the job holds its text
- [x] the pointer to `recovery.md` ("Flows, Workers and Conflicts", event `merge-conflict`, line 354): copy two rules into the event text and drop the rest of that section. Copied: (1) the model merges `epic/<slug>` into the story branch, resolves the files and publishes again, then the conductor runs `design merge` again (the row of `design merge` with `conflicts`); (2) when a conflict has no safe solution, the model gives up with one question and never takes one side of a conflict without a check. Dropped: the chat recovery rows (`flow recover`, `QUIET WORKER`, `LOST session`, the retry of a failed story, the 3 recovery rounds). A decision model never does them. The text of the event `merge-conflict` already holds steps 1 to 5 of the first rule, so only the second rule is new text
- [x] search the data file for each other mention of `driver.md`, `recovery.md`, `orchestrator.md` or `references/`: remove it, or replace it with its short rule. The plugin side lines 1626 and 2662 of `driver.md` stay documents that name "Event `plan-prompt`" and "Event `plan-change`" with `AP guide decision-model`. The data file ends with no mention of a plugin file
- [x] in the plugin documents, replace each path to the moved files with `AP guide decision-model` or `AP guide design-format`. In `driver.md` line 2426, the "Skill Text" row of the job file now says that `job.md` holds the decision-model text ("The Decision Model", and "The Design Format" for a design event). In `driver.md` line 2449, remove the plugin-root lookup (`PLUGIN_ROOT`, `CLAUDE_PLUGIN_ROOT`): a missing data file still gives the reason class `no-skill`. In `autopilot-setup/SKILL.md` line 52, name the wrapper templates as packaged in the CLI and installed by `AP install-wrapper`, with no `assets/` path. Remove the moved files from the path tables and from the `SKILL_PATH_RE` checks that name them
- [x] add `guide` to the Commands table of `driver.md` (the layout test checks that each command is documented), and add `guide` to the Code Layout diagram and table of `driver.md` at its import level (it imports `resources` only)
- [x] re-aim the layout tests: the test-only-hook scan reads the data folder, and `decision-model.md` is read from `cli/autopilot_driver/data/`
- [x] test `guide` (list, each topic equals its file, unknown topic). Test that the decision-model and design-format texts name no plugin file. Check the new rules against the tests of the events: the job of `merge-conflict` holds the rule "never take one side" and no `recovery.md`, and the job of `run-failed` names no plugin file (both are in `STORY_EVENTS` of `SkillTextTest`; extend that test, do not add a copy)
- [x] run the tests of the changed modules (done: the guide, decision job, layout, design, resources, cli, import, version, wrapper, changes, watchdog job, plugin path, agents md, release, run tests and validate tests pass; `tests/test_autopilot_design.py` pointed to the old path of `design-format.md`: fixed. `design-format.md` says "the event `design-format` of the decision model", with no `guide` command, because a design job holds that text)

### Task 4: Messages name commands, not plugin files

**Files:**
- Modify: the modules named in Context under "the messages", and their tests
- Modify: `tests/test_autopilot_layout.py`

- [x] list each string of `cli/` that names a plugin file (`references/`, a `*.md` of the plugin, "the autopilot-setup skill", "autopilot-plan skill", "autopilot-run skill", "orchestrator", "Staying in Charge") (done: 33 hits; the scan of the layout test now finds only the two allowed names)
- [x] rewrite each one: name the CLI command that does the work, or carry the short text (for example, the install hint of `tools.native_install` names the release download; the limit rule in `flowtext.ASK_LONG` says what to ask). Do not name a command that does not exist yet (`autopilot setup` comes in story 9). The two messages whose only pointer to long text is a skill get these short texts: (done: `common.SETUP_HINT` is the text of `gate.SETUP`; the wrapper templates in `data/assets/` also lost the name `autopilot-setup`; `autopilot-user-agent-names-the-skill` is in the backlog)
  - `gate.SETUP` ("run the autopilot-setup skill") becomes "run `autopilot setup-check` and install each item that it lists". `setup-check` exists now (`setupcli.py`)
  - `hooks.py` line 344 ("autopilot skill: the orchestrator watches its flow") becomes the rule itself: "this chat watches the flow: post each update and show each question to the user"
  - `hooks.py` line 361 ("autopilot-run skill, \"Staying in Charge\"") becomes the rule itself: "this chat stays in charge of the run until its final report: post the updates, then the report"
- [x] update the tests that match the old text (done: `test_autopilot.py`, `test_autopilot_layout.py` and `control.md`; new checks in `test_autopilot_gate.py` and `test_autopilot_lost_report.py`)
- [x] add a layout test: an AST scan of the string constants of `cli/` (not docstrings) finds no plugin file name, no `references/` path and no skill name. The scan has this explicit allowlist, each entry with its reason in the test: (1) `updates.py`: the `User-Agent` value `autopilot-skill`, a name that the release server already sees (a rename is outside this story: record it as a backlog item if wanted); (2) `hostenv.py`: the `HOSTS` table facts `CLAUDE_PLUGIN_ROOT`, `PLUGIN_ROOT` and the host `plugins` folder, because "no other module names a host variable" (AGENTS.md); (3) the names `.claude-plugin` and `.codex-plugin`, and `plugin.json`, only where a module reads a host's installed plugin (a host fact), listed by module and constant. Each other hit fails the test. A new entry needs a reason in the allowlist (done: `MessagesNameNoPluginFile`; it also scans the files of `data/`, and a test checks that each allowlist entry is still used. No module reads a host plugin now, so entry (3) has no module yet)
- [x] write the answer to epic question 4 in the module docstring of `resources.py` (done)
- [x] run the tests of the changed modules (done: the unit run, `test_autopilot` and `test_autopilot_wrapper` pass)

### Task 5: The launchers and the launcher constant

**Files:**
- Create: `cli/autopilot` (POSIX shell, mode 755 in the Git index), `cli/autopilot.cmd`
- Modify: `.gitattributes` (two scoped rules, see below)
- Modify: `cli/autopilot_driver/common.py`, `hooks.py`
- Create: `tests/test_autopilot_launcher.py`

- [x] `autopilot`: resolve its own real path through each link (a portable loop, no `readlink -f`), find a Python 3.9+ (`python3`, `python`, `py -3` on Windows), and run the entry file by its real path: `lib/autopilot.py` beside the launcher when that exists (the archive layout of story 11), else `autopilot.py` beside it (a checkout). No override variable. With no Python 3.9+ it prints the install hint and exits 1 (done: `cli/autopilot`; the real-path loop handles absolute, relative and chained links)
- [x] `autopilot.cmd`: the same by `%~dp0` and the same Python search (done: `cli/autopilot.cmd`, CRLF; its run test is Windows only, so it is not run on this machine)
- [x] line endings and mode: add exactly two rules to `.gitattributes`: `cli/autopilot text eol=lf` and `cli/autopilot.cmd text eol=crlf`. No `*.cmd` rule: `data/assets/codex-agrouter.cmd` stays as it is, because `write_wrapper` converts it to CRLF itself and the wrapper test compares it. The executable bit is a mode of the Git index, not of the disk: set it with `git update-index --chmod=+x cli/autopilot` (a checkout on Windows keeps mode 100755 in the index). A test reads `git ls-files -s cli/autopilot` and checks the mode `100755` (skipped outside a Git checkout). A test of the real execution runs on POSIX only (done: two rules in `.gitattributes`; the index mode is 100755; `LauncherFiles` checks the mode, the rules and `git check-attr`)
- [x] `common.SCRIPT` stays the path of `cli/autopilot.py`. Add `common.LAUNCHER`, which follows the same two layouts as the launcher script: `lib/autopilot.py` has its launcher one folder up (the archive of story 11), and `autopilot.py` has its launcher beside it (a checkout). `LAUNCHER` is `autopilot.cmd` on Windows and `autopilot` elsewhere. A test checks both layouts in a `mkdtemp` folder, so story 11 needs no change here. `hooks.AP` and the text for the user use `LAUNCHER`. `SCRIPT` stays with `sys.executable` (or `console_python()`) in each start of a process (done: `common.launcher_of` and `common.LAUNCHER`; `hooks.AP` is the quoted launcher path; `prog` of the two parsers is `autopilot`)
- [x] add the guard test, with an explicit allowlist of call sites (an AST rule alone cannot see an f-string, an alias or a name that is imported). The test names each use of `SCRIPT` and each use of `LAUNCHER` in `cli/` by module and function, and it fails on a use that the list does not hold. The `SCRIPT` list: `jobs`, `conductlaunch`, `watchdogjob`, `conductor.py` (line 558), `watchdog.py` (line 373), `sessions.py` (line 117: it binds `py, me = sys.executable, str(SCRIPT)`), `qnudge`, `probe`, `docsconfig` (it imports `SCRIPT` by name) and `decidejob.command_line` (an f-string `"{sys.executable}" "{common.SCRIPT}"`). The scan resolves three forms: a `Name` or an `Attribute` of `SCRIPT`, a name that `from ... import SCRIPT` binds, and an f-string part. For each use it requires `sys.executable` or `console_python()` in the same function. The `LAUNCHER` list: `hooks` and the text for the user only, never in an argument list or a call of `subprocess`. A use of `SCRIPT` with `shell=True` or a `.cmd` or `sh` start fails. A new use needs a new entry in the list, with its reason. Add a runtime check that `conductlaunch` and `watchdogjob.own_job()` hand a `.py` file to Python and no launcher (done: `EntryFileGuard` in `tests/test_autopilot_launcher.py`, with scanner self-tests; `EntryFileAndLauncherStaySeparate` is the run time check)
- [x] launcher tests in a `mkdtemp` folder: a copy of `cli/` with a symbolic link to the launcher runs `--version` (skip the link case on Windows); a fake Python 3.8 first on `PATH` is skipped for a 3.9+ one; no Python gives the hint; the `.cmd` test runs on Windows only (done: `LauncherRuns`; the 3.8 case and the no-Python case use their own PATH)
- [x] re-aim the hook text tests that compare `python3 "<SCRIPT>"` with the launcher text (done: `test_autopilot_lost_report`, `test_autopilot_flowwatch` and `test_autopilot_plugin_path`)
- [x] run the tests of the changed modules (done: launcher, layout, hooks, version, import, wrapper, watchdog job and validate tests pass)

### Task 6: The standalone test

**Files:**
- Create: `tests/test_autopilot_standalone.py` (add it to `INTEGRATION` in `scripts/run_tests.py` with its reason: it starts real processes)

- [x] in a `mkdtemp` folder, copy only `cli/` (no `plugin/`, no sibling file; skip `__pycache__`). Use that copy for every command. The test does not import `DRIVER` from `tests/test_autopilot_flows.py` (it points to the repository `cli/autopilot.py`). It sets its own `COPY_DRIVER` (the `autopilot.py` of the copy), runs each child with `[sys.executable, COPY_DRIVER, ...]` and sets `AUTOPILOT_DRIVER_DIR` and `PYTHONPATH` to the `cli/` folder of the copy only. The repository `cli/` is on no path of a child (done: `StandaloneCase` copies `cli/` into a `mkdtemp` folder with `copy_cli`; `COPY_DRIVER` is `self.driver`; `PYTHONPATH` and `AUTOPILOT_DRIVER_DIR` name the copy only, and a test checks that the repository `cli/` is in no value of the child environment)
- [x] the isolation of each child, from "Autopilot Test Isolation" in `AGENTS.md`: its own state folder and the six variables of `tests/temp_home.py` (`HOME`, `USERPROFILE`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR`, `AUTOPILOT_CONFIG` and `CODEX_HOME`, all in its own temporary home; no `CLAUDE_CONFIG_DIR`, no `AUTOPILOT_SESSION`), `AUTOPILOT_LAUNCH_METHOD=popen`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_MIRROR_FENCE` (its own temporary folder), `AUTOPILOT_NET_CHECK=on`, `AUTOPILOT_WAKE=off`, `AUTOPILOT_END_STAGES=off`, `AUTOPILOT_DESIGN=1`, and no `ORCA_AGENT_SESSION_ID`, `ORCA_CLI_COMMAND` or `ORCA_TERMINAL_HANDLE` (and no `orca` on `PATH`). The test imports `tests/autopilot_fence.py` (it sets the variables for its own process) and builds the child environment from `os.environ` after that import. The setup of `tests/autopilot_ready.py` (and `autopilot_ready.NO_SANDBOX_CHECK` when it keeps the real `PATH`) makes `flow start` pass the setup check, so it never refuses as new work. The test needs a fake `claude` and `codex` on `PATH`, as in `tests/autopilot_endtoend.py` (done: `child_env` builds the environment from `os.environ` after the fence import, with its own home from `temp_home.CONFIG_PATHS`, state and mirror-fence folders; `autopilot_ready.tool_path` and `NO_SANDBOX_CHECK`; a fake `claude`, `codex` and `python3` on `PATH`)
- [x] run `autopilot --version` (the launcher of the copy; POSIX only, and the `.cmd` on Windows) and `doctor` from the copy and check the output (done: `TheCopy.test_the_launcher_prints_the_version` runs the launcher of the copy, the `.cmd` on Windows; `test_doctor_runs_from_the_copy`)
- [x] run a flow with the fake runner (`AUTOPILOT_CLI`, as in `tests/autopilot_endtoend.py`): start the flow and check that the run ends (done: `TheRun.test_a_run_of_the_flow_ends`; `flow start --task`, `autopilot_ready.record_kind`, then `run --plan --flow` until `done`)
- [x] a decision job from the copy: the fake runner reads the job file that its prompt names, and the test checks that it holds the text of `data/decision-model.md` of the copy (done: `decide start --event design-format` with a fake `claude` that copies its job file; a line that only the copy of the data holds must be in `job.md`, with the design-format text)
- [x] the checks that need a fake job manager and a patched `watchdogjob.auto_start_allowed` (the `write_wrapper` check and the watchdog job) run in a child process, never in the process of the test. The reason: the repository `autopilot_driver` is already imported in that process, and a second import of the copy under the same name would clash. The test writes one small script in its own folder (not in the copy), and runs it with `[sys.executable, '-I', script]` plus an explicit `sys.path.insert(0, <copy>/cli)` as its first line. The script imports `autopilot_driver` from the copy, asserts `autopilot_driver.__file__` is below the copy, patches `watchdogjob.auto_start_allowed` and the job manager in its own process, and prints one JSON line. The test reads that line. The environment of that child holds the same isolation variables as the other children
- [x] in that child script, `write_wrapper` writes the wrapper files equal to the data files of the copy (after the placeholders), and the watchdog job record names the Python and the `autopilot.py` of the copy (done: `TheChildScript`; the child script is `CHILD`, run by `python -I`)
- [x] the detached conductor: its process command line names the `autopilot.py` of the copy. The test keeps its `Popen` handle and waits for it ("Autopilot Test Isolation") (done: the child script keeps the `Popen` handle of `conductlaunch.start`, reads the command line with `ps` (POSIX), ends the process and waits for it)
- [x] the test deletes only its own folder, and it never touches a real state folder (done: `StandaloneCase` removes only its own `mkdtemp` folder and stops its own sessions through `stop`)
- [x] run the new test file and `tests.test_run_tests` (done: the standalone test passes alone three times; the run tests, layout, agents md and launcher tests pass; the file is in `INTEGRATION`)

### Task 7: Verify acceptance criteria

- [x] run `python3 scripts/run_tests.py` (the unit run) and fix failures (done: 726 tests in 77 files, 3 skipped, 0 failed runs; the skips are Windows only or need `BACKLOG_SOURCE_REPO`)
- [x] run `python3 scripts/run_tests.py --integration` (done: 302 tests in 22 files, 0 failed runs)
- [x] run `python3 scripts/validate_plugins.py` and `claude plugin validate ./plugin` when available (done: both pass; `claude plugin validate` only warns that the plugin has no icon, which is outside this story)
- [x] check that no file of `cli/` reads `plugin/`, and that `grep -rn bridge cli tests` shows no driver bridge (done: `cli/` names `plugin/` only in two docstring lines of `resources.py`; `bridge` is only in `tests/test_autopilot_resources.py`, which checks that `bridge.py` is gone)
- [x] check that the standalone test passes alone (`python3 -m unittest tests.test_autopilot_standalone`) (done: 9 tests pass)
- [x] check the test coverage of the new code (the new modules and the launcher tests) (done: no `coverage` package here, so a stdlib `trace` run counted the lines; every function body of `resources.py` and `guide.py` runs; the only missed lines are module constants that run at import; `common.launcher_of` is run by both layouts of the launcher test)

### Task 8: Update documentation

- [x] `plugin/skills/autopilot/references/driver.md`: Code Layout (each new module, `resources` and `guide`, in the diagram and in the table at its import level, as `AGENTS.md` requires; no `bridge`; the layout test checks them against the imports), the Commands table (`--version`, `guide`), the section on the job text (the text is in `job.md`), the launcher and the two constants (done: the modules, the commands and the job text came with Tasks 1 to 3; this task adds the launchers and the table of `SCRIPT` and `LAUNCHER` to "Code Layout", and `LAUNCHER` to the `common.py` row)
- [x] `plugin/README.md`: the module table and the data files (the text about the bridge and the plugin-next-to-the-driver path for the driver) (done: the module table and the data-file text were already right; this task adds the launchers and `--version` to its Code Layout)
- [x] `AGENTS.md`: the Repository Layout (`cli/autopilot`, `cli/autopilot.cmd`, `cli/autopilot_driver/data/`), the paragraph on `bridge.py`, and the rule on the entry file versus the launcher (done: the layout lists both launchers and `VERSION`; the paragraph on `bridge.py` was already gone; a new rule in "Large Helper Scripts" says that a process starts the `.py` entry file and a launcher is only for the user and for text)
- [x] list each recorded backlog item in `docs/backlog/README.md` (done: the one item of this story, `20261216-autopilot-user-agent-names-the-skill.md`, is index line 68; a check found no file of `docs/backlog/` that the index leaves out)

## Post-Completion
- Story 8 removes the plugin-side path tests (`tests/test_autopilot_plugin_path.py`) and the `AP` rows with the driver path.
- Story 13 handles the old watchdog job that holds version 2.2.1.
- The owner pushes the tag `v1.0.0` after the merge. No story pushes it.

# Story 2: Agent context: AGENTS.md, CLAUDE.md and the doc settings

## Overview

Complete the `AGENTS.md` that story 1 seeded. Add `CLAUDE.md`, which includes `AGENTS.md`. Pass `AGENTS.md` as a `--doc` to the plan runner (`claude_args` in `.ralphex/config`) and to the Codex wrapper. A new test checks the three links and checks that each path named in `AGENTS.md` exists.

Settled question 2 (which `cc-stuff` rules does `AGENTS.md` drop): take the proposed default. `AGENTS.md` drops the rules of other plugins and the marketplace registry rules: "Marketplace Registry", "Adding a New Plugin", "Plugin Naming", "Optional Plugin Dependencies" and the `partner-agents` row of the helper-script table. The seeded file already drops them. Both marketplace files stay in the layout tree. Story 8 finishes them and updates `AGENTS.md` then.

Rules for every task:
- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of `AGENTS.md`.
- Side findings: fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) and do not fix it.

## Context

- Files involved:
  - `AGENTS.md`: seeded in story 1 (123 lines). It has the layout, the Python version, path portability, large helper scripts (the driver rules), test isolation, test commands and local plugin testing.
  - Missing from `AGENTS.md`, compared with the rules of `cc-stuff` at 05cea83: the skill conventions and the plan rules of this epic.
  - `.ralphex/config`: `claude_args` has `--doc=README.md` only.
  - `.ralphex/scripts/codex-agrouter.sh`: the `docs=( 'README.md' )` array of the wrapper. `set-docs` generates it.
  - `cli/autopilot_driver/docsconfig.py`: `set-docs` (`AP set-docs --docs F... --doc-dirs D...`) rewrites the `--doc` part of `claude_args` and regenerates the wrapper.
  - `tests/test_autopilot_import.py`: `OUTSIDE_READS` lists each file outside `cli/`, `plugin/` and `tests/` that a test reads. `SCANNED` lists the files that must not name the old repository. `AGENTS.md` is in both, so the new text must not name `cc-stuff`.
  - `tests/test_autopilot_layout.py`: `GUARDED`, `REPORTS`, `WORKER_PHRASES`. The skill conventions name them. It also reads sections of `AGENTS.md`.
  - `tests/test_helper_script_layout.py` and `tests/test_run_tests.py`: read the sections "Large Helper Scripts" and "Running the Tests". Keep both sections as they are.
- Related patterns: story 1 plan `docs/plans/completed/20261215-import-the-code-and-the-tests-and-run-ci.md`. `CLAUDE.md` of `cc-stuff` is `# Shared repository instructions` and `@AGENTS.md`.
- Dependencies: story 1 (merged). No new tool. The wrapper comes from the template of the driver, not from a hand edit.

## Development Approach

- **Testing approach**: Regular (content first, then the test that checks it).
- Complete each task fully before the next one.
- Run only the test files of the changed modules after each task (`python3 -m unittest tests.test_<module>`). Run the unit run (`python3 scripts/run_tests.py`) once, in the last verify task.
- **CRITICAL: every task MUST include new or updated tests**
- **CRITICAL: all tests must pass before starting the next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Complete AGENTS.md

**Files:**
- Modify: `AGENTS.md`
- Create: `tests/test_agents_md.py`

- [x] compare `AGENTS.md` with `git -C ~/Projects/cc-stuff show 05cea83:AGENTS.md` (read only): check that each autopilot rule of the source is present, with the corrected path (`cli/`, `plugin/skills/autopilot/references/...`), and that the five dropped sections are absent
- [x] add the section `## Skill Conventions`, moved from "Skill Writing Conventions" with corrected paths: third-person description with trigger phrases, imperative body, lean `SKILL.md` (1,500–2,000 words) with detail in `references/`, progressive disclosure, user-invoked skills (`argument-hint`, `allowed-tools`, version under `metadata`, no dependence on the Skill or AskUserQuestion tool), host capabilities
- [x] keep the two rules of the old "(autopilot)" labels in that section, and drop the label text "(autopilot)": each new report goes in "Reports for the User" of `plugin/skills/autopilot/references/report.md` and in `REPORTS` of `tests/test_autopilot_layout.py`; each new `.md` under `plugin/skills/` goes in `GUARDED` of the same test, and no guarded doc names the old worker path (`WORKER_PHRASES`). Write each path with the corrected prefix: `plugin/skills/`, never `autopilot/skills/`
- [x] add the section `## Plan Rules` with the two rules of this epic: the `mktemp -d` test rule (a test uses its own new folder from `mktemp -d`, and never deletes or writes the autopilot state folder, a flow file or another worktree) and the side-finding rule (fix a small issue inside the scope now; record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it). The index line is needed because `test_autopilot_release` reads that index
- [x] do not add `CLAUDE.md` to the layout tree in this task: Task 2 creates the file and adds the tree line. Keep the name `cc-stuff` out of the file (the old-name scan reads it)
- [x] write tests: new `tests/test_agents_md.py` with a checker function `missing_paths(text, root)`. It reads the backtick spans and the layout tree of the text. It takes a span as a path when it has no space, `<`, `>`, `*`, `$` or `~`, and starts with a top-level folder of this repository (`cli/`, `plugin/`, `tests/`, `scripts/`, `docs/`, `.github/`, `.agents/`, `.claude-plugin/`, `.ralphex/`, `.autopilot/`) or is a root file. A bare file name passes when a file of that name exists in the repository. Check a bare name only when it ends in `.py`, `.md` or `.sh` (`driver.md`, `bridge.py`); skip other names, such as the state files `flow.json`, `session.json` and `conductor.json`, which are not in the repository. The tree check builds each path from the indentation. The tests: the real `AGENTS.md` has no missing path; the two new sections exist and name `mktemp -d` and `docs/backlog/`; a checker run on a text in a new `tempfile.mkdtemp` folder reports a missing path
- [x] run `python3 -m unittest tests.test_agents_md tests.test_helper_script_layout tests.test_autopilot_layout tests.test_run_tests`; fix a path in `AGENTS.md` that the check finds missing (a small side issue inside the scope); record any other real issue in `docs/backlog/`

### Task 2: Add CLAUDE.md

**Files:**
- Create: `CLAUDE.md`
- Modify: `AGENTS.md`, `tests/test_agents_md.py`, `tests/test_autopilot_import.py`

- [x] create `CLAUDE.md` with the title `# Shared repository instructions` and the line `@AGENTS.md`
- [x] add `CLAUDE.md` to the layout tree of `AGENTS.md` (`# Includes AGENTS.md`), now that the file exists
- [x] add `CLAUDE.md` to `SCANNED` and to `OUTSIDE_READS` in `tests/test_autopilot_import.py` (reason: `test_agents_md` reads it)
- [x] write tests: in `tests/test_agents_md.py`, `CLAUDE.md` exists and holds the line `@AGENTS.md`; it holds no other rule text (it only includes `AGENTS.md`)
- [x] run `python3 -m unittest tests.test_agents_md tests.test_autopilot_import`

### Task 3: Pass AGENTS.md to the runner and to the Codex wrapper

**Files:**
- Modify: `.ralphex/config`, `.ralphex/scripts/codex-agrouter.sh`, `tests/test_agents_md.py`, `tests/test_autopilot_import.py`

- [x] first try the command in a new `mktemp -d` folder: `git init` there, copy only `.ralphex/config` and `.ralphex/scripts/` (not the `progress/` logs), `README.md` and `AGENTS.md`, and run `python3 <worktree>/cli/autopilot.py set-docs --docs README.md AGENTS.md` from that folder. Set `HOME`, `USERPROFILE`, `CODEX_HOME`, `AGROUTER_CONFIG_DIR`, `RALPHEX_CONFIG_DIR` and `AUTOPILOT_CONFIG` to paths in the folder, `AUTOPILOT_STATE_DIR` to a new folder in it, `AUTOPILOT_MIRROR_FENCE` to the folder, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_NET_CHECK=on` and `AUTOPILOT_WAKE=off`, and unset `ORCA_AGENT_SESSION_ID`, `ORCA_CLI_COMMAND` and `ORCA_TERMINAL_HANDLE`
- [x] check the result of that trial: `claude_args` holds `--doc=README.md --doc=AGENTS.md` before ` -- `, the wrapper `docs` array holds both files, and the rest of the wrapper is the same as before
- [x] run the same command in this repository, with the same variables (state folder, mirror fence and temporary home in a new `mktemp -d` folder), so that the real state folder and the shared mirror stay untouched. Do not edit `.ralphex/config` or the wrapper by hand. Save the output of `git diff` (or the hashes of both files) after the first run. Run it a second time: the output of `git diff` (or the hashes) is the same as the saved one, so the command changes nothing more
- [x] write tests: in `tests/test_agents_md.py`, `.ralphex/config` names `--doc=AGENTS.md` in `claude_args` before ` -- ` (use `docsconfig.claude_docs`), and the `docs=( ... )` array of `.ralphex/scripts/codex-agrouter.sh` names `AGENTS.md`
- [x] add `.ralphex/config` and `.ralphex/scripts/codex-agrouter.sh` to `OUTSIDE_READS` (reason: `test_agents_md` reads them)
- [x] run `python3 -m unittest tests.test_agents_md tests.test_autopilot_import tests.test_autopilot_wrapper`; check that `git status` shows only the files of this story (no state folder, no `__pycache__`)

### Task 4: Verify acceptance criteria

- [x] check the done criteria: `CLAUDE.md` includes `AGENTS.md`; `.ralphex/config` and the wrapper pass `AGENTS.md`; the path check passes
- [x] run `python3 scripts/validate_plugins.py`
- [x] run the unit run once: `python3 scripts/run_tests.py` (do not run `--all` or `--integration`; CI runs them on the pull request)
- [x] run `git status`: nothing unwanted, and `~/.local/state/autopilot` and `~/.config` did not change in this story

### Task 5: Update documentation

- [x] update `README.md` only if it lists the files of the root folder (add `CLAUDE.md`); otherwise leave it (skipped - README does not list root files)
- [x] update the part of `AGENTS.md` that names the files and checks of this story (the layout tree and "Running the Tests" list `tests/test_agents_md.py` and its check); keep the section titles that other tests read
- [x] run `python3 -m unittest tests.test_agents_md` again after the edit

## Post-Completion

- Story 4 changes `AGENTS.md` after this story, so the path check of this story must stay green there.
- Story 8 finishes the marketplace files and the layout of `plugin/`, and updates `AGENTS.md` for them.

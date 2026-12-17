# Story 8: The plugin calls the installed CLI

## Overview

The skills and the hooks of the plugin stop using the driver path in `cli/`. They call the installed `autopilot` command. The plugin finds that command with one finder script. The script keeps the safety rules of `toolcheck.lookup`: it never runs a file of the checkout. It also checks the installed CLI against the version range that the plugin accepts.

The story also does these things:
- It registers the `session-start` hook for both hosts.
- It finishes the one-plugin marketplaces and `validate_plugins.py`.
- It adds the contract test and the Git marketplace fixtures.
- It makes the layout of the progress messages clear (user changes c1 and c2): the skills say it, the CLI prints it, and the Stop hook checks it.

Answers to the open questions of this story:

| # | Answer |
|---|---|
| 6 | `hook.sh` only finds a Python and starts `plugin/scripts/find_cli.py run hook <event>`. The finder searches the absolute `PATH` folders. On Windows it tries `autopilot.cmd`, `.exe`, `.bat` and `.com` in each folder. Then it searches the install folders of the scripts: `~/.local/bin` and `%LOCALAPPDATA%\Programs\autopilot`. It uses the exclusions of `toolcheck.lookup` in all places (a relative or empty `PATH` entry, a folder in the repository, a link into the repository, the current folder on Windows). It starts the CLI itself with `subprocess` and the absolute path. The shell never sees a path. |
| 7 | Register `session-start` for both hosts. Claude Code and Codex both have the `SessionStart` event with the same input schema. A test checks `hooks.json`, runs `hook.sh session-start` with a fake `autopilot`, and checks the `SessionStart` output of the real CLI hook. No host can fire the event in CI, so a hand check of each host goes into the manual notes (Post-Completion). |
| 8 | One data file: `plugin/scripts/cli-versions.json` (`{"cli": ">=1.0.0,<2.0.0"}`). The finder reads it. Skills read it only through the finder. |
| 16 | The host commands work with no login, checked by hand on 2026-12-16 (Claude Code 2.1.346, Codex 0.177.4, isolated `HOME`, `CLAUDE_CONFIG_DIR` and `CODEX_HOME`). Claude: `claude plugin marketplace add <path>`, `claude plugin install`, `claude plugin marketplace update`, `claude plugin update`. Codex: `codex plugin marketplace add`, `codex plugin add`, `codex plugin marketplace upgrade`. Codex accepts a Git marketplace only as an owner/repo or a Git URL, and it rejects `file://` and a local path for `upgrade`. So the fixture sets `GIT_CONFIG_GLOBAL` in the temporary home with `url.<file:///fixture/>.insteadOf = https://git.test/`. Then `codex plugin marketplace add https://git.test/<repo>` is a Git marketplace, and `upgrade` also updates the installed plugin. A host command that is not on `PATH` skips its test locally. In CI, the install step pins both host CLIs (`@anthropic-ai/claude-code@2.1.346`, `@openai/codex@0.177.4`) and a check step prints which hosts ran ("Task 7"). |
| c1/c2 scope | The update block holds the progress lines of one `flow next` return: the `updates`, the `ACCOUNT CHANGED` block of `switches`, the `Story N: a → b` lines of `steps_changed`, and the `•`, `⏩` and `⏱` lines of `closed`. A `⏸` line is already an update. An action line stays outside the block, as plain text: the head line, `FLOW ...`, `LOST`, `QUIET WORKER`, the wake lines (`LIMIT`, `LONG LIMIT`, `WAKE`), `!`, `NO NEWS`, `FLOW done` and `next:`. The chat acts on these and may name them in its sentences. The Stop hook checks the same set (one line for each item: the first line of an update, the head line of a switch). |

## Context

- Files involved:
  - Plugin: `plugin/hooks/hook.sh`, `plugin/hooks/hooks.json`, `plugin/skills/*/SKILL.md` (the `Driver` rows and the `AP` text), `plugin/skills/autopilot/references/{orchestrator,monitoring,control,driver,hosts,windows,preflight}.md`, `plugin/skills/autopilot-setup/references/{install,tool-check}.md`, `plugin/README.md`, both `plugin.json`, `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json`
  - CLI (for c2): `cli/autopilot_driver/flowtext.py` (`flow_text`), `cli/autopilot_driver/watch.py` (`next_text`, `note_to_post`), `cli/autopilot_driver/hooks.py` (`last_message`, `unposted_updates`, `cmd_hook`)
  - Checks: `scripts/validate_plugins.py`, `.github/workflows/tests.yml`, `AGENTS.md`
  - Tests: `tests/test_autopilot_plugin_path.py` (this story removes it, as its header says), `tests/test_autopilot_layout.py`, `tests/test_validate_plugins.py`, `tests/test_autopilot_hosts.py`, `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot_version.py`, `tests/test_agents_md.py`, `scripts/run_tests.py` (`INTEGRATION`)
- New files: `plugin/scripts/find_cli.py`, `plugin/scripts/cli-versions.json`, `tests/test_plugin_find_cli.py`, `tests/test_plugin_calls_cli.py`, `tests/test_plugin_contract.py`, `tests/test_plugin_marketplace.py`
- Related patterns:
  - `toolcheck.lookup`, `held_back`, `off_limits` and `toolcheck.Host` in `cli/autopilot_driver/toolcheck.py`
  - the test fences (`tests/autopilot_fence.py`, `tests/temp_home.py`)
  - `GUARDED`, `REPORTS` and `WORKER_PHRASES` in `tests/test_autopilot_layout.py`
- Dependencies: none new. The finder uses the standard library only and runs on Python 3.9. A layout test parses it as 3.9, as it does for the driver.
- Not in this story: the plugin version stays 2.2.1 (story 14 sets 2.3.0). The setup skill changes only in the step that guides the CLI install or upgrade (story 9 does the rest). The backlog item `20261207-autopilot-session-start-hook` has no file in `docs/backlog/` (it did not move), so this story only does its work.
- The manifests already use `homepage` and `repository` of this repository, and the marketplaces are already named `svtlv-autopilot` with `./plugin` sources. Task 7 only checks and finishes them.

## Development Approach

- **Testing approach**: Regular (code first, then tests), except task 3, where the finder tests come first (TDD) because the lookup rule is a security rule.
- Complete each task fully before moving to the next.
- **CRITICAL: every task MUST include new/updated tests.**
- **CRITICAL: all tests must pass before starting next task.**
- **Test rule for every task**: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A test that starts the driver also follows "Autopilot Test Isolation" in `AGENTS.md` (the fence import and the isolation variables).
- After each task, run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run (`python3 scripts/run_tests.py`) once, in the last verify task. Do not run `--all` or `--integration` locally.
- Side findings: fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The CLI prints the update lines as one text block, and the Stop hook checks the block (c2)

**Files:**
- Modify: `cli/autopilot_driver/flowtext.py`, `cli/autopilot_driver/flowwatch.py`, `cli/autopilot_driver/watch.py`, `cli/autopilot_driver/hooks.py`
- Modify: `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot.py` (the files that test `flow_text`, `next_text` and the Stop hook; find them with `grep -n "to-post\|unposted\|next_text\|flow_text" tests/*.py`)

- [x] add one helper that makes the update block. Input: the update lines. Output: a marker line `----- update lines to post (post this block as is in the last message, then add 1 to 3 short plain sentences below it; a question stays last) -----`, a fenced `text` block with all lines in order (the full lines, also the `Plan:` and `Done:` lines), and a marker line `----- end of update lines -----`. The fence is longer than any run of backticks in the lines
- [x] decide the lines of the block (answer "c1/c2 scope" above): add `progress_lines(out)` to `flowtext.py`. It returns the lines in the print order: the `switchreport.block_lines` of `switches`, then `out['updates']`, then the `Story N: a → b` lines of `steps_changed`, then the `•`, `⏩` and `⏱` lines of `closed`. It also returns the lines to check: the first line of each update, the head line of each switch, and each other line as it is. `flow_text` prints the block at the place of the `switches`, `updates`, `steps_changed` and `closed` lines. The action lines (head, `FLOW ...`, `LOST`, `QUIET WORKER`, the wake lines, `!`, `NO NEWS`, `next:`) stay plain, in their old order. The question form stays the last block
- [x] `next_text` does the same for its `updates`, except for `next --worker`: a worker posts nothing and keeps the plain lines
- [x] keep `--json` output and its fields unchanged. Keep `note_to_post` for `next` (it stores the first line of each update). For `flow next`, `FlowWatch.commit` in `flowwatch.py` stores the lines to check from `progress_lines`, not only `self.updates`, so the Stop hook checks every line of the block
- [x] hooks: keep the raw (multi-line) text of the last message. `last_message` stays as `one_line(raw)`. Add a scanner for fenced code blocks (a fence of 3 or more backticks or `~`, closed by the same character with the same length or longer, an indent of up to 3 spaces). A line counts as in a block when it is inside the body of one block of the last message
- [x] `unposted_updates` returns two groups: lines missing from the message, and lines present but outside every block. Keep the one-time rule: the check clears `to-post.json` before it decides, so a chat cannot get stuck. Keep the `stop_hook_active` bypass. A message may hold more than one block: it passes when each line is in some block
- [x] `cmd_hook`: a missing line gives the existing block reason. A line outside a block gives a new reason: post the lines again in one `text` block, as the last message, with no tool call after it
- [x] tests: `flow next` and `next` print the block between the two markers inside one fence, and their JSON stays the same; lines in a block pass; lines as normal text are stopped once, and the next check passes; missing lines are stopped once; a message with two blocks passes when all lines are in blocks; a line with backticks gets a longer fence; a host with no way to see the chat fails open; a `flow next` return with a `Story N: a → b` line, a `⏱` line and an `ACCOUNT CHANGED` block holds them all in the block, an action line (`LOST`, `NO NEWS`) stays outside it, and the Stop hook stops once when a `⏱` line is outside a block
- [x] run `python3 -m unittest tests.test_autopilot_flowwatch tests.test_autopilot` and the other test files of the changed modules - must pass before task 2

### Task 2: The layout of the progress messages in the skills (c1)

**Files:**
- Modify: `plugin/skills/autopilot/references/orchestrator.md` ("Watch the Flow"), `plugin/skills/autopilot/SKILL.md` ("Step 5 - Watch and Relay"), `plugin/skills/autopilot/references/monitoring.md` ("Update Formats"), `plugin/skills/autopilot/references/control.md` (the `Stop` hook row), `plugin/skills/autopilot/references/driver.md` (`flow next`, `next` and `hook` rows)
- Modify: `tests/test_autopilot_layout.py`

- [x] in the text above the table and in the first table row of "Watch the Flow": the chat posts all update lines of one `flow next` return exactly as written, in order, inside ONE fenced `text` code block. It adds 1 to 3 short plain sentences below the block: what it means, what comes next, and whether a question is open. A question still comes last. Replace "Post nothing else for it"
- [x] make the table agree with the block scope (answer "c1/c2 scope"): the rows `Story 3: UserService: planning → running`, `• Change ...`, `✓ Change ...`, `✗ Change ...`, `⏱ ...`, `⏩ ...`, `ACCOUNT CHANGED ...` and `⏸ ...` say "Post it in the block, with the other update lines" and no longer "as one line". The rows of the action lines (`LOST`, `QUIET WORKER`, `LIMIT`, `WAKE`, `FLOW ...`, `NO NEWS`, `waiting for you`) keep their actions and say that the line is outside the block
- [x] show one example in `orchestrator.md`: the block with two update lines (one is a `Story N: a → b` line), then two plain sentences, then a question
- [x] say that `flow next` prints the lines already in this block between two marker lines, with one instruction line, and that the Stop hook checks the layout once per turn
- [x] `SKILL.md` Step 5: the same rule in two or three sentences
- [x] `monitoring.md` "Update Formats": replace "Add no text around the block" with the rule that 1 to 3 short plain sentences go below the block, and that nothing goes above it. Keep "Never rewrite an update line into a sentence"
- [x] `control.md` and `driver.md`: describe the new output and the layout check of the Stop hook (one block per turn limit stays)
- [x] tests in `test_autopilot_layout.py`: the table rows for the block lines say "block" and none says "as one line"; the three documents hold the same rule (one `text` block, 1 to 3 sentences below, question last) and `monitoring.md` no longer says "Add no text around the block". Keep the `GUARDED` and word-count checks passing
- [x] run `python3 -m unittest tests.test_autopilot_layout` - must pass before task 3

### Task 3: The finder script and the version range file

**Files:**
- Create: `plugin/scripts/find_cli.py`, `plugin/scripts/cli-versions.json`, `tests/test_plugin_find_cli.py`
- Modify: `tests/test_autopilot_layout.py` (parse `find_cli.py` as Python 3.9), `tests/test_autopilot_version.py` (the range file is valid)

- [x] write the table-driven tests first. One table of cases is built in a temporary tree: an absolute `PATH` folder; a relative entry (`bin`, `.`); an empty entry; a `PATH` folder inside the repository; a file that links into the repository; a folder that links into the repository; the current folder on Windows (`autopilot.cmd`); a command only in the repository. Each case runs through `toolcheck.lookup` and through the finder with an equal `Host`, and the two must give the same path
- [x] implement `lookup(command, host)` in `find_cli.py` with the same rules (standard library only, a small `Host` tuple with the fields of `toolcheck.Host`). Add the install folders after the `PATH` search, with the same exclusions. The repository is the Git root of the current folder (`git rev-parse --show-toplevel`; none when Git fails; the `git` call has a timeout of 2 seconds)
- [x] version check: run only the absolute path from the lookup with `--version`, no shell, a new empty working folder, a timeout of 4 seconds and a `PATH` without the skipped folders (as `toolcheck.child_env`). Parse `autopilot X.Y.Z`. Read the range from `cli-versions.json` and compare numbers (no dependency). Time budget: the hook timeout is 15 s, so one hook call must stay below it: `git rev-parse` (timeout 2 s) + the version run (4 s) leave at least 9 s for the real `hook` call, which has the 2 s sleep of the Stop path. A hook calls only `run`, and a skill calls only `where` (once, then it runs the printed path directly), so no step runs the version check twice
- [x] commands, with their exit codes and messages (one table; the tests check each row):

  | Command | State | Exit | Output |
  |---|---|---|---|
  | `where` | CLI found, inside the range | 0 | the absolute path on stdout, nothing on stderr |
  | `where` | no CLI | 3 | the install message on stderr |
  | `where` | CLI below the range | 4 | the upgrade message on stderr (installed and accepted version) |
  | `where` | CLI above the range | 5 | "the plugin needs a newer version: update the plugin" on stderr (installed and accepted version) |
  | `where` | version line does not parse, or the `--version` run hangs or fails | 6 | "the CLI does not answer `--version`" on stderr |
  | `run ARGS...` | CLI found, inside the range | the exit code of the CLI | its stdout and stderr, with the inherited stdin |
  | `run ARGS...` | no CLI, outside the range, or the check fails | 0 | nothing on stdout and stderr (a hook fails open) |

  The skills read the exit code of `where` and print its stderr to the user. The finder never prints a path of the checkout
- [x] the messages: the install commands per system are fixed text in the finder (Homebrew cask, install script, PowerShell install script, as in `install.md` for agrouter); the repository URL is `https://github.com/svtlv/autopilot`. Each message names the installed and the accepted version
- [x] tests: a fake `autopilot` written into a temporary folder (a `autopilot` script with a `#!` line on POSIX, an `autopilot.cmd` on Windows; one helper in the test file writes the right form) with versions below, inside and above the range, a version line that does not parse, a CLI that hangs (the timeout), a CLI that exits non-zero; each row of the table above; a checkout file named `autopilot` on `PATH` never runs (the file writes a marker; the test checks that the marker is absent); the message holds no path of the checkout; the real CLI of the checkout (`cli/autopilot --version` through `sys.executable cli/autopilot.py`) is inside the range of the file. A link case skips with a reason when `os.symlink` raises `OSError` or `NotImplementedError` (Windows with no link right); the `.cmd` and current-folder cases run on Windows only
- [x] run `python3 -m unittest tests.test_plugin_find_cli tests.test_autopilot_layout tests.test_autopilot_version` - must pass before task 4

### Task 4: `hook.sh` calls the installed CLI, and `session-start` is registered

**Files:**
- Modify: `plugin/hooks/hook.sh`, `plugin/hooks/hooks.json`
- Create: `tests/test_plugin_calls_cli.py` (hook part)
- Modify: `tests/test_autopilot_plugin_path.py`: the `Hook` class (and `working_bash`, `BASH`, `TempCase`, `FlowCase` that it needs) moves into `tests/test_plugin_calls_cli.py` and is rewritten for the new `hook.sh`; delete only the `DriverPath` class here (it tests the old driver path that `hook.sh` no longer uses). The rest of the file goes in Task 5

- [x] `hook.sh`: find a working Python (`python3`, `python`, `py`), find its own folder, then run `"$py" "$root/scripts/find_cli.py" run hook "$event"` with the hook input on stdin. Remove the `../cli/autopilot.py` path. Keep `set -uo pipefail` and the exit code 0 always. Keep `PLUGIN_ROOT` first, then `CLAUDE_PLUGIN_ROOT`, then the own location
- [x] the hook time budget: the hook timeout is 15 s. `hook.sh` adds only one Python start for the finder, and the finder spends at most 2 s (`git`) + 4 s (`--version`) before the real `hook` call ("Task 3"). Add a test that a fake CLI which hangs in `--version` makes `hook.sh` return in less than 8 s, with exit 0 and no output
- [x] `hooks.json`: add the `SessionStart` event with the command `bash "${CLAUDE_PLUGIN_ROOT}/hooks/hook.sh" session-start` and a timeout of 15. Update the `description` text. Both hosts read this one file
- [x] Windows: the hook tests need a working bash, as the old `Hook` class does (`working_bash()`, which skips the class when `bash` is the WSL stub). The fake `autopilot` is an `autopilot.cmd` on Windows and a `#!` script elsewhere (the helper of `tests/test_plugin_find_cli.py`). Link cases skip when the system has no link right
- [x] tests with a fake `autopilot` on `PATH` that records its arguments and its stdin: `hook.sh prompt`, `stop` and `session-start` each call it with `hook <event>` and pass the input; no argument contains `autopilot.py` or a path of `cli/`; with no CLI the hook prints nothing and exits 0; with a CLI outside the range it prints nothing; a checkout file named `autopilot` on `PATH` and a relative `PATH` entry never run; the hook runs from a project folder that holds such a file
- [x] a test of the real CLI: `hook session-start` with a flow that needs a chat prints `SessionStart` output (extend `tests/test_autopilot_hosts.py` only if the existing case does not cover it)
- [x] run `python3 -m unittest tests.test_plugin_calls_cli tests.test_autopilot_plugin_path tests.test_autopilot_hosts` - must pass before task 5 (done without `tests.test_autopilot_plugin_path`: after the `Hook` class moved and `DriverPath` went, nothing was left in that file, so `git rm` removed it here; task 5 only checks that nothing imports it)

### Task 5: The skills call the installed CLI

**Files:**
- Modify: the five `plugin/skills/*/SKILL.md`, `plugin/skills/autopilot/references/{orchestrator,control,driver,hosts,windows,preflight}.md` (`control.md` names `autopilot.py hook` and `hosts.md` names `autopilot.py hook prompt|stop|session-start`), `plugin/skills/autopilot-setup/references/{install,tool-check}.md`, `plugin/README.md`
- Modify: `tests/test_autopilot_layout.py`, `tests/test_plugin_calls_cli.py`
- Delete: `tests/test_autopilot_plugin_path.py` (already removed in Task 4: nothing was left in it after its `DriverPath` and `Hook` classes went; check that no test and no doc still names it)

- [x] replace each `Driver` row and the `AP` definition. The new text: run `python3 <skill-dir>/../../scripts/find_cli.py where` once at the start (`py -3` on Windows, resolved from the active skill folder). On exit 0 `AP` is the printed absolute path (quote it); on another exit, show the message of the finder and stop. Remove each use of `python3 <driver path>`, `cli/autopilot.py` and `../../../cli/autopilot.py` from `plugin/`, including `hosts.md`, `windows.md`, `driver.md` and the README
- [x] the setup skill: change only the step that guides the CLI install or upgrade (stage 3 and `install.md`): the CLI row (Homebrew cask, install script, PowerShell script) and "When the Driver Cannot Start" in `tool-check.md`. Do not change another step of the skill
- [x] the skills keep the rule: when the CLI fails with a Python error, tell the user to update Python to the latest stable version
- [x] add `find_cli.py` and `cli-versions.json` to the docs that list plugin files. Keep `GUARDED` and `REPORTS` tests green
- [x] a test with the fake `autopilot`: for each skill, extract the `AP` commands of its document set, replace `AP` with the fake path from the finder, and check that the skill text names no driver path, `autopilot.py` or `python3 <path>` form (a scan of every `.md` and script under `plugin/`). The scan allows exactly one `python3 <path>` form: the new `AP` step `python3 <skill-dir>/../../scripts/find_cli.py where` (with `py -3` on Windows), and the `find_cli.py run hook <event>` call inside `hook.sh`. Any other `python3 <path>` form fails the scan
- [x] a test of the finder step in each skill: the `where` command works from the skill folder with the real file layout of an installed copy (only `plugin/` in a temporary folder)
- [x] run `python3 -m unittest tests.test_autopilot_layout tests.test_plugin_calls_cli tests.test_autopilot_hosts` - must pass before task 6 (also ran `tests.test_plugin_find_cli`, `test_autopilot_release`, `test_agents_md`, `test_autopilot_import`, `test_validate_plugins` and `validate_plugins.py`: all pass)

### Task 6: The contract test

**Files:**
- Create: `tests/test_plugin_contract.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`, with a reason, only if the file starts real processes and is slow)

- [x] write the scanner first: it reads every `AP <command> ...` and option in the `plugin/` documents (`.md` files and `hook.sh`), and prints the set of (command path, options). Build `CONTRACT` from that real output, not from memory, so the first run of the scanner test passes. The list must cover every command that the documents use, including: `log`, `config-set`, `config-init`, `config-show`, `config-unset`, `config-changes`, `config-summary`, `classifier`, `setup-check`, `layout`, `place`, `notifications`, `notify`, `policy`, `upgrade-wrapper`, `install-wrapper`, `watch-status`, `quota-probe`, `catalog`, `watchdog status|stop`, `probe`, `decide start|wait|show`, `ask-timer`, `skip-review`, `extend`, `timer`, `plan-rev`, `account`, `wait`, `list`, `set-docs`, `flow start|kind|next|list|recover|wake|stop|cleanup|publish-choice|conduct|status|rebuild|done`, `question add|shown|answer|extend|list`, `change add|show`, `backlog add`, `design check|review|create|publish`, `plan`, `plan-review`, `run`, `next`, `answer`, `recommend`, `check-plan`, `resume`, `report`, `mark-reported`, `tools`, `doctor`, `guide`, `hook`, `--version`. Add any other command that the scanner prints. Each entry also lists the output fields that the skills read (for example `flow` and `env` of `flow start`; the keys of `flow list --json`, `flow next --json`, `doctor --json`, `config-summary`)
- [x] each `CONTRACT` entry has a `mode`: `run` (the test runs it against the CLI) or `parse` (the test only parses it with `build_parser`). `run`: `--version`, `flow start|list|next|kind|stop|status`, `question add|shown|answer|list`, `change add|show`, `backlog add`, `design check`, `config-show|config-summary|config-init|config-set|config-unset|config-changes`, `layout`, `place`, `policy`, `catalog`, `plan-rev`, `list`, `log`, `watch-status`, `check-plan`, `recommend`, `tools`, `doctor --json`, `guide`, `hook`, `timer`, `ask-timer`, `extend`, `set-docs` (each in a temporary state folder, repository and home, with a fake runner where one is needed). `parse` only: every command that starts a real runner, model, login, job or message, or costs money: `plan`, `plan-review`, `run`, `resume`, `next` with a live session, `flow conduct|recover|wake|cleanup|publish-choice|rebuild|done`, `design review|create|publish`, `decide start|wait|show`, `skip-review`, `answer` on a session, `wait`, `account`, `probe`, `quota-probe`, `classifier`, `setup-check` (a test of `--routing` never runs), `notifications`, `notify`, `report`, `mark-reported`, `install-wrapper`, `upgrade-wrapper`, `watchdog status|stop`. The test fails when a `parse` entry is added for a command that the test could run safely and the entry has no reason string
- [x] a scanner test fails when a command or an option in the documents is not in `CONTRACT`, and when a `CONTRACT` entry is not used by any document, so a new use needs a new entry
- [x] each entry is checked against the real parser (`build_parser`): the command and each option parse. Each `run` entry runs against the CLI in a temporary state folder, a temporary repository and a temporary home (the isolation variables of `AGENTS.md`: `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_NET_CHECK=on`, `AUTOPILOT_WAKE=off`, the `ORCA_*` variables unset), and the test checks the JSON fields
- [x] a test that the checkout CLI answers `--version` inside the range of `cli-versions.json`
- [x] run `python3 -m unittest tests.test_plugin_contract` - must pass before task 7 (also ran `test_run_tests`, `test_agents_md`, `test_autopilot_layout`, `test_plugin_find_cli`, `test_plugin_calls_cli` and `test_autopilot_version`: all pass; `change list` and `question extend` run instead of parse; `test_plugin_contract` is in `INTEGRATION`)

### Task 7: Manifests, marketplaces, `validate_plugins.py` and the Git marketplace fixtures

**Files:**
- Modify: `scripts/validate_plugins.py`, `tests/test_validate_plugins.py`, `.github/workflows/tests.yml`, `tests/test_autopilot_import.py` (the pin test), `scripts/run_tests.py` (`INTEGRATION`), `.claude-plugin/marketplace.json`, `.agents/plugins/marketplace.json` (only if a check finds a gap)
- Create: `tests/test_plugin_marketplace.py`

- [x] `validate_plugins.py`: require the three hook events (`UserPromptSubmit`, `Stop`, `SessionStart`); check `scripts/cli-versions.json` (valid range, lower bound below upper bound); check that no file of `plugin/` names a driver path; check that a marketplace entry has no `version`, `sha` or `ref`; check that the marketplace name differs from the old marketplace name; keep the `homepage` and `repository` checks. Add a broken-copy case in `test_validate_plugins.py` for each new rule
- [x] the old marketplace name never appears as a literal: `tests/test_autopilot_import.py` (`NoOldName`) scans `cli`, `plugin`, `tests`, `scripts`, `.github`, both marketplace files, `README.md` and `AGENTS.md`, and fails on it. In `validate_plugins.py`, `test_validate_plugins.py` and every other new file or doc of this story, build the word in two parts (`'cc' + '-stuff'`), as `test_validate_plugins.py` and `test_backlog_items.py` do. Write "the old marketplace" in the docs (Task 9), never the name. Run `python3 -m unittest tests.test_autopilot_import` in this task
- [x] the fixtures test, with the real host CLIs and a new `mktemp -d` base folder: `HOME`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `GIT_CONFIG_GLOBAL` (with the `insteadOf` rule) are new folders there; the test creates the three config folders (`codex` warns when `CODEX_HOME` does not exist), and the real home is never read
- [x] fixture A, one repository: a copy of `plugin/` and the two marketplace files of this repository. Claude Code: add the folder, install, bump the plugin version in the fixture only, `marketplace update`, `plugin update`. Codex: add the repository as a Git marketplace through the `insteadOf` URL, `plugin add`, bump, `marketplace upgrade`, and check that the installed copy has the new version without a second `plugin add`
- [x] fixture B, a second repository with a marketplace file for each host: a `git-subdir` source, `path: plugin`, no `ref`, no `version`. Claude Code: add, install, bump in repository A, `marketplace update`, `plugin update`. Codex: add, `plugin add`, bump, run `upgrade`, then `plugin add` again. The test asserts only that `plugin add` again gives the new version. It does not assert that `upgrade` fails to give it: that is a host quirk of 0.177.4. The test prints what `upgrade` did as an observation (a `print` line of the log), so a change of the host does not fail the test (Claude Code cannot resolve the fake address for `marketplace add <url>`, so it adds repository B as a folder; its `git-subdir` source url `https://git.test/a` resolves through the `insteadOf` rule)
- [x] after each install, the test checks: the installed copy holds exactly the files of `plugin/`; its skills and hooks call a fake `autopilot` on `PATH` (run `hook.sh` of the installed copy) and name no driver path; no commit and no file change in the marketplace repository (`git status` and `git rev-list --count` stay the same after the host commands)
- [x] a host CLI that is not on `PATH` skips its test with the reason when the variable `AUTOPILOT_REQUIRE_HOSTS` is not set. When it is set to `1`, a missing host CLI fails the test (CI sets it). Mark the file `INTEGRATION` in `scripts/run_tests.py` with its reason (it starts real host processes) (`scripts/run_tests.py` also shows the `HOST ...` lines of a good file, so the CI log tells which hosts ran; `tests/test_run_tests.py` checks it)
- [x] `tests.yml`: add two steps after "Validate plugins" and before "Run all tests". The first installs the hosts with the checked versions: `npm install -g @anthropic-ai/claude-code@2.1.346 @openai/codex@0.177.4`, with `continue-on-error: true` (an `npm` fault on one system must not hide the other results). The second prints the hosts that are present (`claude --version`, `codex --version`, each with `|| echo "<host> missing"`) and sets `AUTOPILOT_REQUIRE_HOSTS=1` through `GITHUB_ENV` only on Ubuntu and macOS, where the install is checked; on Windows a missing host skips the test and the log says so. The test prints one line for each host test: `HOST claude: ran` or `HOST claude: skipped (<reason>)`. Keep `tests/test_autopilot_import.py` `Workflow` green: the "Validate plugins" step stays first, there is still exactly one `--all` step, and the permissions stay `contents: read`. Add one test in `test_autopilot_import.py` that the file pins both versions (no `npm install` without `@<version>`)
- [x] run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_validate_plugins tests.test_plugin_marketplace tests.test_autopilot_import` - must pass before task 8 (also ran `test_run_tests`, `test_agents_md`, `test_autopilot_layout`, `test_plugin_find_cli`, `test_plugin_calls_cli`, `test_autopilot_release`, `test_autopilot_version`: all pass; the host tests ran with the real `claude` 2.1.346 and `codex` 0.177.4)

### Task 8: Verify acceptance criteria

- [x] run the unit run: `python3 scripts/run_tests.py` (785 tests in 78 files, 0 failed runs, 3 skips that name their own reason)
- [x] run `python3 -m unittest tests.test_plugin_marketplace tests.test_plugin_contract` (the integration files of this story) (35 tests pass; the host tests ran with the real `claude` and `codex`)
- [x] run `python3 scripts/validate_plugins.py` and `claude plugin validate ./plugin` (both pass; `claude plugin validate` ran with a temporary `HOME`, `CLAUDE_CONFIG_DIR` and `CODEX_HOME`; it warns `ICON_MISSING` for the plugin directory listing, and the warning does not change its result)
- [x] run `python3 scripts/trace_home_reads.py` for the new test files only if the config readers changed; the new tests use the temporary home fence (skipped - not needed: this story changed only `flowtext`, `flowwatch`, `watch`, `hooks` and the new `updateblock` in `cli/`, and no config reader)
- [x] check the done-when list of the story: each skill and each hook calls the fake `autopilot` and no driver path; a checkout file on `PATH` never runs; a missing CLI gives the install message; the fixtures install and update in both hosts with no commit in the marketplace repository; `validate_plugins.py` passes (checked by `test_plugin_calls_cli` (`Hook`, `SkillsCallTheCli`), `test_plugin_find_cli`, `test_plugin_marketplace` and `test_validate_plugins`: all pass)
- [x] check that the five c1 and c2 behaviors work: the block in `flow next` and `next` (with the `Story N: a → b`, `⏱`, `⏩`, `•` and `ACCOUNT CHANGED` lines inside it), the Stop hook cases, and the three documents agree (checked by `UpdateBlock` and `ChatPosts` in `test_autopilot_flowwatch`, the `next` tests in `test_autopilot`, and the block-rule tests in `test_autopilot_layout`: all pass)
- [x] check that the CI log of the host step shows which hosts ran (`HOST <name>: ran` or `skipped`) (`run_tests.py` prints the `HOST ...` lines of a good file; the local run printed `HOST claude: ran` and `HOST codex: ran`; the `tests.yml` check step prints each host version or "missing")

### Task 9: Update documentation

- [x] `AGENTS.md`: add `plugin/scripts/` to the layout, the finder and the range file to "Path Portability" and "Skill Conventions" (a skill finds the CLI only through the finder; a hook runs only the path of the finder), and the rule that a new CLI command or option that a skill uses goes into `CONTRACT`. Keep `tests/test_agents_md.py` passing (the layout lists `plugin/scripts/`; the finder, the range file and the `CONTRACT` rule are in "Skill Conventions", "Path Portability" and the plugin paragraph; `tests.test_agents_md` checks them)
- [x] `plugin/README.md` and `README.md`: the plugin needs the installed CLI, the accepted range, the install and upgrade message, the `session-start` hook, and the update commands of each host for the marketplace of this repository. Never write the old marketplace name in these files (`NoOldName` fails on it): say "the old marketplace" (both state the range, the install and upgrade messages with the exit codes of `where`, the `session-start` hook and the update commands of each host; `NoOldName` passes)
- [x] `plugin/skills/autopilot/references/driver.md`: the "plugin finds the driver" paragraph and its Code Layout note change to the finder (the paragraph and the Code Layout note name the finder, its exit codes and the fail-open `run`)
- [x] update the epic table row of story 8 only through the autopilot flow (do not edit it here) (skipped - the autopilot flow does it, not this plan)

## Post-Completion

Manual checks, not done by the plan:
- Fire the `SessionStart` event once in a real Claude Code session and once in a real Codex session with the plugin from the marketplace of this repository. Record the result in the release notes of story 14.
- If a host install needs a login on the CI runner, keep the fixture check for the other host and record the hand run of that host in the release notes (question 16).

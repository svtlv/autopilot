# Story 6: Offer updates of autopilot and its plugin

## Overview

The setup gate offers an update of ralphex and agrouter today. This story adds the autopilot CLI and the autopilot plugin to the same offer.

```
skill ─► find_cli.py plugin ─► --plugin-version, --plugin-marketplace
  │
  └─► AP doctor --updates + those options + --plugin-host
          │
          ├─ CLI:    newest release vX.Y.Z of svtlv/autopilot
          └─ plugin: plugin.json on master of svtlv/autopilot
          │
          ▼
     gate question (timed) ─► yes: setup upgrades and checks the version
                           └─► skip: record each release under its own key
```

**Note:** the CLI reads no file of `plugin/`. The skill tells `doctor` which plugin version it loaded.

**Test rule for each task and each review fix (c8):**

- After a task or a review fix (Claude or Codex), run `python3 scripts/run_tests.py`.
- Also run only the slow test files of the changed code: `python3 -m unittest tests.test_<module>`.
- Do not start the full run again after a review fix.
- Run `python3 scripts/run_tests.py --all` one time only, in Task 6. When a test fails there, fix it and run only its file again.
- CI runs the full set on the pull request. The story merges only when CI passes.

## Context

- Files involved:
  - `cli/autopilot_driver/updates.py`: release lookup, cache, skip and pending updates.
  - `cli/autopilot_driver/doctor.py`, `cli/autopilot_driver/cli.py`, `cli/autopilot.py`: the `doctor` options and fields.
  - `plugin/scripts/find_cli.py`: the finder and the plugin update commands.
  - `plugin/skills/autopilot/references/preflight.md` and `driver.md`.
  - `plugin/skills/autopilot-setup/SKILL.md`, `references/install.md` and `references/tool-check.md`.
  - the other four `plugin/skills/*/SKILL.md`: their finder rule.
  - `tests/test_plugin_contract.py`, `tests/test_plugin_find_cli.py` and `tests/test_autopilot_layout.py`.
- Related patterns:
  - `AUTOPILOT_LATEST` replaces GitHub in tests.
  - The `AP --version` check before each command of CLI 1.4.0 (`OlderCliStatus`).
  - `install_via` finds how a user installed a tool.
- Dependencies: none. The update check reads public GitHub data with the client name `autopilot-cli/<version>` and no login.

## Open question 7 (answered)

- Question: Where does the newest plugin version come from?
- Answer (the proposed default): `plugin/.claude-plugin/plugin.json` on `master` of `svtlv/autopilot`. Both marketplaces follow `master`. `validate_plugins.py` keeps the two manifests equal, so one file is sufficient.

## Decisions

- **Selective skip.** `--skip-updates` takes optional names (`--skip-updates plugin`). With no name, it skips all reported releases, as today. So the user can skip the CLI or the plugin alone.
- **Loaded version and marketplace.** A new finder command, `find_cli.py plugin`, reads both from the loaded folder of the plugin. It prints the `doctor` options.
- **Host.** The chat adds `--plugin-host claude` or `--plugin-host codex`. Another host adds no host option, so `doctor` names `install.md`.
- **CLI releases.** The check reads `releases/latest` of `svtlv/autopilot`, so many pre-releases cannot hide a stable release. It accepts only a tag `vX.Y.Z` that GitHub does not mark as a pre-release. The ralphex and agrouter lookups do not change.
- **Plugin names in the driver.** `tests/test_autopilot_layout.py` refuses them. Add one exception for each necessary string of `updates.py`, with its reason: the key `plugin`, the manifest URL and the `install.md` message.
- **Module size.** `cli.py` has 599 lines and `doctor.py` has 593. The limit is 600. The new options and the update report go into `updates.py`.
- **Runs elsewhere.** `active_sessions` lists only this repository. The new `doctor` field `active_sessions_all` lists all repositories, and the upgrade recommendation reads it.
- **Older CLI.** With a CLI older than 1.4.0, the skill adds no new option. It shows the upgrade step of `install.md`.
- **VERSION.** `data/VERSION` is 1.4.0 already (story 3). Do not change it.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before the next task.
- **Rule for each task:** a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- No test sends a request to GitHub. Fake `urlopen` or set `AUTOPILOT_LATEST`.
- Fix a small issue inside the scope now. Record each other real issue as one file in `docs/backlog/`.
- Keep Python 3.9 and the standard library only.
- **CRITICAL: each task MUST include new or updated tests.**
- **CRITICAL: the tests of the task MUST pass before the next task starts.**

## Validation Commands

- `python3 scripts/run_tests.py`
- `python3 scripts/validate_plugins.py`

Test rule for each task and each review fix (c8): run the unit run and only the slow test files of the changed code (`python3 -m unittest tests.test_<module>`). Do not start the full run again after a review fix. The full run (`python3 scripts/run_tests.py --all`) happens one time, in Task 6. When a test fails there, fix it and run only its file again. CI runs the full set on the pull request, and the story merges only when CI passes. This is the rule of "Running the Tests" in `AGENTS.md`.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Look up the newest CLI and plugin versions

**Files:**
- Modify: `cli/autopilot_driver/updates.py`, `tests/test_autopilot_layout.py`
- Create: `tests/test_autopilot_updates.py` (a unit file, it starts no process)
- ➕ Modify also: `tests/test_autopilot_launcher.py` (one row for `updates.ENTRY`) and `tests/test_autopilot_resources.py` (it reads the exception list of the layout test)

- [x] add the keys `autopilot` and `plugin` to the lookup, beside `cli` and `router`
- [x] for `autopilot`, read `releases/latest` of `svtlv/autopilot`; accept only a tag `vX.Y.Z` with no `draft` and no `prerelease` flag; give None after an error
- [x] do not change `latest_release`: ralphex and agrouter still use it
- [x] for `plugin`, read the `version` of the manifest on `master`; accept only `N.N.N`; give None after an error
- [x] make a cache with no entry for a key stale, so a new CLI looks up at once
- [x] extend `pending_updates` with the two entries (tool names `autopilot` and `plugin`)
- [x] add `plugin_commands(host, marketplace)`: give no command for an unknown host or a bad or empty marketplace name
  - claude: `claude plugin marketplace update M`, `claude plugin update autopilot@M`
  - codex: `codex plugin marketplace upgrade M`, `codex plugin add autopilot@M`
- [x] find how the user installed the CLI from the path of the entry file: `brew` (Caskroom), `script` (`<data>/<version>/lib`, or `%LOCALAPPDATA%\Programs\autopilot\lib`) or null
- [x] add to `PLUGIN_NAME_ALLOWED` of `tests/test_autopilot_layout.py`, each with its reason: `('updates', 'plugin')` (the key and tool name) and `('updates', <manifest URL>)`; write each string in `updates.py` only, as one whole literal
- [x] write tests for the offer, the skip, the offline and the cached case, each for the CLI and for the plugin
- [x] write tests for the pre-release filter, a bad manifest, the commands of each host and the install ways
- [x] write a test with ten pre-releases newer than the stable release: the check still offers the stable release (the fake `urlopen` gives the pre-releases for the list URL and the stable release for `releases/latest`)
- [x] run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot tests.test_autopilot_setup_cmd`: they must pass before Task 2

### Task 2: Add the plugin options to `doctor`

**Files:**
- Modify: `cli/autopilot_driver/cli.py`, `cli/autopilot_driver/doctor.py`, `cli/autopilot_driver/updates.py`, `cli/autopilot.py`
- Modify: `tests/test_autopilot_gate.py`, `tests/test_autopilot_notify.py`, `tests/test_autopilot_layout.py`
- ➕ Modify also: `tests/test_autopilot_updates.py` (the plugin update has `commands` or `note`)
- ➕ Create: `docs/backlog/20261230-autopilot-doctor-sessions-miss-a-waiting-conductor.md`

- [x] move the definitions of `--latest`, `--updates` and `--skip-updates` to `updates.add_options(parser)`, and the update block of `cmd_doctor` to `updates.report(info, args)`; `cli.py` and `doctor.py` stay at 600 lines or fewer
- [x] add `--plugin-version`, `--plugin-host claude|codex` and `--plugin-marketplace` in `updates.add_options`
- [x] change `--skip-updates` to take optional names (`nargs='*'`, default None); test for `is not None`, because an empty list means all; set `skip_updates=None` in the namespace of `test_autopilot_notify.py`
- [x] filter the pending updates by the given names before `skip_updates`; report only these as new skips, and keep the earlier skips of the cache
- [x] add the field `autopilot` (`version`, `path`, `via`) and, with `--plugin-version`, the field `plugin` (`version`, `host`, `marketplace`)
- [x] give each `plugin` update its `commands`; with no command, name `install.md`, and add this message to `PLUGIN_NAME_ALLOWED` with its reason
- [x] give each `update:autopilot` and `update:plugin` optional item its correct `fix` text (`autopilot tools` does not show these)
- [x] add the field `active_sessions_all`: the live sessions of all repositories (`list_sessions(all_repos=True)`); `active_sessions` does not change
- [x] write `doctor` tests: offer, offline, cached, no plugin options, path with no marketplace
- [x] write a `doctor` test of the plugin skip: run `--skip-updates plugin` with `--plugin-version`, `--plugin-host` and `--plugin-marketplace`, then check that the next check does not offer that release
- [x] write `doctor` skip tests with both updates available: `--skip-updates plugin` still offers the CLI; `--skip-updates autopilot` still offers the plugin; an earlier skip stays; `--skip-updates` with no name skips both
- [x] write a `doctor` test: a live session of another repository, in a temporary state folder, is in `active_sessions_all` and not in `active_sessions`
- [x] run `python3 scripts/run_tests.py`: it must pass before Task 3

### Task 3: Give the finder the plugin identity and the real names

**Files:**
- Modify: `plugin/scripts/find_cli.py`
- Modify: `tests/test_plugin_find_cli.py`, `tests/test_plugin_marketplace.py`

- [x] add `find_cli.py plugin`: it prints `--plugin-version V` and, when known, `--plugin-marketplace M`; it needs no CLI
- [x] read the marketplace only from a path `.../plugins/cache/M/autopilot/<version>`; use the loaded path, not the real path
- [x] make `plugin_message` give the commands of this marketplace; with none, give the commands for `svtlv-autopilot` and `svtlv-cc-stuff`
- [x] include `codex plugin add autopilot@M` in the commands
- [x] write tests: a cache path, a checkout path, a bad manifest, the message with and without a marketplace
- [x] write a test that the finder commands equal `updates.plugin_commands`
- [x] in the marketplace test, check `find_cli.py plugin` on a copy that the real host installed
- [x] run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_plugin_marketplace`: they must pass before Task 4

### Task 4: Tell the skills how to offer and run the updates

**Files:**
- Modify: `plugin/skills/autopilot/references/preflight.md`, `plugin/skills/autopilot/references/driver.md`
- Modify: `plugin/skills/autopilot-setup/SKILL.md`, `references/install.md`, `references/tool-check.md`
- Modify: `plugin/skills/autopilot/SKILL.md`, `autopilot-design/SKILL.md`, `autopilot-plan/SKILL.md`, `autopilot-run/SKILL.md`
- Modify: `tests/test_plugin_contract.py`, `tests/test_plugin_find_cli.py`

- [x] in each of the five `SKILL.md`: permit one more finder command, `find_cli.py plugin` from the active skill folder; `where` still runs one time and stays the only CLI lookup
- [x] `driver.md`: update the `doctor` row (the new options and fields) and the `updates.py` row, in the same change as their `CONTRACT` entries
- [x] "Run the Check": run `AP --version`; with CLI 1.4.0 or newer, add the output of `find_cli.py plugin` and `--plugin-host`; with an older CLI, show the upgrade step of `install.md`
- [x] "An Update": keep one timed question for all updates; let the user skip one tool by name; put the version check and `install.md` in this section
- [x] "An Update": write the skip command with the same plugin options as the check: `AP doctor --json --skip-updates <names>` with `--plugin-version`, `--plugin-host` and `--plugin-marketplace` (when known); without them, `doctor` does not record the plugin release as skipped
- [x] "An Update": recommend **Continue** when `active_sessions_all` is not empty (with an older CLI: `active_sessions`); a CLI upgrade can break a running conductor, also in another repository
- [x] "An Update": give the CLI step for each `via` value: `brew` (`brew update && brew upgrade --cask autopilot`), `script` (run the installer of the OS again), null (the "Autopilot CLI" table of `install.md`)
- [x] "An Update": give the plugin commands for Claude Code and for Codex with the detected marketplace (the `commands` of the update; with an older CLI, the marketplace of `find_cli.py plugin`); with no marketplace, name `install.md`
- [x] "An Update": a yes gives setup the argument `tools` and the accepted `updates` entries
- [x] after a plugin update, say that a new session loads it; do not offer the plugin again in this conversation
- [x] setup Stage 1: run `AP --version`; with CLI 1.4.0 or newer, add the output of `find_cli.py plugin` and `--plugin-host` to the `doctor --latest` command
- [x] setup with `tools` from the gate: keep the accepted `updates` entries for Stage 3; the `doctor` report of Stage 1 does not replace them or add to them
- [x] setup Stage 3 with no Stage 2: use `models` of the Stage 1 check as `<choice>`; when it is null, run `AP setup check --json` without `--models`
- [x] setup Stage 3: upgrade each accepted update (CLI before the plugin), then check its version (`AP --version`, `claude plugin list`, `codex plugin list`); when the version did not change, say so
- [x] `install.md`: give the CLI step for each `via` value, and add a plugin table for each host with `svtlv-autopilot` and `svtlv-cc-stuff`
- [x] `tool-check.md`: send the `autopilot` and `plugin` updates to `install.md`
- [x] add the new options to the `doctor` entry of `CONTRACT`
- [x] extend the 1.4.0 version check of `tests/test_plugin_find_cli.py` to the `--plugin-*` options
- [x] write text tests: the continue recommendation, the new-session line, and the real commands of both marketplaces in `install.md`
- [x] write text tests: each `SKILL.md` permits `find_cli.py plugin`; "An Update" has the CLI step of each `via` value and the plugin commands of each host
- [x] write text tests: the Stage 1 `doctor` command has the plugin options; setup keeps the accepted updates and the present model choice
- [x] write a text test of the skip command in "An Update": it has `--skip-updates`, `--plugin-version`, `--plugin-host` and `--plugin-marketplace`
- [x] run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_plugin_contract`: they must pass before Task 5

### Task 5: Update documentation, the plugin version and the backlog

**Files:**
- Modify: `README.md`, `plugin/README.md`, `AGENTS.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`
- Create: `docs/backlog/20261230-autopilot-brew-upgrade-removes-the-folder-of-a-running-flow.md`
- Modify: `docs/backlog/README.md`

- [x] set the plugin version to 2.24.0, or to the next free number, in both manifests, each `metadata.version` and the `README.md` table
  - ➕ used 2.25.0: the branch of story 4 already has 2.24.0
- [x] `plugin/README.md`: add "What Is New in 2.24.0" (written as 2.25.0) and update the status line
- [x] `README.md` "Update": say that the setup gate offers these updates
- [x] `AGENTS.md`: add `find_cli.py plugin` to the finder rules, and the rule that the finder, `updates.py`, `install.md` and `preflight.md` hold the same commands
- [x] record one backlog item: `brew upgrade` removes the old version folder of a running flow; the recommendation to continue does not stop the user
- [x] run `python3 scripts/validate_plugins.py` and `python3 scripts/run_tests.py`: they must pass before Task 6

### Task 6: Verify acceptance criteria

- [x] check that tests show the offer, the skip, the offline and the cached case for the CLI and for the plugin
- [x] check each scope item of "### Story 6" in the design against the code and the documents
- [x] run `python3 scripts/validate_plugins.py`
- [x] run the full run one time: `python3 scripts/run_tests.py --all`
- [x] when a test fails there, fix it and run only its file again
  - ➕ full run: 3429 tests in 149 files, 11 skipped, 1 failed run. `test_autopilot_epic_scenario.py` ran longer than 1200 s under load; alone, its 5 tests passed in 521 s. No code change. The backlog item `20261224-test-time-limits-fail-under-load` covers this limit.

## Post-Completion

- CI runs the full set on the pull request. The story merges only when CI passes.
- The update offer of the CLI works after the owner pushes the tag of the next release.
- The owner can check one real update in Claude Code and in Codex. Story 7 writes the release notes.

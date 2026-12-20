# Fix the resume item of a lost session with a stop request, and the User-Agent of the release lookup

## Overview
Story 2 of the epic `docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md`. It makes two small fixes and removes the two backlog items that asked for them.

1. `flow recover` gives a `blocked` item, not `resume`, for a lost session whose inbox holds a stop request (`guard.stop_request`). Today `AP resume` starts a new session with no stop, so the stop of the user is lost.
2. `updates.latest_release` sends `User-Agent: autopilot-cli/<version>` (from `resources.cli_version()`), not `autopilot-skill`. The entry leaves `PLUGIN_NAME_ALLOWED`.

Done when: both new tests pass and the two backlog files are gone.

## Context
- Files involved:
  - `cli/autopilot_driver/recover.py` (`Part.resume`, `Part.user_first`)
  - `cli/autopilot_driver/recoverchat.py` (`decision_items`: the same fix for a decision model, the wording to follow)
  - `cli/autopilot_driver/guard.py` (`stop_request`)
  - `cli/autopilot_driver/updates.py` (`latest_release`)
  - `cli/autopilot_driver/resources.py` (`cli_version`)
  - `tests/test_autopilot_recover.py` (class `KeptItems`)
  - `tests/test_autopilot_setup_cmd.py` (imports `updates`; a unit file)
  - `tests/test_autopilot_layout.py` (`PLUGIN_NAME_ALLOWED`, test `MessagesNameNoPluginFile`)
  - `docs/backlog/20261216-autopilot-resume-item-ignores-queued-stop.md` and `docs/backlog/20261216-autopilot-user-agent-names-the-skill.md` (remove)
  - `docs/backlog/README.md` (items 41 and 69; renumber the items after them)
- Related patterns:
  - `recoverchat.decision_items` already blocks a decision model with a stop request. Use the same check and the same kind of text.
  - `Part.resume` already blocks through `self.block(stage, 'why\nstep for the user')` (see `user_first`).
  - `watchdog.not_allowed` skips a session with a stop request, so `flow recover` and the watchdog must agree.
- Dependencies: none.

## Development Approach
- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before moving to the next
- Keep the change small. Add no new module, no new command and no new option. No `CONTRACT` entry is needed.
- A stopped session already gets a `blocked` item from `user_first`. The new check covers a lost session (status not in `ENDED`) only.
- A returned `blocked` item must name the next step for the user in its second line, as `user_first` does. Use ASD-STE100 style in the text.
- **Test rule for every task**: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. Both test files already use a temporary state folder through `FlowState` and `SetupCase`. Do not set or change the live `AUTOPILOT_STATE_DIR`.
- **Side findings**: fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line, and do not fix it here.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**
- Run only the test files of the changed modules after each task. Run the unit run (`python3 scripts/run_tests.py`) once, in the last verify task.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: `flow recover` blocks a lost session with a stop request

**Files:**
- Modify: `cli/autopilot_driver/recover.py`
- Modify: `tests/test_autopilot_recover.py`

- [x] in `Part.user_first` (or at the start of `Part.resume`), add the check: when the session status is not in `ENDED` and `guard.stop_request(s['dir'])` is true, return a reason with a second line for the user. Example: `<label> <sid> is lost and its inbox holds a stop request`, then `Ask the user. Run AP resume <sid> only when the user wants this work to go on.` Keep the wording close to `recoverchat.decision_items`.
- [x] update the docstring of `user_first` so that it also names the stop request in the inbox
- [x] in `KeptItems` of `tests/test_autopilot_recover.py`, add a test: a lost run session with `{'stop': True}` in `inbox/1.json` gives action `blocked` and no `AP resume` command. Also check `{'stop_after_task': True}` the same way. Check that a later `{'stop_after_task': False}` cancel gives `resume` again. Check that a lost session with an empty inbox still gives `resume` (the old test covers it)
- [x] the helper `self.recover` already checks that the call only reads the state folder: keep that check in the test
- [x] run `python3 -m unittest tests.test_autopilot_recover` and `python3 -m unittest tests.test_autopilot_guard` - must pass before task 2

### Task 2: the User-Agent names the CLI and its version

**Files:**
- Modify: `cli/autopilot_driver/updates.py`
- Modify: `tests/test_autopilot_layout.py`
- Modify: `tests/test_autopilot_setup_cmd.py`

- [x] in `updates.latest_release`, send `User-Agent: autopilot-cli/<version>` with `resources.cli_version()`. When `cli_version()` returns None, send `autopilot-cli` with no version. The new import of `resources` in `updates.py` needs no change to `driver.md`: `resources` sits on the lowest line of the layout diagram, below `updates`, and the `updates.py` row of the module table lists no imports
- [x] remove the entry `('updates', 'autopilot-skill')` from `PLUGIN_NAME_ALLOWED` in `tests/test_autopilot_layout.py`. Fix the comment above the dict if it names this entry
- [x] add a small test class in `tests/test_autopilot_setup_cmd.py` with a fake `urlopen` (`mock.patch.object(updates.urllib.request, 'urlopen')`): it returns a JSON list of releases, and the test reads the `Request` that the fake got. Check the header `User-Agent` equals `autopilot-cli/<resources.cli_version()>`, check `Accept`, and check the tag that `latest_release` returns (a draft and a `contains` miss are skipped). Check that an `OSError` from the fake gives None. Patch `resources.cli_version` to return None and check that the header `User-Agent` equals `autopilot-cli` with no version. No test opens a real connection
- [x] run `python3 -m unittest tests.test_autopilot_layout tests.test_autopilot_setup_cmd` - must pass before task 3

### Task 3: remove the two backlog items

**Files:**
- Delete: `docs/backlog/20261216-autopilot-resume-item-ignores-queued-stop.md`
- Delete: `docs/backlog/20261216-autopilot-user-agent-names-the-skill.md`
- Modify: `docs/backlog/README.md`

- [x] remove both files with `git rm`
- [x] remove the index lines of items 41 and 69 (and their note lines) from `docs/backlog/README.md`, then renumber the later items so the numbers stay in one sequence
- [x] check that no file still links to the two removed files (`grep -rn` for the two names outside `docs/plans/completed/` and `docs/designs/`); fix a live link, leave a completed plan as it is
- [x] run `python3 -m unittest tests.test_agents_md tests.test_autopilot_backlog` (the tests that read `docs/backlog/`) - must pass before task 4

### Task 4: Verify acceptance criteria

- [x] check that both new tests pass and that the two backlog files are gone
- [x] run the unit run: `python3 scripts/run_tests.py` (1369 tests; only `test_plugin_calls_cli.py` failed under load, and it passes alone in 100 s: 23 tests OK. It tests no changed code)
- [x] run `python3 scripts/validate_plugins.py`
- [x] check that `git status` shows only the files named in this plan (the tree was clean: all work is in the earlier commits)

### Task 5: Update documentation

- [x] search `plugin/skills/autopilot/references/` (`driver.md`, recover-related text) for a list of the cases that give a `resume` or `blocked` item. Add the stop request in the inbox of a lost session there if a list exists. If a plugin document changes, raise the plugin version in all places that the release rules list (done in `driver.md` (`flow recover` row) and `recovery.md` (`blocked` row). No version raise here: the epic raises the plugin one time to 2.4.0, in story 1)
- [x] update AGENTS.md only if an internal rule changed (none changed)

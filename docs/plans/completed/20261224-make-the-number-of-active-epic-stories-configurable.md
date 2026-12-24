# Make the Number of Active Epic Stories Configurable

## Overview
An epic runs at most 3 stories at the same time. The number is the constant `MAX_ACTIVE` in `cli/autopilot_driver/design.py`. This plan makes it a key of the autopilot config, with the default 3:

```ini
# <repo>/.autopilot/config (wins) or ~/.config/autopilot/config
[epic]
max_active_stories = 3
```

```
global config ─► repository config ─► timing.max_active(repo) ─► flows.max_active(info)
                                                                   ├─► ready_steps (which stories start)
                                                                   ├─► set_step (is a slot free)
                                                                   └─► epicexplain (the text for the user)
```
**Note:** one reader gives the limit. The start of a story, the slot check and the explanation all use it.

Behavior:

| Case | Result |
|---|---|
| No key | 3, as today |
| A whole number of 1 or more | That number of stories can plan, run or merge at the same time |
| Any other value (`0`, `-1`, `two`, empty) | The driver uses 3. `doctor` and `config-changes` name the key as `invalid`, as for a bad response time |
| A config file that cannot be read | The driver uses 3 |
| A change while a flow runs | The next pass of the conductor uses the new number. A lower number stops no active story: it only starts no new one |

Out of scope: a run cap per account across projects (`docs/backlog/20261206-autopilot-multi-project-account-limits.md`). This plan only corrects the text of that item.

## Context
- Files involved (code): `cli/autopilot_driver/timing.py`, `design.py`, `flows.py`, `epicexplain.py`, `conductstory.py`, `configvalid.py`, `configchanges.py`, `doctor.py`, `templates.py`, `data/design-format.md`, and `.autopilot/config` (comments only)
- Files involved (plugin): `plugin/README.md`, `plugin/skills/autopilot/SKILL.md`, `plugin/skills/autopilot/references/driver.md`, `plugin/skills/autopilot/references/orchestrator.md`, `plugin/skills/autopilot-setup/references/{config-recipes,repo-config,reconfigure}.md`, both manifests and the `metadata.version` of the five skills
- Files involved (other docs): `README.md`, `AGENTS.md`, `docs/backlog/20261206-autopilot-multi-project-account-limits.md`
- Related patterns: `timing.autopilot_config(section, repo)` merges the global and the repository file. `decideroute.decision_spec` reads `[decision]` with it and catches `OSError` and `ValueError`. `configvalid.response_times` and `unreadable_time` prove a bad `[timeouts]` value, and `configchanges.invalid_rows` reports it. `configvalid.response_times` reads each file with `ini.read_config()`, which refuses a pipe, a device and a file over its size limit; the reader of the story limit does the same
- Import levels: `timing` is below `design` and `flows` in the Code Layout diagram of `driver.md`, so `flows` can import it. `epicexplain` already imports `flows`. The diagram does not change
- `flow.json` holds the repository of the flow in `repo`. `ready_steps(info)` and `set_step` (inside `edit_flow`) both have it
- Dependencies: none

## Development Approach
- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before moving to the next
- Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree
- A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`
- Side findings: fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it
- The CLI `VERSION` stays 1.1.0, and `plugin/scripts/cli-versions.json` does not change. The owner sets the version in the next CLI release
- `plugin/` changes, so the plugin version goes to 2.5.0 (rule of "A later plugin release" in `AGENTS.md`)
- After each task, run only the test files of the changed modules. Run the unit run one time, in Task 6
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Read the key and prove a bad value

**Files:**
- Modify: `cli/autopilot_driver/timing.py`
- Modify: `cli/autopilot_driver/configvalid.py`
- Modify: `cli/autopilot_driver/configchanges.py`
- Modify: `tests/test_autopilot_changes.py`

- [x] in `timing.py` add the default `MAX_ACTIVE = 3`, the names of the section (`epic`) and the key (`max_active_stories`), and `parse_active(text)`: a whole number of 1 or more, else `ValueError`
- [x] add `timing.max_active(repo=None)`: it reads each file of `autopilot_config_paths(repo)` that exists with `ini.read_config()`, as `configvalid.response_times` does, and the last file that sets the key counts. Do not use `autopilot_config` here: its `Path.read_text()` has no limit, and a pipe can block `flows.set_step()` while it holds the flow lock. It gives `MAX_ACTIVE` for no key, a bad value, or an `OSError` or `ValueError` of a file; update the module docstring
- [x] in `configvalid.py` extend `unreadable_time` and `response_times` to the new key, and give them names that fit both settings (for example `unreadable_value` and `autopilot_values`); keep the rule that the last file that sets a key counts; `check_setting` then refuses a bad new value too
- [x] update the call and the docstring of `configchanges.invalid_rows`
- [x] write tests in `tests/test_autopilot_changes.py`: default, global value, repository value over the global value, each kind of bad value, a file that is not UTF-8, a file over the size limit of `read_config`, a config file that is a named pipe (it gives 3 and does not block; skip this case on Windows); an `invalid` row for `[epic] max_active_stories = 0`, and `config-changes --set` that refuses a bad value and writes a good one
- [x] run `python3 -m unittest tests.test_autopilot_changes` - must pass before task 2

### Task 2: Use the configured limit for the start of stories

**Files:**
- Modify: `cli/autopilot_driver/design.py`
- Modify: `cli/autopilot_driver/flows.py`
- Modify: `cli/autopilot_driver/conductstory.py`
- Modify: `cli/autopilot_driver/epicexplain.py`
- Modify: `cli/autopilot_driver/data/design-format.md`
- Modify: `tests/test_autopilot_flows.py`
- Modify: `tests/test_autopilot_conductor_story.py`
- Modify: `tests/test_autopilot_epic_explain.py`

- [x] in `design.py` remove `MAX_ACTIVE` and its comment, and give `ready` a required argument `limit`; correct its docstring
- [x] in `flows.py` add `max_active(info)` (`timing.max_active` for the `repo` of the flow), and use it in `ready_steps` and in the slot check of `set_step`; the error text names the limit in use; remove the import of `MAX_ACTIVE`
- [x] correct the docstrings of `set_step` and of `conductstory.py` that name `MAX_ACTIVE`
- [x] treat a full slot as a reason to wait: the limit can become lower between `ready_steps()` and `set_step()`. In `flows.py` add `SlotsFull`, a subclass of `FlowError`, and raise it from the slot check of `set_step`. In `conductstory.worktree()` catch it before `FAILED_STARTS` and return None: the conductor asks no question about a failed start, the story stays queued, and a later pass tries again
- [x] in `epicexplain.py` give `render` the limit of the flow (`flows.max_active(info)` in `write_explain`) and use it in the two sentences that name the number; make both correct for the value 1 ("1 story")
- [x] in `data/design-format.md` replace "at most 3 at a time" with a text that names the default 3 and the key `[epic] max_active_stories`
- [x] write tests in `tests/test_autopilot_flows.py` with `FlowRepo` and the `FLAT` design (eight stories with no dependency): the default gives 3 ready stories and refuses a fourth active story; the value 5 gives 5; the value 1 gives 1 and its error text names 1
- [x] add a test of a change during a flow: with 3 active stories and a new value of 2, no story is ready and the 3 active stories keep their state
- [x] add a test in `tests/test_autopilot_conductor_story.py`: the story is in the ready list, then the limit becomes lower and no slot is free; `worktree()` returns None, asks no question, and the story stays queued
- [x] write tests in `tests/test_autopilot_epic_explain.py`: the explanation names 3 by default, 5 with the value 5, and has the singular form with the value 1 (the test case patches `autopilot_config_paths`, so give it a file in its own temporary folder)
- [x] run `python3 -m unittest tests.test_autopilot_flows tests.test_autopilot_design tests.test_autopilot_conductor_story tests.test_autopilot_epic_explain tests.test_autopilot_guide tests.test_autopilot_decision_job` - must pass before task 3

### Task 3: Add the section to the template, doctor and config-summary

**Files:**
- Modify: `cli/autopilot_driver/templates.py`
- Modify: `cli/autopilot_driver/doctor.py`
- Modify: `.autopilot/config`
- Modify: `tests/test_autopilot_release.py`
- Modify: `tests/test_autopilot_changes.py`
- Modify: `tests/test_autopilot_setupcheck.py`
- Modify: `tests/test_autopilot_setup.py`

- [x] in `autopilot_template` add `[epic]` after `[decision]`, with a short comment and `# max_active_stories = 3` (the number from `timing.MAX_ACTIVE`); correct the header text that names two sections, and the comment above `OBSOLETE_SECTIONS`
- [x] in `doctor.py` name the three sections in the obsolete-section issue; add `max_active_stories` (the number in use) to `config-summary`, and an issue line for a value that cannot be read
- [x] in `doctor.py` handle an autopilot config file that cannot be read (for example invalid UTF-8) on the whole `config-summary` path: `cmd_config_summary` calls `load_policy()` before it reads the new limit, and that call raises on such a file. Check each file of `autopilot_config_paths(repo)` with `ini.read_config()` first; when one fails, keep the built-in response times, show the limit 3, and add an issue line that names the file. In `missing_repo_configs` read `.autopilot/config` in the same safe way
- [x] in `.autopilot/config` correct the old header comment and add the `[decision]` and `[epic]` sections of the template as comments only; set no active value
- [x] update the tests that name the two sections (`test_autopilot_release.py`, `test_autopilot_setupcheck.py`); add tests: the template default equals `timing.MAX_ACTIVE`, an old config with no `[epic]` section needs no change, and `config-summary` shows the value and names a bad one, and with a `.autopilot/config` that is not UTF-8 `config-summary` does not fail, shows 3 and names the file in an issue
- [x] run `python3 -m unittest tests.test_autopilot_release tests.test_autopilot_changes tests.test_autopilot_setupcheck tests.test_autopilot_setup tests.test_autopilot_setup_cmd tests.test_autopilot_gate` - must pass before task 4

### Task 4: Update the plugin documents and the plugin version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `plugin/skills/autopilot/references/orchestrator.md`
- Modify: `plugin/skills/autopilot/SKILL.md`, and the `metadata.version` of the other four `SKILL.md` files
- Modify: `plugin/skills/autopilot-setup/references/config-recipes.md`, `repo-config.md`, `reconfigure.md`
- Modify: `plugin/README.md`, `README.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`
- Modify: `tests/test_release_versions.py`, `tests/test_agents_md.py`, `tests/test_autopilot_release.py`

- [x] in `driver.md` correct each text with the fixed limit: the intro (three sections), the rows `design check`, `design step` and `design worktree`, "The Story Stages" (`MAX_ACTIVE` (3)), "The End Stages" (its slot), the `invalid` row and the validity table (the autopilot row), and the module rows of `timing.py`, `flows.py`, `configvalid.py` and `conductstory.py`; describe the key one time, with the table of "Overview", and refer to it from the other places
- [x] in `orchestrator.md`, `autopilot/SKILL.md` and the row "Stories in parallel" of `plugin/README.md` write "at most 3 by default (`[epic] max_active_stories`)"
- [x] in the setup references name `[epic]` with the other sections, and add one property row to both tables of `reconfigure.md`: read it from `config-summary`, change it with `AP config-set .autopilot/config max_active_stories --section epic --value <n>`; say that more stories use the limit of the account faster
- [x] in the setup references offer this setting only when the output of `AP config-summary` holds `max_active_stories`: the plugin 2.5.0 still accepts the CLI 1.1.0, which omits the field, but its `config-set` accepts the key and the CLI then ignores it. With no field, show no row and do not set the key
- [x] raise the plugin version to 2.5.0 in both manifests, the five skills, `README.md` and the status line of `plugin/README.md`; add "What Is New in 2.5.0" above 2.4.0, and say that the CLI 1.1.0 ignores the key and keeps 3, and that a later CLI reads it
- [x] update the version tests; in `test_autopilot_release.py` check the words of the 2.4.0 part under its own fixed heading, and add a check of the new part (`max_active_stories`)
- [x] in `test_autopilot_release.py` give the 2.4.0 part its own list in `readme_parts()`, under the fixed heading `## What Is New in 2.4.0`, so that `rest` does not hold it: after the version change that part is no longer `current`, and its "worker" text fails `test_the_rest_names_no_worker`
- [x] search `plugin/`, `cli/`, `README.md` and `AGENTS.md` for other texts with the fixed limit of 3 stories (`MAX_ACTIVE`, "at most 3", "3 stories", "3 active", "fewer than 3") and correct them; do not change a completed plan, a completed design or a release note
- [x] run `python3 -m unittest tests.test_release_versions tests.test_release_notes tests.test_agents_md tests.test_autopilot_release tests.test_autopilot_layout tests.test_plugin_contract` and `python3 scripts/validate_plugins.py` - must pass before task 5

### Task 5: Correct the backlog item and add the repository rule

**Files:**
- Modify: `docs/backlog/20261206-autopilot-multi-project-account-limits.md`
- Modify: `AGENTS.md`
- Modify: `tests/test_autopilot_layout.py`

- [x] in the backlog item correct the row "Active runs": the cap of active stories is per flow, 3 by default, and `[epic] max_active_stories` sets it
- [x] keep its acceptance criteria as they are, also "(built-in default 3, no config key)": that rule is for the separate cap per account, not for `[epic] max_active_stories`; keep the item open and change no other text
- [x] in `AGENTS.md` add one rule to "Large Helper Scripts": read the limit of active stories only through `flows.max_active` (reader `timing.max_active`), and never compare with the default constant
- [x] add a layout test: no module of `autopilot_driver/` other than `timing` and `templates` names `MAX_ACTIVE`
- [x] run `python3 -m unittest tests.test_autopilot_layout tests.test_agents_md tests.test_autopilot_release` - must pass before task 6

### Task 6: Verify acceptance criteria

- [x] run the unit run one time: `python3 scripts/run_tests.py`
- [x] run `python3 -m unittest tests.test_autopilot_conductor_story` again if the unit run did not include it (see `INTEGRATION` in `scripts/run_tests.py`) - not necessary: the unit run included it
- [x] run `python3 scripts/trace_home_reads.py`: a config reader changed, so `AGENTS.md` requires this check. It runs the full suite (`--all`) under the trace and must exit 0
- [x] run `python3 scripts/validate_plugins.py` (the check of the plugin files; the repository has no other linter)
- [x] smoke test in one shell call, with a new `mktemp -d` folder, a temporary Git repository and the full isolation set of `AGENTS.md`: `config-init --tool autopilot`, `config-set` of the key to 5, then `config-summary` shows 5; set it to 0, then `config-summary` shows 3 and the issue
- [x] confirm that each changed branch has a test (the coverage of the changed code is 80% or more)
- [x] confirm with `git diff --stat master...HEAD` (the full branch, also the commits of earlier tasks) that `VERSION`, `cli-versions.json`, `Casks/` and `docs/releases/` did not change

## Post-Completion
- The full suite runs in CI on the pull request (Ubuntu, macOS and Windows)
- Owner: the key works for users after the next CLI release. A new option is a minor version (1.2.0), and its release notes name the key

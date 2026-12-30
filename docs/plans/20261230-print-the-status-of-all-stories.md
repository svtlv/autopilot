# Print the status of all stories

## Overview

Add the command `AP status [--flow ID]...`. It prints the status in the layout of "The Status of All Stories": first line, table, diagram, Note and side task lines. It uses no model. It reads saved records only. The chat runs the command and shows its text.

Decisions:

| Question | Decision |
|---|---|
| Flows with no `--flow` | Each flow of this repository that is not `done`, also a paused or stopped flow (answer of the user) |
| Flows with `--flow` | Each named flow, also a `done` flow. The option can repeat |
| Output | Markdown text, not JSON. `AP flow status` does not change |
| Writes | The command makes no record change of its own. The only exceptions are `endpass.look` for each printed flow and the restore of a lost record from the mirror. It calls no host and no model itself. It does no `settle_stop` and no side refresh |
| Versions | CLI `VERSION` 1.4.0, plugin 2.23.0 (or the next free number at merge) |

```
endpass.look (only a flow with a lost conductor starts its end pass)
      │
      ▼
flow.json ─────────┐
conductor.json ────┤
session state.json ┼──► statustext ──► AP status ──► the chat shows the text
questions, side ───┘
```

**Note:** the command first does the look that each command that shows a flow does. Then it reads the records that the driver saved.

## Context

- Files involved: `cli/autopilot_driver/statustext.py` (new), `cli/autopilot_driver/cli.py`, `cli/autopilot_driver/data/VERSION`, `plugin/skills/autopilot/references/monitoring.md`, `plugin/skills/autopilot/references/driver.md`, `plugin/skills/autopilot/SKILL.md`, `tests/test_autopilot_statustext.py` (new), `tests/test_plugin_contract.py`, `tests/test_plugin_find_cli.py`
- Related patterns: `endpass.look` as `flowwatch.flow_next` and `recovertext` call it (a command that shows a flow), `termreport.plain` and `termreport.brief` (control characters), `flowlist.recent_folders` and `flowlist.same_checkout` (flows of the repository), `simplestory.saved_story` and `publish.ended_publish` (SIMPLE flow), `watch.events_since` (saved timeline of a session), `mirror.mirrored_flows` (flows of the mirror), `side.tasks_of` (side record), `sidecli.add_parsers` (a parser with `description` and no `help`)
- Dependencies: none, standard library only

## Development Approach

- **Testing approach**: Regular (code first, then tests)
- Complete each task before the next one
- Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree
- A shell command that runs the driver uses a new `mktemp -d` folder and the variables of "Autopilot Test Isolation" in `AGENTS.md`
- Fix a small issue inside the scope of this plan. Record each other real issue as one file in `docs/backlog/` with one index line, and do not fix it
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Validation Commands

- `python3 scripts/run_tests.py`
- `python3 scripts/validate_plugins.py`

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Render the status of one flow

**Files:**
- Create: `cli/autopilot_driver/statustext.py`
- Create: `tests/test_autopilot_statustext.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout diagram and table)

- [x] Add the function that renders one flow from `flow.json`, `conductor.json`, the session state, the questions and the side record. The function writes no record
- [x] First line: the number of done and running stories and the number of open questions. Add one sentence for a paused, stopped or done flow
- [x] Table `#`, `Story`, `State`, `Now`, with each story in number order
- [x] `State`: `done` gives ✅ done; `planning`, `running`, `merging` give ▶ running; `queued` with all dependencies done gives 🟢 ready; other `queued` gives ⏳ waiting; `blocked` gives ⛔ blocked; `failed` gives ❌ failed
- [x] `Now` for a running story: from the stage in `conductor.json` (worktree, plan, publish, wait for CI, merge). In the stages `plan` and `run`, read the saved timeline of the plan session or of the run session with `watch.events_since(sdir, state, 0)`. The `events` of `state.json` hold only the last 40, so do not read them alone
- [x] Stage `plan`: the conductor keeps this stage during the plan review. If the last `phase-start` of the plan session has the phase `plan review`, show `plan review` with the round from its `section`. Else show `plan`
- [x] Stage `run`: `Task 3/8` from the last `task-start`, or the name of the phase of a later `phase-start`, with the round from its `section` when it has one. The `tasks` key counts checkboxes, so do not use it
- [x] `Now` for other stories: `PR #5` (GitLab: `MR !5`) for done (the next item covers a done story with no request); `needs 4` for waiting; `starts next` (in `flows.ready_steps`) or `starts when a place opens` for ready; fixed words for blocked and failed
- [x] `Now` for a done story with no request: an epic story with `pr_skipped` (the value that `epicmerge` accepts) shows `merged, no PR`. A SIMPLE flow with no `pr` in its publish records shows `pushed, no PR` when `publish.ended_publish` of its run session says `pushed`, else `done, no PR`
- [x] Diagram: only the stories that are left. Group stories with the same open dependencies (`3, 4, 5 ──▶ 6`). Leave out the diagram and the Note when fewer than two stories are left
- [x] Note: what an arrow means, the main blocker (the story that the most left stories wait for) and what starts next. With no arrow, say that no story waits for another story
- [x] Side lines under the table: id, state and work place (`s1 · running · worktree`). No brief and no result text. No line with no task
- [x] Pass each title and each value from a record through `termreport.plain`. Cut long titles. Escape `|`, `[`, `]`, `<` and the backtick in titles
- [x] SIMPLE flow: one row from the saved records: `simplestory.saved_story` (title, `run_session`) and `publish` of `flow.json`. Do not call `simplestory.view` or `plan_path`: they search the worktree and the repository. The state is done for a `done` flow, running with a run session, planning with a story record, else queued. A flow with no story yet: the first line with its stage, and no table
- [x] Add the module to Code Layout in `driver.md` at its import level
- [x] In the new test module, import `autopilot_fence` before the driver. `tests/test_autopilot_layout.py` checks this isolation
- [x] Write tests from records in a new temporary state folder: each state, each `Now` form, the diagram rules, side lines, a title with control characters and `|`, a SIMPLE flow, a flow with no stories, a missing session record
- [x] Write a test of a SIMPLE flow with an inaccessible worktree (mode 000 in the temporary folder, skip on Windows). The row still prints, and the test fails if `simplestory.plan_path` runs
- [x] Write a test with more than 40 events after the last `task-start`: `Now` still shows the task
- [x] Write a test with two plan review rounds in a plan session: `Now` shows round 2. Also test the phase of a run session
- [x] Write tests for a done epic story with `pr_skipped` and for a SIMPLE flow that ended after a push
- [x] Run `python3 scripts/run_tests.py`. It must pass before task 2

### Task 2: Add the command for one flow and several flows

**Files:**
- Modify: `cli/autopilot_driver/statustext.py`, `cli/autopilot_driver/cli.py`
- Modify: `tests/test_autopilot_statustext.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Commands table)

- [x] Add `status [--flow ID]...` with a `description` and no `help`, so the top help does not change
- [x] With no `--flow`: print each flow of this repository whose state is not `done`, newest first. With no such flow, print `There is no open flow.`
- [x] Find these flows in the state folder (`flowlist.recent_folders`) and in the mirror of the common Git folder (`mirror.mirrored_flows`). Read each id one time with `load_flow`, which restores a lost record. So an open flow that survives only in the mirror also shows
- [x] With more than one flow, put a heading with the flow id above each block
- [x] An unknown `--flow` id ends the command with an error, as other flow commands do
- [x] Select the flows first. Then call `endpass.look` for each flow that the command prints, before it reads the records of that flow. So a flow that this look ends still shows, as `done`
- [x] Do not call `settle_stop` or a side refresh
- [x] Add the `status` row to the Commands table of `driver.md`. It says that the command starts the end pass of a flow with a lost conductor
- [x] Write tests: two flows from test records print both layouts; a paused flow shows; a `done` flow shows only when named; a flow of another repository does not show
- [x] Write a test with two distinct `--flow` options: both flows print
- [x] Write a test of the automatic selection after state loss: set `AUTOPILOT_MIRROR_FENCE` to the temporary folder of the test repository, remove the flow folder from the temporary state folder of the test, and run the command with no `--flow`. The flow still prints
- [x] Write a test with a fake `conductlaunch.start`: a flow with a lost conductor gets `endpass.look`, and the fake gets one call for its end pass
- [x] Write a test for flows with no lost conductor: the state folder has the same files and bytes before and after the command
- [x] Run `python3 scripts/run_tests.py`. It must pass before task 3

### Task 3: Tell the chat to run the command and set the versions

**Files:**
- Modify: `plugin/skills/autopilot/references/monitoring.md`, `plugin/skills/autopilot/SKILL.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, `metadata.version` of each `plugin/skills/*/SKILL.md`, the version table of `README.md`
- Modify: `cli/autopilot_driver/data/VERSION`
- Modify: `tests/test_plugin_contract.py`, `tests/test_plugin_find_cli.py`

- [x] Rewrite "The Status of All Stories": run `AP --version` first. With CLI 1.4.0 or newer, run `AP status --flow <flow>` (or `AP status` for all open flows) and show its text as it is
- [x] With an older CLI, show the upgrade step of `install.md`. Do no manual status work
- [x] Keep the example and the rule table as the description of the output
- [x] In `SKILL.md`, keep the pointer to this section and remove any text that tells the chat to build the layout
- [x] Add a `run` entry to `CONTRACT` for `status --flow`, and add `status` to `RUN_COMMANDS`. Add a text step (`text=True`) for it, as `flow next` has. The fields of the entry are fixed words of the output of the flow of the test scene
- [x] In `tests/test_plugin_find_cli.py`, add the check that each instruction for `AP status` has `AP --version` and `1.4.0` before it, with an exception for `driver.md`
- [x] Set `VERSION` to 1.4.0 if it is still 1.3.0. Do not change `cli-versions.json`
- [x] Set the plugin version to 2.23.0, or to the next free number
- [x] Run `python3 scripts/run_tests.py` and `python3 scripts/validate_plugins.py`. Both must pass before task 4

### Task 4: Verify acceptance criteria

- [ ] Check that the test with two flows prints the layout from test records
- [ ] Check that the command starts no model, calls no host and makes no record change of its own. The only exceptions are `endpass.look` and the restore of a lost record from the mirror
- [ ] Run `python3 scripts/run_tests.py --all`. Fix each failure and run only its file again
- [ ] Run `python3 scripts/validate_plugins.py`

### Task 5: Update documentation

- [ ] Add `status` to `README.md` or `plugin/README.md` where they list commands for the user, with the need for CLI 1.4.0
- [ ] Do not write `docs/releases/v1.4.0.md`: Story 7 writes it
- [ ] Run `python3 scripts/run_tests.py`. It must pass

# Story 6: The chat rule for side work and the plugin minimum 1.1.0

## Overview
Stories 1 to 5 built the CLI part of side work: `AP side start/show/done/list/clean`, the routing, the `SIDE` lines of `flow next`, the report and the recovery. The CLI is 1.1.0 and the plugin is 2.4.0.

This story writes the rule for the chat. The chat answers small things itself, sends a change of a plan to `AP change add`, and sends any other task to a background subagent. The story also raises the plugin minimum to CLI 1.1.0 and removes the finished backlog items.

```
message of the user during a flow
  ├─ reply, status, stop, a task with no file change and a few reads ─► the chat answers
  ├─ change of the plan of a story ──────────────────────────────────► AP change add
  └─ any other task ─► brief file ─► AP side start ─► background subagent
                         │                              │ writes result.txt as its last act
                         ▼                              ▼
              flow next goes on          flow next: "SIDE s1 ended" ─► AP side show ─► relay ─► AP side done
```
**Note:** the watch of the flow never stops. The steps of the flow still start no subagent.

Answers to the open questions of this story:

| # | Question | Answer recorded in this plan |
|---|---|---|
| 6 | How does the plugin tell a user that the CLI is too old before the owner release? | The finder message for a too-old CLI stays as it is (no change in `find_cli.py`). The release notes `docs/releases/v1.1.0.md` say that the owner pushes the tag `v1.1.0` at once after the merge, and that the plugin refuses CLI 1.0.0 until then. |
| 7 | Does the chat start the subagent with the effort from the route? | Yes, when the Agent tool or the subagent call of the host takes an effort. Otherwise the chat passes the model only. A `null` model or effort in the route means the host default: the chat passes nothing for it. |

One more decision of this plan (the epic leaves it open): a subagent cannot ask the user during its run. When it needs a decision, the brief tells it to stop and to write one line `QUESTION: <text>` as the first line of the result file. The chat shows it as one question, after any open question of the flow, and starts a new side task with the answer in its brief. The chat never sends a message into a running subagent, so no `SendMessage` tool is needed.

## Context
- Files involved:
  - Rule: `plugin/skills/autopilot/SKILL.md`, `references/orchestrator.md`, `references/control.md`, `references/hosts.md`, `references/monitoring.md` (status layout)
  - Version: `plugin/scripts/cli-versions.json`, `tests/test_plugin_find_cli.py`, `tests/test_release_versions.py`, `scripts/validate_plugins.py` (message text only), `README.md` (line 88), `plugin/README.md`, `docs/releases/v1.1.0.md`, `tests/test_release_notes.py`
  - Backlog: `docs/backlog/20261213-autopilot-side-work-subagents.md`, `docs/backlog/20261219-plugin-readme-names-cli-1-0-0.md`, `docs/backlog/README.md`
  - Tests: `tests/test_autopilot_layout.py` (new class for the side rule; `ProgressBlockDocs.OUTSIDE`), `tests/test_autopilot_release.py` (the backlog test), `tests/test_plugin_contract.py` (read only)
- Related patterns:
  - `driver.md` "Side Work" and "Routing, Views and Recovery" already name the commands, the `SIDE s1 started` and `SIDE s1 ended` lines and the work places. The new text links to them and does not copy them.
  - Layout tests pin old phrases. Keep: "start no subagent for it" (SKILL.md), "The chat starts no subagent for the flow" (orchestrator.md), "A flow uses no subagent: its conductor runs each step" in the `| Subagents ` row of hosts.md. Add side work beside them.
  - `test_each_host_tool_has_a_row_with_a_fallback`: each host tool that a skill names (`Agent`, `wait_agent`) needs a hosts.md table row with a fallback cell.
  - `SKILL.md` is already above 2,000 words. Add at most 80 words there. Put the detail in `orchestrator.md`.
  - Every `AP side` form that a document uses already has a `CONTRACT` entry. No new CLI option appears, so `CONTRACT` needs no new entry. Run the contract test to confirm.
  - No new `.md` file is planned, so `GUARDED` does not change. If one is added, add it to `GUARDED`.
- Dependencies: Story 5 is merged. The plugin stays 2.4.0: the epic raised it once, in story 1, and the one final pull request carries it.
- Rule for every task: a test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver uses a new `mktemp -d` folder and the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Side findings: fix a small issue inside the scope of this plan now. Record any other real issue as one file in `docs/backlog/` with one index line, and do not fix it.

## Development Approach
- **Testing approach**: Regular (docs first, then the layout tests that pin them). The version task is TDD-like: change the tests with the range, then the file.
- Complete each task fully before the next.
- The text for the user follows ASD-STE100 (see the "Output Language" rules of `SKILL.md`). Imperative form in skills, never the second person.
- **CRITICAL: every task MUST include new or updated tests**
- **CRITICAL: all tests of the changed modules must pass before the next task** (run `python3 -m unittest tests.test_<module>`; run the unit run once, in the last task)

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Raise the minimum CLI version to 1.1.0

**Files:**
- Modify: `plugin/scripts/cli-versions.json`
- Modify: `tests/test_plugin_find_cli.py`, `tests/test_release_versions.py`, `tests/test_release_notes.py`
- Modify: `scripts/validate_plugins.py` (the example range in one message), `README.md` (line 88), `docs/releases/v1.1.0.md` (line 12)

- [x] change `RANGE` in `tests/test_plugin_find_cli.py` and the accepted range in `tests/test_release_versions.py` to `>=1.1.0,<2.0.0`
- [x] add a finder test: a fake CLI `autopilot 1.0.0` is "older" (the upgrade message, same exit code as `0.9.2`), `1.1.0` and `1.2.3` are inside, `2.0.0` is "newer". Keep the finder message text as it is (answer to question 6)
- [x] add a release-versions test: the low bound of the range equals `CLI_VERSION` (the minimum is the CLI of this release)
- [x] in `tests/test_release_notes.py`, class `Content`, `test_the_two_versions_and_the_range` (about lines 286-288) reads the accepted range from `cli-versions.json` and expects it in `docs/releases/v1.0.0.md`. That file holds only `>=1.0.0,<2.0.0`, and it is history: do not edit it. Pin the check to its own range: a constant `V1_0_0_RANGE = '>=1.0.0,<2.0.0'` in place of the `json.loads` read. Then the test stays green when the range is `>=1.1.0,<2.0.0`. The new v1.1.0 checks (below) read the real range
- [x] set `{"cli": ">=1.1.0,<2.0.0"}` in `plugin/scripts/cli-versions.json`
- [x] change the example range in the `validate_plugins.py` message and the range text in `README.md`
- [x] in `docs/releases/v1.1.0.md`: say that plugin 2.4.0 needs CLI 1.1.0 or newer in 1.x, that it refuses 1.0.0, and that the owner pushes the tag `v1.1.0` at once after the merge; add a check for these facts in `tests/test_release_notes.py`
- [x] run `tests.test_plugin_find_cli`, `tests.test_release_versions`, `tests.test_release_notes`, `tests.test_validate_plugins` and `python3 scripts/validate_plugins.py`

### Task 2: Write the chat rule for side work in the skill documents

**Files:**
- Modify: `plugin/skills/autopilot/references/orchestrator.md` (new section "Side Work", after "Change Requests")
- Modify: `plugin/skills/autopilot/SKILL.md`, `references/control.md`, `references/monitoring.md`
- Modify: `tests/test_autopilot_layout.py` (new class `SideWorkDocs`; `ProgressBlockDocs.OUTSIDE`)

- [x] `orchestrator.md` "Side Work": the three paths of the diagram above; side work is any task that is not a step and not a plan change, with the examples of the epic "Goal" (a fix in another repository, a search for the cause of a warning, a config change); the chat works alone only when the task needs no file change and at most a few reads; a plan change always goes to `AP change add`
- [x] the work place table (none, `--worktree [--repo] [--base]`, `--dir`): a task that changes files in the repository of the flow gets `--worktree`; the default is no work place
- [x] the brief: written to a file in a new `mktemp -d` folder outside any repository and outside the state folder. It holds the words of the user, the work place from the `side start` output, the tools or agents that the user named (for example `hermes`), the limits (no merge, no push, no other outside action that the user did not ask for), the expected result, and the order to write the result file as the last act. It holds no secret (the driver refuses one). The limits are a rule of the brief, not a barrier
- [x] the lifecycle: `AP side start --flow <flow> --brief-file <file> --host <claude|codex>`. The option `--host` is required, and `side.HOSTS` allows only `claude` and `codex`. The chat passes the host that it runs on (`claude` on Claude Code, `codex` on Codex): the route, the model and the brief logic depend on it. Then start the subagent in the background with the route (model, and effort when the host takes it), and go on with `AP flow next`; on `SIDE <id> ended` (or the host notification) run `AP side show`, relay the result in a few lines (what changed, the checks, the open decisions), then `AP side done`; the final message of a subagent that wrote no file goes in with `AP side done --result-file`
- [x] the watch lines: add the `SIDE` row to the table of "Watch the Flow" in `orchestrator.md`, one row for both lines: first cell `` `SIDE s1 started ...`, `SIDE s1 ended ...` ``. Action: `started` ends no wait, and the chat only goes on with `flow next`; `ended` means run `AP side show`, relay the result, then `AP side done` ("Side Work"). The cell ends with "The line is outside the block." Add `SIDE` to the sentence "An action line stays outside the block, as plain text: ..." in the same section. Add the same row to the "Flow loop" table of "Monitoring a Flow" in `monitoring.md`, as `` `SIDE s1 started ...`, `SIDE s1 ended ...` `` with a pointer to "Side Work" in `orchestrator.md`. `driver.md` already makes `SIDE` an action line outside the update block: do not change it. In `ProgressBlockDocs.OUTSIDE` of `tests/test_autopilot_layout.py` (about line 1805), add the first cell of the new row, so `test_each_block_line_says_block_and_none_says_one_line` pins "outside the block" for it. Keep `ProgressBlockDocs` green
- [x] the question of a subagent: the `QUESTION:` line; one question at a time; shown after an open question of the flow, never instead of it. The order: (1) `AP side show` reads the `QUESTION:` line; (2) the chat asks the user; (3) `AP side done` closes the asking task (it is `ended`); (4) a new `AP side start` begins the follow-up with the answer in its new brief. A task with a work place `none` or `--dir` starts again with the same work place. A task with `--worktree` made a worktree that `side done` keeps. So the follow-up uses `--dir <path of that worktree>` (the path that `side start` printed for the first task), and its brief says that the folder holds the partial work. It never uses a second `--worktree` for it, because that starts again from the base and loses the partial work. The chat runs `AP side clean` for the first task only after the follow-up is `done`. `sideplace.check_dir` refuses only the state folder, the checkout of the flow and the worktrees of active flows, so the sibling side worktree `<repo>-side-<id>` is a valid `--dir`. Task 2 adds no driver code
- [x] `SKILL.md` Step 5 and "Rules": one short bullet each that points to "Side Work" (at most 80 words); keep "start no subagent for it"
- [x] `control.md` "Mid-Run Requests": add a table row for side work (the chat does not edit files during a run stays true) and a note that the watch of the flow continues; `monitoring.md` "The Status of All Stories": add the rule that the status names each side task by id, state and work place under the stories table
- [x] `SideWorkDocs` tests: each document holds its key phrases (the three paths, the `--worktree` rule, the `--host` rule, the brief items, the order of `show` then `done`, the `QUESTION:` order with `done` before the new `start` and `--dir` for the follow-up of a worktree task, one question at a time, the status rule, the `SIDE` row in both tables, "The chat starts no subagent for the flow" still present); the `AP side` forms match `CONTRACT` (run `tests.test_plugin_contract`)
- [x] run `tests.test_autopilot_layout` and `tests.test_plugin_contract`

### Task 3: Write the host rows for side work

**Files:**
- Modify: `plugin/skills/autopilot/references/hosts.md` (the `| Subagents ` row, a new section "Side Work")
- Modify: `tests/test_autopilot_layout.py`

- [x] the `| Subagents ` row: add the side-work subagent beside the read-only helper, keep "A flow uses no subagent: its conductor runs each step", and give the fallback: the chat does the work itself
- [x] new section "Side Work" with a table, one row for each host. The columns are `Host`, `Start`, `End signal` and, as the last column, `Fallback` (`FALLBACK_HEADS` and `fallback_rows` in `tests/test_autopilot_layout.py` count a row only when the last column is headed `Fallback`, `When missing` or `Another host or terminal`, and its last cell is not empty). Put each host tool in a non-last cell of a row whose `Fallback` cell is filled:
  - Claude Code: `Start` is the `Agent` tool in the background, with the model and, when the tool takes it, the effort of the route; `End signal` is the `SIDE <id> ended` line of `flow next`, and faster the background-task notification; `Fallback`: the subagent wrote no result file, so its final message goes in with `AP side done --result-file`
  - Codex: `Start` is a subagent with the model and effort of the route; `End signal` is the `SIDE <id> ended` line and the wait tool of the host, `wait_agent`; `Fallback`: the same as Claude Code. `wait_agent` stands in the `End signal` cell, not in the `Fallback` cell
  - a host with no subagent tool: see the next item
- [x] the value of `--host` and the fallback of a host with no subagents. `side start` takes only `claude` or `codex`, so the chat always passes the host that it runs on, also when it has no subagent tool. In that case the chat does the task itself, in this order: `AP side start ... --host <its host>` (the record, the work place, the route and the report stay), do the work in the work place that `side start` printed (the `--worktree` folder, the `--dir` folder, or the chat folder for no work place), then `AP side done --flow <flow> --id <id> --result-file <file>`, because the task is still `running` and has no result file. The result file holds the same few lines as a subagent result. The row `Fallback` cell for this case reads: the chat does the task itself, then closes it with `--result-file`. The chat still goes on with `flow next` between steps of long work
- [x] say that a failed or `host-default` route means no model and no effort are passed (answer to question 7)
- [x] tests: the new rows exist, and `fallback_rows` returns text that holds `Agent` and `wait_agent` (the existing `test_each_host_tool_has_a_row_with_a_fallback` then passes: run it); the old `| Subagents ` row phrase stays; the section names the three cases (Claude Code, Codex, no subagents) and the `--host` rule
- [x] run `tests.test_autopilot_layout`

### Task 4: Update the plugin README and remove the finished backlog items

**Files:**
- Modify: `plugin/README.md`
- Delete: `docs/backlog/20261213-autopilot-side-work-subagents.md`, `docs/backlog/20261219-plugin-readme-names-cli-1-0-0.md`
- Modify: `docs/backlog/README.md` (remove the two index lines, renumber the list)
- Modify: `tests/test_autopilot_release.py` (class `BacklogAndConfig`)

- [x] `plugin/README.md`: change these lines (numbers are from the file now; read it again before the edit):
  - line 69, the Note of "What Is New in 2.4.0": the minimum CLI is now 1.1.0 (`cli-versions.json` is changed)
  - line 727: "now `1.0.0`" becomes `1.1.0`
  - lines 943 to 945, the "Install" status: "1.0.0 or a later 1.x" becomes "1.1.0 or a later 1.x", and the tag `v1.0.0` becomes `v1.1.0`
  - line 959, "The CLI That the Plugin Needs": "now `>=1.0.0,<2.0.0`" becomes "now `>=1.1.0,<2.0.0`"
  - lines 75 and 80 stay as they are. Both are in "What Is New in 2.3.0", which is history: they say what 2.3.0 did when CLI 1.0.0 was the CLI. Lines 379 and 937 name agrouter v1.0.0, not the CLI: they stay too
  - the backlog item `20261219-plugin-readme-names-cli-1-0-0.md` lists lines 75 and 80 as lines to change. This plan decides that they stay as history, so removing the item is consistent: its other lines (727, 943 to 945, 959) and the "What Is New in 2.4.0" rows are done here. Say so in the commit message
- [x] "What Is New in 2.4.0": add rows for the `side` commands, the rule of the chat, the `SIDE` lines of `flow next`, the side items of `flow recover`, the `side` field of the report and the clean-up of side worktrees; the Note says the minimum CLI is now 1.1.0
- [x] remove the two backlog files and their README lines; renumber the list. `tests/test_autopilot_release.py` class `BacklogAndConfig` already checks that each item has an index line, that each link of the index resolves to a file, and that the numbers count from one with no gap. Add no new link test. Add one small test there, in the style of `test_the_five_items_of_the_epic_are_gone_with_their_lines`: the two full file names are gone from the folder and from the index
- [x] run `tests.test_autopilot_release`, `tests.test_autopilot_layout`, `tests.test_validate_plugins`, `tests.test_release_versions` and `python3 scripts/validate_plugins.py`

### Task 5: Verify acceptance criteria

- [x] run the unit run: `python3 scripts/run_tests.py` (the layout, contract, version and finder tests must pass)
- [x] run `python3 scripts/validate_plugins.py`, and `claude plugin validate ./plugin` when `claude` is on the `PATH`
- [x] run `python3 scripts/build_release.py check-tag v1.1.0` (it must still pass)
- [x] check that `docs/backlog/20261213-autopilot-side-work-subagents.md` is gone and that `docs/backlog/README.md`, `plugin/` and `tests/` do not name it. The epic `docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md` (lines 8 and 211) and this plan name it as history: leave them out of the check (for example `grep -rn 20261213-autopilot-side-work-subagents docs/backlog plugin tests`) (checked: the file is gone; the only hit is the removal test in `tests/test_autopilot_release.py`, which must name the file to prove it is gone)
- [x] check that `AGENTS.md` needs no change (no new module, no new `.md`); change it only if a rule changed

## Post-Completion
- The owner pushes the tag `v1.1.0` from `master` after the merge, as "Release Steps of the Owner" says. Until then, the plugin 2.4.0 refuses CLI 1.0.0. No story and no agent pushes the tag.
- The owner starts one manual check of the rule in a live flow in Claude Code and in Codex (a side task with no work place, one with `--worktree`).

# Restart a lost conductor in flow recover

## Overview
Today `flow recover` gives no item for a flow that its conductor runs. It gives only the text `its conductor runs it`, and the watchdog restarts a lost conductor. This plan changes one case. A flow has a conductor record (`conductor.json`) with state `running` or `waiting`, and the conductor process is dead. For this flow, `flow recover` gives one item. The command of the item restarts the conductor: `AP flow conduct --flow <flow>` (the default `--by user`). The item starts no chat worker and changes no state.

All other cases keep their output: a live conductor, a `refused` record, a `done` or `stopped` record, a flow with no conductor record, and a quiet flow (state `stopped` or `done`).

This is Story 6 of the epic `docs/designs/completed/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md`. It does the item `20261210-autopilot-recover-lost-conductor`. That backlog file is already removed, so there is no file to delete.

## Context
- Files involved:
  - `cli/autopilot_driver/recover.py` (the `Flow` and `Part` classes, `conducted`, `plan`)
  - `cli/autopilot_driver/conductrec.py` (`restart_due`, `alive`, `locked`; docstring only)
  - `cli/autopilot_driver/recovertext.py` (prints `run here`; no change expected)
  - `tests/test_autopilot_recover.py` (the test `test_a_lost_conductor_gives_no_item_only_the_reason` must change)
  - `tests/test_autopilot_layout.py` (`RECOVER_WORDS`, `RECOVER_ACTIONS`, doc checks)
  - Docs: `plugin/skills/autopilot/references/orchestrator.md` ("Recover the Flow", line 135), `recovery.md` ("After a Kill", "Flows, Workers and Conflicts"), `driver.md` (the `flow recover` row, "The claim readers", the `recover.py` row), `plugin/README.md` (the After a Kill note)
- Related patterns:
  - The item uses the action `continue` ("the chat runs the command"). So no new action word enters `ACTIONS`, `RECOVER_ACTIONS` or the docs tables.
  - `conductrec.restart_due(flow, finished, info)` is the rule that the watchdog uses: work left, record not `done`, `stopped` or `refused`, and no live pid and no live process lock. Reuse it. Do not write a second rule.
  - A `refused` record keeps its text `its conductor stopped (...)`, because the user must read `conductor.log` first.
  - The item belongs to the part of the flow itself (no story). Each story part still returns an empty text.
  - The `stopping` flow keeps its filter (only `watch` items). A `stopped` or `done` flow returns early in `plan`.
- Dependencies: story 4 is merged. No new module, so no change to the Code Layout table of `driver.md` except the text of the `recover.py` row.
- Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`, as `FlowState` does). It never deletes or writes the autopilot state folder, a flow file or another worktree. A test starts no real process: it uses a fake record and a dead pid from `dead_pid()`. A test that could reach `conductlaunch.start` patches it to fail.
- Side findings: fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it.

## Development Approach
- **Testing approach**: Regular (code first, then tests), in small steps.
- Complete each task fully before moving to the next.
- Run only the test files of the changed modules after each task. Run the unit run once, in the last task.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Give an item for a lost conductor in recover.py

**Files:**
- Modify: `cli/autopilot_driver/recover.py`
- Modify: `cli/autopilot_driver/conductrec.py` (docstring of `owns` only)
- Modify: `tests/test_autopilot_recover.py`

- [x] in `recover.py`, add a function `lost_conductor(flow, info)`: it returns the record when `conductrec.restart_due(flow, flowdone.flow_finished(info), info)` is true, else None. Keep `conducted()` for the live and `refused` texts
- [x] in `Flow.__init__`, set `self.lost = lost_conductor(flow, self.info)` beside `self.conducted`
- [x] in `Part.recover`, in the `self.data.conducted` branch: for the flow part (`sid is None`) with `self.data.lost`, return `self.item('continue', self.info.get('stage'), <why>, f'AP flow conduct --flow {self.flow}')`. The why says that the conductor process is lost (record state, no live process) and that the command starts it again in the background. A story part still returns an empty text. A `refused` record still returns the `its conductor stopped` text, with no item
- [x] keep `plan()` read-only: it makes no commit, no start and no write. Update the module docstring of `recover.py` in two places: the `continue` line of the list "The first that fits counts" (it now says "the triage of a `pending` flow" only; add the restart of a lost conductor) and the paragraph about conducted flows. Update the docstring of `conductrec.owns` to say that a lost conductor gives one item and the watchdog also starts it
- [x] `wakecmd.fire` (`cli/autopilot_driver/wakecmd.py:127`) also calls `recover.plan`, so `flow wake --fire` now gives the `continue` item for a lost conductor. Check `wakecmd.fire_text` and `tests/test_autopilot_wake.py` (no test there names `recover` today): the text must show the item like any other item. Add one test with a fake `running` record and a dead pid that shows the item in `out['recover']`, or record in the task notes that no change is needed
- [x] update the existing test `test_a_lost_conductor_gives_no_item_only_the_reason`: a record `waiting` with no live pid now gives one `continue` item with `AP flow conduct --flow <flow>`
- [x] write new tests in `tests/test_autopilot_recover.py` (class with a fake record, `dead_pid()` and no real process):
  - record `running` with a dead pid: one item, action `continue`, command parses with `ap_words` to `flow conduct --flow <flow>` and `args.by == 'user'`; the stories of an epic flow give no item; the text shows `run here`
  - record `waiting` with a dead pid: the same item
  - live record (`pid=os.getpid()`, `token=common.own_token()`): no item, why `its conductor runs it`
  - `refused` record with a dead pid: no item, why `its conductor stopped`
  - record `done` or `stopped` on an active flow: no item, why `no conductor runs it` (output unchanged)
  - flow state `stopped` or `done` with a `running` dead record: no item, why `it is stopped` or `it is done` (the quiet flow keeps its output)
  - a simple flow with a lost conductor gives the same item
  - the `recover` helper already checks that the state and the repository do not change; add a patch of `conductlaunch.start` that fails, so a test proves that `flow recover` starts nothing
- [x] run `python3 -m unittest tests.test_autopilot_recover tests.test_autopilot_wake` - must pass before task 2

### Task 2: Update the docs and the layout tests

**Files:**
- Modify: `plugin/skills/autopilot/references/orchestrator.md`
- Modify: `plugin/skills/autopilot/references/recovery.md`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `plugin/skills/autopilot/references/hosts.md`
- Modify: `plugin/README.md`
- Modify: `tests/test_autopilot_layout.py`

- [x] `orchestrator.md`: in the line 135 row (`QUIET WORKER driver`), say that `flow recover` now gives one `run here` item that restarts the conductor. In "Recover the Flow", change the diagram, add a row for `run here: AP flow conduct --flow <flow>` (run it in the background, like the `refused` row), and keep the rows `its conductor runs it` (live conductor), `its conductor stopped` and `no conductor runs it`. Keep the Note under the diagram
- [x] `recovery.md`: change the paragraph "A part of a flow that its conductor runs gets no item" and the `QUIET WORKER` row of "Flows, Workers and Conflicts": a dead conductor gives one `continue` item with `AP flow conduct --flow <flow>`; the watchdog may start it first, and a second start is harmless (the process lock). Add the `continue` example to the actions table
- [x] `driver.md`: update the `flow recover` row (line 65), the table "The claim readers" (the `recover.py` row), the closing sentence ("`flow recover` reports a lost session and a dead conductor, and the watchdog starts the conductor again"), and the `recover.py` row of the Code Layout table. Keep the words `its conductor runs it` and `its conductor stopped`, which the layout tests check. Keep the sentence "No chat starts a worker for it". These phrases stay verbatim, because layout tests assert them: in `driver.md`, "`flow recover` reports a lost session and a dead conductor, and the watchdog starts the conductor again" (`tests/test_autopilot_layout.py:1499,1757,1767`) and "Only the items of the chat stay" (line 1774). Add the new words after them, or in another sentence; do not reword them
- [x] `hosts.md`: the sentence "The watchdog starts it again. The chat starts no subagent" (`tests/test_autopilot_layout.py:1674`) stays verbatim. Add, next to it, that `flow recover` also gives the user one command to restart the conductor, if the text says that only the watchdog restarts it. If the text already fits, make no edit and say so in the task notes
- [x] `plugin/README.md`: adjust the Note under the After a Kill diagram if it says that only the watchdog restarts a conductor
- [x] `tests/test_autopilot_layout.py`: add the new command text to the checks of `RECOVER_WORDS` and `test_flow_recover_gives_no_worker_item_for_a_flow_of_the_conductor` (the doc and the code name the same words); keep `WORKER_WORDS` clean. Rename a test whose name says "no item" for a lost conductor. The tests at lines 1499, 1674, 1757, 1767 and 1774 check the phrases above and stay unchanged; only the `RECOVER_WORDS` check and the test `test_flow_recover_gives_no_worker_item_for_a_flow_of_the_conductor` change
- [x] run `python3 -m unittest tests.test_autopilot_layout tests.test_agents_md tests.test_autopilot_recover` - must pass before task 3

### Task 3: Verify acceptance criteria

- [x] run `python3 -m unittest tests.test_autopilot_recover tests.test_autopilot_wake`. Do not run the integration files `test_autopilot_conductor_kill`, `test_autopilot_kill` and `test_autopilot_watchdog_kill` locally: none of them calls `flow recover` or `recover.plan`, and AGENTS.md says to run an integration file only when it tests the changed code. The CI `--all` run covers the epic criterion "the kill and recover tests pass"
- [x] run the unit run once: `python3 scripts/run_tests.py` - must pass
- [x] run `python3 scripts/validate_plugins.py`
- [x] check that the done, stopped and quiet cases print the same text as before (the tests of task 1 hold the strings)
- [x] check with `git status` that no file outside `cli/`, `plugin/`, `tests/` and `docs/` changed, and that any new backlog file has one index line in `docs/backlog/README.md`

### Task 4: Update project documents

- [x] check `AGENTS.md`: the rule about the claim label `driver` already says "no chat starts a worker for it"; change it only if it says that `flow recover` gives no item for a lost conductor (checked: no change needed)
- [x] do not edit the epic file by hand if the driver marks Story 6 as done at merge (not edited)

## Post-Completion
- A manual check in a real chat: kill a real conductor, run `AP flow recover --flow <flow>`, run the given command, and watch `flow next`. This needs a real flow, so the plan does not run it.

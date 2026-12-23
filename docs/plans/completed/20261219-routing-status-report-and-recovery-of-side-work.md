# Routing, status, report and recovery of side work (Story 4)

## Overview
Story 4 of the epic `docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md` adds four things to the side work of Story 3:

- `side start` routes the brief with the type `side` through agrouter.
- `flow status`, `flow next`, `report` and `flow recover` show each side task by id, with fixed text only.
- A task whose chat is lost gets one recovery item.
- A side task never hides an open question and never delays an update line.

Settled answers of the open questions of this story (they go into "Side Work" of `driver.md`):

- Question 4, "How does the brief check find a secret?": reuse the checks that Story 3 already built in `side.check_brief` (`ini.names_secret`, `decidejob.secret_in`, `decidejob.known_secrets`). The check runs before any routing and before any write. It refuses and never redacts. This story adds only a test that a refused brief makes no agrouter call.
- Question 5, "Which line does `flow next` show for a side task?": one line at start and one line at end, with fixed text and the id.
  - The end line (`SIDE s1 ended ...`) ends the wait of `flow next` at once. It is the end signal for a host with no background-task notification.
  - The start line (`SIDE s1 started ...`) never ends a wait. The next report carries it. The chat made the task itself, so a call that returns only for this line would be noise.
  - A new chat (replay) hears both lines again, for each task that is `running` or `ended` and not `done`.

Other decisions:

- The route holds fixed words only: `host`, `model`, `effort`, `source`. `side.json` never holds the `reason` text of agrouter, and no log line of a side route holds it: for a failed call it can hold agrouter stderr, which is not fixed text.
- The log line has `role` `side-<id>` and `type` `side`. Its `reason` is a fixed word line (`routed by agrouter` or `host default`), not the text of agrouter. The `subagents` list of `report` shows it with no change of `ROUTE_KEYS`, and so shows fixed text only.
- Routing runs after the task is `running`, not while it is `starting`. A kill or a lost chat during the call leaves a `running` task (with no route, so the host default). The recovery item of task 4 covers it. A `starting` task needs no new item.
- The limit of time for a `running` task is `side.STALE_S` (Story 3 set it, question 3).
- No new CLI option: the new `side` type of `route-agent --type` is the only new value. Check that no `CONTRACT` entry is needed.
- `recover` stays read-only. A pure helper gives the state of a task whose result file is settled but not yet moved to `ended`.

## Context
- Files involved:
  - `cli/autopilot_driver/routing.py`, `side.py`
  - `cli/autopilot_driver/waiting.py` (`status_view`, and its module docstring)
  - `cli/autopilot_driver/flowwatch.py` (`FlowWatch.check`, `report`, `flow_next` replay), `flowtext.py` (`news_lines`)
  - `cli/autopilot_driver/report.py`, `recoverchat.py`, `recover.py` (docstring)
  - `plugin/skills/autopilot/references/driver.md`, `report.md`
  - New tests: `tests/test_autopilot_side_route.py`, `tests/test_autopilot_side_views.py`
  - Fixture changes: `tests/test_autopilot_side.py` (`SideCase.setUp`), `tests/test_autopilot_side_scenario.py`, `tests/test_autopilot_side_clean.py`, `tests/test_autopilot_mirror.py` (it calls `side.start`)
- Related patterns:
  - `routing.route_agent` and `cmd_route_agent` (one `kind: route` line in `decisions.jsonl`)
  - `routing.route_decision`
  - The cursor of `flowwatch` (`seen.json`: `lost`, `lapsed`)
  - `recoverchat.decision_items` (`chat.item`, `chat.block`)
  - `tests/test_autopilot_decide_route.py` (the fake agrouter: patch `routing.uses_router`, `routing.router_catalog`, `routing.find_program` and `common.run_quiet`)
  - `tests/autopilot_route.py` (`no_router`)
- Rules of AGENTS.md that apply:
  - Views and lines for the owner chat show fixed text and ids only.
  - Write state only through the `common` helpers.
  - Patch a name in the module that looks it up.
  - A `done` flow reports no side line (`DONE_NEWS` has no `side` key).
  - A new `.md` file under `plugin/skills/` goes into `GUARDED` (this story adds none).
  - Do not raise the plugin version: Story 1 made it 2.4.0, and `tests/test_release_versions.py` keeps it.
- Dependencies: none new. Standard library only.
- Test isolation rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`) and never deletes or writes the autopilot state folder, a flow file or another worktree. A subprocess test sets `AUTOPILOT_STATE_DIR`, `HOME` and the other isolation variables of "Autopilot Test Isolation" to that folder. It uses a PATH with no real `agrouter`.

## Development Approach
- **Testing approach**: Regular (code first, then tests), one task at a time.
- Complete each task fully before the next one.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before the next task starts.**
- After each task, run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run (`python3 scripts/run_tests.py`) once, in the last verify task. Do not run `--all` or `--integration`.
- Record any other real issue as one file in `docs/backlog/` with one line in `docs/backlog/README.md`. Do not fix it here.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Route the brief of `side start`

**Files:**
- Modify: `cli/autopilot_driver/routing.py`, `cli/autopilot_driver/side.py`
- Modify: `tests/test_autopilot_side.py`, `tests/test_autopilot_side_scenario.py`, `tests/test_autopilot_side_clean.py`, `tests/test_autopilot_mirror.py`
- Create: `tests/test_autopilot_side_route.py`

- [x] In `routing.py`, add `SIDE = 'side'`. Add `DECISION_TYPES = ('plan', 'run', 'review')` and set `TYPES = DECISION_TYPES + (SIDE,)`. Make `route_decision` check `DECISION_TYPES`, so a decision model still has no type `side`.
- [x] In `routing.py`, add one helper (for example `log_route(flow, role, type_, route, reason)`) that writes the `kind: route` line with `common.log_decision` and keeps the `OSError` guard (a failed write never stops the caller). Make `cmd_route_agent` use it, so no call is copied.
- [x] In `side.start`, after the task is set to `running` (the edit after `common.crash_point('side.placed')`, and after the check that the flow did not stop), call `routing.route_agent(routing.SIDE, <stored brief path>, host, info['repo'])`. Never hold `side.lock` during the call. A kill during the call leaves a `running` task with no route.
- [x] Store `route` as `{host, model, effort, source}` in the task with a second `edit` (fixed words only; a `rule` route has the source `host-default`). Skip the store when the task is gone or no longer `running`; the start output then shows the state, as it does now.
- [x] Write one `kind: route` line through the helper with `role=side-<id>`, `type=side`, `host`, `model`, `effort`, `source`, `session=None` and a fixed `reason` (`routed by agrouter` or `host default`). Never write the `reason` text of agrouter to this line.
- [x] Keep the existing order: the refusals (flow state, options, brief secret, work place) come before any agrouter call, so a refused start makes no call and no line.
- [x] Update the module docstring of `side.py`: the `route` field and the layer line (it now imports `routing`). Check that `routing` imports nothing that imports `side`. Update the docstring of `routing.py`: the type `side` and the new helper.
- [x] Give every existing test that calls `side.start` a fixture with no real router: `autopilot_route.no_router(self)` in `SideCase.setUp` and in the scenario, clean and mirror tests (`tests/test_autopilot_mirror.py:108` calls `side.start(flow, ..., 'codex')`). `test_autopilot_side_place.py` never calls `side.start` and `test_plugin_contract.py` already has no router (`autopilot_ready.configs`), so leave both as they are.
- [x] Write `tests/test_autopilot_side_route.py` with a fake agrouter. Each test has its own `mkdtemp` state folder and repository. The tests show:
  - an agrouter answer gives the route in the task record and one `route` line in `flows/<flow>/decisions.jsonl` with `role` `side-s1` and `type` `side`
  - agrouter gets the stored `side/<id>/brief.md` and the right `--cli`
  - the Codex host passes the model id as it is, and the Claude host gets the family word
  - a timeout, an exit code other than 0 and a bad answer give the host default (`model` and `effort` null) and the task still starts
  - "No router" gives the host default with no call
  - a repository classifier key skips the call
  - a brief with a secret value or a secret key name makes no call, no line, no task and no folder (question 4)
  - a refused `--dir` makes no call
  - `side.json` and the `route` line of the side task hold no `reason` text of agrouter (a marker word in the fake agrouter reason and in its stderr stays out of both)
  - a kill during the routing call (patch `routing.route_agent` to raise) leaves a `running` task with no route
- [x] Run `python3 -m unittest tests.test_autopilot_side_route tests.test_autopilot_side tests.test_autopilot_side_scenario tests.test_autopilot_side_place tests.test_autopilot_side_clean tests.test_autopilot_mirror tests.test_plugin_contract tests.test_autopilot_router_context` - must pass before task 2.

### Task 2: Show side tasks in `flow status` and `flow next`

**Files:**
- Modify: `cli/autopilot_driver/side.py` (a pure `seen_state`), `cli/autopilot_driver/waiting.py`, `cli/autopilot_driver/flowwatch.py`, `cli/autopilot_driver/flowtext.py`
- Create: `tests/test_autopilot_side_views.py`

- [x] In `side.py`, add a pure function `seen_state(flow, task, now=None)`. It gives `ended` for a `running` task whose result file is settled (`settled_size`), else the state of the task. It writes nothing. Recovery and the views use it.
- [x] `waiting.status_view` adds `side`: the tasks from `side.list_tasks(flow)` (`id`, `state`, `work`, `route`, times, `stale`, no text). A flow with no tasks gets `[]`.
- [x] Update the module docstring of `waiting.py`: it no longer imports only `common` and `flows`, it also imports `side`. Check that `side` imports nothing that imports `waiting`.
- [x] `FlowWatch.check` calls `side.refresh(flow)` for a flow that is not in `QUIET_STATES`. It compares the tasks with `cursor['side']` (id → the state reported).
  - A task `ended` and not yet reported as `ended` goes to `found['side']`, which ends the wait.
  - A task `running` with no entry goes to the start list of `self.last`. It ends no wait.
- [x] `FlowWatch.report` puts both lists into `out['side']` as `{id, state}` (`ended` or `running`).
  - It updates `cursor['side']` and drops ids that are not in the record.
  - It counts `out['side']` in the `heartbeat` rule, so a report with a side line is not `NO NEWS`.
  - `DONE_NEWS` stays as it is: a done flow reports no side line.
- [x] `flow_next` resets `cursor['side']` to `{}` on a replay (a new chat), like `lost` and `lapsed`.
- [x] `flowtext.news_lines` adds one fixed line for each `out['side']` entry, after the `LOST` and `QUIET WORKER` lines:
  - `SIDE s1 started · the watch goes on`
  - `SIDE s1 ended · its result waits: run AP side show --flow F --id s1, tell the user, then run AP side done --flow F --id s1`
  - The lines hold no repository text and no result text. They are not in the update block and not in `to_check`.
- [x] Write the tests in `tests/test_autopilot_side_views.py` (the fixture of `test_autopilot_flowwatch.py`, a temporary state folder, no conductor, `no_router`):
  - `flow status` lists each task by id with the route and the state, and holds no brief or result text (a marker word in both files never appears)
  - a result file that settles moves the task to `ended` and the end line comes once, and the end line ends a `flow next --timeout` wait at once
  - the start line comes with the next report and ends no wait
  - an open question and an ended task are in the same report, and the question text block stays last
  - a routine update line and an ended task are in the same report, so the side task delays no update line
  - a new chat (replay) gets the line of each `running` and each `ended` task again
  - a `done` task and a done flow give no line
- [x] Run `python3 -m unittest tests.test_autopilot_side_views tests.test_autopilot_flowwatch tests.test_autopilot_side tests.test_autopilot_termwatch` - must pass before task 3.

### Task 3: Show side tasks in the report

**Files:**
- Modify: `cli/autopilot_driver/report.py`, `plugin/skills/autopilot/references/report.md`
- Modify: `tests/test_autopilot_side_views.py`, `tests/test_autopilot_report.py` (only if an exact-key test needs it)

- [x] `report_data` adds `side`: one row for each task of the flow (empty list when there is none, when `flow` is `None` (a `report --session` with no flow), and for a flow with no `flow.json`). Guard on `flow` before `side.tasks_of(flow)`, because `common.flow_dir(None)` raises. A row holds the fixed fields of `side.public` (id, state, work kind and branch, route, times, `result_size`, `secret`, `checkout_changed`, `cleaned`, `worktree_removed`). It adds the fixed line `CHECKOUT_WARNING` as `warning` when `checkout_changed` is true. It holds no brief and no result text.
- [x] The route of each task also reaches `subagents`: the `kind: route` lines of the flow log already pass through it. The `role` `side-<id>` links the two.
- [x] `report.md`: add the `side` field to the list of report fields and one short table of its row fields. Add no new `.md` file.
- [x] Add tests:
  - the report shows the route of a side task in `subagents` and the row in `side`, with fixed text only
  - a task with a changed checkout has the warning line
  - a flow with no side task has `side == []`, and a report of a session with no flow (`flow` is `None`) has `side == []` and does not raise
  - the `reason` of a side route in `subagents` is the fixed line, also when the agrouter call failed with stderr text
  - a kept worktree and a `--dir` task show their kind and path
- [x] Run `python3 -m unittest tests.test_autopilot_side_views tests.test_autopilot_report tests.test_autopilot_lost_report tests.test_autopilot_layout` - must pass before task 4.

### Task 4: Recovery items of side tasks

**Files:**
- Modify: `cli/autopilot_driver/recoverchat.py`, `cli/autopilot_driver/recover.py` (docstring only)
- Modify: `tests/test_autopilot_side_views.py`, `tests/test_autopilot_recover.py` (only if a count of items changes)

- [x] Add `side_items(data, chat)` to `recoverchat.items`, after the wake item and before the decision items. It reads `side.tasks_of(data.flow)` and `side.seen_state`. It gives one item for each task and writes nothing.
  - A task `ended` (also a `running` task with a settled result file) and not `done`: action `side`. The reason is fixed: `side task s1 has a result that no chat relayed: show it to the user, then close it`. The command is `AP side show --flow F --id s1`. The `why` names `AP side done --flow F --id s1` as the step after it.
  - A task `running` past the limit of time (`side.stale`): a `blocked` item (`chat.block`). The reason is fixed: `side task s1 is running with no sign of life for N min`. The next step tells the chat to check the subagent with its host, and, when the subagent is lost, to ask the user whether to start the task again or to close it with `AP side done --flow F --id s1 --result-file FILE`.
  - A `starting`, `stopped` or `done` task gives no item. A stopped flow or a done flow gives no item (`plan` returns first). A `stopping` flow keeps only `watch` items.
- [x] Make sure that `recover_text` prints the new action with its folder-free `run here` line, and that `flow wake --fire` prints the same plan.
- [x] Update the docstring of `recover.py` and `recoverchat.py`: the new items and the action `side`.
- [x] Add tests (temporary state folder, fake clock through the `mtime` of files):
  - an `ended` task gives one `side` item with the show command
  - a `running` task with a settled result file also gives that item, and `recover` wrote nothing (the record is unchanged)
  - a `running` task that is older than `STALE_S` gives one `blocked` item with fixed text
  - a young `running` task gives no item
  - a `done` task and a `stopped` flow give no item
  - two tasks give two items
  - no result text or brief text is in any item
- [x] Run `python3 -m unittest tests.test_autopilot_side_views tests.test_autopilot_recover tests.test_autopilot_wake` (use the real name of the wake test file if it differs) - must pass before task 5.

### Task 5: Update the documents

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/README.md` (the `route-agent` types)
- Modify: `docs/backlog/` (only if a real new issue came up)

- [x] In the table of commands, update the rows of `flow status` (the `side` list), `flow next` (the two `SIDE` lines, the cursor key `side`, the end line ends the wait), `flow recover` (the `side` item and the `blocked` item, and that `recover` still writes nothing), `report` (the `side` field and the `side-<id>` routes in `subagents`) and `route-agent` (the type `side`).
- [x] In "Side Work": remove the sentence that says the routing and the views come with Story 4. Update the `route` row of the record table (`host`, `model`, `effort`, `source`; no `reason`). Add a short section "Routing, Views and Recovery" with a table of the four views and what each shows. Record the answers to questions 4 and 5 and the rule that a side task never hides a question and never delays an update line.
- [x] Update the text that says `route-agent` accepts only `plan`, `run` and `review`: the `route-agent` row of `driver.md`, line 66 of `plugin/README.md` and the docstring of `routing.py` (task 1). They name the type `side` too, and say that a decision model never gets it.
- [x] Update the module table of `driver.md` (`side.py` imports `routing`; `routing.py`, `waiting.py`, `flowwatch.py`, `flowtext.py`, `report.py`, `recoverchat.py` and `recover.py` rows) and the Code Layout diagram only where the layout test needs it. This story adds no module.
- [x] Check that no document names a new option without a `CONTRACT` entry. Add an entry in `tests/test_plugin_contract.py` only when the test asks for it.
- [x] Do not raise the plugin version.
- [x] Run `python3 -m unittest tests.test_autopilot_layout tests.test_plugin_contract tests.test_agents_md tests.test_release_versions` and `python3 scripts/validate_plugins.py` - must pass.

### Task 6: Verify acceptance criteria

- [x] "Done when" check: tests with a fake agrouter show the route in `decisions.jsonl` (task 1), the lines in `flow status` and the report (tasks 2 and 3) and the recovery item (task 4). A test of an open question and of an update line next to a side line passes.
- [x] Run the unit run once: `python3 scripts/run_tests.py`. It must pass. If a file fails only under load, run it alone before you report a failure. (1494 tests; `test_plugin_calls_cli` failed once under load average 40 and passed alone)
- [x] Run `python3 scripts/validate_plugins.py`.
- [x] Run `python3 scripts/trace_home_reads.py` only if a config reader or the fence changed. Expect no change. (skipped - no config reader or fence changed)
- [x] Check that no test wrote to the real state folder or the real home, and that no real `agrouter` ran.

### Task 7: Update documentation

- [x] Check `plugin/README.md`: the types of `route-agent` are updated in task 5. Update it for the status, report or recovery output of side work only if it describes them. Do not raise the version.
- [x] Update `AGENTS.md` only if a rule changed. Add one rule line to the `side.json` rule if needed: a view shows ids and fixed text, and a route holds fixed words only.
- [x] Do not edit the epic file `docs/designs/completed/20261217-run-the-side-work-of-the-user-in-a-routed-background-subagen.md`. The conductor records the state of the story there.

## Post-Completion
- The owner reviews the pull request of Story 4. No story and no agent pushes a tag or makes a release.
- Story 5 prepares CLI 1.1.0 after this story merges into the epic branch.

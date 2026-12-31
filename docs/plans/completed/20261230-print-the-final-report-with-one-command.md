# Print the final report with one command

## Overview

Add `AP report --flow <flow> --text`. It prints the complete final report from the saved records, in the layout of `report.md`. It uses no model and reads no host. `AP report --flow <flow> --group` prints the reports of all flows that ran in parallel. The end of a flow gives one line that names the command.

```
saved records ──► report_data ──► renderer ──┬──► AP report --text / --group
                                             └──► flow watch (terminal)

flow ends ──┬─ a chat watches ──► flow next: REPORT line ─┐
            └─ no chat ─────────► watchdog: one wake line ┴──► one record for each end
```

**Note:** one renderer makes all report text. The two paths of the line at the end share one record, so the chat gets the line one time.

**Test rule (keep it in this plan):**

- After each task and each review fix (Claude review or Codex review), run `python3 scripts/run_tests.py`.
- Also run only the slow test files of the changed code: `python3 -m unittest tests.test_<module>`.
- Do not run the full test run again after a review fix.
- Run `python3 scripts/run_tests.py --all` one time, in Task 7. When a test fails there, fix it and run only its file again.
- CI runs the full set on the pull request. The story merges only when CI passes.

### Decisions

| Question | Decision |
|---|---|
| Command form | Options `--text` and `--group` of `report`. `AP report` with no option still prints JSON |
| Output | Markdown, as `AP status` prints it. The terminal watcher prints the same text |
| Sections of today that the layout does not have | "Sessions" and "Limits" go out. The JSON keeps the data. Errors of failed sessions go to "Open items" |
| Explanation | A function gives the text. It is empty until story 5, and an empty part has no heading |
| Group of flows | Same Git common folder. Run times that overlap, also through a third flow, make one group |
| Run time of a flow | Start: `created`, else the first session start. End: `done_at`, the stop time or the pause time. A flow that still runs ends "now" |
| End time with no saved end | A flow that does not run and has no end time (abandoned, missing records, older version) ends at its last saved activity: claim times, session start, end and state write. Watch times do not count. "Now" is never the fallback. With no saved time, the flow joins no group |
| A flow "still runs" | A saved state `done`, `stopped` or `paused` wins: the flow does not run, also while a conductor or a session of it lives. Else it has a live session, a live conductor or an open question. Or it has work left (`flow_activity`) and its last saved activity is in the last 24 hours |
| A flow that was opened again | It counts from its first start |
| Flows in the group output | Oldest first. Each flow that does not run gets its full report. Each flow that runs is named in one line |
| A flow with missing records | One short line: the flow id and the command to look at it. The other reports go on |
| Call in the line at the end | `--group` when the group has more than one flow and none of the other flows runs. Else `--text` |
| Record of the line | Field `report_line` of `flow.json`: the key of the end, the state (`due`, `pending`, `failed`, `given`), the path (`next` or `wake`), the time and the tries. The write of the end state makes it `due` |
| Lock of the line | `flow next` and the watchdog use `watcher.lock` of the flow. Each one checks again under the lock before it delivers |
| Confirmed delivery | The line reached the tab or the agent, or the notification gave `sent`. Only then the state is `given` |
| End of a flow | `done` or `stopped`. A paused flow did not end |
| Wake line limits | A `report_line` record has no age limit. An end with no record (older version) gets a wake line only in the last 24 hours. Thus an upgrade sends no lines for old flows |
| Commit count and duration | Count: the saved field `report_git` of `flow.json`, written before a merge or a clean-up can erase it. Duration: the saved times of `flow.json` |
| Long values | The report never cuts a command, an owner action, a pull request link or a path |
| Versions | `VERSION` is 1.4.0 already (story 3). Plugin 2.24.0, or the next free number at merge |

## Context

- Files involved:
  - `cli/autopilot_driver/termreport.py`, `report.py`, `reportfacts.py`, `cli.py`
  - `cli/autopilot_driver/reportwork.py`, `reportgroup.py`, `reportline.py`, `reportgit.py` (new)
  - `cli/autopilot_driver/termwatch.py`, `flowwatch.py`, `flowtext.py`, `flowdone.py`, `flowcmd.py`, `flowclean.py`, `watchdog.py`, `wake.py`, `statustext.py`
  - `plugin/skills/autopilot/references/report.md`, `orchestrator.md`, `control.md`, `driver.md`, the skills that write a report
  - `tests/test_autopilot_report.py`, `test_autopilot_termwatch.py`, `test_autopilot_termflow.py`, `test_release_end_to_end.py`, `test_plugin_contract.py`, `test_plugin_find_cli.py`
- Related patterns:
  - `statustext.cell` (safe Markdown), `statustext.restore_lost` and `endpass.look` (a command that shows a flow)
  - `flowlist.recent_folders`, `flowlist.same_checkout`, `mirror.mirrored_flows` (flows of the repository)
  - `idlewake.watch_pass` and `has_work` (a wake line from the watchdog), `wake.deliver` (fixed text and ids only)
- Dependencies: story 2 (merged). Standard library only

## Development Approach

- **Testing approach**: Regular (code first, then tests)
- Complete each task before the next one
- Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree
- A shell command that runs the driver uses a new `mktemp -d` folder and the variables of "Autopilot Test Isolation" in `AGENTS.md`
- Fix a small issue inside the scope of this plan. Record each other real issue as one file in `docs/backlog/` with one index line, and do not fix it
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests of the test rule must pass before the next task**

## Validation Commands

- `python3 scripts/run_tests.py`
- `python3 scripts/validate_plugins.py`

Test rule for each task and each review fix (Claude review or Codex review): run the unit run and only the slow test files of the changed code (`python3 -m unittest tests.test_<module>`). Do not run `--all` here. The one full run is in Task 7. CI runs the full set on the pull request.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name and use it inside one shell call.
- Never delete or write the live state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on a variable that the runner set.

## Implementation Steps

### Task 1: Render the head and the first two parts in the layout of report.md

**Files:**
- Create: `cli/autopilot_driver/reportgit.py`, `cli/autopilot_driver/termtext.py`, `cli/autopilot_driver/termhead.py`, `tests/test_autopilot_reportgit.py`
- Modify: `cli/autopilot_driver/termreport.py`, `statustext.py`, `report.py`, `flowclean.py`, `flowcmd.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout)
- Modify: `tests/test_autopilot_report.py`, `tests/test_autopilot_termwatch.py`, `tests/test_autopilot_termflow.py`, `tests/test_autopilot_flow_pause.py`, `tests/test_release_end_to_end.py`

- [x] Move the safe Markdown cell (`MARKUP_RE`, `cell`) from `statustext` to `termreport`. `statustext` uses it from there. Done with one change: `termreport.py` was over the limit of 600 lines, so the safe text is in the new `termtext.py` and the head is in the new `termhead.py`. `termreport` and `statustext` import `cell` from `termtext`
- [x] Let `cell` take `limit=None` (no cut). `cell` cuts at 40 characters by default, so use `None` for commands, owner actions, problem actions, pull request links and paths
- [x] `reportgit` (imports only `common`, `place` and `flows`): save `report_git` in `flow.json` with `branch`, `base`, `commits` (`git rev-list --count <base>..<branch>`, with no limit of 60), the diffstat line and the time. A failed read or a count of zero never replaces a saved count. A save never raises
- [x] Call the save in `flowclean.tidy` (before its test for a held flow), in `flowclean.clean` before a removal (also for `flow cleanup`), and when `flow stop` makes the flow `stopped`
- [x] The report reads `report_git`. With no record, it reads Git live. A failed read or a count of zero then gives "commits not known"
- [x] The duration goes from `created` to `done_at`, `stop.stopped` or `halt.t`. A missing time gives "duration not known"
- [x] Title line `# Autopilot report: <task in a few words>` (the design title of an epic, else the task)
- [x] `**Result:**` line: `done`, `partly done`, `failed`, `stopped` or `paused`, the branch, the commit count, the duration, the restart count and `result`. `partly done`: the result is `incomplete` and a story or a run is done. `failed`: the result is `incomplete` and nothing is done
- [x] Lines `Owner actions`, `Left`, `Epic`, `Pull request`, `Worktree`, `Account change` (from `switches`), `Limit wait` (from `waits`) and `Decided without you: <N> decisions`, with the rules of "Layout"
- [x] Part 1 as the table `When | Decision | Made by | Why | How to change it`. Mark a choice with no recommendation with `⚠ review`
- [x] Part 2 as the table `Subject | What happened | Tries | Skipped work | State | Action`. Never cut an action
- [x] Each value from a record passes through the safe cell. A missing or old field gives a short fixed text, not an error
- [x] Update the tests that read the old head, the old tables and the status cell
- [x] Write tests for each `Result` word, the account and limit lines, and a title with control characters and `|`
- [x] Write tests that a long command, a long pull request URL and a long path stay whole in the report
- [x] Write a test of an earlier epic after its branch was merged and removed: the report keeps the commit count and the duration
- [x] Run the unit run and the slow files `tests.test_autopilot_report`, `tests.test_autopilot_termwatch`, `tests.test_autopilot_termflow`, `tests.test_autopilot_flow_pause`, `tests.test_autopilot_flowclean`, `tests.test_autopilot_flowcmd`

### Task 2: Render the work part, the decision models, the backlog items and the open items

**Files:**
- Create: `cli/autopilot_driver/reportwork.py`, `tests/test_autopilot_reportwork.py` (the rules, with no repository: a unit file)
- Modify: `cli/autopilot_driver/termreport.py`, `report.py` (the field `alive` of a session), `termtext.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout, "The Terminal Flow"), `report.md` (the field `alive`), `AGENTS.md`
- Modify: `tests/test_autopilot_report.py`, `tests/test_autopilot_termwatch.py`, `tests/test_autopilot_termflow.py`, `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_epic_stage.py`, `tests/test_release_end_to_end.py`

- [x] Part 3: `**Goal:**` with the plan file path, then `**What was done:**`
- [x] Add the function that gives the explanation text. It gives an empty text now. The renderer puts a text under "What was done" only when it is not empty
- [x] For an epic: the stories table `Story | State | Plan | Pull request | Depends on`, with each story of each wave. Then one task table for each story under `**Story N: title**`, from all run sessions of that story
- [x] Task table `Task | Status | What was done | Model and effort | Chosen by | Minutes | Commit` from `task_log` and `router_log.selections`. Review steps table `Step | Model and effort | Chosen by`. Follow the rules of "Layout" for a missing selection and a missing router log
- [x] Keep the tables of the draft state, `no_request`, conflicts, CI retries, checks, required items and clean-up. Done with one change: they are Markdown tables now, as in "Layout". The block of the request links went out: the head and the stories table have each link
- [x] Add the table `Run | Story | Reason` of runs with no external review to part 3, from `no_external_review`. It has each such run. A run of no story shows a fixed text
- [x] Add "Decision models" and "Backlog items added" (with the pending items and their folder)
- [x] Part 4 "Open items" with fixed rules: tasks that did not end, the last error of a failed session, live sessions, sessions that an account change left `blocked`, `held`, `failed` or `long-limit`, and pending backlog items. Do not repeat a problem or an owner action. Then give one to three fixed next steps. With nothing open, write "None." and one next step. An error, a task or a session of an account change is open only when its story is not done and no later session did its work
- [x] Remove the "Sessions" and "Limits" sections, with `session_line` and `session_lines` of `termreport`
- [x] Change `test_it_lists_each_run_with_no_external_review`: it checks the rendered report for every affected run, story and reason, and no row for a run with a review. It does not call `session_line`
- [x] Write a test of one full report from test records: an epic with two waves, two run sessions of one story, a run with no external review and a decision model. Write a test with no router log and a test of the empty explanation
- [x] Run the unit run and the slow files `tests.test_autopilot_report`, `tests.test_autopilot_termwatch`, `tests.test_autopilot_termflow`

### Task 3: Add the command, the group of flows and the same report in the terminal

**Files:**
- Create: `cli/autopilot_driver/reportgroup.py`, `tests/test_autopilot_reportgroup.py`
- Modify: `cli/autopilot_driver/cli.py`, `termreport.py`, `termwatch.py`, `statustext.py`, `mirror.py`, `idlewake.py`, `termhead.py`, and the module notes of `termtext.py`, `endpass.py` and `flowlist.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout, "The Terminal Flow", "The end pass")
- Modify: `tests/test_autopilot_termwatch.py`, `tests/test_autopilot_report.py`. The new test file starts no process, so it is a unit file

- [x] `reportgroup`: find the flows of the repository (state folder and mirror), their run times and whether each one runs. Make the group of a flow as "Decisions" says, with its end time fallback and with the priority of a saved end state
- [x] One function of `reportgroup` gives the complete output text of `--text` and `--group`. It includes the unfinished stories of an ended epic with the requeue command (move `unfinished` there), and it writes `autopilot` for `AP` (move `CHAT_COMMAND_RE` to `termreport`)
- [x] `--text`: restore lost records, run `endpass.look` for the named flow, print the report of the flow. When other flows of the group run, add one line below `Result` that names them
- [x] `--group`: print the report of each flow of the group that does not run, oldest first, with a separator line. Name the flows that run in one line. A group of one flow gives one report
- [x] `endpass.look` runs only for the flow that the user names: it can start a process that publishes work. For each other flow of the group, only restore and read records
- [x] Tasks 3 to 5 write no `AP report --text` and no `AP report --group` in a file of `plugin/`: Task 6 adds them with the contract entry
- [x] A flow whose records cannot make a report gives one short line, also a flow with no readable `flow.json` that its session records place here
- [x] Move `restore_lost` to a module that `statustext` and `reportgroup` can both import. It is in `mirror.py`, with `restore_session` for the lost log and state of one session
- [x] `termwatch.finish` prints the text of the command that the line at the end names (`--group` or `--text`), with the same function. It adds no story list of its own. It marks only its own flow
- [x] Test that the terminal and the command give the same complete text for an incomplete epic, also its unfinished stories and its commands
- [x] Test that the last two flows both end (`done`) before either conductor exits: both get a full report, and neither one is named as a flow that runs
- [x] Test that a stale flow with no saved end, between two separate groups, does not join them
- [x] Test that a group report starts no recovery and no host operation for another flow
- [x] Tests: two flows that overlap and end at different times, one of them reported before; two flows that did not overlap (one report only); a third flow that links two; one flow that still runs; one flow with missing records; a stopped and an incomplete flow of the group; a flow of another repository
- [x] Terminal tests: a stopped flow, a failed end and an older flow with missing records
- [x] Run the unit run and the slow files `tests.test_autopilot_termwatch`, `tests.test_autopilot_termflow`, `tests.test_autopilot_report`, `tests.test_plugin_contract`

### Task 4: Give the report line in flow next, one time for each end

**Files:**
- Create: `cli/autopilot_driver/reportline.py`, `cli/autopilot_driver/flowgroup.py`, `tests/test_autopilot_reportline.py` (it starts no process, so it is a unit file)
- Modify: `cli/autopilot_driver/flowwatch.py`, `flowtext.py`, `flowdone.py`, `flowcmd.py`, `reportgroup.py`, `termhead.py`, `termwatch.py`, and the module note of `flowlist.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout, "The Done State", the `flow next` row)
- Modify: `tests/test_autopilot_reportgroup.py`, `test_autopilot_termwatch.py`, `test_autopilot_upgrade.py`

- [x] `reportline`: the key of an end, the test "a line is due" (ended, no `reported`, no `report_line` of this key with the state `given`), the write of the record under the flow lock, and the fixed line with the call of "Decisions". Done with two changes, because imports must make no cycle. The key (`end_key`) and the `due` record (`owe_line`) are in `flowdone`. The group of flows moved from `reportgroup` to the new `flowgroup.py`, which imports no report text. So `watchdog` can import `reportline` in Task 5
- [x] `flowdone.close` and the `stopped` write of `flowcmd` put `report_line` with the state `due` into the same write as the end state
- [x] `flow next` of a chat: add the line for a `done` and a `stopped` flow. The line comes before `FLOW done`. A terminal watcher takes no line
- [x] Check again that the line is due inside `watcher.lock` (the block that reports in `flow_next`), not only in `check`. Write `given` in `commit`, after the print and under the same lock. The lock order is `watcher.lock`, then the flow lock
- [x] `FLOW done` and the `next` text of `flow done` do not tell the chat to write a report
- [x] `flowdone.reopen` removes `reported`, as `flowreopen` does, so a new end gets its line. `flow stop` removes it too: a terminal marks the report of a paused flow, and a later stop is a new end
- [x] Tests: a first call gives the line and a second call does not; a new chat gets no second line; `mark-reported` before the call gives no line; a reopened flow that ends again gets a new line; a stopped flow gets the line; a paused flow gets none; the line names `--group` or `--text` correctly
- [x] Run the unit run and the slow files `tests.test_autopilot_flowwatch`, `tests.test_autopilot_simple_scenario`, `tests.test_autopilot_conductor_end_git`

### Task 5: Send one wake line when no chat watches

**Files:**
- Modify: `cli/autopilot_driver/reportline.py`, `watchdog.py`, `wake.py`, `flows.py` (`edit_flow` takes a lock wait), and the module note of `flowdone.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (watchdog pass, "The Wake Targets", "The Report Line", Code Layout), `AGENTS.md` (the delivery rule)
- Modify: `tests/test_autopilot_reportline.py`

- [x] Add `watch_pass` and `has_work` to `reportline`. Add them to `watchdog.check` and `watchdog.new_work`
- [x] Send only when a line is due, no chat watches, the last watch ended more than the watch gap ago, the network is on and `AUTOPILOT_WAKE` is not `off`
- [x] The 24-hour limit is only for an end with no `report_line` record (older version). A recorded end has no age limit, so a watchdog that was off still sends the line
- [x] Hold `watcher.lock` of the flow from the check to the saved result. Check again under the lock that the line is due and that no chat watches. Take the lock with a short wait; on a timeout, try at the next pass
- [x] Write `pending` before the delivery. Write `given` only after a confirmed delivery, else `failed`
- [x] `wake.py`: add a function beside `deliver` that also says if the delivery is confirmed (`reach_chat` worked, or `notify` gave `sent`). `deliver` keeps its result for its other callers. The new function is `deliver_checked`
- [x] After `failed`, try again after `wakeplan.RESEND_S`, at most `wakeplan.RESENDS` more times. A `pending` record that a kill left gets no second wake line. In both cases, a later `flow next` still gives the line
- [x] The wake line and the notice hold fixed text and ids only: the report command and `mark-reported`. The line starts with `autopilot: report flow <flow> (it ended and no chat watches it): run ...`. Task 6 uses this text
- [x] A damaged flow gives an error for that flow and does not stop the other flows
- [x] Tests with a fake delivery: one line and no second one; no line with a live watch, between two watches, with `reported`, or for an old end with no record; `flow next` after a confirmed wake line gives no line; a wake after `flow next` sends nothing; `has_work` keeps the watchdog only while a wake line is due
- [x] Test a new unreported end after an outage of more than 24 hours: the line is sent
- [x] Test a failed notification and a missing notification tool, and a kill after `pending`: a later `flow next` gives the line
- [x] Concurrent test: `flow next` and the watchdog pass run at the same time on one ended flow, and exactly one of them gives the line
- [x] Run the unit run and the slow file `tests.test_autopilot_wake_e2e`

### Task 6: Update the chat instructions, the versions and the backlog

**Files:**
- Modify: `plugin/skills/autopilot/references/report.md`, `orchestrator.md`, `control.md`, `driver.md`
- Modify (texts that told the chat to put a line into the report by hand): `recovery.md`, `limits.md`, `preflight.md`, `plan-check.md`, `reviews.md`, `response-times.md`, `plugin/skills/autopilot-setup/references/config-updates.md`
- Modify: `plugin/skills/autopilot/SKILL.md`, `plugin/skills/autopilot-run/SKILL.md`, `plugin/skills/autopilot-design/SKILL.md`
- Modify: `tests/test_plugin_contract.py`, `tests/test_autopilot_reportline.py`
- Modify: `tests/test_plugin_find_cli.py`, both `plugin.json` files, `metadata.version` of each `SKILL.md`, `README.md`, `plugin/README.md`, `AGENTS.md`
- Create: `docs/backlog/20261230-autopilot-limited-chat-gets-no-report-line.md`
- Modify (links to the old item): `docs/backlog/20261229-autopilot-chat-is-only-a-relay.md`, `docs/backlog/20261214-autopilot-telegram-notifier.md`
- Delete: `docs/backlog/20261209-autopilot-done-flow-report-no-wake-up.md`

- [x] `report.md`: the chat runs `AP --version` first. With CLI 1.4.0 or newer, it runs the command, shows the text as it is and runs `mark-reported`. With an older CLI, it shows the upgrade step and writes no report by hand
- [x] `report.md`: keep "Layout" as the description of the command output. Remove the steps to gather and write the report by hand, the save of `report.md` and the sentence about the limits section. Keep the pull request description part. Done with one addition: a run with no flow has no `flow.json`, so the command has no text for it. The part "A Run with No Flow" keeps the report by hand for such a run only, and "The JSON Form" keeps the table of the fields
- [x] `orchestrator.md`: change the `FLOW done` and `stopped` rows, add the `REPORT` line and the wake line, and change "End the Flow"
- [x] `control.md`: change "Reattach" step 4 and the report step after a stop. For a flow, the chat writes the report only for the `REPORT` line of `flow next` or the wake line with the report command. The path of a run with no flow does not change
- [x] `orchestrator.md` and `report.md` give the same rule: a `FLOW done` or a stopped flow with no `REPORT` line gets no new report. The user can still ask for it
- [x] Test in `test_autopilot_reportline.py`: a confirmed wake line, then a new chat reattaches. Its `flow next` gives `FLOW done` with no `REPORT` line, and a second call does the same
- [x] The other skills link to "The Final Report" and do not repeat the command
- [x] Add `--text` and `--group` to the `report` entry of `CONTRACT` in `test_plugin_contract.py`, and to the `report` row of `driver.md`
- [x] Add the version check of the new options to `test_plugin_find_cli.py`, as for `AP status`
- [x] Set plugin 2.24.0 (or the next free number) and add its "What Is New" part
- [x] Add one `AGENTS.md` rule: a new path that ends a flow keeps the key of the end right, and a new report text goes through the safe cell
- [x] Add the new backlog item (a chat that watches but is at its usage limit gets no wake line). Remove the old item. Update the index in `docs/backlog/README.md`
- [x] Run the unit run, `python3 scripts/validate_plugins.py`, `python3 -m unittest tests.test_autopilot_reportline` and the slow file `tests.test_plugin_contract`

### Task 7: Verify acceptance criteria

**Files:**
- Modify: `cli/autopilot_driver/reportgit.py`, `plugin/skills/autopilot/references/driver.md` (Code Layout), `tests/test_autopilot_reportgit.py`

- [x] Check that `AP report --text` prints a full report from test records, and that both paths of the line at the end have a passing test. The command also ran as a real process in a temporary folder
- [x] Check each test of the group: overlap with one reported flow, no overlap, a flow that still runs, missing records
- [x] Run `python3 scripts/run_tests.py --all` one time. When a test fails, fix it and run only its file again. Result: 3332 tests in 152 files, 4 red jobs. Two sessions used the 4 cores at the same time, so the limit of 1200 seconds cut `test_autopilot_kill` (part 2), `test_autopilot_steps`, `test_autopilot_mirror` and `test_autopilot_epic_scenario` (known: `docs/backlog/20261224-test-time-limits-fail-under-load.md`). Each of them passed in split parts later. `test_autopilot_mirror` also found a real fault: a flow that another flow took over still saved `report_git`. Now `reportgit.save` asks `steps.owner_problem` first, so `reportgit` imports `steps` too
- [x] Run `python3 scripts/validate_plugins.py`
- [x] Move this plan to `docs/plans/completed/`. The plan runner does this move at the end of its run (`move_plan_on_completion`), as for the earlier plans: its reviews still read the plan here

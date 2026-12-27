# End each flow with its final pull request, as a draft while a problem is open

## Overview

This plan is Story 8 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`. After this story, no question holds a flow with no end. Each flow gets the state `done` and the result `complete` or `incomplete`. Only the stop answer and `flow stop` of the owner stop a flow.

The plan first corrects two faults of Story 6 (change c6).

```
question ─▶ reply ─────────────────────────────▶ do what the owner said
    └─▶ no reply ─┬─ recommended option ───────▶ take it one time, continue: no problem
                  └─ no option, or used before ─▶ problem, end that part, continue

end of the flow ─▶ a merged story? ─ no ──▶ no request ─────────▶ done, incomplete
                        │ yes
                        ├─ no open problem ─▶ normal request ───▶ done, complete
                        └─ open problem ────▶ draft + list ─────▶ done, incomplete
```

**Note:** the top part shows the rule for each question. The bottom part shows how the driver ends a flow.

## Context

- Files involved (all in `cli/autopilot_driver/` unless the path says more):
  - Questions: `conductasks.py`, `conductor.py`, `conductstory.py`, `conductsimple.py`, `simpledecide.py`, `conductfail.py`, `conductprompt.py`, `conductstop.py`, `conductanswer.py`, `decideask.py`, `conductrec.py`, `questions.py`, `retrykeys.py`
  - End of a flow: `conductepic.py` (600 lines, at the limit), `conductend.py`, `conductover.py`, `epicdirty.py`, `epicready.py`, `flowdone.py`, `flowreopen.py`, `steps.py`, `prhost.py`, `conductpr.py`, `publish.py`
  - Watchdog and views: `conductwatch.py`, `conductentry.py`, `conductlaunch.py`, `flowwatch.py`, `flowcmd.py`, `recover.py`, `termwatch.py`
  - Change c6: `flowreopen.py`, `sessions.py`, `conductheal.py`, `control.py`, `decide.py`
- Related patterns:
  - `retry.py` holds the limits and the problem records. A new limit goes through it.
  - `publishretry.attempt` runs each write on the host.
  - `tests/autopilot_fakegh.py` is the fake host. `tests/autopilot_fence.py` isolates each test.
- Dependencies: Stories 3, 4, 5, 6 and 7 are merged. Use only the standard library and Python 3.9 syntax.

### Open questions of this story

| # | Question | Answer in this plan |
|---|---|---|
| 8 | The owner stopped a run with `AP stop` and gives no reply. | The driver never resumes that run and publishes nothing for it. An epic story is `blocked`. A SIMPLE flow ends `incomplete`. The owner action is `AP resume <session>`. |
| 9 | A runner text prompt has no safe answer. | The driver stops the session. It blocks that story, or ends the SIMPLE flow. The owner actions hold the prompt as one cleaned line. |

### Decisions of this plan

| Decision | Reason |
|---|---|
| A story of `steps` keeps its timed question of today. No reply blocks that story only. | Story 8 changes the questions that have no timer. |
| The timer takes a recommended option one time for each subject and question. After a new failure, the driver asks no second question. | "A recommended `Try again` that fails and gives one problem." |
| An answer of the owner and a requeue clear this mark. | A present owner keeps each option. |
| `epic-user`, `run-budget`, `run-stopped` and a text prompt have no recommended option. | No option lets the flow continue without the owner. A timer answer gives no new CI wait. |
| `question extend --never` of the owner holds that question past `answer_wait`. | It is an explicit act of the owner. |
| A SIMPLE run that the driver stops at a text prompt is a failed run. It follows `publish_choice`. | The owner did not stop it. |
| The report text about problems, the draft and missing approvals stays for Story 9. | Story 9 owns the report. |

### Recommended option for each question

| Question | Recommended option |
|---|---|
| Design stage: `start`, `design-start` | `Try again` |
| Design stage: `recovery` | `Start the design again` |
| SIMPLE: `plan-start`, `run-start`, `no-place`, `publish`, `run-failed` | `Try again` |
| SIMPLE: `plan`, `plan-file`, `plan-revise` | `Plan again`, only when the flow has a task |
| Epic: `epic-publish`, `ci-failed`, `merge-conflict` | `Try again` |
| Epic: `epic-no-pr` | `Finish with no pull request`, as today |
| A decision with no other story that gave up, and a decision with a lost record | `Try the decision again`, only when a decision start is left |
| `run-budget`, `run-stopped`, `epic-user`, a text prompt, "What must change?" | none |

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before you start the next task.
- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test uses a fake host, a fake runner and a fake clock. It opens no real pull request.
- Fix a small issue inside the scope of this plan now. Record each other real issue as one file in `docs/backlog/` with one index line. Do not fix it.
- After each task, run only the test files of the changed modules.
- A new test file that starts real processes goes into `INTEGRATION` in `scripts/run_tests.py`.
- Add each new module to the Code Layout diagram and table of `plugin/skills/autopilot/references/driver.md` in the same task.
- Keep each module at 600 lines or less. Write state files only through `common`.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before you start the next task.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Correct the two faults of Story 6

**Files:**
- Create: `cli/autopilot_driver/sessionlaunch.py`
- Modify: `cli/autopilot_driver/conductstory.py`, `conductentry.py`, `sessions.py`, `conductheal.py`, `control.py`, `decide.py` (or a module below `control.py`)
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_reopen.py`, `tests/test_autopilot_decision_ends.py`

- [x] First, move code out of `sessions.py`, which has 600 lines. Move `launch_supervisor` and its launch helpers into `sessionlaunch.py`. Update the test patches.
- [x] In `conductstory.watch_run`, call `conductheal.launched` also when `newest == first`, the status is `starting` or `failed`, and no pid exists. Ask `run-start` when it fails.
- [x] In `sessionlaunch.launch_supervisor`, read the pid again under the flow lock. Start no second supervisor.
- [x] In `conductentry.open_again`, on a merged final request, set the conductor record to `done` and remove the mark.
- [x] Before the driver finishes an unstarted SIMPLE launch, read the final request. When it is merged, start nothing, and set the flow and the record to `done`.
- [x] When `AP resume` resumes a decision start with a recorded end, save the branch tip as its new `head` before the runner starts. Make this a journal step of the resume, so a rerun does not replace the value.
- [x] Take the decision record lock in the resume. Keep the lock order free of a deadlock with `control.no_resume`.
- [x] Test: kill at `reopen.record` and at `reopen.flow`, then one conductor pass. The runner starts one time.
- [x] Test: the same kills with a merged final request. Nothing starts.
- [x] Test: a start ends with no commit, the owner commits, the resumed start ends with no commit. The decision is not `committed`.
- [x] Test: a commit of the resumed model is still found.
- [x] Update the two texts of `driver.md` that describe these cases.
- [x] Run the changed test files. They must pass before Task 2.

### Task 2: Give each question a last deadline

**Files:**
- Create: `cli/autopilot_driver/askdeadline.py`, `promptkind.py`, `tests/test_autopilot_answer_wait.py`
- Modify: `conductor.py`, `conductprompt.py`, `decideask.py`, `simpledecide.py`, `retrykeys.py`, `driver.md`

- [x] First, move code out of `conductprompt.py`, which has 592 lines. Move the prompt kinds and their helpers into `promptkind.py`.
- [x] Add `askdeadline.expire(flow)`. Apply it to each open question of the flow, at each queue position. Skip the login question of the supervisor.
- [x] Apply the last deadline `answer_wait` from the time of `created`. It needs no watcher and no shown question.
- [x] Skip a question whose response time is `never`, except for the key `recovery`. Skip a question that the owner holds with `extend --never`.
- [x] A question with a recommendation takes it, by `auto`. A question with no recommendation is cancelled.
- [x] A shown question with the key `recovery` and no recommendation also ends after the response time `recovery`.
- [x] Use the key `recovery` for a runner prompt with no safe answer. Add to the reason of each question with no option: with no reply, the driver records a problem and goes on.
- [x] Change the key of "What must change?" in `simpledecide.ask_change` from `decide` to `recovery`. It then has the response time `recovery` and `answer_wait`.
- [x] Call `expire` from each pass of the conductor. Add `answer_wait` to `EFFECTIVE`.
- [x] Write tests: each kind of question ends with `recovery = never` and with no watcher. A `draft = never` question waits. A restart keeps the start time.
- [x] Run the changed test files. They must pass before Task 3.

### Task 3: Add recommended options and end a part with no reply

**Files:**
- Create: `cli/autopilot_driver/conductgiveup.py`
- Modify: `conductrec.py`, `conductstop.py`, `conductanswer.py`, `conductor.py`, `conductstory.py`, `conductfail.py`, `decideask.py`, `conductprompt.py`, `flowdone.py`, `flowreopen.py`, `driver.md`
- Modify: `tests/test_autopilot_conductor.py`, `test_autopilot_conductor_stop.py`, `test_autopilot_conductor_prompt.py`, `test_autopilot_conductor_fail.py`, `test_autopilot_decision_ends.py`, `test_autopilot_flowdone.py`

- [x] In `flowdone.close`, set the field `result` of `flow.json`: `incomplete` while a problem of the flow is open, else `complete`. Before this, solve each problem of a `done` story.
- [x] In `flowdone.reopen`, which opens a flow for a new question, remove the field `result`.
- [x] In `conductrec`, keep the field `taken`: the subject and question whose option a timer took. An answer of the owner clears it. `flowreopen` clears it for the queued stories and for `epic`.
- [x] In `conductor.ask` and `conductstory.ask`, read `taken` before the ask. If it is set, ask no question and call `conductgiveup`.
- [x] In `decideask`, also ask no question when `taken` is set. The caller of the decision then calls `conductgiveup`, with no import cycle.
- [x] Give the design stage questions and the decision questions their recommended option, as the table says.
- [x] Add `conductgiveup`: write one problem for the subject, when no open problem exists. Then end that part: stop its sessions and keep each branch and commit.
- [x] For the design stage, end the flow `incomplete` with no request, and set the record `done`.
- [x] In `conductstop.stop_story`, call `conductor.stop` only for an answer by `user`. A story of `steps` is blocked. Each other subject goes to `conductgiveup`.
- [x] Remove the ask-again paths with no timer (`reask_story`, `clear_ask`). Change `conductanswer.goes_on` so that only a free reply of the owner counts.
- [x] For a runner prompt with no safe answer in an epic story, stop the session with `conductheal.stop_old` and block the story. Put the cleaned prompt into the owner action.
- [x] Handle a text prompt of the design session with no decision start. Its question is cancelled, but `handled` keeps the qid.
- [x] In this case, stop the design session with `sessionstop.stop`. Then call `conductgiveup` for the design stage.
- [x] For a stopped run of an epic story, make the owner action `AP resume <session>`.
- [x] In `test_autopilot_conductor_fail.py`, change the test that expects no timer for a SIMPLE decision question.
- [x] Write tests: the timer option keeps the result `complete`. A recommended `Try again` that fails gives one problem. A stop answer of the owner still stops the flow. A requeue clears the mark.
- [x] Write tests: after the mark, no second question comes. A design text prompt with no decision start ends the flow.
- [x] Run the changed test files. They must pass before Task 4.

### Task 4: Correct the macOS check of the hung agent tests (change c7)

The macOS check of the merged Story 7 (commit `8106c6d`, GitHub run 51644828801) fails. Ubuntu and Windows pass. `HungAgent.test_an_agent_that_does_not_exit_after_its_session` and `HungAgent.test_an_agent_with_a_command_that_hangs` fail 3 times of 3 with `the session ends: not reached in 60s`.

The probable cause is not proven. The fake agent is a link with the name `claude` to the interpreter. A framework Python on macOS starts `Python.app/Contents/MacOS/Python` in its place. Then `ps` can show `Python`, and `agentproc.find_agent` finds no agent.

Result: the sources of Apple `ps` and of the CPython launcher agree with this cause. A simulated launcher on Linux gives the same failure with the old link and passes with the new one. macOS itself was not tested locally. `folder_of` was wrong for a path that `lsof` escapes, so it is corrected.

**Files:**
- Modify: `tests/test_autopilot_hang_proc.py`, `tests/test_autopilot_hang.py`
- Modify, only if it is wrong for macOS: `cli/autopilot_driver/agentproc.py`

- [x] Make the fake agent keep the program name `claude` in `ps` on macOS. When `Resources/Python.app/Contents/MacOS/Python` exists below `sys.base_prefix`, link `claude` to it.
- [x] Do not skip these tests on macOS. Do not raise their time limits. Do not weaken `find_agent`.
- [x] Check the macOS paths of `agentproc.py`: the output of `ps -o comm=`, and `folder_of` with `lsof`.
- [x] Check also a temporary folder below `/var`, which is a link to `/private/var`.
- [x] If `agentproc.py` is wrong for macOS, correct it. Add a unit test with macOS output of `ps` and `lsof` to `tests/test_autopilot_hang.py`.
- [x] When a wait of the two tests fails, add to the failure text the process table rows below the runner. Add also the result of `agentproc.look`.
- [x] Write a test for the choice of the link target, with and without the `Python.app` file.
- [x] Say in the commit message that macOS was not tested locally.
- [x] Run the changed test files. They must pass before Task 5.

### Task 5: End a SIMPLE flow as its publish choice says

**Files:**
- Modify: `conductsimple.py`, `conductstory.py`, `simpledecide.py`, `conductgiveup.py`, `conductfail.py`, `simplestory.py`, `driver.md`
- Modify: `tests/test_autopilot_conductor_simple.py`, `test_autopilot_simple_decide.py`, `test_autopilot_simple_scenario.py`
- Delete: `docs/backlog/20261211-autopilot-simple-draft-of-failed-run.md` (and its line in `docs/backlog/README.md`)

- [x] Give each SIMPLE question its recommended option, as the table says.
- [x] Do not use `conductstop.timer` for this: it gives `None` for the SIMPLE story. Keep the recommended option beside each question in `ASKS`.
- [x] Make `conductstory.ask` pass that option for the SIMPLE story. `Try again` and `Plan again` are option 2, after `Stop the flow`.
- [x] Make `simpledecide.no_place` pass it too. With the mark `taken` set, each SIMPLE ask path asks no question and calls `conductgiveup`.
- [x] For a runner prompt with no safe answer, find the open prompt whose question in `handled` is cancelled. Stop the session with `conductheal.stop_old`.
- [x] For a failed run with no reply, publish it one time with `publish_choice`: `pr` opens a draft, `push` pushes the branch, `off` publishes nothing. Never change the choice.
- [x] Give this publish its own success check, because it never returns `flow_done`. `pr` needs the request URL. `push` needs a pushed branch.
- [x] Publish nothing for a run that the owner stopped, or when the flow has no run.
- [x] When the publish fails after its retries, keep its problem. The owner action names the branch. Then end the flow.
- [x] When "What must change?" gets no reply, write the problem, and show the implement question again.
- [x] End the flow `done` with the result, and set the record `done`.
- [x] Write tests: a failed run for each `publish_choice`, a stopped run, a text prompt, and each question with no reply. A kill before the publish publishes one time.
- [x] Run the changed test files. They must pass before Task 6.

### Task 6: Write the draft state and the marked part of the final request

**Files:**
- Create: `cli/autopilot_driver/finalpr.py`, `tests/test_autopilot_finalpr.py`
- Modify: `prhost.py`, `conductpr.py`, `conductsimple.py`, `conductgiveup.py`, `tests/autopilot_fakegh.py`, `tests/test_autopilot_conductor_simple.py`, `driver.md`

- [x] Build the marked part between `<!-- autopilot:problems -->` and `<!-- /autopilot:problems -->`. It starts with `Do not merge yet`.
- [x] List each open problem: the story or check, the reason, the tries, the waiting stories and the owner action. Keep the length inside a limit.
- [x] Add `finalpr.apply(flow, url, problems)`. With problems, write only the marked part at the top, and make the request a draft (`gh pr ready --undo`, `glab mr update --draft`).
- [x] With no problem and a marked part, remove the part and mark the request ready. Keep the other text.
- [x] Do nothing with a merged or closed request.
- [x] When the host has no drafts, keep a normal request with the marked part. Save this fact in the field `final` of `flow.json`.
- [x] Run each host write through the retry rule of a publish. After the last try, write the problem and go on.
- [x] Call `finalpr.apply` from each SIMPLE end that has a request, also with no open problem. A later end then removes the marked part.
- [x] Write a test: a SIMPLE draft has the marked part and the list of problems. A later end with no problem removes the part.
- [x] Write tests with a fake GitHub and a fake GitLab for each rule above. A test checks that no secret goes into the text.
- [x] Run the changed test files. They must pass before Task 7.

### Task 7: Open the final request at each end with a merged story

**Files:**
- Create: `cli/autopilot_driver/flowend.py`, `cli/autopilot_driver/conductepicask.py`, `tests/test_autopilot_flow_end.py`
- Modify: `conductepic.py`, `conductasks.py`, `conductend.py`, `epicdirty.py`, `steps.py`, `flowdone.py`, `conductgiveup.py`, `termwatch.py`, `driver.md`
- Modify: `tests/test_autopilot_conductor_epic.py`, `test_autopilot_conductor_end.py`, `test_autopilot_conductor_stop.py`, `test_autopilot_epic_scenario.py`, `scripts/run_tests.py`

- [x] Move the questions of the epic step from `conductepic.py` into `conductepicask.py`.
- [x] Add `flowend`: the one end of a flow. It solves the stale problems, applies `finalpr`, then closes the flow.
- [x] Make the `ready` path of the gate (`conductepic.closed`) call `flowend`. A live session still keeps the flow open.
- [x] Make `flowend` use `flowdone.close`, not `flowdone.close_epic`, which refuses a story that is not `done`. Keep `close_epic` for `AP design publish`.
- [x] In `conductepicask.ask_epic`, read `taken` before the ask. If it is set, ask no question and call `conductgiveup`.
- [x] In `test_autopilot_conductor_end.py`, remove the use of `NO_TIMER`. In `test_autopilot_conductor_stop.py`, expect a draft request, not no request.
- [x] With missing stories and no merged story, open no request and end the flow `incomplete`.
- [x] With missing stories and a merged story, run the gate. Change the "stories left" test of `base` so that it counts only stories that did not end.
- [x] Give `steps.publish_epic` the draft state and the marked part. A draft that the driver wants is a success, not a problem. Never mark it ready while a problem is open. Open a normal request when the host has no drafts.
- [x] Give each epic question its recommended option. Remove `NO_TIMER`.
- [x] When an epic question ends with no option, open the request from the pushed commits (no base merge), then end the flow `incomplete`.
- [x] When the request cannot open, the problem names the pushed branch and the reason. The flow still ends.
- [x] Build no guard: no watchdog pass for the request, no commit status, no merge date and no hold branch.
- [x] Never merge the final request.
- [x] Write tests: one blocked story gives a draft that lists it. Failed final checks give a draft. A missing approval keeps a normal request. A requeue that solves the last problem makes the draft ready.
- [x] Write tests: the driver does not touch a draft that a person marked ready. `flow stop` and a stop answer open no request. A conflict and a dirty worktree open the request from the pushed commits.
- [x] Run the changed test files. They must pass before Task 8.

### Task 8: Let the watchdog end a flow whose conductor it gave up

**Files:**
- Create: `cli/autopilot_driver/endpass.py`, `flowlist.py`, `tests/test_autopilot_end_pass.py`
- Modify: `conductwatch.py`, `conductentry.py`, `conductlaunch.py`, `conductrec.py`, `flowwatch.py`, `flowcmd.py`, `recover.py`, `driver.md`, `scripts/run_tests.py`

- [x] First, move code out of `flowwatch.py`, which has 596 lines. Move the functions of `flow list` into `flowlist.py`. Update the test patches.
- [x] Add the end pass. It holds the process lock of the conductor and runs no stage.
- [x] It stops the live sessions first, and keeps each branch, worktree and commit.
- [x] It sets each open story to `blocked`. It opens the request from the pushed commits only, with no commit and no base merge.
- [x] It ends a SIMPLE flow as `publish_choice` says. A stopped flow gets no request.
- [x] Start it as a detached process from `conductwatch` after `give_up`. Keep the watchdog alive while the flow is not `done`.
- [x] Count its starts with the retry rule of the step `conductor`. After the last try, the watchdog writes `done`, `incomplete` and the problem itself, with no host call.
- [x] Keep the problem of the lost conductor open in this end. `solve_restarts` must not solve it here.
- [x] Start the same end pass from `flow next`, `flow status` and `flow recover` when they find such a flow.
- [x] Keep `AP flow conduct` of the owner as the way to continue the flow before its end.
- [x] Write tests: the watchdog ends a flow, an end pass that fails each time, a kill in the end pass, a computer with no watchdog, and a stopped flow.
- [x] Run the changed test files. They must pass before Task 9.

### Task 9: Verify acceptance criteria

- [x] Check each item of "Done when" of Story 8 against a named test. Add each missing test.
- [x] Run `python3 scripts/run_tests.py`. It must pass.
- [x] Run `python3 scripts/run_tests.py --integration` only if the user asks. CI runs the full set on the pull request. (not run: the user did not ask)
- [x] Run `python3 scripts/validate_plugins.py`.
- [x] Check that no module of the driver is longer than 600 lines.

Result: each item of "Done when" has a named test.

| Item | Test |
|---|---|
| Each question ends, also with `recovery = never` and no watcher | `test_autopilot_answer_wait`: `EachQuestion`, `Passes`, and the new classes `DesignFlow`, `EpicStep`, `SimpleFlow` |
| The timer takes an option: normal request, `complete` | `EpicStep.test_the_option_that_helps_keeps_a_normal_request_and_the_result_complete` |
| `Try again` fails: one problem | `EpicStep.test_the_option_that_fails_again_gives_one_problem` |
| One blocked story: a draft that lists it | `test_autopilot_flow_end`: `Missing.test_one_blocked_story_gives_a_draft_that_lists_it` |
| Failed final checks: a draft | `Checked.test_failed_final_checks_with_no_attempt_left_give_a_draft` |
| A requeue makes the draft ready | `Missing.test_a_requeue_that_solves_the_last_problem_makes_the_draft_ready` |
| A person marked the draft ready | `Missing.test_a_draft_that_a_person_marked_ready_stays_as_it_is` |
| A missing approval: a normal request | `Checked.test_a_missing_approval_keeps_a_normal_request` |
| A failed SIMPLE run for each `publish_choice` | `test_autopilot_conductor_simple`: `FailedRun.test_the_choice_*` |
| The watchdog ends a flow | `test_autopilot_end_pass`: `Watchdog` |
| The stop answer of the owner stops the flow | `test_autopilot_flow_end`: `Stopped.test_a_stop_answer_opens_no_request` |

The unit run had one failure: `test_plugin_calls_cli.Hook.test_the_real_cli_answers_through_the_hook`. The computer had a load of about 50 on 4 CPUs, and `--version` took more than the 4 s of the finder. The class passed when it ran again.

### Task 10: Update documentation

**Files:**
- Modify: `AGENTS.md`, `tests/test_agents_md.py`, `plugin/skills/autopilot/references/driver.md`, `response-times.md`, `orchestrator.md`, `limits.md`, `recovery.md`
- Modify: `plugin/skills/autopilot/SKILL.md`, `plugin/skills/autopilot-design/SKILL.md`
- Modify: `README.md`, `plugin/README.md`, both `plugin.json` files, `metadata.version` of each `SKILL.md`

- [x] Change the rules of Story 8 from "The rules that change": the timer rule with `NO_TIMER`, and the gate rule of a `done` epic.
- [x] In the gate rule, name `flowend` as the close of the gate.
- [x] In `tests/test_agents_md.py`, change the words of the gate rule, such as `has no timer` and `flowdone.close_epic`.
- [x] Add `answer_wait` to the list "The limits in force" in `AGENTS.md`.
- [x] In `driver.md`, update "The epic step", "The SIMPLE Stages", "The Expired Login" and "The Done State". Add the end pass.
- [x] In `response-times.md`, give the questions of a SIMPLE flow and of the epic step the response time `recovery` and `answer_wait`.
- [x] In both skills and in "End the Flow", write the report at each end, `complete` or `incomplete`.
- [x] Raise the plugin version from 2.12.0 to 2.13.0 in each place that `AGENTS.md` names. Do not change the CLI version.
- [x] Add a `CONTRACT` entry in `tests/test_plugin_contract.py` for each new command use in `plugin/`. (`plugin/` uses no new command. The entry of `flow status` got its new field `result`)
- [x] Run `python3 scripts/run_tests.py`. It must pass.

`flow status` now gives `result` (`flows.status`). Before, no command showed the chat if a flow ended `complete` or `incomplete`.

`test_plugin_calls_cli.Hook.test_the_real_cli_answers_through_the_hook` failed at a load between 23 and 50 on 4 CPUs. The committed code before this task failed in the same way. The cause is the 4 s limit of the finder for `--version` (`docs/backlog/20261224-test-time-limits-fail-under-load.md`). The last unit run passed with no failed file.

## Post-Completion

- CI runs the full test set on Ubuntu, macOS and Windows.
- Check `gh pr ready --undo` and `glab mr update --draft` one time against a real host.

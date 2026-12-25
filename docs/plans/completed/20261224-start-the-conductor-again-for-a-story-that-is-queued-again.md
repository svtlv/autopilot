# Start the conductor again for a story that is queued again

## Overview

This plan is Story 6 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

- One function opens an ended flow again. A requeue, `AP flow conduct`, a resume and a new run use it.
- A requeue starts a conductor when the old one ended.
- `flow recover` gives one `continue` item for such a flow.
- The driver records each next try and each exact blocker.
- Correction c5: the driver does not take a commit of the owner as the fix with no answer of the owner.

```
design step N --state queued
  ├─ flowreopen.blocker gives a reason ──▶ error, no write, the open question stays
  └─ cancel the epic question ──▶ flowreopen.reopen
        flow lock ─▶ conductor record lock
        1 story queued + mark `reopening`   2 retry entries removed
        3 record running, new allowances    4 flow active, mark removed (last write)
     then: start the conductor (it waits for the process lock of an old one)
```

**Note:** the last write opens the flow. The mark stays until then. After a kill, the same command does all writes again.

## Context

- Files involved:
  - `cli/autopilot_driver/`: `flowdone.py`, `flows.py`, `flowcmd.py`, `conductor.py`, `conductover.py`, `conductrec.py`, `conductwatch.py`, `conductlaunch.py`, `conductstop.py`, `recover.py`, `sessions.py`, `retry.py`, `cicommit.py`, `ciwait.py`, `decide.py`, `conductprogress.py`, `conductfix.py`
  - New: `cli/autopilot_driver/flowreopen.py`, `cli/autopilot_driver/conductentry.py`
  - `plugin/skills/autopilot/references/`: `driver.md`, `recovery.md`
  - `plugin/README.md`, `docs/backlog/`, `AGENTS.md`, the plugin version files
- Related patterns: `flowdone.reopen` and `flowdone.end_record` (flow lock, then record), `common.crash_point`, the problem record of `retry.problem`
- Dependencies: Stories 2 and 4 are merged. Stories 5 and 7 run now and edit `retry.py`, `conductepic.py`, `conductsimple.py` and `driver.md`.

## Decisions in this plan

| Point | Decision |
|---|---|
| Stopped flow | A requeue of a story ends with an error and writes nothing. A conductor record `stopped` counts as stopped. |
| Merged request | The function reads the recorded final request. `merged` refuses. A failed read also refuses a requeue. |
| Refused run or resume | In an ended flow, a refusal starts no runner. The flow stays closed. |
| Resume and new run, SIMPLE | They give the ended flow a conductor again, which publishes the run. Today a run after the end has no conductor. |
| Resume and new run, COMPLEX | They queue no story. The record leaves `done` only when a story is `queued`. |
| Requeue behind a blocker | When a dependency is `failed` or `blocked`, the requeue refuses and names the story to queue first. Else the conductor waits with no end. |
| Reopening mark | `reopening` in `flow.json` holds the story IDs from the first write to the last write. It tells an interrupted reopening from a completed one. |
| Allowances | New for the story and the final request: fix cycles, `allowance`, retry entries and CI records. `story_decision_starts` stays, because it is a budget. |
| Next try | The retry rule and the CI read write one flow note with the time, for each try that waits. |
| Exact problem | One problem record when the watchdog gives up a conductor. One for each block of a story that has no problem record of another path. |
| "Long Limits" | The epic table gives this row to Story 6. Story 7 builds the behavior, so Story 7 changes that text. |

## Development Approach

- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before the next task.
- A test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test uses a fake host and a fake runner. It starts no real CI job and opens no real pull request.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- No module has more than 600 lines.
- After each task, run only the test files of the changed modules.
- A new module goes into the Code Layout diagram and table of `driver.md`, and into the table of `plugin/README.md`, in the task that creates it. `tests/test_autopilot_layout.py` checks this.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Take a commit as the fix only when the model made it (c5)

**Files:**
- Modify: `cli/autopilot_driver/decide.py`, `cli/autopilot_driver/conductprogress.py`, `cli/autopilot_driver/conductfix.py`
- Modify: `tests/test_autopilot_conductor_fix.py`, `tests/test_autopilot_conductor_resume.py`

- [x] `new_start`: keep the branch tip in the start record (`head` of that start).
- [x] `ended`: at the first end of a start, set `end_head` of the decision record to the tip when the start moved the branch. Else keep the old `end_head`, or `head` of the decision when there is none. A resume of the session records it again.
- [x] `fix_commit`: add the parameter `end` with three meanings. The default `conductprogress.ANY` makes no check of the end (the explicit retry of the user). `None` (a record with no `end_head`) gives no commit. A commit gives the tip only when the tip equals it and differs from `head`.
- [x] `conductprogress.open_stage`: add the parameter `end` and pass it to `fix_commit`. It forwards only `head` today.
- [x] `decide.after_end` passes `end_head` of the record.
- [x] `conductfix.takes` passes `end_head` of the view to `open_stage`. It passes `ANY` only when the answer to the driver question is by `user`. So an answer of a timer is also no answer of the owner.
- [x] Update `test_a_commit_while_the_question_waits_cancels_the_question`: the owner commits part of a fix, the question stays open and nothing is published. Then the answer `Try the decision again` of the user can use the commit.
- [x] Update `test_a_commit_during_the_delay_of_the_retry_starts_no_model`: the owner commits during the retry delay. The second start comes and makes no commit. The driver does not take the commit.
- [x] Test: a commit of the model is still taken, also after a resume. An old record with no `end_head` gives no error.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_fix` - must pass before task 2.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_resume` - must pass before task 2. It is an integration file, so the unit run skips it.

### Task 2: Build the one function that opens an ended flow

**Files:**
- Create: `cli/autopilot_driver/flowreopen.py`, `tests/test_autopilot_reopen.py`
- Modify: `cli/autopilot_driver/flows.py`, `cli/autopilot_driver/retry.py`, `cli/autopilot_driver/cicommit.py`
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/README.md`

- [x] First merge the epic branch. When Story 5 or 7 moved the key tables to `retrykeys.py`, use that. Else make the same move, because `retry.py` is full.
- [x] `flows.set_step`: add an optional `held` flow record, for a caller that holds `flow.lock` and writes the file itself. Add no net lines past 600.
- [x] `retry.py`: add a function that removes the entries of the given subjects.
- [x] `cicommit.py`: add a function that gives the new CI record of a reset and writes nothing. `cicommit.reset` uses it.
- [x] `flowreopen.blocker(flow, sid=None)`: give the reason of a refusal, or None. It writes nothing and takes no lock.
- [x] Reasons of `blocker`: a `stopping` or `stopped` flow, a conductor record `stopped`, a dependency of `sid` that is `failed` or `blocked` (name the story to queue first), and a story that cannot go to `queued`.
- [x] `blocker` also reads the recorded final request (`epic.pr`, or `publish.pr`) with `cihost.read`. It refuses `merged` and a failed read.
- [x] `flowreopen.reopen`: take `flow.lock`, then the record lock. Add an optional held `flow.lock` (the path that `sessions.launch_lock` yields); with it, take no second flow lock. `common.file_lock` cannot take one lock two times.
- [x] Under the locks, check the stopped state and the dependencies again. Write in the order of the epic table "How an ended flow opens again", with a `crash_point` after each write.
- [x] First write: `reopening` in `flow.json` holds the story ID (no ID for a run with no story). A second requeue adds its ID. The story goes to `queued` through `set_step` in the same write. Branches, commits, sessions and the saved conflict stay.
- [x] A story that the mark names gets all writes again. A story that is `queued` with no mark, in a flow that is not `done` and a record that is not `done`, is a completed request: write nothing.
- [x] Allowances come from the IDs of the mark, not from the queued stories: `set_step` also queues the dependent stories. Remove the retry entries of these stories and of `epic`.
- [x] Allowances in the record: clear `allowance` and renew the fix cycles of each marked story. Start the CI record of its published commit and of the epic head again.
- [x] Write the CI records into the record that `reopen` holds, with the new function of `cicommit`. Do not call `cicommit.reset` or `conductrec.update_commit` there: they take the record lock again.
- [x] Final request cycles: renew `ci-failed`. Renew `merge-conflict` only when it is exhausted, so an open merge keeps its cycle. Set `base_since` to the epic head.
- [x] Record write (with the allowances of the record): `running`, `step` and `stage` `stories` (SIMPLE: `step` null). Clear `refused`, `restarts`, `restart_mark` and `epic.ask`. A flow with no record gets none.
- [x] Last write: `active`, `reopened`, and no `reopening`, `reported` or `result`.
- [x] Each other story keeps its state and its counts.
- [x] Add `flowreopen` to the Code Layout diagram (its own line above `changes · cicommit`) and table of `driver.md`, and to the table of `plugin/README.md`.
- [x] Tests: each refusal writes nothing; a `done` flow and an `active` flow with a `done` record; a kill after each write, then the same call again; a reopening with a CI record takes no lock two times; `flow_finished` is false for a published flow with a queued story.
- [x] Test: a kill after the first write, with two dependent stories and one unrelated story. The next call resets the counts of the marked story only. The dependents are `queued`, and the unrelated story does not change.
- [x] Test: a second call after a completed reopening resets no retry count and no CI deadline.
- [x] Run the tests of `reopen`, `retry`, `flows`, `cicommit` and `layout` - must pass before task 3.

### Task 3: A requeue starts the conductor, and the end of the conductor loses no story

**Files:**
- Create: `cli/autopilot_driver/conductentry.py`
- Modify: `cli/autopilot_driver/flowcmd.py`, `cli/autopilot_driver/conductor.py`, `cli/autopilot_driver/conductover.py`, `cli/autopilot_driver/conductlaunch.py`, `cli/autopilot_driver/cli.py`
- Modify: `tests/test_autopilot_reopen.py`, `tests/test_autopilot_conductor.py`, `tests/test_autopilot_launcher.py`
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/README.md`

- [x] `cmd_design_step` with `--state queued` and a conductor record: call `flowreopen.blocker` first. On a refusal, end with the error: write nothing and keep the open question of the epic step.
- [x] When `blocker` gives None, cancel the open question of the epic step, call `flowreopen.reopen`, then start the conductor. The output says `conductor: started` or `running`. A completed request cancels no question.
- [x] Do not use `conductrec.alive` to decide the start: an old conductor can live after its last check. Call `conductlaunch.start(flow, 'requeue')` when the record was `done`, the mark was there, or no process holds the process lock.
- [x] `conductlaunch.BY`: add `requeue`. Only with this value, `conductentry.conduct` waits for the process lock (the default wait of `common.file_lock`). So the replacement runs when the old process releases the lock. Each other value keeps `wait=0`.
- [x] A flow with no conductor record keeps the behavior of today.
- [x] `conductover.finish`: under `flow.lock`, read `flow.json` again. When a story is `queued`, write no `done` and make one more pass.
- [x] Move `idle_reason`, `conduct`, `cmd_flow_conduct` and `add_parsers` from `conductor.py` to `conductentry.py`.
- [x] Update `ManagerStart` in `tests/test_autopilot_conductor.py`: it patches `conductentry.jobs` and calls `conductentry.cmd_flow_conduct`. In `tests/test_autopilot_launcher.py`, change the module of the `cmd_flow_conduct` use to `conductentry`.
- [x] `conductentry.conduct`: after the process lock is free, run again when the flow is active and the record is not final. So a requeue at the end of a conductor is not lost.
- [x] Add `conductentry` to the Code Layout diagram (its own line between `cli` and `conductor`) and table of `driver.md`, and to the table of `plugin/README.md`.
- [x] Test: a timer blocks the last story, the conductor ends, the requeue starts a conductor, and the story goes on with its old run. No new plan and no new run start.
- [x] Test: a requeue between the last pass and the write of `done`; a requeue while the old process holds the lock; a stopped flow starts no conductor; the other stories do not change.
- [x] Test, with the watchdog off: a requeue after the last check of the old conductor and before its process ends. A replacement runs after the old process releases the lock.
- [x] Test: a refused requeue (dependency, then merged request) keeps the open question. A repeated requeue resets no count.
- [x] Run the tests of `reopen`, `conductor`, `conductor_end`, `launcher` and `layout` - must pass before task 4.

### Task 4: `flow conduct`, `flow recover`, resume and new run use the function

**Files:**
- Modify: `cli/autopilot_driver/flowreopen.py`, `cli/autopilot_driver/conductentry.py`, `cli/autopilot_driver/conductwatch.py`, `cli/autopilot_driver/recover.py`, `cli/autopilot_driver/sessions.py`, `cli/autopilot_driver/flowdone.py`
- Modify: `tests/test_autopilot_reopen.py`, `tests/test_autopilot_recover.py`, `tests/test_autopilot_flowdone.py`

- [x] Add `flowreopen.due(flow, info)`: the flow is not stopped, and the `reopening` mark is there, or a story is `queued` and the record is `done` or the flow is `done`.
- [x] `conductentry.conduct`: when `due`, call `blocker` before `idle_reason`. A refusal gives `idle` with the reason and keeps the open question. A refusal for a merged request also removes the mark, with one note. Else cancel the open question of the epic step and reopen.
- [x] `conductwatch.work_left`: a flow with the mark has work, also with a `done` flow or a `done` record. A stopped flow and a `refused` record have none.
- [x] `recover`: when `due`, give one `continue` item with `AP flow conduct --flow <flow>`, and no story or worker item. This includes a `done` flow that a kill left.
- [x] `sessions.launch_supervisor`: in an ended flow (`flow_finished`, or a `done` record), call `blocker` before `launch_lock`. Under the lock, pass the held `flow.lock` to `flowreopen.reopen`.
- [x] A refusal there starts no runner and does not call `flowdone.reopen`. Remove the session folder and end with the reason, as the `launch_problem` path does. Keep `sessions.py` at 600 lines or less.
- [x] A SIMPLE run then gets its conductor back. Replace the `done_at` rule of `flowdone.reopen`. `questions.add` keeps `flowdone.reopen`.
- [x] `reopen` for a SIMPLE run: in the record write, set the stage `run` and `run_session` to the new session for the SIMPLE story, and clear `published` and `ask`. Do this also when the record has no SIMPLE story: the default stage `worktree` never goes on.
- [x] Tests: `flow conduct` after a killed reopening; the one `continue` item; a SIMPLE run after the end; a flow with a record and no SIMPLE story; a COMPLEX resume that queues nothing; a stopped flow.
- [x] Test: a kill after the record write and before the last write, for an `active` flow with a `done` record and for a `done` flow. `flow recover` gives the `continue` item, and a watchdog pass starts the conductor that finishes the reopening.
- [x] Test: a run and a resume in a finished flow with a merged request start no runner, and the flow stays `done`.
- [x] Run the tests of `reopen`, `recover`, `flowdone`, `watchdog`, `conductor_simple` and `layout` - must pass before task 5.

### Task 5: Record each next try and each exact blocker

**Files:**
- Modify: `cli/autopilot_driver/retry.py`, `cli/autopilot_driver/cicommit.py`, `cli/autopilot_driver/ciwait.py`, `cli/autopilot_driver/conductrec.py`, `cli/autopilot_driver/conductwatch.py`, `cli/autopilot_driver/conductstop.py`, `cli/autopilot_driver/flows.py`, `cli/autopilot_driver/conductover.py`, `cli/autopilot_driver/conductend.py`
- Modify: `tests/test_autopilot_retry.py`, `tests/test_autopilot_reopen.py`, `tests/test_autopilot_cicommit.py`

- [x] `retry.failed`: when the entry waits, write one flow note with the step, the subject and the time of the next try. A second call writes nothing.
- [x] Host retries do not use `retry.failed`. When `cicommit.look` saves a failed read that waits, record the time of the next read in the CI record (`next`) and write one flow note with it.
- [x] Get that time from one function of `ciwait` that `poll_due` also uses (last poll plus `host_retry_delay`). Add the field to `conductrec.COMMIT_DEFAULTS`.
- [x] `conductrec.count_restart`: write the problem `conductor:flow:<cause>` before the record gets `refused`, with a `crash_point` between. The cause is a hash of `restart_mark`. The action is `AP flow conduct --flow <flow>`. So a kill loses no problem.
- [x] `conductstop.stop_story` passes the question ID to `block`. `block` saves it in the step (`block_cause`) in the same `set_step` write. `set_step` removes the field in each call that does not set it.
- [x] `conductover.mark_ended`: for a `failed` or `blocked` story with no `blocked_by`, write `story:<id>:<cause>` before `drop_ask` and before the write that clears `ask`.
- [x] The cause is the first of: the question ID of the block, the open question of the story, its decision ID, its run or plan session, a short hash of the time of the block. The record holds the reason of the block, the waiting stories and the requeue command.
- [x] Write no such record when another path wrote an open problem for the story after its newest requeue.
- [x] At the end of the conductor, write the same record for each `failed` or `blocked` story that got none, for example a story with no story record.
- [x] Set these problems to `solved`: the story problem when the story merges, the conductor problem when the conductor ends.
- [x] Keep `conductend.py`, `retry.py`, `flows.py` and `conductor.py` at 600 lines or less.
- [x] Tests: the note of the next try; each problem one time, also after a restart; a kill between the problem and the refusal; each solution.
- [x] Test: a failed host read gives one note with the time, also after repeated passes and a restart.
- [x] Test: two different blocks of one story with no run session give two problem records, each with its cause.
- [x] Run the tests of `retry`, `cicommit`, `ciwait`, `reopen`, `conductor_end` and `layout` - must pass before task 6.

### Task 6: Verify acceptance criteria

- [x] Check each point of "Done when": a last story that a timer blocks, the end of the conductor, a requeue with the old sessions, a kill between the writes, and a stopped flow.
- [x] Put a new test file that starts real processes into `INTEGRATION` of `scripts/run_tests.py`, with the reason. (No entry is necessary: `test_autopilot_reopen.py` starts only `git rev-parse`, with no supervisor, runner, fake CLI or Git repository.)
- [x] Run `python3 scripts/run_tests.py` (the unit run) - must pass.
- [x] Run `python3 scripts/validate_plugins.py` - must pass.

### Task 7: Update documentation, backlog and version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/skills/autopilot/references/recovery.md`, `AGENTS.md`
- Modify: the plugin version files, `plugin/README.md`, `README.md`
- Delete: `docs/backlog/20261217-autopilot-conductor-ends-with-queued-stories.md`

- [x] `driver.md`: update "The Conductor", "The Story Stages" and "The Done State".
- [x] `driver.md`, c5: correct the table of the four facts. Correct also the paragraph "The starts": before a retry, the driver takes only a commit of the model, not each later commit.
- [x] `recovery.md`: a requeue starts the conductor again.
- [x] `AGENTS.md`: add the rule that each path that opens an ended flow uses `flowreopen`. Name the one exception of the watchdog: it goes on with a `done` flow that has the `reopening` mark.
- [x] Delete the backlog item and its index line.
- [x] Add one backlog item: a commit of the owner between the end of a model and the next pass of a conductor counts as the model's commit.
- [x] Raise the plugin version to the next free one, in each place that `AGENTS.md` names.
- [x] Run `python3 -m unittest tests.test_agents_md tests.test_autopilot_layout tests.test_release_versions` - must pass.

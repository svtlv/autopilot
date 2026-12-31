# Finish all work of the epic gate before done

## Overview

This plan is Story 1 of `docs/designs/completed/20261229-let-autopilot-do-all-the-work-of-a-flow.md`. The epic gate must finish all its work on the final request before the flow is `done`. It also fixes four known faults in the same gate.

```
CI record says `ready`
        │
        ▼
remote: new commit on the base or on epic/<slug>? ── yes ──► the gate syncs again
        │ no
        ▼
proof read of the request (as today)
        │
        ▼
one forced read of conflict and checks ── no answer ──────► wait, read again later
        │                              ── conflict/failed ► decision model
        ▼ clean
news `ready to merge` ──► flow `done`
```
**Note:** this is the last look. Each pass that ends the flow does all these steps first.

### Answers to the open questions

| # | Question | Answer in this plan |
|---|---|---|
| 1 | The base moved and the limit of base merges is used. Does the last look merge it? | Yes, one more time for each end. A later move is judged by the conflict state and the checks of the head |
| 2 | Does the last look count as a try of the host? | No. It is one forced read. A read with no answer waits and removes the stored result. The normal reads then count the failures |

### Other decisions

| Decision | Reason |
|---|---|
| With `retries = 0`, the number of base merges is 1. For `retries` of 1 or more, it stays `retries` | It is the smallest change that meets the criterion |
| The proof read stays before the forced read | Its retry rule and its question after the last try stay as they are |
| The driver records a newer merged request only when it has no missing part | The epic says to check the request before the driver accepts it |
| A forced read with no answer saves no result | A permanent host failure then ends in `unknown` and `epic-user`, with the retry rule of today |

## Context

- Files involved (driver, `cli/autopilot_driver/`): `conductepic.py`, `epicready.py`, `epicstory.py`, `epicsync.py`, `openmerge.py`, `cicommit.py`, `conductfix.py`, `conductrec.py`, `conductasks.py`, `mergedrequest.py`, `prhost.py`, `flowdone.py`, `steps.py`, `retry.py`, `common.py`
- Tests: `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_cicommit.py`, `tests/test_autopilot_epic_ready.py`, `tests/test_autopilot_mirror.py`, `tests/test_autopilot_steps.py`, `tests/test_autopilot_epic_sync.py`, `tests/test_autopilot_conductor_end.py`, `tests/autopilot_epicgit.py`
- Documents: `plugin/skills/autopilot/references/driver.md`, `AGENTS.md`, `docs/backlog/`
- Related patterns: `GateCase` and `MergedRequest` in the gate tests; `retry._load` for the restore of a lost file; `publishretry.attempt` for retries
- Dependencies: none
- The CLI `VERSION` does not change, because this story adds no command and no option

## Validation Commands

- `python3 scripts/run_tests.py`
- `python3 scripts/validate_plugins.py`

## Development Approach

- **Testing approach**: Regular (code first, then tests)
- Complete each task before you start the next one.
- **Test rule for every task:** a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A shell command that runs the driver uses the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Fix a small issue inside this scope now. Record each other real issue as one file in `docs/backlog/` with one index line.
- **CRITICAL: every task MUST include new or updated tests**
- **CRITICAL: all tests must pass before you start the next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Merge the base with `retries = 0`, and restore a lost flow log

Note: `test_autopilot_flow_pause` and `test_autopilot_flow_resume` are now in `INTEGRATION` of
`scripts/run_tests.py`. They started 372 and 1613 processes before this change too, so the unit run
failed at its limit of 200.

**Files:**
- Modify: `cli/autopilot_driver/retry.py`, `cli/autopilot_driver/common.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_mirror.py`
- Delete: `docs/backlog/20261224-autopilot-zero-retries-keeps-the-base-out.md`, `docs/backlog/20261224-autopilot-problem-notes-miss-a-lost-log.md`

- [x] Make `retry.base_limit` return the larger of `retries` and 1
- [x] In `retry._notes`, call `common.on_lost` for an absent `decisions.jsonl` before the read
- [x] In `common.log_decision`, do the same before the append, so a new line never starts a new log first
- [x] Make sure that `mirror.lost` cannot call itself or take its lock two times through this path
- [x] In `driver.md`, give the number of base merges for each value of `retries`, also 0
- [x] Add a test: with `retries = 0`, the gate merges the base one time
- [x] Add a test with the mirror on: open a problem, remove only `decisions.jsonl`, then read the open problem
- [x] Add a test: a new line after that removal keeps the old lines
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Remove the two backlog files and their index lines in `docs/backlog/README.md`
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_conductor_epic tests.test_autopilot_mirror`; all must pass

### Task 2: A forced read that never uses the stored result

**Files:**
- Modify: `cli/autopilot_driver/cicommit.py`, `cli/autopilot_driver/epicready.py`, `cli/autopilot_driver/epicstory.py`
- Modify: `tests/test_autopilot_cicommit.py`, `tests/test_autopilot_epic_ready.py`, `tests/test_autopilot_epic_sync.py`

- [x] Add the parameter `fresh` to `cicommit.look`: it reads now, sends no request and counts no try
- [x] With `fresh`, no answer is: no network, `ciwait.FAILED_READ` or `ciwait.OTHER_HEAD`; return None for it
- [x] With no answer, save the record with `result` None, so no old `ready` result stays
- [x] With no answer, keep `errors` and the runner tries, and save the fields `cause`, `offline` and `lost` of the read
- [x] Make sure that the next normal reads count the failures and end in `unknown`, which asks `epic-user`
- [x] With `fresh` and an answer, save the new result, also when it is None because checks run
- [x] Add `epicready.last_read(flow, url, folder, sha, ci)`: the verdict of one `fresh` read; no answer is `WAIT` with `no-answer`
- [x] Add `epicstory.ahead(info, name)`: True when the remote branch `name` has a commit that `epic/<slug>` does not have
- [x] Make `ahead` give None when the remote gives no answer
- [x] Add tests: a stored `passed` with no answer gives no verdict `ready`; the result goes, and the tries stay
- [x] Add a test: a host that never answers, or never gives the merge state, ends in `unknown` after the retries
- [x] Add tests: a fresh read with failed checks, a conflict, running checks and an unknown merge state
- [x] Add tests for `ahead` with a real epic worktree and a bare remote in `tests/test_autopilot_epic_sync.py` (in `INTEGRATION`)
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_cicommit tests.test_autopilot_epic_ready tests.test_autopilot_epic_sync`; all must pass

### Task 3: The last look before `done`

**Files:**
- Create: `cli/autopilot_driver/conductepicend.py`
- Modify: `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/conductrec.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_conductor_end.py`, `tests/autopilot_epicgit.py`

Note: `conductepic.py` had 600 lines, the limit of the layout test. So `ready` and the last look are in
the new module `conductepicend.py`. `conductepic.py` has 562 lines now.

- [x] In `conductepic.ready`, before `read_proof`, look at the base and at `epic/<slug>` on the remote with `epicstory.ahead`
- [x] A new commit on `epic/<slug>` clears `epic.synced`, so the gate takes it and reads its checks
- [x] No answer of the remote also clears `epic.synced`, so the step `base` applies its network rules
- [x] A moved base under the limit clears `epic.synced`, so the step `base` merges it
- [x] A moved base at the limit clears `epic.synced` and sets `epic.last_merge` to `{end: <ends of flow.json>, due: true}`
- [x] Make `base` merge one time for a due `last_merge`, then set `due` to false
- [x] When this end used its extra merge, continue and judge the conflict state and the checks
- [x] After `read_proof`, call `epicready.last_read`; a `conflict` or `failed` starts `merge-conflict` or `ci-failed` as `checks` does
- [x] A `user` verdict calls `no_proof`; a `wait` writes `waiting for the host` and holds the next read for `POLL_S`
- [x] While the epic question is open, each result that is not clean keeps the question and waits
- [x] Skip the last look for the verdict `merged`
- [x] Solve the problems and write `ready to merge` only after the last look
- [x] Update the docstrings of `conductepic` and `conductrec`, and "The epic step" in `driver.md`
- [x] In `EndCase` of `tests/test_autopilot_conductor_end.py`, patch `epicstory.ahead` to give False: its epic worktree is false (`/wt/epic`) and its `fake_remote_sha` has no base branch
- [x] Add a test with two epic branches: the owner merges the first one while a story of the second one still runs
- [x] In that test, the second one merges the base, a model corrects the conflict, and the flow ends `ready to merge` with no answer
- [x] Add a test: the base moves after the ready result and before `done`; the gate merges it and reads the new checks
- [x] Add a test with `retries = 0` and two changes of the base: one extra merge, then `done` with no third merge
- [x] Add a test: the host gives no answer at the last look; the flow is not `done`, no question opens, and a later pass ends it
- [x] Add a test: the checks read never answers after the ready result, and the proof read passes; after the retries, `epic-user` asks
- [x] Add a test: a failed check at the last look gives no `ready to merge`; after the fix, the lines are correct
- [x] Add a test: a conflict at the last look starts `merge-conflict`
- [x] Change `test_the_driver_judges_the_last_head_after_the_limit` to expect the one extra merge
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_conductor_epic tests.test_autopilot_conductor_end tests.test_autopilot_conductor_end_git tests.test_autopilot_conductor_kill tests.test_autopilot_epic_scenario tests.test_autopilot_publish_retry tests.test_autopilot_answer_wait tests.test_autopilot_conductor_stop tests.test_autopilot_decision_ends tests.test_autopilot_conductor_resume`; all must pass

### Task 4: A push of the user to the epic branch starts no fix model

**Files:**
- Modify: `cli/autopilot_driver/conductfix.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/epicstory.py`, `cli/autopilot_driver/epicsync.py`, `cli/autopilot_driver/openmerge.py` (docstring table)
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_conductor_epic.py`
- Delete: `docs/backlog/20261224-autopilot-user-push-to-the-epic-before-try-again.md`

Note: `conductepic.py` passed 600 lines, the limit of the layout test. So the check for a push and the
step that takes it are in the new module `conductepicpush.py`. For `merge-conflict` with equal heads, the
head must also be new: a host can report a conflict that Git does not have, and that is no push.

- [x] In `conductepic.cycle`, give `conductfix.handle` a `gone` for each event of the epic
- [x] For `ci-failed`, `gone` is true when `epicstory.ahead(info, branch)` is True (a push from a clone)
- [x] It is also true when `epicstory.head_of` equals `epicstory.pushed_head` and differs from `story['ci']['sha']` (a push from the epic worktree, or a manual `AP design publish`)
- [x] In that second case, the head must also differ from `end_head` of the newest decision of the cycle: a commit of the model is no push of the user
- [x] With no head, no `ci` field or an unreadable decision record, the second case is false
- [x] Add `epicstory.push_ends_conflict(info)` for `merge-conflict`: fetch the base and the epic branch
- [x] For a push from a clone, make it true only when the pushed tip is ahead, contains the remote base and contains the local head
- [x] For a push from the epic worktree (equal heads), make it true when `epicstory.fixed(info)` is ok
- [x] For each other push, or a failed read, keep the rules of today for `merge-conflict`
- [x] Give `conductfix.replied` and `conductfix.gave_up` the parameter `gone`; the `unrecovered` lambda in `handle` passes it too
- [x] In `conductfix.replied`, after a retry answer, return `FIXED` when `gone()` is true, before the check of the fix
- [x] Add `epicsync.take_push`: under `git_lock`, check the owner of the flow, end an open merge, then fast-forward
- [x] End the open merge only with `openmerge.save_and_abort`, which saves the work, verifies the copy, then aborts
- [x] When the save fails, keep the merge, start no model and ask `epic-publish`
- [x] When the fast-forward fails after `save_and_abort`, the saved work stays, no model starts and the driver asks `epic-publish`
- [x] In `conductepic.cycle`, make each True answer of `gone` set a flag of this pass
- [x] With this flag, `FIXED` means a push: `cycle` reads the remote no second time and does not call `fixed`
- [x] For a push, take it, renew the cycle, drop `ci` and clear `epic.synced`
- [x] Write one note with fixed text for this push, and no line `checks corrected` or `conflict corrected`
- [x] Keep the stop answer of the user stronger than the push
- [x] Update "An open merge" and "The epic step" in `driver.md`, and the table of `openmerge`
- [x] Add a test with a bare remote for `ci-failed`: push from a clone, answer `Try the decision again`; no new decision starts
- [x] In that test, the gate takes the pushed commit, reads its checks and ends the flow
- [x] Add a test with a bare remote for `merge-conflict`: a merge is open, and a clone pushes a commit with the base and the solution
- [x] In that test, no new decision starts, the saved copy exists, no merge is open and the gate reads the checks of the push
- [x] In that test, a later conflict does not get the saved work back, because its base commit is in the branch
- [x] Add a test: a push from the epic worktree, then `Try the decision again`; no new decision starts and no line `checks corrected` comes
- [x] Add a test: a commit of the model with failed checks still starts the next attempt
- [x] Add a test: a push that does not end the conflict starts a model, as today
- [x] Add a test: a failed save keeps the merge open and starts no model
- [x] Add a test: a failed fast-forward keeps the saved work, starts no model and asks `epic-publish`
- [x] Add tests: a push before the first attempt starts no model; a stop answer after a push stops the flow
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Remove the fixed backlog file and its index line
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_conductor_epic tests.test_autopilot_conductor_fix tests.test_autopilot_conductor_end tests.test_autopilot_openmerge tests.test_autopilot_epic_sync`; all must pass

### Task 5: Read a newer merged final request

**Files:**
- Modify: `cli/autopilot_driver/prhost.py`, `cli/autopilot_driver/mergedrequest.py`, `cli/autopilot_driver/conductasks.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_conductor_epic.py`
- Delete: `docs/backlog/20261228-autopilot-newer-merged-final-request-is-not-read.md`

- [x] Add `prhost.newer_merged`: from `listed`, the newest merged request of the branch into the base that opened after the recorded one
- [x] When the recorded one is not in the list, use the start of the flow as the age limit
- [x] Keep `prhost.find` as it is
- [x] In `mergedrequest.look`, move the check of the parts and the proof into one function
- [x] When the recorded request lacks a part, run this function on the newer request and use its result
- [x] Keep `accept` as the only write, so only a complete request is recorded
- [x] Remove "do not merge that request before the flow is done" from `mergedrequest.report` and from the question in `conductasks`
- [x] Update "A merged final request" in `driver.md`
- [x] Add a test: the owner merges the new request before `Try again`; the flow ends with that request and its proof
- [x] Add tests: a request into another base, an older one and a closed one do not count
- [x] Add tests: an incomplete newer request names its missing parts; a failed list read counts as a failed read
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Remove the backlog file and its index line
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_conductor_epic`; all must pass

### Task 6: A manual `design publish` does not pass the gate

**Files:**
- Modify: `cli/autopilot_driver/flowdone.py`, `cli/autopilot_driver/steps.py`
- Modify: `plugin/skills/autopilot/references/driver.md`, `AGENTS.md`
- Modify: `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_steps.py`, `tests/test_autopilot_mirror.py`
- Modify: `plugin/README.md` (one sentence)

Note: a flow that `flow rebuild` made has a conductor record too. So the takeover test of
`tests/test_autopilot_mirror.py` now expects that the manual publish leaves this flow open.

- [x] Make `flowdone.close_epic` return False when the flow has a `conductor.json`
- [x] Call `common.on_lost` for an absent `conductor.json` before this test
- [x] In `steps.publish_epic` with `close=True` and a conductor record, call `flowdone.keep_open`, so the watchdog keeps the conductor
- [x] Call it outside each `edit_flow` block (the flow lock is not reentrant) and before the write of the proof
- [x] So a kill after the proof leaves the `reopened` mark, `flow_finished` is false and the watchdog restarts the conductor
- [x] Correct the docstring of `steps.publish_epic` ("the flow is done (flowdone), unless close is false")
- [x] Correct the module docstring of `flowdone` ("active ──► done design publish")
- [x] Correct the rule in `AGENTS.md` ("the conductor makes an epic `complete` only through its gate")
- [x] Correct `driver.md`: the row `design publish`, step 3 of "The epic step" and the row in "The Done State"
- [x] Correct the matching rule in the docstring of `conductepic`
- [x] Add a test: with a conductor, the manual publish leaves the flow open; the gate ends it after the last look
- [x] Add a test: with no conductor record, the manual publish makes the flow `done`, as today
- [x] Add a test: a manual publish while the epic question is open does not end the flow
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Run `python3 scripts/run_tests.py`, then `python3 -m unittest tests.test_autopilot_conductor_epic tests.test_autopilot_steps tests.test_autopilot_flowclean tests.test_autopilot_flow_end`; all must pass

### Task 7: Update the documents and the plugin version

**Files:**
- Modify: `AGENTS.md`, `plugin/skills/autopilot/references/driver.md`, `README.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `plugin/README.md`
- Modify: `cli/autopilot_driver/conductepic.py` (docstring only)

Note: the version is 2.23.0, because the branch of Story 2 already uses 2.22.0. This task changes text
only, so it has no new test: the unit run and `validate_plugins.py` check the files.

- [x] Add one rule to `AGENTS.md`: each success end of the epic gate does the last look first
- [x] In the same rule, name `last_read`, the extra base merge for each end and the wait for no answer
- [x] Read `driver.md` for old text about the gate, the merged request and `retries`, and correct it
- [x] Raise the plugin version to the next free number in both manifests, each `SKILL.md`, and the table and the diagram of `README.md`
- [x] In `plugin/README.md`, add the "What Is New" section of this version and correct the version in the "Status" line
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Run `python3 scripts/run_tests.py` and `python3 scripts/validate_plugins.py`; all must pass

### Task 8: Verify the acceptance criteria

Note: the full run on 2026-12-29 had 3337 tests in 147 files, and 146 files passed. Only
`test_autopilot_epic_scenario` failed, in the class `OneStorySpendsItsStarts`: at a high load, the
conductor came after the 6 s of the supervisor. A run that held the conductor for 9 s gave the same
failure with no load. So this class is now in `ALONE` of `scripts/run_tests.py`. Then each class of the
file passed. `NoReply` also failed in 1 of 9 runs. The base commit has the same failure, from a race in
the supervisor. It is out of scope and in
`docs/backlog/20261229-autopilot-output-reader-ends-on-a-state-write.md`.

- [x] Check that each criterion of the four removed backlog items has a passing test
- [x] Check that the tests of the last look and of the manual publish exist and pass
- [x] Check that `docs/backlog/README.md` has no link to a removed file
- [x] Test rule: each test uses its own `mktemp -d` folder and writes no autopilot state, flow file or other worktree
- [x] Run `python3 scripts/run_tests.py --all`; it must pass
- [x] When a file fails, fix it and run only that file again

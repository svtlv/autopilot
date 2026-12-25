# Retry the publish and wait for a clean worktree

## Overview

This plan is Story 5 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

- A pull request creation that fails with a temporary server error gets new tries (step `publish`).
- The driver keeps the identity of each request in `flow.json`. It reads this request before it opens one.
- Uncommitted changes in the epic worktree make the conductor wait (step `worktree`).
- A worktree that stays dirty gets a final request from the pushed commits only.

```
publish ─▶ ok ─────────────────────────────────────▶ next stage
   ├─▶ temporary error ─▶ try left ─▶ wait ─▶ read the request ─▶ publish
   │                   └▶ no try left ─▶ problem ─▶ question of today
   ├─▶ other error ─────▶ problem ─▶ question of today
   └─▶ lost network ────▶ no try counted, next pass (as today)
```
**Note:** a retry repeats the publish only. It never starts a plan or a run again.

```
epic gate ─▶ worktree dirty?
  no  ─▶ merge the base ─▶ open or reuse the final request ─▶ checks
  yes ─▶ record the files ─▶ look again after the delay
            ├─ clean ─────▶ same path as "no"
            └─ still dirty ─▶ remote epic head has each done story?
                                ├─ yes ─▶ draft request from the pushed commits
                                └─ no  ─▶ no request, record the blocker
                              then: problem ─▶ question `epic-publish`
```
**Note:** the second path changes nothing in the worktree. It makes no commit, push or base merge.

### Choices for your review

| Choice | Proposal | Reason |
|---|---|---|
| Request from pushed commits | Draft. Normal request when the host has no drafts. | A problem is open. The epic makes such a request a draft. |
| After that request opens | Ask `epic-publish` (no timer). `Try again` waits for the worktree again. | The epic says: until story 8, use the question of today. |
| Merged request without the new commit | Open no new request. Record a problem. | The work is not in the target. |
| Commands `publish` and `design publish` by hand | They can open a new request after a closed or merged one. | The owner action names this command. |

### Request rules for the conductor

When the recorded request is not open, the driver first looks for an open request of the branch. It uses that one and records it.

| Request found | Action |
|---|---|
| Open | Use it. |
| Merged, its head has the commit | Use it. Open no new request. |
| Merged, without the commit | Open none. Record the problem. |
| Closed | Open none. Record the problem. |
| None | Create one. Record it directly. |

## Context

- Files involved (`cli/autopilot_driver/`): `publish.py`, `steps.py`, `conductpush.py`, `conductend.py`, `conductsimple.py`, `conductepic.py`, `retry.py`, `remotes.py`
- New modules: `prhost.py` (host requests), `publishretry.py` (the common rule for a publish), `epicdirty.py` (the dirty worktree), `retrykeys.py` (the key tables of the retry rule)
- Tests: `tests/test_autopilot_steps.py` (fake `gh` and `glab`), `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_conductor_simple.py`, `tests/test_autopilot_upgrade.py`
- Related patterns: `retry.start` / `failed` / `problem` as in `cicommit.py` and `decidetries.py`; `conductpush.offline` for a lost network
- Dependencies: story 1 (merged). Story 4 is not merged yet and also edits `conductend.py` and `conductepic.py`.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before you start the next one.
- **Every task:** a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- **Every task:** fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, and do not fix it.
- **Every task:** use a fake host and a fake runner. Open no real pull request.
- Keep each module at 600 lines or less. Keep Python 3.9 compatibility and the standard library only.
- Add each new module to the "Code Layout" diagram and table of `driver.md` in the task that creates it.
- After each task, run only the test files of the changed modules.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before the next task starts.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Host request helpers and the identity of a request

**Files:**
- Create: `cli/autopilot_driver/prhost.py`
- Modify: `cli/autopilot_driver/publish.py`, `cli/autopilot_driver/steps.py`, `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_steps.py`, `tests/test_autopilot_conductor_end_git.py`, `tests/test_autopilot_upgrade.py`

- [x] Move `TOOLS`, `BaseMismatch`, `PrLookupError`, `open_pr_of`, `pr_tool`, `reuse_pr`, `create_pr`, `open_pr` and `mark_ready` to `prhost.py`. Update the imports and the test patches.
- [x] Add `temporary(text)`. It is true for `HTTP 5xx`, the GraphQL text `Something went wrong while executing your query`, `Bad Gateway`, `Service Unavailable`, `Gateway Timeout`, `Internal Server Error` and a Git `returned error: 5xx`. It is false for each other error.
- [x] `create_pr` puts the line with the temporary error into its reason, not only the last line.
- [x] Add `remember(flow, branch, base, url)`: it writes `requests[<branch>]` = `{url, number, branch, base}` in `flow.json`. It does nothing for a run with no `flow.json`.
- [x] Add `find(...)`: read the recorded request first, in each state. With no record, list all requests of the branch (`gh pr list --state all`, `glab mr list --all`). Ignore forks. Take an open request first. Else take the newest closed or merged one that opened after the start of the flow.
- [x] When the recorded request is not open, `find` lists the requests of the branch and takes an open one. With no open one, it returns the recorded request.
- [x] `find` reads the host with `stderr='on-failure'`. A failed read raises `PrLookupError`. Then the driver opens no request.
- [x] Start the text of this error with a fixed phrase and the error line of the tool. Put the branch name after them, because the conductor keeps only 300 characters.
- [x] `temporary` is also true for this fixed phrase: a failed read of `find` is always temporary.
- [x] Add the `requests` keys to `NEW_KEYS` of the upgrade test.
- [x] Extend the fake `gh` and `glab`: request states, `createdAt`, `headRefOid`, `pr view`, and a create error with a count.
- [x] Write tests: recorded request in each state, list lookup with an old and a new closed request, a recorded closed request with a new open one, a fork, a failed read with `HTTP 502` (the error keeps this text and is temporary), and a table of temporary and other errors.
- [x] Run the changed test files. They must pass before task 2.

### Task 2: Use the request rules in each publish

**Files:**
- Modify: `cli/autopilot_driver/publish.py`, `cli/autopilot_driver/steps.py`, `cli/autopilot_driver/conductpush.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/prhost.py`
- Modify: `tests/test_autopilot_steps.py`

- [x] Call `remember` directly after each creation, before the journal step ends. Also call it when a publish reuses a request.
- [x] Give `push_run` and `steps.publish_epic` a conductor mode. In this mode they use `find` and the rules of the table. By hand, they keep the behavior of today.
- [x] `steps.publish_epic` gets no new parameter: `close=False` is the conductor mode. So the fakes of this function in the tests stay valid.
- [x] For `push_run`, `conductpush.publish_story` sets a new field `conductor` in `args`. `push_run` reads it with `getattr`.
- [x] A closed request, or a merged request without the commit, gives no request when the branch has no open one. The result names the URL and the state (`request_state`).
- [x] The rerun check of the journal step `pull-request` uses the same rules.
- [x] Write tests: reuse of an open request, a closed one, a merged one with and without the commit, a kill between creation and record, a manual publish after a closed request, and a new open request after a recorded closed one.
- [x] Run the changed test files. They must pass before task 3.

### Task 3: Apply the common rule to the publish

**Files:**
- Create: `cli/autopilot_driver/publishretry.py`, `cli/autopilot_driver/retrykeys.py`, `tests/test_autopilot_publish_retry.py`
- Modify: `cli/autopilot_driver/retry.py`, `cli/autopilot_driver/conductpush.py`, `cli/autopilot_driver/conductend.py`, `cli/autopilot_driver/conductsimple.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/conductasks.py`
- Modify: `cli/autopilot_driver/prhost.py`, `cli/autopilot_driver/publish.py`, `cli/autopilot_driver/steps.py`, `cli/autopilot_driver/remotes.py`
- Modify: `plugin/skills/autopilot/references/driver.md`, `scripts/run_tests.py`

- [x] First, move the key tables of `retry.py` (from `STEPS` to `ABOUT`) to `retrykeys.py`. `retry.py` has 592 lines, and the limit is 600.
- [x] Import each moved name back into `retry.py`, so `retry.EFFECTIVE` and the other names stay valid.
- [x] Add one helper for a publish try. It reads the entry. `waiting` starts nothing. It counts the try, calls the publish, then records success or failure.
- [x] Before the helper counts a try, it calls `retry.renew` on a `done` entry. `retry.start` keeps the old tries after a success. So a later publish (after a user push or a conflict fix) gets new tries, also after a kill.
- [x] A lost network counts no try. A temporary error waits for `publish_retry_delay`. Another error gets no retry (`retry.fatal`). The last failure writes the problem `publish:<subject>:<cause>`.
- [x] Add `prhost.error_line(text)`: the first line for which `temporary` is true, else the last line. Use it for the push error of `push_run` and of `steps.push_branch`.
- [x] Add `remotes.remote_read(folder, remote, branch)`: the commit and the error text. `remote_sha` calls it and keeps its result of today.
- [x] Use `remote_read` for each "cannot read the branches" error of `push_run` and `steps.publish_epic`, and keep the server error line.
- [x] Put the server error line near the start of each message, because the conductor keeps only 300 characters.
- [x] Use a stable cause: the run session for a story and for SIMPLE, and the merge commit of the last merged story for the epic.
- [x] Use the helper for the story publish, the SIMPLE publish and the final publish. After the last try, ask the question of today.
- [x] `Try again` gives new tries. Add `retry.renew` for this. Call it before the question clears.
- [x] Story question `publish`: `conductend.wait_ask` calls `renew`.
- [x] SIMPLE question `publish`: `conductsimple.visit` calls `renew` before `conductstory.wait_ask`, only when the answer is `Try again`. `conductstory.py` (600 lines) does not change.
- [x] Epic question `epic-publish`: `conductepic.wait_epic` calls `renew`.
- [x] Keep `conductend.py` (600 lines) at 600 lines or less: move the body of `publish_stage` to `publishretry.py`. It returns the result, and `conductend` only calls `refused` or `no_proof`. `publishretry.py` does not import `conductend`.
- [x] Closed request of a story: block that story only, with no question. Write the recorded URL into the step field `pr`, then call `no_proof(flow, sid, 'closed')`.
- [x] `no_proof` records the published commit, so `last_look` reads the story again before the epic gate. The reason of the block names the queue command (`conductstop.command`).
- [x] In `WITH_NO_PROOF['closed']`, set the action to "open the pull request again, or run the publish command by hand".
- [x] Closed request of SIMPLE: ask `publish`. Closed request of the epic: ask `epic-user`. The problem has the same owner action, with the URL.
- [x] A success writes `solved` for an open publish problem.
- [x] Add `publish_retries` and `publish_retry_delay` to `EFFECTIVE` and `ABOUT` in `retrykeys.py`.
- [x] Write tests: an error that ends, one that stays, one that is not temporary, a request closed or merged between two retries, a restart of the conductor during the wait, and `Try again`.
- [x] Write tests: a failed read of the request before a retry, a push with the server error before the last line, and a failed remote read with a server error. Each one gets a new try.
- [x] Write tests: a new publish after a success has all its tries. A closed story request that the owner opens again merges at the last look.
- [x] Write one test: the number of plan and run sessions is the same before and after a publish retry.
- [x] Add the new test file to `INTEGRATION` if it makes real Git repositories, with the reason. (not added: it makes only the one repository of the conductor fixture for each test and starts no process, as `test_autopilot_conductor_end` of the unit set; the real Git push and read cases are in `test_autopilot_steps`, which is in `INTEGRATION`)
- [x] Run the changed test files. They must pass before task 4.

### Task 4: Wait for a clean epic worktree

**Files:**
- Create: `cli/autopilot_driver/epicdirty.py`
- Modify: `cli/autopilot_driver/epicsync.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/retrykeys.py`
- Modify: `plugin/skills/autopilot/references/driver.md`, `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_upgrade.py`

- [x] Make the dirty-file list of `epicsync.refuse_dirty` one function that both callers use. An open merge is not this case: it goes to the fix cycle as today.
- [x] In the gate step `base`, look for dirty files before the `epicready.sync_due` check. So each pass sees them before a publish, also within `POLL_S` of a sync.
- [x] Keep each file. Ask no question.
- [x] Save the exact files and the stage in the record field `epic.dirty` of `conductor.json`. Write one note.
- [x] Look again with the step `worktree` (`worktree_retries`, `worktree_retry_delay`). Add both keys to `EFFECTIVE` and `ABOUT`.
- [x] A clean worktree renews the entry, removes `epic.dirty` and solves the problem. Then the gate merges the base and opens or reuses the request.
- [x] Add the new state key to `NEW_KEYS`.
- [x] Write tests: a worktree that becomes clean has the base merge, all story results and no question. A restart keeps the count.
- [x] Write one test: a backlog file becomes dirty within `POLL_S` of a sync. The driver makes no commit and no publish.
- [x] Run the changed test files. They must pass before task 5.

### Task 5: Open the final request from the pushed commits

**Files:**
- Modify: `cli/autopilot_driver/epicdirty.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/conductpr.py`, `cli/autopilot_driver/prhost.py`
- Modify: `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_publish_retry.py`

- [x] When no try is left, read the head of `epic/<slug>` on the remote and fetch it.
- [x] Verify that the head contains `merged_sha` of each `done` story. A missing commit or `merged_sha` opens no request and records the blocker.
- [x] Open or reuse a draft request with `prhost`, not with `steps.publish_epic`. When the host has no drafts, open a normal request.
- [x] Add `prhost.no_drafts(text)`. It is true for the `gh` text `Draft pull requests are not supported` and for the old `glab` text `unknown flag: --draft`. GitLab has drafts on each tier.
- [x] `create_pr` keeps such a line in its reason. Only this path then calls `create_pr` again with no draft.
- [x] Add one fixed line to the body: "This request was opened from the pushed commit `<sha>` of `epic/<slug>`." It stays true when the normal publish reuses the request.
- [x] Give `conductpr.body` the verified head. It then reads the epic file with `git show <sha>:<path>`, not from the worktree.
- [x] Make no commit, no push, no base merge and no change in the worktree.
- [x] Set `epic.pr`, `published_all=False` and `published_waiting=None`, so that the normal publish runs later. `flowdone.epic_published` then stays false, also after an earlier full publish.
- [x] The problem names the local files, the backlog items that did not land and the design move to `completed/`.
- [x] Ask `epic-publish`. `Try again` renews the `worktree` entry.
- [x] A temporary server error here uses the step `publish`.
- [x] Write tests: the worktree stays dirty and has the same files and the same local commits; a remote head without a done story; a clean worktree after `Try again` reuses the request and marks it ready.
- [x] Write tests: a host with no drafts (`gh` and `glab`), a temporary server error on this path, uncommitted text in the epic file that does not go into the body, and an earlier full publish.
- [x] Run the changed test files. They must pass before task 6.

### Task 6: Verify the acceptance criteria

- [x] Check that a test covers each case of "Done when" of Story 5.
- [x] Run `python3 scripts/run_tests.py` (the unit run). It must pass.
- [x] Run `python3 -m unittest tests.test_autopilot_publish_retry tests.test_autopilot_conductor_epic tests.test_autopilot_conductor_end_git tests.test_autopilot_steps tests.test_autopilot_upgrade`. It must pass.
- [x] Do not run `--all` or `--integration`: CI does this on the pull request.

### Task 7: Update the documentation, the backlog and the version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `AGENTS.md`, `docs/backlog/README.md`, `README.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `plugin/README.md`
- Delete: `docs/backlog/20261217-autopilot-publish-retry-after-a-server-error.md`

- [x] `driver.md`: update "The End Stages", "The SIMPLE Stages" and "The Retry Limits" with the publish retry, the request rules and the dirty worktree.
- [x] `AGENTS.md`: add the rule that each new publish path reads the recorded request first and uses the common rule.
- [x] `AGENTS.md`: add `publish_retries`, `publish_retry_delay`, `worktree_retries` and `worktree_retry_delay` to the list of the limits in force.
- [x] Remove the backlog item and its index line. Story 4 covers its third criterion (continue at the publish).
- [x] Raise the plugin version from 2.7.0 in each place that `AGENTS.md` names.
- [x] `plugin/README.md`: update the status line and the "What Is New" section.
- [x] Run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_autopilot_layout tests.test_release_versions tests.test_agents_md tests.test_plugin_contract`. They must pass.

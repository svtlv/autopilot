# Publish fixes (Story 5 of the resume epic)

## Overview

This plan corrects three publish problems. Source: "### Story 5" of `docs/designs/completed/20261227-resume-a-stopped-flow-with-one-final-pull-request.md`.

1. A kill between a publish write and its commit leaves files that hold the epic gate.
2. The owner merges a request while a publish or a fix is still open.
3. A manual `design merge` ignores commits after `published_sha`.

```
 gate ─► finish a stopped publish ─► is a base sync or a publish due?
                                          │
                              read the recorded final request
                        ┌─────────────────┼──────────────────────┐
                   not merged      merged, complete        merged, part missing
                        │                 │                      │
                 sync, publish     flow ends, no new       one question,
                   (as today)          request          no base merge, no request
```

**Note:** the gate reads the final request before it changes the epic branch.

## Answer to the open question of the epic (#8)

Question: how does the conductor know the files of a stopped publish from the files of the user?

Answer: the publish records its files before it writes them. The record is `epic.writes` of `flow.json`. `flow.json` is already mirrored, so no new state file is necessary. It holds:

- `message` and `move` (a design move or a backlog write)
- `files`: for each path, the SHA-256 of the exact bytes before the write, and each new text with its SHA-256. No line end or space is changed for the compare.
- `temps`: the exact path of each temporary file of `atomic_write`
- `items`: the keys of the backlog items that this write lands

The rules of the recovery:

- The driver checks every recorded path before it changes one. The bytes of the file and its index entry must be a recorded state.
- When one path differs, the driver changes and commits nothing. The files hold the publish.
- The driver writes the missing backlog files from the record, commits all of them and marks the items merged.
- The driver takes a stopped design move back to HEAD. The next publish moves the design again.
- With no record, the driver restores nothing.

## Decisions of this plan

- The gate reads only the request that `requests[<epic branch>]` records.
- A request counts as `merged` only with proof that its merged head contains the recorded commit. A head that lacks the commit counts as `closed`. A missing or unreadable head is a failed read. Without this rule, the check of a fix merges a commit with no checks.
- The epic request keeps its rule: a merged head with only newer base merges is good (`prhost.proof`).
- A manual `design publish` does not change for a merged request with a missing part. It commits and pushes the rest for a new request.
- The question gives story ids, the number of backlog items and fixed words. The problem record gives the file names.

## Context

- Files involved, in `cli/autopilot_driver/`: `steps.py`, `backlog.py`, `designmove.py`, `epicdirty.py`, `conductepic.py`, `conductepicask.py`, `conductasks.py`, `publish.py`, `cihost.py`, `cicommit.py`, `epicmerge.py`, `common.py`
- New: `cli/autopilot_driver/publishwrites.py`, `cli/autopilot_driver/mergedrequest.py`
- Documents: `plugin/skills/autopilot/references/driver.md`, `AGENTS.md`, `docs/backlog/`
- Related patterns: `designmove.take_back`, `prhost.find`, `prhost.proof`, `publishretry.attempt`, `GateCase` of `tests/test_autopilot_conductor_epic.py`
- Dependencies: Story 2 (merged). No external dependency.
- `cli/autopilot_driver/data/VERSION` does not change. Story 7 sets 1.3.0.

## Development Approach

- **Testing approach**: Regular (code first, then tests)
- Complete each task fully before you move to the next one.
- Each test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A shell command that runs the driver uses the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Fix a small issue inside this scope now. Record each other real issue as one file in `docs/backlog/`, with one line in its `README.md`. Do not fix it.
- Add each new module to the Code Layout diagram and table of `driver.md`.
- After each task, run only the test files of the changed modules.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Finish a stopped publish

**Files:**
- Create: `cli/autopilot_driver/publishwrites.py`
- Modify: `cli/autopilot_driver/common.py`, `cli/autopilot_driver/steps.py`, `cli/autopilot_driver/backlog.py`, `cli/autopilot_driver/designmove.py`, `cli/autopilot_driver/epicdirty.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Delete: `docs/backlog/20261224-autopilot-stopped-publish-leaves-files-that-hold-the-gate.md`

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] add `publishwrites.py`: `record`, `clear` and `finish` for `epic.writes` (the fields of the answer to #8)
- [x] add `common.temp_path(path)`, the temporary name that `atomic_write` uses; record it before each write
- [x] change `backlog.land_items`: build each new text (items and README) first, give texts and item keys to a `before` call, then write each file atomically
- [x] change `designmove.move`: build the texts before `git mv`, then record them with `move`
- [x] change `designmove.take_back`: restore only from the record; remove the compare that strips spaces and line ends
- [x] before a restore or a commit, check every recorded path: the exact bytes and the index entry (`git ls-files -s`) are a recorded state or the HEAD state
- [x] when one path differs (also a space or a staged change), change nothing and keep the record
- [x] in `steps.publish_epic`, record before each write and clear after each commit
- [x] add the crash points `design-publish.writing` (after the first backlog file) and `design-publish.landed` (before the commit)
- [x] in `finish`, remove only the files of `temps`; keep each other file, also one with a similar name
- [x] in `finish`, for backlog writes: write each file that is still in its state before, commit all, then mark `items` merged
- [x] in `finish`, for a move: call `take_back`
- [x] in `finish`, when HEAD already has each new state, only mark the items and clear the record
- [x] in `finish`, keep the record while a recorded file stays dirty
- [x] call `finish` in `epicdirty.look` under `git_lock`, after the held-state, `owner_problem` and `steps.require_checkout` checks; a failed check changes no file
- [x] call `finish` in `publish_epic` after `require_checkout`, before `refuse_dirty`, in place of the direct `take_back` call
- [x] describe the record in "A dirty epic worktree" of `driver.md`
- [x] test with a real epic worktree: stop at `design-publish.writing` with two items, then the gate finishes with no question
- [x] in that test, check that HEAD has every item file and every README link, and that each item is merged
- [x] test: the same for a stop at `design-publish.landed` and at `design-publish.moving`
- [x] test: a file that the user changed still holds the publish, also a change of spaces only and a staged change
- [x] test: an unrecorded `.<name>.<pid>.<tid>.tmp` file stays
- [x] test: a worktree on another branch gets no write and no commit
- [x] remove the backlog item and its line in `docs/backlog/README.md` in the commit of the fix
- [x] run the changed test files - must pass before task 2

### Task 2: End the flow for a merged final request

**Files:**
- Create: `cli/autopilot_driver/mergedrequest.py`
- Modify: `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/conductepicask.py`, `cli/autopilot_driver/conductasks.py`, `cli/autopilot_driver/epicdirty.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_conductor_epic.py`

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] add `mergedrequest.look`: read the recorded request with `prhost.find`; return nothing unless it is merged
- [x] fetch its head with `prhost.fetch_head`
- [x] list each missing part: the original base, or the `merged_sha` of each done story
- [x] list each backlog item of the flow whose file the history of the head does not have
- [x] check the design move when each story is done, with `designmove.places`: the head has the completed file and does not have the original path
- [x] skip the design check only when `places` gives None, or no commit of the epic branch ever had the design
- [x] with no missing part, call `prhost.proof` with the local head of the epic branch as the checked head (a merged head that comes after the local head is the checked head: it has all the local work)
- [x] a failed proof means later work that the request omits; keep the `only_base_merges` rule of `prhost.proof`
- [x] add `mergedrequest.accept`: require a merged verdict for the merged head (`cicommit.look` with `force`, then `epicready.judge` gives `merged`)
- [x] in `accept`, save the request, the publish fields and an empty `epic.proof` in one write
- [x] in `conductepic.base`, call `look` inside the retried call, before `epicsync.sync`, only when each story ended
- [x] in `conductepic.open_request`, call `look` inside the retried call, before `steps.publish_epic`
- [x] complete request in the gate: `accept`, clear `epic.synced`, then `conductepic.ready` with the local epic head
- [x] never call `conductepicask.closed` directly: `ready` reads the proof again and then closes, with its own reason
- [x] in `epicdirty.pushed_request`, call `look` before `pushed_head` (the host can delete a merged branch)
- [x] in `epicdirty.from_pushed`, a complete merged request writes no worktree problem
- [x] in `conductepic.from_pushed`, a complete merged request goes to `ready` and asks no question
- [x] in `epicdirty.last_request`, handle a complete merged request: `accept`, read the proof with `epicready.prove`, save it
- [x] in `last_request`, a proof that waits returns False; the result has no `pr` to note
- [x] missing part: write one problem, then ask `epic-user` with a text that names the missing parts
- [x] give the action in the text: `AP design publish`, a new request on the host, then `Try again`
- [x] describe the read in the epic gate section of `driver.md`
- [x] update `test_a_request_merged_before_a_base_merge_of_the_gate_still_ends_the_flow`: the flow ends in one pass, with no base merge and an unchanged remote head
- [x] keep the three rejection tests after it (later commit, other merge, change in a base merge): each still asks `epic-user`, with no base merge and no new request
- [x] test: a base merge pushed after the merged head still ends the flow (`only_base_merges`)
- [x] test: the same as the complete case with a dirty worktree (`from_pushed`): no worktree problem, no question
- [x] test: `last_request` with a complete merged request, apart from the gate tests
- [x] test: a merged request without one story, without the design move and without a backlog item
- [x] test: a merged head that deleted the design is a missing design move
- [x] test: each of these asks one question, merges no base and opens no request
- [x] test: a failed read merges no base and follows the retry rule
- [x] run the changed test files - must pass before task 3

### Task 3: Do not wait for `ci_wait` when a story request is merged during a fix

**Files:**
- Modify: `cli/autopilot_driver/publish.py`, `cli/autopilot_driver/cihost.py`, `cli/autopilot_driver/cicommit.py`, `cli/autopilot_driver/conductasks.py`, `cli/autopilot_driver/conductepic.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `tests/test_autopilot_cihost.py`
- Delete: `docs/backlog/20261224-autopilot-request-merged-while-a-publish-is-open.md`

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] in the `record` step of `publish_run`, keep the request URL of a fix model for `merged`, as for `closed`
- [x] in `cihost.read`, give the head of a merged request when the host shows it (`cihost.head_of`)
- [x] in `cicommit.look`, keep `merged` only when the merged head is the commit, or Git shows that it contains the commit
- [x] when Git cannot compare, fetch the head with `prhost.fetch_head`, then compare again
- [x] a head that surely lacks the commit reads as `closed`
- [x] no head, or a head that Git still cannot compare, is a failed read (`no-answer`); it ends in `unknown` after `host_retries`, never in `merged`
- [x] use the same rule for the epic request
- [x] in `conductepic.checks`, when the epic verdict is `closed`, call `mergedrequest.look` first; a complete request takes the path of task 2 (in `no_proof`, so the fix cycle of the epic does it too; `read_proof` moved to `conductepicask` for the line limit)
- [x] change the `closed` text of `WITH_NO_PROOF`, so it is also true for this case
- [x] add the rule to "The CI Wait" and to the check of a fix in `driver.md`
- [x] update `test_a_request_that_is_not_open`: a merged read has the head, a closed read has none
- [x] test: the head of a merged request from GitHub (`headRefOid`) and from GitLab (`sha`, `diff_refs.head_sha`)
- [x] test: the check of the fix ends at once, the story does not merge the unchecked commit
- [x] test: a merged request with a missing head, and with an unreadable head, never merges the commit
- [x] test: a merged request that has the commit still merges
- [x] remove the backlog item and its line in `docs/backlog/README.md` in the commit of the fix
- [x] run the changed test files - must pass before task 4

### Task 4: Stop a manual `design merge` with commits after `published_sha`

**Files:**
- Modify: `cli/autopilot_driver/epicmerge.py`
- Modify: `plugin/skills/autopilot/references/driver.md`
- Delete: `docs/backlog/20261209-autopilot-design-merge-after-publish-commits.md`

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] in `merge_locked`, when `expect` is None, read the story branch on the remote before a new merge
- [x] stop when it has commits that neither `published_sha` nor the epic branch has
- [x] stop also when the remote cannot be read
- [x] name the next steps: take the commits into the story worktree, then `AP publish <session> --step <id>`
- [x] do not check a done story, or a stopped merge whose merge commit exists
- [x] add the rule to the `design merge` row and to "The End Stages" of `driver.md`
- [x] test: a commit after the publish stops the merge; after a new publish it merges
- [x] test: a remote branch that the host deleted does not stop the merge
- [x] remove the backlog item and its line in `docs/backlog/README.md` in the commit of the fix
- [x] run the changed test files - must pass before task 5

### Task 5: Plugin version and repository rules

**Files:**
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `README.md`, `AGENTS.md`

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] raise the plugin version above both `origin/master` (now 2.14.0) and this branch (now 2.18.0): 2.19.0 when it is free
- [x] check by hand the version in both manifests, in each `SKILL.md` and in each entry of `README.md`
- [x] add to `AGENTS.md`: each new publish write in the epic worktree goes into `epic.writes` first
- [x] add to `AGENTS.md`: each new base sync or publish path of the epic reads `mergedrequest.look` first
- [x] run `python3 scripts/validate_plugins.py` and `python3 -m unittest tests.test_plugin_contract` - must pass before task 6

### Task 6: Verify acceptance criteria

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] check that the three backlog items and their lines are gone
- [x] check that each criterion of the three items has a passing test or its document text
- [x] run `python3 scripts/run_tests.py` (the unit run)
- [x] run each changed test file of the integration set
- [x] run `python3 scripts/validate_plugins.py`

### Task 7: Update documentation

Test rule: each test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] check the Code Layout of `driver.md` for the two new modules
- [x] check that `driver.md` agrees with the final code of tasks 1 to 4
- [x] move this plan to `docs/plans/completed/`

## Post-Completion

- CI runs the full suite on Ubuntu, macOS and Windows for the pull request.
- `worker.md` does not exist, so `driver.md` holds its rule.

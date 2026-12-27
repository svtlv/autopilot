# One final pull request per flow

## Overview
Each flow with the publish choice `pr` ends with exactly one final pull request. The driver records that request and uses it again after a stop, a resume, a conductor restart or a new chat. A new flow that continues an integration branch takes it over with one exclusive transfer. Each create of a final request waits for a create that a kill left running. The driver declares success only after it proves the request on the host.

A SIMPLE flow with `push` or `off`, and a run on the base branch, have no request. With no remote, no `gh` or `glab`, or a host with no support, the driver opens no request and gives the reason.

## Settled questions
- Q2, how a takeover finds its request. The driver reads the old record first (`requests` or `epic.pr` of `flow.json`, also from the mirror). With no recorded request, it lists the requests of the epic branch on the host, in every state. It keeps a request only when its head is the first own commit of the epic or comes after it. A closed request then blocks a new one. A merged one blocks it unless its head has the pushed commit.
- The first own commit, with no base. A design can be on the base branch before `design start`, so the commit that adds the file is not enough. The driver reads the epic branch only:
  - Take each design name with the slug of the branch, in `docs/designs/` or `docs/designs/completed/` at the branch tip.
  - For each name, search the first-parent line, with no merge commits. Find the newest commit that adds `docs/designs/<name>` and does not delete `docs/designs/completed/<name>` (a move back). This is the original add. It can be absent.
  - Use the oldest commit of `design start` at or after the original add: its subject starts with `docs(design): add the epic `, and it adds or changes the design file. With no original add, search the whole line.
  - With no such commit, use the original add.
  - The newest result of all names is the first own commit. Its name is the design of the epic.
  - With no result, the rebuild writes nothing and names the reason.
- The base of a rebuilt or takeover flow, in this order: `--base`, the base of the old record, the one base that all kept requests name. The base does not have to contain the first own commit.
- The base is uncertain when these sources give no base or several bases. It is also uncertain when `--base` differs from the old record or from an open request, or when the base is no local branch.
- An unreadable host or an uncertain base publishes nothing. The rebuild writes nothing and moves no owner mark. The message names `--base` or the failed read. The current branch is no default.
- SIMPLE base. The question "A SIMPLE flow starts on a feature branch, and its run works on that same branch. What does the driver do with the final request?" was asked in the plan session. A timer took its recommended option: open the request into the source branch of the feature branch, as today. The start base applies only when the run uses another branch. `place.run_work` does this today, and a test pins it.
- The closed-request rule is for the final request only. A by-hand publish of a story request keeps its behaviour.

## Context
- Files involved:
  - `cli/autopilot_driver/prhost.py`, `journal.py`, `recover.py`, `publishretry.py`
  - `cli/autopilot_driver/steps.py`, `epicdirty.py`, `publish.py`
  - `cli/autopilot_driver/rebuild.py`, `cli.py`, `flowcmd.py`
  - `cli/autopilot_driver/flowresume.py`, `cleanup.py`, `finalpr.py`
  - `cli/autopilot_driver/epicready.py`, `flowdone.py`, `conductepic.py`, `conductsimple.py`, `simpleend.py`
  - `cli/autopilot_driver/reportfacts.py`, `termreport.py`
  - `plugin/skills/autopilot/references/driver.md`, `recovery.md`, `report.md`
  - `tests/test_autopilot_steps.py`, `test_autopilot_conductor_epic.py`, `test_autopilot_conductor_simple.py`, `test_autopilot_mirror.py`, `test_autopilot_epic_ready.py`, `test_autopilot_flow_end.py`, `test_autopilot_flow_resume.py`, `test_autopilot_flow_pause.py`, `test_autopilot_recover.py`, `test_plugin_contract.py`
  - `docs/backlog/20261206-autopilot-design-publish-orphan-create.md` and `docs/backlog/README.md`
- Related patterns: `Journal.wait_orphans` and the labelled child `pr-create`; `journal.running_children`; `prhost.find`; `steps.epic_lock`; `gitlock.git_lock` and `publish_lock`; `FakeHost` and `Requests` in the tests.
- Dependencies: Story 1 is merged. Story 4 runs in parallel and also changes `rebuild.py`. If Story 4 merges first, keep its conductor start and do the transfer before its record writes.

## Development Approach
- Testing approach: Regular (code first, then tests)
- Complete each task fully before the next one
- Fix a small issue in scope now. Record each other real issue as one file in `docs/backlog/` with one index line.
- Lock order: the journal operation lock, then `git_lock`, then `publish_lock`. These locks are not reentrant.
- CRITICAL: every task MUST include new or updated tests
- CRITICAL: all tests must pass before the next task starts

The path of one final request:

```
  pushed commit ──► wait for an old create ──► read the recorded request
                                                    │
                    ┌───────────────────────────────┼───────────────────────┐
                    ▼                               ▼                       ▼
              open: use it                    none: create        closed, or merged without
                    │                               │             the commit: name it, no create
                    └───────────────┬───────────────┘
                                    ▼
                    save epic.pr with an empty proof
                                    ▼
                    prove base, head and merges ──► save the proof ──► flow done
```

Note: all paths that create the final request use this one order. With no proof, the flow is not `done`, also after a kill.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Read the recorded final request on each path, also by hand

**Files:**
- Modify: `cli/autopilot_driver/prhost.py`, `steps.py`, `publish.py`, `publishretry.py`
- Modify: `tests/test_autopilot_steps.py`, `tests/test_autopilot_conductor_simple.py`

Test rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] `steps.publish_epic` passes the pushed epic head to `prhost.open_pr`, also by hand. So `find` reads the recorded request in each state.
- [x] `publish.push_run` does the same for a run with no story in a flow. A story publish does not change.
- [x] For a final request, the refusal says: open the request again on the host. It names the URL. It does not tell the owner to publish by hand.
- [x] A merged request cannot open again. For a final request that is merged without the commit, or into another base, define this step of the owner: open a new request of the branch into the base on the host, then run the publish command again. `find` takes that open request in place of the merged one.
- [x] Give this step in the two merged texts of `existing_pr`. Give it also in `publishretry.failure` for the final request (subjects `epic` and `simple`), also when `by_hand` gives the action. A story request keeps its texts.
- [x] `epicdirty.pushed_request` already passes the commit. Add a test that pins it for a closed request.
- [x] Change the last part of `test_the_epic_publish_follows_the_same_rules`: a closed request blocks a by-hand epic publish.
- [x] Test: a SIMPLE publish by hand after a closed request opens no new one. A reopened request is used again.
- [x] Test: a run on the same feature branch as the flow start opens its request into the source branch.
- [x] Test: a final request merged without the commit, and one merged into another base, name the step of the owner. The next publish uses a request that is opened on the host.
- [x] run the test files of the changed modules - must pass before task 2

### Task 2: One guarded create for all paths of the final request

**Files:**
- Modify: `cli/autopilot_driver/journal.py`, `prhost.py`, `steps.py`, `epicdirty.py`, `publish.py`, `flowcmd.py`, `recover.py`
- Delete: `docs/backlog/20261206-autopilot-design-publish-orphan-create.md`
- Modify: `docs/backlog/README.md`
- Modify: `tests/test_autopilot_steps.py`, `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_flow_pause.py`, `tests/test_autopilot_recover.py`

Test rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [ ] Add one context manager in `prhost` for the final request. It uses one journal for each flow: kind `final-request`, no key, in `flows/<flow>/ops/`.
- [ ] It takes the operation lock, then waits for a `pr-create` child that the journal holds. The caller then looks up the request, and creates only when there is none.
- [ ] Add a public `Journal.watched` method: it records each labelled child of a call, with no step marker.
- [ ] The context manager removes the journal when no child of it still runs. So only a kill or a live child leaves it.
- [ ] Use it in `steps.publish_epic`, `epicdirty.pushed_request` and the final request of `publish.push_run` (each session of the flow). Take its lock before `git_lock`.
- [ ] A run with no flow uses no guarded create: `ops_dir(flow=None)` is one global folder. The `publish` journal of its session already waits for its `pr-create` child.
- [ ] Give `OrphanRunning` a clear refusal on each path, also in `pushed_request` and `design publish`.
- [ ] `flowcmd.orphan_children` also reads the ops folder of the flow (`flows/<flow>/ops/`). So `flow stop` and `flow pause` do not end while a create of the epic request still runs.
- [ ] Add `final-request` as the last kind of `recover.OPS`. `flow recover` ignores a readable journal of this kind: it has no step, and the next publish uses it. An unreadable one stays a `blocked` item and hides no other open operation. Update "Code Layout" in `driver.md` when the import level of `prhost` changes.
- [ ] Remove the orphan backlog item and its index line, and keep the list numbers in sequence.
- [ ] Test: kill `design publish` at `proc.pr-create.started` with a slow fake `gh`. Run it again while the child runs, and after it ends. The create count is 1.
- [ ] Test: a create that one path left running is waited for by each other path (by-hand publish, pushed request, a second SIMPLE session).
- [ ] Test: a left `final-request` journal gives no item of `flow recover`. With another open operation, that operation still gets its item.
- [ ] Test: with that child running, `flow stop` stays `stopping` and `flow pause` stays `pausing`. Each ends after the child ends.
- [ ] run the test files of the changed modules - must pass before task 3

### Task 3: Takeover of an integration branch by `flow rebuild`

**Files:**
- Modify: `cli/autopilot_driver/rebuild.py`, `cli.py` (option `--take-over`), `prhost.py`
- Modify: `cli/autopilot_driver/steps.py`, `publish.py`, `flowresume.py`, `cleanup.py`, `finalpr.py`, `epicdirty.py`
- Modify: `plugin/skills/autopilot/references/recovery.md`
- Modify: `tests/test_autopilot_mirror.py`, `tests/test_plugin_contract.py`

Test rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [ ] Find the first own commit and the design as in "Settled questions". Remove the base diff of `find_design`. With no commit, write nothing and name the reason.
- [ ] Read the story merges on the first-parent line from the first own commit, not from `base..epic`. The range includes that commit. So a merged request does not hide them.
- [ ] `story_record` uses the first own commit, not `commits[0]`, to check that a story branch is of this epic.
- [ ] Refuse the takeover while a child in the `final-request` journal of the old flow still runs, or when that journal cannot be read. Check this before the first read of the host.
- [ ] Recover the request and the base as in "Settled questions". Fetch the epic branch before the check of the request heads. Do all reads before the first write.
- [ ] Write the found request to `requests` of the new `flow.json`. In the same write, set `epic.pr`, an empty `epic.proof` and `published_all` False. Record the source (`record`, `mirror` or `host`).
- [ ] Find the old flow first: search the flow records, also those of the mirror, for `taken_over` equal to the id of this call. With none, take the owner mark of the epic branch. So a call after a kill still finds the old base and request.
- [ ] `live_owner` refuses a paused or stopped owner without `--take-over`, and names `flow resume`. Another live owner stays refused. An owner with no record does not block.
- [ ] `find_epic` and `story_record` give `live_owner` the owner that this call takes over, and it accepts that owner. So done stories keep their worktrees, and other stories keep their state.
- [ ] A takeover from a `done` flow is not possible: it stays refused. Correct the text, which now names `flow stop`. For an incomplete `done` flow, name the requeue command (`AP design step <sid> --flow <old> --state queued`). For a complete one, say that it is done.
- [ ] Transfer under `steps.epic_lock`, the `git_lock` of the old flow and each story `publish_lock` of the old flow (no wait: a held lock refuses). Under these locks, read the old record again and check the `final-request` journal again.
- [ ] Transfer order: `taken_over` into the old record, the story owner marks, the epic owner mark, the new `flow.json`. A second call after a kill completes it: an old record whose `taken_over` is this flow does not block.
- [ ] `from_branches` does not call `own_worktree` before the transfer: that call writes the epic owner mark. Its reads run in the repository. The transfer calls `own_worktree` and `copy_configs` at the step of the epic owner mark.
- [ ] Add `steps.owner_problem`: the flow has `taken_over`, or the epic branch or an open story branch has another owner. Each caller below checks it while it holds `git_lock`.
- [ ] Resume: `resume_flow` holds `git_lock` from this check until `flow.json` is `active`. No function inside takes `git_lock` again.
- [ ] Epic publish and merge: `require_epic` (in `publish_epic`, `merge_locked`, `epicsync`), `pushed_request` and `finalpr.write`, each inside its `git_lock`.
- [ ] Story publish: take `git_lock`, then `publish_lock`, check, release `git_lock`, keep `publish_lock` to the end.
- [ ] Clean-up: `clean_run`, `clean_sides` and `clean_side` check inside their `git_lock`. `clean_story` checks under the lock of its caller (`design merge` holds `git_lock`) and takes no new lock.
- [ ] Change the "base branch" row of the table in `recovery.md` and the help text of `--base` in `cli.py` to the new order of the base. The current branch is no default.
- [ ] Document `flow rebuild --take-over` in `recovery.md`, and add its `CONTRACT` entry. The document needs CLI 1.3.0: the instruction runs `AP --version` first. An older CLI (1.1.0 or 1.2.0) shows the upgrade step, and no takeover command is given. Follow the same check that Story 4 uses in `recovery.md`.
- [ ] Update the rebuild tests that rely on the current branch as the base.
- [ ] Tests: a stopped old flow needs the option. After the transfer, resume, publish, merge and clean-up of the old flow are refused, also when the transfer happens while the command waits for `git_lock`.
- [ ] Test: a takeover from a paused flow keeps the state and the worktree of a story that is not done, and of a done story.
- [ ] Test: a `done` owner is refused, and the text names no `flow stop`.
- [ ] Tests: an older closed request blocks; an older merged one is named; an unrelated branch of the same name is ignored; a base that does not contain the first own commit is accepted.
- [ ] Test: the design is committed on the base first. The rebuild finds the commit of `design start`, also when the design came to the branch through a merge. It lists each story merge and keeps the request.
- [ ] Test: a running create of the old flow refuses the takeover, and nothing is written. After the child ends, the takeover works.
- [ ] Tests: an unreadable host and two bases write nothing. A kill in the transfer is completed by the next call, also a kill after the epic owner mark: the old base and request stay.
- [ ] run the test files of the changed modules - must pass before task 4

### Task 4: Prove the request before the flow is done

**Files:**
- Modify: `cli/autopilot_driver/prhost.py`, `steps.py`, `epicdirty.py`, `flowdone.py`, `epicready.py`, `conductepic.py`, `publish.py`, `conductsimple.py`, `simpleend.py`
- Modify: `cli/autopilot_driver/reportfacts.py`, `termreport.py`, `plugin/skills/autopilot/references/report.md`, `driver.md`
- Modify: `tests/test_autopilot_epic_ready.py`, `tests/test_autopilot_flow_end.py`, `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_steps.py`, `tests/test_autopilot_conductor_simple.py`

Test rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [ ] Add one proof function in `prhost`. It reads the request once and checks four things: it is open or merged; its target is the recorded base; its head is the checked commit; the head holds `merged_sha` of every `done` story.
- [ ] A `done` story with no `merged_sha` gives no proof.
- [ ] The proof is `epic.proof`: URL, base, head, and the `merged_sha` of each story.
- [ ] `publish_epic` and `pushed_request` save an empty `epic.proof` in the same write as `epic.pr`. The takeover record does this already (Task 3).
- [ ] After that write, `publish_epic` reads the request and saves the proof. Add a test-only crash point between the two writes. `epicready` and `conductepic.ready` check the proof again before the end.
- [ ] A failed read waits under the retry rule. So does an old head: a head that is an ancestor of the pushed commit, which the host can show for a short time after a push. A wrong base, another head or a missing merge is a problem for the owner, and the flow is not `done`.
- [ ] With no proof, `publish_epic` returns `proof_problem`. For a failed read and an old head, the text starts with `prhost.LOOKUP_FAILED`, so `prhost.temporary` is true. For a wrong proof, it does not. `flow_done` is False.
- [ ] `conductepic.open_request` treats each `proof_problem` as the problem of the try, also when the result has a request. So the retry rule counts it. With no try left, it asks `epic-user` with a text about the proof, not about a draft.
- [ ] `conductepic.ready` runs the proof before `conductepicask.closed`. A failed read or an old head returns None, and the next pass reads again. A wrong proof asks `epic-user`.
- [ ] SIMPLE proof in `push_run` (also by hand): for a run with no story and mode `pr`, `record_simple` saves `publish` with an empty `proof`. Then `push_run` reads the request and saves the proof into the same record. The proof checks the state, the base and the pushed commit, with no story merges.
- [ ] With no SIMPLE proof, `push_run` returns `proof_problem` in the same form. It writes no `published` line and calls no `close_run`.
- [ ] `conductsimple.publish_run` (also the publish of a failed run in `simpleend`) returns `proof_problem` as its problem. A temporary one gets new tries. With no try left, or with a wrong proof, the question `publish` comes.
- [ ] `flowdone.publish_done` is False for a `publish` record with an empty or old `proof`. So `flow_finished` and `earlier_publish` wait after a kill. A record with no `proof` field keeps the old rule.
- [ ] `flowdone.epic_published` needs a proof that agrees with `epic.pr`, the base and the `done` stories. An empty or old proof gives False. Only a record with no `proof` field at all keeps the old rule.
- [ ] `close_epic` (`design publish` by hand) closes the flow only with the same saved proof.
- [ ] The base of a SIMPLE final request: when the run branch is the `base_branch` of the flow (Task 1 case), it is `--base`, else the base of `run_work`. In each other case, it is the `base_branch` of the flow.
- [ ] `push_run` uses this base for the request and the proof, and refuses another `--base`. The fallback to the default branch stays for the Task 1 case only. The flow is `done` only when the request head has the pushed commit.
- [ ] SIMPLE flows with `push` or `off`, and a run on the base branch, open no request. The report names the branch. A run in the main checkout publishes its run branch.
- [ ] `publish.py` saves the branch and the reason of a run with no story that ends with no request (`push`, `off`, base branch, no remote, no tool, no support), also by hand. The field is `no_request` of `flow.json` (`branch`, `mode`, `reason`), not `publish`, so `flow_finished` does not change. A recorded request removes it. `reportfacts` reads it.
- [ ] With no remote, no `gh` or `glab`, or a host with no support: an epic is not `complete`. The report gives the reason and the step of the owner, for an epic and for a SIMPLE flow.
- [ ] Add each new report fact to `reportfacts`, `termreport`, `report.md` and the `report` row of `driver.md`.
- [ ] Make the fake hosts of the tests give the real head of a request.
- [ ] Test: a kill between the save of `epic.pr` and the proof does not end the flow. The next pass saves the proof, and then the flow ends.
- [ ] Test: the same kill in a SIMPLE flow does not end the flow.
- [ ] Test: a head that is an ancestor of the pushed commit waits, and the next read gives the proof. A failed read and a wrong proof count a retry, and the question comes.
- [ ] Test: a SIMPLE run on the feature branch where the flow started (Task 1 case) passes the proof with the source base. Another `--base` is refused in each other case.
- [ ] Tests: a retargeted request; a changed head; a head without one story merge; `design publish` by hand with each of these does not close the flow; a failed read waits.
- [ ] Tests: SIMPLE `push` and `off`, an epic with no tool, a run on the base branch.
- [ ] run the test files of the changed modules - must pass before task 5

### Task 5: The three acceptance flows end with one request

**Files:**
- Modify: `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_flow_resume.py`, `tests/test_autopilot_mirror.py`

Test rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [ ] Test: an epic with a stop and a resume ends with exactly one open request that holds all stories.
- [ ] Test: a new flow takes over an old integration branch, merges the rest and ends with exactly one open request that holds all stories. The old flow is refused.
- [ ] Test: a repeated `design publish` and a repeated conductor pass use the same request. The create count is 1.
- [ ] run the test files of the changed modules - must pass before task 6

### Task 6: Verify acceptance criteria and update documents

Test rule: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree.

- [ ] Update `driver.md`: the final request, the guarded create, the stop with a running create, the takeover, the proof.
- [ ] Update `AGENTS.md`: the guarded create, the owner check under `git_lock`, the proof before `done`.
- [ ] Raise the plugin version in both manifests, each `SKILL.md` and the table of `README.md`. Use the next free number at the merge.
- [ ] run `python3 scripts/validate_plugins.py`
- [ ] run the unit run once: `python3 scripts/run_tests.py`
- [ ] check each "Done when" point of Story 2 against a passing test

## Post-Completion
- CI runs the full suite on the pull request, with the integration files.
- The owner checks one real epic with a stop and a resume, with a real `gh`.

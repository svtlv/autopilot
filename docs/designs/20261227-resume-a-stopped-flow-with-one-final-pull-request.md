# Resume a stopped flow with one final pull request

| | |
|---|---|
| Status | Not started. |
| Date | 2026-12-27 |
| Scope | The CLI driver (`cli/autopilot_driver/`, with `VERSION` 1.3.0): the stop, pause and resume of a flow, the final pull request, the clean-up of merged work and its report, the conductor, the rebuild and the publish. Also the plugin documents and version, `AGENTS.md`, `docs/releases/`, `docs/backlog/` and the tests. The CLI range in `plugin/scripts/cli-versions.json` does not change. |
| How it was made | The task is the backlog item `20261227-autopilot-resume-a-stopped-flow.md` with its acceptance criteria, and nine related backlog items. `ralphex --design` read the backlog items, the driver code and the driver documents. The owner answered two design questions, on the clean-up and on the release of the plugin documents. A decision model reviewed the first draft. The owner reviewed the second draft. The Decision log shows who decided each point. |
| Next step | Each story in [Implementation stories](#6-implementation-stories) becomes its own plan in `docs/plans/`. The plan of a story settles its open questions. This file is in `docs/designs/` because the runner treats every file in `docs/plans/` as a plan. |

<!-- autopilot:steps -->
| Story | Title | Depends on | State | Plan | Branch | PR |
|---|---|---|---|---|---|---|
| 1 | Resume and pause a flow | none | done | `docs/plans/20261227-resume-and-pause-a-flow.md` | `feature/resume-a-stopped-flow-with-one-final-pull-request-1-resume-and-pause-a-flow` | [#44](https://github.com/svtlv/autopilot/pull/44) |
| 2 | One final pull request per flow | 1 | done | `docs/plans/20261228-one-final-pull-request-per-flow.md` | `feature/resume-a-stopped-flow-with-one-final-pull-request-2-one-final-pull-request-per-flow` | [#46](https://github.com/svtlv/autopilot/pull/46) |
| 3 | Clean up merged work at the end of a flow | 2 | done | `docs/plans/20261228-clean-up-merged-work-at-the-end-of-a-flow.md` | `feature/resume-a-stopped-flow-with-one-final-pull-request-3-clean-up-merged-work-at-the-end-of-a-flo` | [#48](https://github.com/svtlv/autopilot/pull/48) |
| 4 | Rebuilt flow, rejected design and stopped report | 1 | done | `docs/plans/20261228-rebuilt-flow-rejected-design-and-stopped-report.md` | `feature/resume-a-stopped-flow-with-one-final-pull-request-4-rebuilt-flow-rejected-design-and-stopped` | [#45](https://github.com/svtlv/autopilot/pull/45) |
| 5 | Publish fixes | 2 | done | `docs/plans/20261228-publish-fixes.md` | `bugfix/resume-a-stopped-flow-with-one-final-pull-request-5-publish-fixes` | [#47](https://github.com/svtlv/autopilot/pull/47) |
| 6 | Merge check and git log readers | none | done | `docs/plans/20261227-merge-check-and-git-log-readers.md` | `feature/resume-a-stopped-flow-with-one-final-pull-request-6-merge-check-and-git-log-readers` | [#43](https://github.com/svtlv/autopilot/pull/43) |
| 7 | Documents, version and release notes | 1, 3, 4, 5, 6 | done | `docs/plans/20261229-documents-version-and-release-notes.md` | `feature/resume-a-stopped-flow-with-one-final-pull-request-7-documents-version-and-release-notes` | [#49](https://github.com/svtlv/autopilot/pull/49) |
<!-- /autopilot:steps -->

## 1. Goal

A stopped flow can never start again today. The owner must then start a second epic and a second integration branch to finish the work, and can get a chain of pull requests. After this epic, the owner continues a stopped or paused flow with one command. Each successful flow that publishes a pull request ends with exactly one final pull request. The end of a flow leaves no merged worktree or branch of a story or of side work, and the merge of the final request removes the rest.

### Non-goals

- No merge of the final pull request by the driver. Only the owner merges it.
- No new flow kind.
- No change of a branch rule or a repository setting.
- No removal of work that is not merged, and no clean-up of a paused or stopped flow.
- No new CLI minimum in the plugin. With an older CLI, the chat shows the upgrade step.
- No tag and no release. The owner does them.

## 2. Today

**Stop.** A stop is final. `flows.launch_problem` refuses each new runner of a flow in `STOP_STATES`. `conductrec.FINAL` holds `stopped`, so no restart continues the conductor record. `flowreopen` never opens a stopped flow. `flowcmd.stop_flow` cancels the open questions. The files stay on disk: the epic, the plans, the branches, the commits and the worktrees. Only the flow cannot use them. A pause has no command of its own.

**Final request.** `prhost.find` takes the request that `requests` of `flow.json` records for the branch. When that one is not open, an open request of the same branch takes its place. With no record and no open request, it takes the newest closed or merged one that opened after the start of the flow. So a lost record on the same branch does not give a second request. The gap is a new integration branch or a new flow: nothing links it to the old branch and its request.

**Clean-up.** The clean-up is partial, and the end of a flow runs none:

- `cleanup.clean_story` removes the worktree and branches of a story after `design merge`. When a check blocks it, only a second merge command tries again.
- `cleanup.clean_run` removes the run of a SIMPLE flow on `flow cleanup` only. It refuses a complex flow. Nothing removes the epic worktree or the epic branch.
- `side clean` and `flow cleanup` remove a side worktree only on a command.
- Nothing sees a merge that the owner makes later on the host. The watchdog ends when it has no work, and a `done` flow is quiet.
- The report does not say which worktrees the driver made, removed or kept.

**Limits.** Each limit is a key of `[limits]`, with its tables in `retrykeys.py`.

## 3. Target architecture

`flow pause` and `flow stop` both keep all files of the flow. Only the owner continues it, with `flow resume`. A flow has one integration branch and, with the publish choice `pr`, one final request, also after a resume or a takeover by a new flow. The clean-up of merged work is a part of the end of a flow.

```
  flow pause ──► paused ──┐
                          ├──► flow resume (owner only) ──► active ──► conductor
  flow stop ───► stopped ─┘                                                │
                                                                           ▼
          stories and side work ──► epic/<slug> ──► end of the flow
                                                          │
                              clean-up of all merged work ──► saved records ──► final report
                                                          │
                              one final request, the epic branch, the epic worktree
                                                          │ the owner merges it
                                                          ▼
                    background check (slow for 14 days, then daily) or `flow cleanup`
                                                          ▼
                              clean-up of all that is left of the flow
```
**Note:** a paused or stopped flow keeps its files. A flow that ends keeps the final request with its branch and worktree, and the work that a real blocker holds. An incomplete flow also keeps the work that a requeue needs. The report says what went and what stayed. In a SIMPLE flow, the run branch and its worktree take the place of the epic ones. A SIMPLE flow with the publish choice `push` or `off` has no request.

## 4. Components

| Component | Change | Owns |
|---|---|---|
| `flows`, `flowcmd`, `side`, `askdeadline` | New states `pausing` and `paused`, the commands `flow pause` and `flow resume`, and the work that a pause keeps | The state of `flow.json` |
| `flowreopen`, `conductrec`, `endpass`, `decidelost` | Only `flow resume` opens a paused or stopped flow. It restores the continuation point and supersedes old answers | The rules to open a flow |
| `conductor`, `conductstory`, `conductstart`, `control` | A resume continues each story at its stage and each eligible session one time, and keeps uncommitted work | The story stages |
| `finalpr`, `prhost`, `publish`, `steps`, `conductepic`, `epicdirty`, `epicready`, `flowdone`, `rebuild` | One final request for each flow, all paths that create it, the exclusive takeover and the check on the host | The record of the final request |
| `cleanup`, `flowend`, `sideplace`, `place`, `runcmd` | Creation records. Each end of a flow removes the merged work that the flow made. The merge of the final request removes the rest | The clean-up of merged work and its records |
| `watchdog` | A check of the final request of a `done` flow, from a saved record. It never resumes a flow | The merge check |
| `rebuild`, `endpass` | A rebuilt flow gets a conductor, also with a plan that has ticked tasks. A rejected design stops the flow also with a lost conductor | Their own paths |
| `reportfacts`, `termreport` | A clean-up part: what was made, merged, removed or kept. One final request for the owner. A stopped flow lists only actions that the owner can do | The report facts |
| `conductepic`, `publish`, `epicmerge`, the `git log` readers | The fixes of the related backlog items | Their own paths |
| Plugin documents | Resume, pause, one final request, clean-up and its report, rebuild, the CLI version checks | The chat instructions |
| `AGENTS.md` | New rules for the resume of a stopped flow, the question after a paused run, the clean-up at the end and the check after the end | The repository rules |

## 5. Security

No change of credentials. The driver reads the host with the `gh` or `glab` of the user, as today. The background check reads the request and writes nothing on the host. A new request text holds no local path (`finalpr.private`). The watchdog, a wake-up, a requeue and a timer never start a paused or stopped flow.

The clean-up now runs with no command of the owner, and it deletes worktrees, local branches and remote branches. So it keeps all current safety checks. It removes only what a creation record shows that the flow made, and only after a proof of the merge for the exact local and remote tips. Uncertain ownership keeps the resource. Before each removal it reads all flow and side-task records. It never touches the main checkout, another flow or a `--dir` folder. It never discards uncommitted or untracked files. The report shows ids and fixed text for side work, never a brief or a result text.

## 6. Implementation stories

Each story ships alone and turns its own behaviour on. Story 7 comes last, because it documents the finished commands. In each story, a pull request that changes `plugin/` raises the plugin version in both manifests, each `SKILL.md` and the table of `README.md`; it takes the next free number when it merges. A plugin instruction that needs CLI 1.3.0 gets its version check in the same pull request. The CLI range does not change.

```
1 resume ──┬──▶ 2 one request ──┬──▶ 3 clean-up ────────┐
           │                    └──▶ 5 publish fixes ───┤
           ├──▶ 4 rebuild, report ──────────────────────┤
           └────────────────────────────────────────────┼──▶ 7 documents
6 merge, git log ───────────────────────────────────────┘
```
**Note:** Stories 1 and 6 start at once. Story 2 needs 1, and Stories 3 and 5 need 2. Story 4 needs 1. Story 7 needs 1, 3, 4, 5 and 6.

### Story 1 — Resume and pause a flow
**Depends on:** none

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- Add `flow pause` and `flow resume`. Resume continues a paused or stopped flow with the same ID, epic, branches, worktrees, plans, sessions and decision log. No second epic or integration branch.
- Continuation point: before a stop or a pause writes the step `stop`, the conductor record saves the stage and step of the flow and of each story. Resume restores them.
- Superseded answers: resume records in `flow.json` the ids of the questions that are cancelled, or that hold a stop answer or a rejection, at that time. Each reader of these answers skips them: `endpass.stop_answer`, `decidelost.stop_answer` and the conductor. So a conductor that is lost after a resume does not stop the flow again. A new stop answer after the resume stops it.
- Obsolete question ids: `find_review`, `review_qid`, each saved `ask` and `draft_rejected` drop a superseded id. When the answer is still needed, the driver asks a new question with a new id. The old questions, their answers and the decision log stay unchanged.
- Sessions: `flow resume` continues each eligible session one time, also in a SIMPLE flow. The owner runs no `AP resume`. A session is eligible when the pause or `flow stop` ended it, it is the newest of its resume chain and its story is not done. A session that the owner stopped with `AP stop` is not eligible. A decision model session is not resumed: the conductor handles it (`decidelaunch.is_decide`). Each resume keeps the checks of `control.check_work`. A refusal stays: the driver reports it and changes no file of the run folder. The resume journal keeps "one time" after a kill.
- An unfinished run continues at its first open task in its worktree. Finished tasks continue with their review, publish or merge. A done story does not run again. A queued story starts when its dependencies are done.
- Never discard or overwrite uncommitted changes. Report them.
- Make a removed worktree again from its branch, before its session resumes. When the branch is gone, name the story and ask one question.
- The watchdog, a wake-up, a requeue and a timer leave the flow stopped or paused. `pausing` and `paused` start no runner, and the time of an open question does not run in them.
- A pause keeps the open questions, the pending change requests, a batch of changes in progress and the side tasks. Each runner finishes its current task. The flow stays `pausing` while a runner, a batch model or a Git command works. No new runner, story or side task starts. A running side task can end, and `side done` records it. After the resume, the batch goes on at its phase and each question gets a new time.
- A stop keeps the files and acts as today: it cancels the open questions, refuses the change requests of a SIMPLE flow and marks the side tasks `stopped`. Resume reports each refused request and each stopped side task, and starts none of them again.
- The question after a paused run offers `Keep the flow paused`. Only the owner can take it, and it pauses the whole flow with all runners. This question has no recommended option and no timer: it waits for the owner (`askdeadline.held`). So a timer never blocks that story and never pauses or stops the flow. Only that story waits, and the other stories go on. The text of `Stop the flow` says that the flow can be continued later.
- A changed setting, such as another reviewer, applies to the runs that start after the resume.
- Update the stop rules and the rule of questions with no end in `AGENTS.md`.
- Tests: a stop during a task, during a review and with an open merge, uncommitted changes, a removed worktree, queued stories. A stop answer, a resume and then a lost conductor: the flow stays active. A resume after a rejected design review asks a new question. A SIMPLE flow and an epic with two runs: each run continues one time, also after a kill in the resume. Ticked work with no commit is refused and reported. A pause during a plan change and during side work. A paused run beside an active story, after the time of the question.
- No backlog item is removed here. Story 7 removes the P1 item.
- **Done when:** `flow resume` continues a stopped or paused flow with its own branches, worktrees and sessions, nothing else starts it, and no old answer stops it again.

### Story 2 — One final pull request per flow
**Depends on:** 1

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- Record the final request of each flow and use it again after a stop, a resume, a restart of the conductor or a new chat.
- The rule of one request is for the publish choice `pr`, which each epic has. A SIMPLE flow with `push` ends with the pushed branch, and one with `off` ends with the local branch. Neither has a request, and the report names the branch. With no remote, no `gh` or `glab`, or a host with no support, the driver opens no request. The report gives the reason and the step of the owner. An epic is then not `complete`, and a SIMPLE flow ends as today. A run in the main checkout publishes its run branch in the same way. A run on the base branch itself has no request.
- This story owns each path that creates the final request: `steps.publish_epic` (also `design publish` by hand), `epicdirty.pushed_request` and the publish of a SIMPLE run (also by hand). Each one reads the recorded request first. A closed recorded request blocks a new one, also by hand: the driver names it, and the owner opens it again.
- A create that still runs after a kill is waited for. A retry on any path reports its request and runs no second create.
- The final request goes into the base branch that the owner chose at the start. It holds every story, also those from before a stop.
- A new flow that continues the work, for example after a lost state, takes over the integration branch and the base. No chain of integration branches.
- The takeover is one exclusive transfer under the epic lock. It writes the id of the new flow as `taken_over` into the record of the old flow, where one exists. Then it moves the owner marks of the epic and story branches. A flow with this mark, or whose branches have another owner, refuses resume, publish, merge and clean-up. Each of these checks the owner under the Git lock. A paused or stopped flow still owns its branches: a takeover from it needs an explicit option of `flow rebuild` that the owner asks for. Without it, the driver names `flow resume`.
- Before the new flow publishes, it recovers the original base and the request. The source is the old record or its mirror. Else it is the host: the requests of the branch in each state, also closed and merged ones from before the new flow, whose head is a commit of this epic branch after its first own commit. An unrelated branch with the same name has no such commit. `flow.json` records the result. When the host cannot be read, or the base is not certain, nothing is published. The owner then names the base with `--base`; the current branch is no default.
- The request of a story goes only into the integration branch of its flow. The driver merges it, and the owner has no work with it.
- The flow is not `done` while finished work is outside the final request, or while the request has another base. Before the driver declares success, it reads the request from the host. The target must be the recorded base. The head must be the checked commit and must hold the merge of every finished story. `epicready` checks the base too, and the driver saves this proof; `flowdone.epic_published` needs it. A retargeted or changed request is a problem for the owner, and a failed read waits. `design publish` by hand closes a flow only with the same proof.
- The final report names one pull request for the owner. When the clean-up keeps nothing, its merge is the only step of the owner.
- Tests: an epic with a stop and a resume, a flow that takes over an old integration branch, a repeated publish. A takeover with an older closed request, with an older merged one and with an unrelated branch of the same name. The old flow after a transfer is refused. A retargeted request and a changed head. SIMPLE flows with `push` and `off`. A retry while the first host process of a create still runs, and after it ends.
- Remove `20261206-autopilot-design-publish-orphan-create` and its line in `docs/backlog/README.md` in the commit that fixes it. Story 7 removes the P1 item.
- **Done when:** each of the first three tests ends with exactly one open final request that holds all stories, the other tests pass and the orphan item is removed.

### Story 3 — Clean up merged work at the end of a flow
**Depends on:** 2

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- This pull request changes `plugin/`, so it raises the plugin version (both manifests, each `SKILL.md`, the table of `README.md`). A new instruction for `flow cleanup` of an epic has the CLI version check.
- Run the clean-up before the final request opens and at each end of a flow. No merged worktree and no merged local or remote branch of a story or side work that the flow made stays.
- Only the final request stays, with its branch and worktree. After the owner merges it, remove them and all that is left.
- Creation record: before the driver makes a worktree or a branch (epic, story, run, side, or one made again), it records the intent, and then the fact. A reuse is recorded as a reuse (`place.worktree_plan`, `runcmd.record_run`). The clean-up deletes only what has this record and the owner mark of the flow. A reused or unmarked resource, or one of a flow of an older version, has uncertain ownership: it stays, and the report names it.
- Before each removal, read all flow records and side-task records, in each state, and the live sessions. Keep a folder that another record uses, also through `--dir`. The `--dir` and `--repo` checks also protect the worktrees of stopped, paused and `done` flows that have a clean-up left.
- Check the local tip and the remote tip before the first removal. Each needs a merge proof, else the worktree and both branches stay. Delete the local branch with `git update-ref -d` and the checked tip, and the remote branch with a lease. Do not use `git branch -d`.
- A merge proof is for the exact tip: the tip is in the target as fetched from the host, or it is the head of the merged request, or each other commit has its patch ID in the target. A squash merge counts by the head of the merged request. The HEAD of a checkout and a stale local base are no proof.
- The target of a side task in the repository of the flow is the epic branch or the run branch, and after the final merge also the base. The target in another repository is the base branch that the task recorded at its start. A remote copy of the same side branch is no proof (`sideplace.unique_commits`). Check a cherry-pick against the target before a local or remote branch goes.
- First resolve what blocks: wait for or end an own finished session, find a cherry-pick by its patch ID, remove an empty folder. Try again after a live session ends.
- Keep a worktree only for uncommitted or untracked files, a live session, a use by another record, uncertain ownership or a commit that is not merged. Never discard work. A blocked clean-up does not stop the final request.
- An `incomplete` flow removes only merged stories and side work. It keeps the worktree and branch of each story that is not done, and the epic branch and worktree, for a requeue. After the merge of its request no requeue is possible: then the epic branch and worktree go, and the work that is not merged stays. A request that the owner closed without a merge removes nothing.
- Never touch the main checkout, another flow or a `--dir` folder. A paused or stopped flow starts no clean-up.
- Find a later merge with no chat from a saved record in `flow.json`: the request, its base and the time of the next read. The check reads at a slow interval for `final_check_wait` (14 days), then once a day, until the clean-up is complete. The record is work for the watchdog, so a restarted watchdog reads it again. `flow cleanup` does the same by hand, also for an epic.
- A requeue, a resume or a new run removes the pending clean-up in the same write that opens the flow. Right before each removal, under the Git lock, check the flow state, the ownership and the merge proof again.
- Before a removal, record why the worktree was made and that it was merged; then record the removal, or why it stays. Add this to `reportfacts`, `termreport`, `report.md` and `driver.md`. Side work: ids and fixed text.
- Tests: the end of an epic with merged stories and side work leaves only the epic worktree and branch; a blocked worktree stays and the report names its reason; the report lists the removed ones; a merge commit, a squash merge, a merge with no chat, a cherry-picked side branch, a worktree with changes, a stopped flow. A squash merge with a stale local base. A local commit that is not on the remote. A reused worktree. Another flow that uses the folder with `--dir` while the merge check waits. A side branch with a remote copy that the target does not have. An `incomplete` flow and a closed request. A merge after day 14 with a restart of the watchdog. A requeue between the merge check and the removal.
- Update the `AGENTS.md` rule of no check after the end of a flow.
- No backlog item goes here. Story 7 removes the P1 item.
- **Done when:** the end of a successful flow leaves only the final request with its branch and worktree, and its merge removes them, except what the report names with a reason; an `incomplete` flow keeps what a requeue needs.

### Story 4 — Rebuilt flow, rejected design and stopped report
**Depends on:** 1

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- This pull request changes `plugin/`, so it raises the plugin version (both manifests, each `SKILL.md`, the table of `README.md`). `recovery.md` gives the rebuild with no manual step only for CLI 1.3.0, and keeps the manual steps for an older one.
- `flow rebuild` writes a conductor record that matches the story states and starts the conductor. It continues each story at its stage, with no second design session and no second plan. `flow recover` gives no worker item for a rebuilt flow. `recovery.md` describes it with no step that the chat runs by hand. A test rebuilds a flow with no mirror and checks the record and the start.
- A `running` story can have a plan with ticked tasks and no session record. A missing worktree is made again from the branch first. With open tasks, the record gets the stage `run` and the plan path, and a new run skips the ticked tasks. With a completed plan, also one in `docs/plans/completed/`, a review-only run starts, so the publish and the merge have a finished run. Ticked work with no commit keeps the refusal of `control.check_work`. With no usable plan path, the driver asks one question and makes no second plan.
- After a rejected design review, the end pass of a lost conductor stops the flow. A timer answer and an approved design do not stop it.
- The report of a stopped flow asks only for actions that the owner can do, and can name `flow resume`. The report of an `incomplete` flow keeps its requeue command.
- Tests also go past the start of the conductor: a plan with open tasks, a completed plan and a missing worktree each reach the merge of the story.
- Remove each item and its line in `docs/backlog/README.md` in the commit that fixes it: `20261211-autopilot-rebuild-has-no-conductor`, `20261225-autopilot-design-rejection-after-a-lost-conductor`, `20261225-autopilot-stopped-flow-actions-need-a-live-flow`.
- **Done when:** the three items are removed, and each of their criteria has a passing test or its document text.

### Story 5 — Publish fixes
**Depends on:** 2

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- This pull request changes `plugin/`, so it raises the plugin version (both manifests, each `SKILL.md`, the table of `README.md`).
- After a kill between the write and the commit of a publish, the conductor finishes it with no action of the user. A file that the user changed still holds the publish.
- The gate reads the recorded final request before the base synchronization and before each publish (`conductepic.gate`, `epicdirty.pushed_request`). A merged request ends the flow with no new request only when it went into the original base, and its head holds each done story, the backlog changes and the design move. When one is missing, the driver merges no base, opens no request and asks the owner one question that names what is missing.
- A story request that is merged during a fix does not wait for the end of `ci_wait`.
- A manual `design merge` stops when the remote story branch has commits after `published_sha`, and names `AP publish`. `driver.md` gets this rule, because `worker.md` does not exist now.
- Tests also cover a merged request that lacks one required change.
- Remove each item and its line in `docs/backlog/README.md` in the commit that fixes it: `20261224-autopilot-stopped-publish-leaves-files-that-hold-the-gate`, `20261224-autopilot-request-merged-while-a-publish-is-open`, `20261209-autopilot-design-merge-after-publish-commits`.
- **Done when:** the three items are removed, and each of them has a passing test.

### Story 6 — Merge check and git log readers
**Depends on:** none

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- `publish` saves in the story record the readiness of the exact published commit: the commit and its draft reasons. The source is the checks of the driver, not the draft state of the request: a host with no drafts opens a ready request.
- `design merge` takes a stopped story only when this record is for `published_sha` and has no draft reason. With a reason, the error gives the exact steps (`resume`, then `publish`). A record of an older version has no such evidence: the error requires a new `publish`.
- Tests: a stopped story with a ready request, with a draft, with a ready request of a host with no drafts, and with an older record.
- Each `git log` call whose output the driver parses passes `--no-show-signature`. A test with `log.showSignature=true` and a signed commit covers a reader that compares lines.
- Remove each item and its line in `docs/backlog/README.md` in the commit that fixes it: `20261206-autopilot-design-merge-stopped-story`, `20261224-autopilot-git-log-readers-and-show-signature`.
- **Done when:** the two items are removed, and their tests pass.

### Story 7 — Documents, version and release notes
**Depends on:** 1, 3, 4, 5, 6

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- `control.md`, `orchestrator.md`, `driver.md` and `report.md` describe the resume, the pause, the one final request and the clean-up.
- `report.md` gives the short clean-up part of the final report: for each story and side task, why the worktree or branch was made, that it was merged and removed, or the reason it stays and the action of the owner.
- A "continue" request in a chat uses `flow resume`. A new flow starts only when the owner asks.
- Check `recovery.md` (Story 4) and the manual merge rule in `driver.md` (Story 5).
- The final report gives no clean-up command that the driver refuses.
- Each instruction that needs CLI 1.3.0 checks the version with `AP --version` first: resume, pause, the takeover option, the rebuild with no manual step and `flow cleanup` of an epic. With an older accepted CLI, the chat shows the upgrade step. It keeps the manual rebuild steps and gives no epic clean-up command.
- A test runs the plugin with an older accepted CLI (1.1.0 and 1.2.0): the finder accepts it, and each instruction that needs 1.3.0 has its version check.
- Each new command in a plugin document gets its `CONTRACT` entry in the same change.
- Set `cli/autopilot_driver/data/VERSION` to 1.3.0 and write `docs/releases/v1.3.0.md`. The tag and the release stay with the owner.
- Raise the plugin version in both manifests, each `SKILL.md` and the table of `README.md`, as each earlier story that changed `plugin/` did.
- Remove `20261227-autopilot-resume-a-stopped-flow` and its line in `docs/backlog/README.md` in the commit that completes its last criterion.
- **Done when:** the plugin validation and the contract tests pass, and the P1 item is removed.

## 7. Open questions, settled per story

The plan of each story settles the questions of its rows and records the answer. The defaults are proposals, not decisions.

| # | Story | Question | Proposed default |
|---|---|---|---|
| 1 | 1 | How does a paused flow differ from a stopped one? | Both keep all files, and only the owner resumes either one with `flow resume`. `flow pause` lets each runner finish its current task, keeps the questions, change requests and side tasks, and the views say `paused`. A stop acts as today |
| 2 | 2 | How does a new flow that takes over an integration branch find its request? | From the old record, else from the host requests whose head is a commit of this epic branch. The takeover records it in `flow.json`. A closed request blocks a new one |
| 3 | 3 | How long does the background check of a final request run, and how often does it read the host? | 14 days with a slow interval, then once a day until the clean-up is complete. Key `final_check_wait` in `[limits]` |
| 4 | 3 | Does the driver delete a remote branch of a squash merge that the host kept? | Yes, after the merge proof of its exact tip, with the lease check of `cleanup.remove_work` |
| 5 | 3 | When is side work merged? | Each commit of its branch, or one with the same patch ID, is in the target of its repository: the epic branch, the run branch or the base; in another repository, the base recorded at the start |
| 6 | 3 | When does the driver end a finished session that still holds a merged worktree? | It waits first. It ends the session only when its result is saved and `agent_exit_wait` passed |
| 7 | 3 | What does the report give as the reason of a side worktree? | Fixed text with the id and the kind of the task, never the brief |
| 8 | 5 | How does the conductor know the files of a stopped publish from the files of the user? | The publish records its files and their content before it writes |

## 8. Decision log

| Decision | Alternatives considered | Why | Decided by |
|---|---|---|---|
| `flow resume` continues a stopped flow and a paused flow, only on a request of the owner | A stop that stays final. A resume by the watchdog | The acceptance criteria of the P1 item | user |
| A paused flow is a state of its own | A flag on a stopped flow | The views and the question answers can tell a pause from a stop | agent |
| The clean-up is a part of the end of the flow. No merged worktree or branch of a story or of side work stays. The driver resolves what blocks first. Only the final epic request stays, with its branch and worktree, when nothing else blocks. The final report says what was made, merged and removed | An optional clean-up step. All worktrees of a flow with an open request stay until the merge. All clean-up only after the final merge | The owner: clean up at the end of the flow, leave no merged worktree, and write the other facts in the final report. This limits "keep all worktrees" of the P1 item to work that is not merged | user |
| A clean-up that fails or is blocked does not stop the final request from opening. The report names what stays | No final request until the clean-up is complete | The reading of the chat of the owner's words. A blocked worktree holds no work of the request. Open for the design review | agent |
| One final pull request holds the CLI and the plugin, with no new CLI minimum | A CLI minimum of 1.3.0 in the same change. A plugin change after the CLI release | The answer of the owner | user |
| The driver finds a later merge by a background check: at a slow interval for 14 days, then once a day until the clean-up is complete | A check that ends after 14 days. No background check: a look at the next session or `flow cleanup` | The owner did not object to the check, but did not choose the limit. A check that ends does not see a late merge | agent (from the design review) |
| A pause keeps the open questions, change requests and side tasks. A stop acts as today | A pause that acts as a stop | A pause must lose no work | agent (from the design review) |
| The question after a paused run waits for the owner, with no timer | A timer that blocks the story. A timer that pauses the flow | A timer must leave this choice to the owner | agent (from the design review) |
| A takeover moves the branches to one flow only | Both flows keep a claim on the branches | Two flows must not control the same branches | agent (from the design review) |
| The rule of one final request is for the publish choice `pr` | A request also for `push` and `off` | The choice of the owner for a SIMPLE flow stays | agent (from the design review) |
| The clean-up deletes only what has a creation record and a merge proof of its exact tip | Delete each branch that has no owner mark of another flow | A resource with uncertain ownership can hold work of the user | agent (from the design review) |

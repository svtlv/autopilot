# Retry and continue until the final pull request is ready

| | |
|---|---|
| Status | Not started. |
| Date | 2026-12-23 |
| Scope | The CLI driver (`cli/autopilot_driver/`): one retry rule with its limits in the config, the decision records, the CI wait, the fix cycle, the publish, the requeue, the end of a flow and the report. Also the plugin references, `AGENTS.md`, the tests, `docs/backlog/` and the version files. |
| How it was made | The task is the backlog item `20261211-autopilot-requeue-after-the-conductor-ended.md` (removed when the epic did its work) with three owner requirements. `ralphex --design` read the item, the related items, the conductor code and the driver documents, and an external review corrected the first version. In the design review, the owner asked for three changes: one common retry rule in place of a rule for each problem, a recommended option that is taken with no reply and is no failure, and no guard of the final pull request. The chat wrote these changes into this file. The Decision log shows who decided each point. |
| Next step | Each story in [Implementation stories](#6-implementation-stories) becomes its own plan in `docs/plans/`. The plan of a story settles its open questions. This file is in `docs/designs/` because the runner treats every file in `docs/plans/` as a plan. |

<!-- autopilot:steps -->
| Story | Title | Depends on | State | Plan | Branch | PR |
|---|---|---|---|---|---|---|
| 1 | Build one retry rule with its limits in the config | none | done | `docs/plans/20261223-build-one-retry-rule-with-its-limits-in-the-config.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-1-build-one-retry-rule-with-its-limits-in` | [#29](https://github.com/svtlv/autopilot/pull/29) |
| 2 | Keep the conductor alive when a decision record cannot be read | 1 | done | `docs/plans/20261223-keep-the-conductor-alive-when-a-decision-record-cannot-be-read.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-2-keep-the-conductor-alive-when-a-decision` | [#33](https://github.com/svtlv/autopilot/pull/33) |
| 3 | Give the CI wait an end and retry a job with no runner | 1 | done | `docs/plans/20261223-give-the-ci-wait-an-end-and-retry-a-job-with-no-runner.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-3-give-the-ci-wait-an-end-and-retry-a-job` | [#30](https://github.com/svtlv/autopilot/pull/30) |
| 4 | Resume a conflict and apply an accepted retry | 1 | done | `docs/plans/20261223-resume-a-conflict-and-apply-an-accepted-retry.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-4-resume-a-conflict-and-apply-an-accepted` | [#31](https://github.com/svtlv/autopilot/pull/31) |
| 5 | Retry the publish and wait for a clean worktree | 1 | done | `docs/plans/20261224-retry-the-publish-and-wait-for-a-clean-worktree.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-5-retry-the-publish-and-wait-for-a-clean-w` | [#35](https://github.com/svtlv/autopilot/pull/35) |
| 6 | Start the conductor again for a story that is queued again | 2, 4 | done | `docs/plans/20261224-start-the-conductor-again-for-a-story-that-is-queued-again.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-6-start-the-conductor-again-for-a-story-th` | [#34](https://github.com/svtlv/autopilot/pull/34) |
| 7 | Give each long wait of a session an end | 1 | done | `docs/plans/20261224-give-each-long-wait-of-a-session-an-end.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-7-give-each-long-wait-of-a-session-an-end` | [#36](https://github.com/svtlv/autopilot/pull/36) |
| 8 | End each flow with its final pull request, as a draft while a problem is open | 3, 4, 5, 6, 7 | done | `docs/plans/20261224-end-each-flow-with-its-final-pull-request.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-8-end-each-flow-with-its-final-pull-reques` | [#37](https://github.com/svtlv/autopilot/pull/37) |
| 9 | Report each problem and prove the recovery with whole flows | 8 | done | `docs/plans/20261225-report-each-problem-and-prove-the-recovery-with-whole-flows.md` | `feature/retry-and-continue-until-the-final-pull-request-is-ready-9-report-each-problem-and-prove-the-recove` | [#38](https://github.com/svtlv/autopilot/pull/38) |
<!-- /autopilot:steps -->

## 1. Goal

A flow must always go on to its end. Today one missing CI runner, one server error or one unanswered question can block a flow for ever.

After this epic, each step follows one rule: try, try again inside the limits of the config, then record the problem and continue. The flow ends with an open final pull request. While a problem is open, this request is a draft. The request and the report list each problem and each action that the owner must do.

### Non-goals

- No merge of the final pull request. Only the owner merges it.
- No bypass of a required check or of a branch rule. A skipped check is never shown as passed.
- No guard of the final pull request. After the end of the flow, the driver does not watch the request and does not turn it back into a draft. What a person does with the draft is the decision of that person.
- No change of a branch rule or of a repository setting. No hold branch, no commit status of the driver and no merge date.
- No change of the explicit stop. The stop answer and `flow stop` of the owner still stop the flow.
- No CI wait for a SIMPLE flow. It ends at its publish, as today. The report says that the driver did not read its checks.
- No new check in the manual `design merge`, and no conductor for a rebuilt flow. Both have their own backlog items.

## 2. Today

The conductor (`AP flow conduct`) runs each step of a flow. Its limits are constants in the code. Some waits have no limit.

| Limit | Value today | Where |
|---|---|---|
| Decision starts of one event | 2 | `decidejob.MAX_STARTS` |
| Decision starts of one story | 30 | `decidejob.MAX_STORY_STARTS` |
| Time of one decision start | 20 minutes | `decidejob.START_TIMEOUT_S` |
| Fix attempts of one cycle | 2 | `conductfix.ATTEMPTS` |
| CI lookup errors in a row | 10 | `ciwait.MAX_ERRORS` |
| Wait for the first check to start | 5 minutes | `ciwait.NO_CHECKS_S` |
| Wait for the checks of a fix | 1 hour | `decidejob.CHECK_WAIT_S` |
| Time that a job can wait for a runner | No limit | `ciwait` reads it as `pending` |
| Whole CI wait of one commit | No limit | `ciwait.advance` |
| Runner retries | None | A missing runner counts as a failed check, or stays `pending` |
| Publish retries | None | `publish.create_pr` |
| Retries for a worktree with uncommitted changes | None | `conductepic` asks a question |
| Watchdog starts with no progress | 3 | `conductrec.MAX_RESTARTS`, `watchdog.MAX_RESTARTS` |
| Restarts of one plan, run or design session | 2, 5 and 2 | `plancmd.py`, `runcmd.py`, `designsession.py`, `conductor.MAX_RESTARTS` |
| Wait for a usage limit | 6 hours for a known reset, no limit for an unknown one | `supervisor/limits.py` |
| Time that an agent process can hang | No limit | The supervisor writes one `stalled` event |
| Wait for a lost network | 24 hours for a run, no limit for a publish or a merge | `supervisor/network.py`, `conductpush.offline` |
| Wait for an expired login | No limit | `supervisor/login.py` |

These facts come from real flows:

- Four conflict jobs all reached the 20-minute limit. One of them made a local merge commit and did not publish it.
- A macOS job got no runner, and this used the last fix attempt. The driver then did not apply the answer `Run the macOS check again`. A timer blocked the story and the three stories after it.
- One GitHub server error stopped a pull request creation. The requeue started a new plan and a new run.
- `conductprompt.catch_up` and `decide.advance` read old decision records. One failed read ended the whole conductor.
- A story that was queued again after the conductor record became `done` got no conductor (`conductrec.FINAL`).

These rules hold a flow open with no end today:

- `conductasks.NO_TIMER` lists four epic questions with no timer: `epic-publish`, `ci-failed`, `merge-conflict` and `epic-user`.
- The driver questions of a SIMPLE flow and of the design stage have no timer.
- With a `failed` or `blocked` story, `conductepic.epic` opens no final pull request, and the flow stays `active`.
- When the watchdog gives up a conductor (`conductwatch.give_up`), the flow stays `active` with no owner.

Two paths can merge a story with no proof of its checks today:

- The `merge-conflict` decision model runs `AP design merge` itself. The checks of its new commit are not read.
- `conductci.no_wait` lets the merge go on when the host tool is missing or the request URL cannot be read.

`steps.publish_epic` (the manual `design publish`) can open a draft already while a story is not done, and it marks the draft ready when each story is done. The conductor does not use this path when a story is missing.

## 3. Target architecture

### The common rule

```
          ┌──────── retry_delay ────────┐
          ▼                             │ retries left
step ─▶ try (at most `wait`) ─▶ failed ─┤
          │                             │ no retry left
          ▼                             ▼
      next step              problem record ─▶ continue with the other work
                                                     │
                                                     ▼
          end of the flow: final pull request, a DRAFT while a problem is open ─▶ report
```
**Note:** each step of a flow uses this one rule. Only the limits can differ, and they are in the config. No problem has a path of its own after its last retry.

A question to the owner is no failure. When it has a recommended option and the owner does not reply in time, the driver takes this option and continues ("The questions to the owner"). It writes no problem record.

"Continue" after a failed step means:

- Work that depends on the failed step does not run. When the step belongs to a story, that story is `blocked`, and the stories that need it are missing work.
- All other work goes on.
- The driver never takes `Stop the flow` for the owner. It never merges a story that did not pass, and it never bypasses a required check.
- When only the owner can act, the problem record holds the action with its command or link.

One helper of the driver holds this rule: the count of the tries, the delay, the limit of one try and the problem record. The steps call it. They do not have their own loops.

A try is work that failed for a reason that a new try can change. The helper stops at once, with the problem record, when a new try cannot help: a missing right, a closed request or an answer of the host that is not a temporary error.

### The limits in the config

The section `[limits]` of the autopilot config has three common keys:

| Key | Meaning | Default |
|---|---|---|
| `retries` | New tries after the first try | 2 |
| `retry_delay` | Time between two tries | 5m |
| `wait` | Longest time of one try | 30m |

A step can have its own value. The key is the name of the step and the common key: `ci_wait`, `run_retries`. A step with no key of its own uses the common key. The driver ships its own value only where the common one does not fit:

| Step | One try | Own default |
|---|---|---|
| `decision` | One start of the decision model | `decision_retries` 1, `decision_wait` 40m |
| `fix` | One attempt to correct failed checks or a conflict | none (3 attempts together, with no delay) |
| `runner` | A CI job gets a runner | none |
| `ci` | All checks of one commit end, with the runner tries in it | `ci_retries` 0, `ci_wait` 4h |
| `no_checks` | The first check of a commit starts | `no_checks_retries` 0, `no_checks_wait` 5m |
| `host` | One read of the CI state from the host | `host_retries` 30, `host_retry_delay` 1m |
| `publish` | The push and the pull request | none |
| `worktree` | The worktree has no uncommitted changes | none |
| `record` | One read of a decision record | none |
| `plan`, `design` | One plan or design session | none |
| `run` | One run session | `run_retries` 5 |
| `agent` | An agent process shows a sign of work | `agent_wait` 4h |
| `agent_exit` | An agent process ends after its session | `agent_exit_wait` 10m |
| `conductor` | One start of the conductor with progress | `conductor_retries` 5 |
| `network`, `login`, `usage` | The network, the login or the usage limit is back | `..._retries` 0, `..._wait` 24h |
| `answer` | The owner answers a question that has no timer today | `answer_retries` 0, `answer_wait` 24h |

One more key is a budget, not a retry: `story_decision_starts` (default 40) limits all decision starts of one story, because each start costs money.

- A flag of the command, such as `--max-restarts`, wins over the key for that session.
- A new count applies at the next check, and the used count stays. A new time applies at the next check too, and the start time stays. Only `decision_wait` applies at the next start: a start that runs keeps its time.
- A wait keeps its start time in the flow records. A restart of the conductor never starts it again.
- The value `never` is not allowed, because a limit must end.

### The results of a check

| Result | Meaning | Fix attempt | Merge |
|---|---|---|---|
| `passed` | The host says that the check passed | No | Yes |
| `skipped` | The host did not run the check (GitHub `SKIPPED`, GitLab `skipped`) | No | Yes when it is not required. When it is required, only when the host accepts the skip |
| `failed` | The check ran and failed | Yes | No, also when the check is not required |
| `unavailable` | No runner took the job after all retries, or the run was canceled each time | No | Not when the check is required |
| `not finished` | The check still runs at the end of `ci_wait` | No | Not when the check is required |
| `unknown` | The driver cannot read the checks or the rules | No | No |

- A `skipped` check is never shown as `passed`. The report has its own line for it. When each check was skipped, the result of the commit is `skipped`.
- A failed check that is not required starts the fix cycle too. When its tries are used, the story does not merge and becomes `blocked`.
- A GitLab job with `allow_failure` is the one exception. The project permits its failure, so it does not hold the merge. The report shows it as failed.

### The proof before a story merge

The driver merges a story only with this proof, for the exact commit that it merges:

1. The host answered, and the head of the request is the recorded commit. An older or another head gives no result, and the driver looks again inside `ci_wait`.
2. The rules of the target branch were read. A required check that is not in the list of the host counts as `not finished`.
3. Each check permits the merge ("The results of a check").

"No checks" needs a proof too: the rules require no check, and the list is still empty after `no_checks_wait`. A remote with no host, such as a local folder, has no checks.

A missing `gh` or `glab`, a request URL that cannot be read and a host with no support are no proof. The result is `unknown`. After `host_retries` looks, the story becomes `blocked`, with the owner action. So `conductci.no_wait` permits no merge any more.

### The CI record of a commit

Each commit has one CI record in `conductor.json`: the start time, the errors of the host, the runner tries and the results. The CI wait of a story, the check of a fix (`decidecheck`) and the gate of the final request (`epicready`) all use this record.

- The time `ci_wait` and the count `runner_retries` start once for each commit. A restart, a new read or the end of a decision never starts them again.
- The time that a decision stays open for its checks counts inside `ci_wait`.
- A new commit gets a new record. `fix_retries` limits the commits of a fix. The common key `retries` limits the new heads that come only from the base. Then the driver judges the last head.
- Only `Try again` of the owner gives the same commit a new wait. The answer of a timer does not.

### The host interface of the CI wait

`ciwait` reads each job, not only the sum of all checks. Story 3 puts these operations behind one interface for the two hosts:

| Operation | GitHub | GitLab |
|---|---|---|
| Job id | The `id` of the Actions job. Its `check_run_url` names the check of the request. | The `id` of the pipeline job. A retry gives a new id. |
| Commit | `head_sha` of the job, `headRefOid` of the request | `sha` of the pipeline, `diff_refs.head_sha` of the request |
| Waits for a runner | Status `queued` with no `runner_id` | Status `pending` with `runner` null |
| Waits for something else | `waiting` and `pending`: an approval or another run | `created`, `manual`, `scheduled`, `waiting_for_resource`, `waiting_for_callback` |
| Runs | `in_progress` | `preparing`, `running`, `canceling` |
| Ended with no runner | `cancelled` with no `runner_id` and no steps | `canceled`, or `failed` with `stuck_or_timeout_failure`, with no `started_at` |
| Is required | `isRequired` of the check, the branch protection and the rulesets of the target branch | `only_allow_merge_if_pipeline_succeeds` of the project and `detailed_merge_status` of the request |
| Accepts a skip | The merge state of the request is not `BLOCKED` | `allow_merge_on_skipped_pipeline` of the project |
| Cancel | The whole run only (`actions/runs/<id>/cancel`) | One job (`jobs/<id>/cancel`) |
| Retry | One job, after its run ended (`actions/jobs/<id>/rerun`) | One job (`jobs/<id>/retry`) |

A check with no job of the host, such as a commit status of another service, has no runner. It gets no retry, and only `ci_wait` ends its wait.

### The merge after a conflict

```
conflict ──▶ decision model: merge the epic branch into the story branch, resolve, test, commit, publish
                                     │ `fixed`
                                     ▼
             conductor: new CI record ──▶ CI wait of the new commit ──▶ proof ──▶ design merge
```
**Note:** the model only makes and publishes the resolution. The conductor waits for its checks and merges it, as for each other commit.

- The job of the event `merge-conflict` names no `design merge` any more. `decidejob.EVENTS`, the event text and `data/decision-model.md` change together.
- `fixed` now means: the published commit is new, it contains the head that the epic branch had at the start of the job, and no merge is open in the story worktree.

### An interrupted merge

A merge with staged work is never aborted before its work is safe. `epicmerge.abort_leftover` aborts each open merge today.

| Worktree | Open merge | What the driver does |
|---|---|---|
| Story | The epic branch into the story branch | It keeps the merge. The next fix attempt goes on with the staged files. |
| Integration | The merge of a story that a kill stopped, with no resolved file | It aborts the merge and does it again, as today. |
| Integration | The base into `epic/<slug>`, with a fix cycle that can go on | It ends this fix cycle first. A story merge waits for it. |
| Integration | The base into `epic/<slug>`, with no attempt left, or a merge that the driver does not know | It saves the merge head, the resolved files and the list of open files in the flow folder. Then it aborts the merge. The next fix attempt gets the saved work back. |

When the driver cannot save the work, it does not abort. The story merge fails, and the problem names the files.

### The questions to the owner

```
question ─▶ reply in time ───────────────────────────▶ do what the owner said
    │
    └─▶ no reply ─┬─ it has a recommended option ─▶ take it, log the decision, continue: NO problem
                  └─ it has none ────────────────▶ problem record, continue with the other work
```
**Note:** a recommended option that the driver takes is a normal decision. It does not make the final request a draft and it does not make the flow `incomplete`.

- The report lists each such decision under "Decided without you", not under the problems.
- Each question of the driver gets a recommended option when an option exists that lets the flow continue, such as `Try again`, a fix or `Finish with no pull request`. Today the questions of `conductasks.NO_TIMER`, of a SIMPLE flow and of the design stage have none.
- `Stop the flow` is never the recommended option that a timer takes. Only the owner stops the flow.
- The work after the option follows the common rule. When the recommended option is `Try again` and this last try also fails, that failed step is the problem, not the question.
- An option that leaves work out, such as the block of a story, is taken only when no option can finish the work. The missing work is then the problem.

The time limits of a question:

- Each question with no timer today gets the response time `recovery` (15 minutes by default).
- `answer_wait` is the last deadline, from the time that the question was asked. The conductor checks it in each pass. It needs no watcher, no chat and no shown question.
- It also applies when `[timeouts] recovery` is `never`. Only a value `never` that the owner set for another response time, such as `draft`, still waits for the owner.
- An expired login has no such timer. It waits `login_wait`.

### The end of a flow

```
all stories ended ─▶ final pull request ─▶ CI wait and conflicts, with the common rule
                                                  │
                     no open problem ─────────────┼─▶ normal request ─▶ `complete`
                     an open problem ─────────────┴─▶ DRAFT with the list ─▶ `incomplete`
```
**Note:** the draft state follows one question only: is a problem of this flow still open? Both ends give a report, and the driver merges nothing.

These problems make the request a draft: a missing story, a conflict, and a check that is `failed`, `unavailable`, `not finished` or `unknown`. A `skipped` check that holds no merge is no problem. A recommended option that the driver took is no problem.

| Point | Rule |
|---|---|
| Text of a draft | It starts with a marked part: `Do not merge yet`. It lists each open problem: the story or the check, the reason, what was tried, the stories that wait for it, and the command or link for the owner. The driver writes only this part again and keeps the other text. |
| Report | It has the same list, and it says that the request is a draft and why. |
| A normal request that keeps a problem after the last try | The driver turns it into a draft one time, at the end of the flow, and writes the marked part. |
| After the end of the flow | The driver does nothing with the request. When a person marks it ready, merges it or closes it, that is the decision of the person. |
| A later requeue that solves the last problem | The driver removes the marked part and marks the request ready. |
| The host has no draft requests | The driver opens a normal request with the marked part. The report says that the request is not a draft. |
| A missing approval | It is no problem of the flow, because no step failed. The request stays normal, and the report names the approval as an owner action. |
| No story is merged | There is no work to show, so there is no request. The report has the problem of each story. |
| The base conflicts with `epic/<slug>`, or the worktree stays dirty | The request opens from the pushed commits of `epic/<slug>`, with no base merge. |
| The request cannot open | The report names the pushed branch and the reason. |
| A SIMPLE run failed | The driver follows the `publish_choice` of the flow: `pr` opens a draft, `push` pushes the branch only, `off` publishes nothing. |

The result `complete` or `incomplete` is a field of the flow record. The state of the flow is `done` in both cases.

### The end of a flow with no conductor

When the watchdog used all starts of a conductor (`conductor_retries`), the watchdog owns the end of this flow. It runs one short end pass with the process lock of the conductor. The end pass runs no stage, so it cannot fail at the step that stopped the conductor.

- It stops the live sessions of the flow first. It keeps each branch, worktree and commit.
- It sets the open stories to `blocked` and makes the same end as each other flow. A stopped flow gets no request.
- The common rule applies to the end pass too. After its last try, the watchdog writes `done`, `incomplete` and the problem itself, with no host call.
- `flow next`, `flow status` and `flow recover` start the same end pass when they find such a flow. So a computer with no watchdog also gets the end.

### How an ended flow opens again

One function opens an ended flow for a requeue, `AP flow conduct`, a resume and a new run. It holds the flow lock and then the lock of the conductor record. It writes the records in this order:

| Record | Change |
|---|---|
| Story in `flow.json` | `queued`. The branches, commits, sessions and the saved conflict stay. |
| Retry allowances | New for this story and for the final request. Each other story keeps its counts. |
| `conductor.json` | `running`. The refusal, the count of the watchdog starts and the open question of the end go away. |
| Report | The mark `reported` goes away, so the next end gives a new report. The problem records stay. |
| `flow.json` | The last write: `active`, with the time `reopened` and no result. |

A kill before the last write leaves the flow `done`. The same command then does all writes again. `flowdone.flow_finished` reads the state, the result and the stories with work left before it reads the publish record. So a published flow with a queued story is not finished. The function refuses a stopped flow and a flow whose final request is merged.

### The problem record

A problem is a set of notes in the flow decision log (`decisions.jsonl`) with the key `problem`. The notes of one problem have the same id. All stories use this form, so no story waits for another one to write it.

| Field | Content |
|---|---|
| Id | `<class>:<subject>:<cause>`. The class is a fixed word. The subject is a story id, `epic`, `design` or `flow`. The cause is a commit, a session id, a decision id or a question id. For a check, a short hash of its name comes after the commit. |
| Number | The number of this note for the id: 1, 2, 3 |
| What happened | A fixed class, the story or the final request, and the names of the checks or files |
| What was tried | Each try with its time, and the number of tries |
| What the driver skipped | The work that did not run |
| Owner action | One action with its command or link, or none |
| State | `open`, or `solved` when a later try worked |

The log is append-only, so nothing changes an old note:

- The id comes only from the facts of the problem, never from the time or the process. So a conductor that starts again makes the same id.
- Before a write, the driver reads the notes of this id. It writes nothing when the newest note has the same state and the same tries.
- A new try, a new decision or a solution is a new note with the same id and the next number. `solved` also names what solved the problem.
- The reader joins the notes of one id, and the newest number wins. Two notes with the same number count once, so a kill between a write and the next step does no harm.
- A solved problem that comes back gets a new note with the state `open`. A requeue closes no problem: only a later success writes `solved`.

### The rules that change

| Place | Rule today | New rule | Story |
|---|---|---|---|
| `AGENTS.md`, the rule of the decision starts; "The Decision Model" in `driver.md` | They name the constants and their values. | They name the common rule and the keys of `[limits]`. | 1 |
| `AGENTS.md`, "a story merges only after the checks of the commit"; "The CI Wait" and "The End Stages" in `driver.md` | Each check must pass, or the repository has no checks. | A story merges only with "The proof before a story merge". A check that is not required and `skipped`, `unavailable` or `not finished` does not hold the merge. A failed check always holds it. | 3 |
| `AGENTS.md`, the same rule; `data/decision-model.md`, "Event `merge-conflict`"; "The End Stages" in `driver.md` | The decision model runs `design merge`, with no new checks. | The model publishes the resolution. The conductor waits for its checks and merges it. | 3 |
| "The Story Stages" in `driver.md` | A story that is queued again starts with a new plan. | A story whose run is `done` goes on at its first open end stage. | 4 |
| "The Conductor" and "The Story Stages" in `driver.md`; "Long Limits" in `limits.md`; `recovery.md` | A `done` record never starts again. A long limit waits for the chat. | A requeue starts the conductor again. The conductor resumes at the reset, inside `usage_wait`. | 6 |
| `AGENTS.md`, "a question that no other story can replace has no timer", and its `NO_TIMER` list | The flow waits for the owner. | The question has a timer. Without a reply, the driver takes the recommended option and continues. With no such option, it records the problem and continues. | 8 |
| `AGENTS.md`, "the conductor makes an epic `done` only through its gate"; "The epic step", "The SIMPLE Stages", "The Expired Login" and "The Done State" in `driver.md` | The flow is `done` only when the request can merge. | The gate gives `complete` with a normal request, or `incomplete` with a draft. | 8 |
| `response-times.md` | The questions of a SIMPLE flow and of the epic step wait for the user. | They have the response time `recovery`. | 8 |
| `autopilot/SKILL.md` and `autopilot-design/SKILL.md`; "End the Flow" in `orchestrator.md` | The chat writes the report only for an epic that is ready to merge. | The chat writes the report at each end, `complete` or `incomplete`. | 8 |
| "The Final Report" in `report.md` | The report has no problem list. | The report names the open problems and the owner actions first. | 9 |

These rules stay: only the owner stops a flow, a timer never stops a flow, nothing acts on a `done` flow with no requeue, and nobody but the owner merges the final pull request.

## 4. Components

| Component | Change | Owns |
|---|---|---|
| Retry rule (new module) | Reads `[limits]`, counts the tries, waits, and writes the problem record. It is below the modules that use it. | The keys, the defaults, the allowed ranges and the form of a problem |
| Decision records (`conductprompt`, `decide`, `decidejob`, `mirror`) | A failed read affects one review only. The mirror can give one record back. The job holds all review findings. | The decision records |
| CI wait (`ciwait`, `conductci`, `decidecheck`, `epicready`) | Reads each job behind one interface for the two hosts. It gives the proof before a merge. | The CI record of each commit |
| Fix cycle (`conductfix`, `conductstop`, `epicmerge`) | Resumes at the first open stage and applies an accepted retry. It saves the conflict of a blocked story and the staged work of an open merge. | The stage progress of each story |
| Publish (`publish`, `steps`, `conductpush`, `epicsync`) | Uses the common rule. It can open the request from the pushed commits only. | The push and the identity of the request of each branch |
| Conductor record (`conductrec`, `conductwatch`, `recover`) | A requeue opens a `done` record again. | The life of the conductor |
| Sessions (`supervisor/`) | Ends an agent process that hangs. Each long wait has an end. | The life of the agent process of a session |
| End of the flow (`conductepic`, `conductasks`, `conductsimple`, `conductwatch`, `flowdone`) | Gives each question a deadline and a recommended option. It opens the final request, as a draft while a problem is open. | The final request and the result `complete` or `incomplete` |
| Report (`report`, `termreport`, the plugin references) | Shows each problem, its tries and its owner action. | No new data: it reads the records |

## 5. Security

- **Cost.** The repository config is a committed file. A high limit can cost money. So each key has an allowed range, and a value outside it gives the default. The driver reads the file of the flow repository, never of a story worktree.
- **Writes on the host.** The driver starts a CI job again, and it can cancel a job that waits for a runner. For the final request, it changes the draft state and the marked part of the text, only until the end of the flow. It does this only for a pull request of its own flow. The driver asks for no new token.
- **Required checks.** The driver reads which checks are required before it merges a story. When the host does not say it, a check counts as required. The driver uses no administrator right to pass a rule.
- **Untrusted text.** Check names, file names, review findings and host errors are data. The driver cuts them to one line, and it checks them for a secret before it stores them, shows them or writes them into a pull request. A wake line holds fixed text and ids only.
- **Shared state.** No force push, no rebase and no write to the base branch.

## 6. Implementation stories

Each story ships alone and keeps the driver working. Story 1 builds the common rule, and the other stories use it. Until story 8, a step with no try left leads to the question of today. Story 8 turns the new end on. Story 9 shows it to the user and tests whole flows.

```
1 common rule ──┬──▶ 3 CI wait ─────────────────────────┐
                ├──▶ 5 publish ─────────────────────────┤
                ├──▶ 7 long waits of a session ─────────┼──▶ 8 end of a flow ──▶ 9 report and recovery tests
                ├──▶ 2 decision records ──┬─▶ 6 requeue ┤
                └──▶ 4 conflict and resume┴─────────────┘
```
**Note:** story 1 starts first. Stories 2, 3, 4, 5 and 7 need only story 1. Story 6 needs stories 2 and 4. Story 8 needs stories 3, 4, 5, 6 and 7. Story 9 is the last one.

Each story plan gives these rules to every task ("Plan Rules" in `AGENTS.md`):

- A test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, and do not fix it.
- A test uses a fake host and a fake runner. It starts no real CI job and opens no real pull request.
- A story that changes a file of `plugin/` raises the plugin version in the same pull request, in each place that `AGENTS.md` names. `driver.md` is such a file. When two stories take the same version, the later merge takes the next one.
- A story that adds a driver module adds it to the diagram and the table of "Code Layout" in `driver.md`, in the same pull request.

### Story 1 — Build one retry rule with its limits in the config
**Depends on:** none

- Read "The common rule" and "The limits in the config" first.
- Add one module with the common rule. It takes the name of a step. It counts the tries, keeps the delay and the start time in the flow records, and writes the problem record after the last try. A restart of the conductor keeps the count and the times.
- Add the section `[limits]` to the autopilot config, in the user file and in the repository file. The repository file wins, as for `[timeouts]`. The key of a step wins over the common key.
- A missing key gives the default. A bad value or an unknown key also gives the default, with one note in the flow log and one line in `doctor`.
- Read the file from the repository of the flow, never from a story worktree. So a story cannot change its own limits.
- Move the limits that have a constant today to the rule: the decision starts and their time, the starts of a story, the fix attempts, the CI errors, the wait for the first check, the restarts of plan, run, design and conductor. A flag `--max-restarts` still wins. Move `timeout_s` from the decision to each of its starts, and read an old record with no such field.
- A key of a step that a later story builds gets its effect in that story. Until then, `doctor` says that the key has no effect yet.
- Show the keys as comments in the config template, each with its reason. Show each value and its source in `report`.
- Update the rules that name the old constants, in `AGENTS.md` and `driver.md`.
- **Done when:** tests show that a common key changes each step with no key of its own, that the key of a step wins, that a missing or bad value gives the default, that a restart keeps the used tries, and that the last try writes one problem record.

### Story 2 — Keep the conductor alive when a decision record cannot be read
**Depends on:** 1

- Handle a failed read at each call that reads a past decision: `conductprompt.catch_up` and `decide.advance`. A first read that works does not make the second read safe.
- Read again with the common rule (step `record`). The other stories go on between two reads. Then ask the state mirror for this one record. Today `mirror.missing` gives nothing back while `flow.json` exists.
- Give one record back under the lock of the decision and then the restore lock of the mirror. Do it only when the record is missing or no valid JSON, and when the copy is valid and has the same decision id. Keep a damaged file beside the new one. Never write over a record that can be read.
- When the mirror has no valid copy, recover from the source review, one time for each record:
  - The prompt is closed: the answer is applied already. Record the problem and go on.
  - The prompt is open: start one new decision from the findings of the plan session. It counts as a decision start of the story.
  - The source is gone, or the new decision gives no result: this is the end of the recovery. Block that story with the owner action. A decision with no story asks the question of today, and story 8 gives it an end.
- When the old record comes back before the new decision starts, use its answer. After that, only the new decision counts.
- Never guess an answer, and never repeat an action that is recorded already. The conductor and the other ready stories go on in each case.
- Give the decision model all review findings, each with its id and its full text. Take them from the plan session when the prompt does not hold them. When they are not available, record that blocker. A list of option numbers is not enough.
- Put the findings into their own section of `job.md`. `decidejob.bounded` cuts the event text at 12,000 characters, and it must not cut this section. A list that is too long for a job counts as not available: the job never holds a part of it.
- The findings are untrusted text. The secret check of the job reads them too.
- **Done when:** tests cover a short read failure, a missing record and a damaged record that the mirror gives back while `flow.json` exists, a record that never comes back, a source review that is gone, and failures that repeat after a restart of the conductor. The other stories go on in each test. One more test reads the real `job.md` of a review with more than 12,000 characters and finds each id with its full text.

### Story 3 — Give the CI wait an end and retry a job with no runner
**Depends on:** 1

- Read the sections from "The results of a check" to "The merge after a conflict" first. They fix the results, the proof, the record and the host interface.
- Read each job behind the host interface. A job that runs is never a job with no runner.
- Use the common rule for a job that waits for a runner (step `runner`), also after a cancel. Never cancel a job that runs. After the last try, the check is `unavailable`.
- Keep one CI record for each commit, with the end `ci_wait`. `conductci`, `decidecheck` and `epicready` use it, and a fix or a restart never starts the wait again.
- Accept a result only when the head of the host is the recorded commit.
- Give `skipped` its own result, apart from `passed`.
- Merge a story only with the proof. When it is missing at the end of the wait, leave the pull request open and unmerged. Record the problem, and set the story to `blocked`.
- Treat a failed check that is not required as a failure: fix cycle first, then `blocked`. An `unavailable` check uses no fix attempt.
- Remove `design merge` from the job of `merge-conflict`. The conductor waits for the checks of the resolution and merges it.
- Continue all work that does not depend on a blocked story. Read its checks once more when no other work is left, and merge when the proof is there.
- Use the same wait for the final pull request and for the checks of a fix.
- Update the merge rules in `AGENTS.md`, `data/decision-model.md`, and "The CI Wait" and "The End Stages" in `driver.md`.
- **Done when:** tests with a fake GitHub and a fake GitLab cover these cases. Runner: a job that stays queued until it is `unavailable`, a job that runs longer than `runner_wait` and gets no retry, a retry that gets a runner, two retries that do not, a canceled run and the end of `ci_wait` after a restart and a fix check. Proof: a skipped required and a skipped optional check in the merge and in the report, a failed optional check, a head that is not the recorded commit, a missing host tool that merges nothing, a conflict resolution that merges only after its checks, and a blocked story beside an independent story that still merges.

### Story 4 — Resume a conflict and apply an accepted retry
**Depends on:** 1

- Read "An interrupted merge" first.
- Record the progress of a story at each end stage (conflict, tests, publish, merge), with the commit that the driver verified. Check four facts separately: the local merge, the test result, the head of the request and the epic branch.
- After a timeout, go on at the first stage that is not complete. Keep a test result only for the exact commit that it tested.
- Continue or save an open merge with its staged changes, in the story worktree and in the integration worktree. Replace `epicmerge.abort_leftover` with these rules. A story that is queued again starts no new work on top of an open merge.
- Keep an active conflict and a saved conflict apart. `conflicts` and `conflict_sha` mean that a fix cycle works on the conflict now. When the story becomes `blocked`, one write moves them to `saved_conflict`.
- `flowdone.conflicted` reads only the active fields. So a story with a saved conflict has ended, and `conductend.all_ended` can be true. A requeue moves the saved conflict back.
- So a resolution that is tested and published later merges with no manual edit of the flow record.
- A story whose run is `done` goes on at its first open end stage when it is queued again. `conductstory.begin` then keeps its session references. It gets no new plan and no new run.
- Use the common rule for the attempts of a fix (step `fix`). Apply an accepted retry also when no attempt is left:
  - An answer of the owner always gives one more attempt. When `story_decision_starts` is used, it also adds the starts of this one attempt.
  - An answer of a timer gives one more attempt for each event of a story, one time only. The story record keeps this allowance. A new cycle does not renew it, and a requeue of the owner does. The attempt needs a decision start that is left in the story budget.
- Remove the fixed items `20261217-autopilot-fix-answer-after-last-attempt.md` and `20261210-autopilot-requeue-open-merge.md` from `docs/backlog/`.
- **Done when:** tests cover a timeout between the local commit and the publish, an open merge with staged changes in each of the two worktrees, a conflict that a timer blocked and that merges after a later tested publish, a blocked story with a saved conflict that does not hold the end of the epic, an accepted retry after the last attempt, and timer answers that give one extra attempt only, also after a new cycle and a restart.

### Story 5 — Retry the publish and wait for a clean worktree
**Depends on:** 1

- Use the common rule for a pull request creation that fails with a temporary server error (step `publish`). An error that is not temporary gets no retry.
- Keep the identity of each request in `flow.json`: its URL, its number, its branch and its base. Write it directly after the creation.
- Before each retry, read the recorded request first, in each state. With no record, look for all requests of the branch that opened after the start of the flow, not only for open ones.
  - Open: use it.
  - Merged: the work is in the target, so open no new request.
  - Closed: open no new request. Record the problem. The owner action is to open the request again, or to run the publish command by hand.
- A publish retry repeats only the publish. It never starts a finished plan or a finished run again, also after a restart of the conductor.
- When uncommitted changes block the final publish, keep them. Record the exact files and the failed stage. Look again with the common rule (step `worktree`).
- When the worktree is clean, merge the base, then open or reuse the final request. Ask no routine stop-or-retry question. All story results stay in the final request.
- Add a second publication path for a worktree that stays dirty. It opens the final request from the pushed commits only:
  - It reads the head of `epic/<slug>` on the remote, and it verifies that this head contains the merge of each `done` story. When it does not, it opens no request and records the blocker.
  - It does not use `steps.publish_epic`, which commits backlog and design files. It makes no commit, no push, no base merge and no change in the worktree.
  - The problem names the local files and the backlog and design changes that are not in the request.
- Remove the fixed item `20261217-autopilot-publish-retry-after-a-server-error.md` from `docs/backlog/`.
- **Done when:** tests with a fake host cover a server error that ends, one that stays, an error that is not temporary, a request that exists already, a request that a person closed or merged between two retries, a worktree that becomes clean, and one that stays dirty and has the same files and the same local commits after the publish. One more test shows the same number of plan and run sessions before and after a publish retry.

### Story 6 — Start the conductor again for a story that is queued again
**Depends on:** 2, 4

- Read "How an ended flow opens again" first, and build its one function here. A requeue, `AP flow conduct`, a resume and a new run use it.
- Start a conductor when a story goes back to `queued` after the record of the conductor became `done`. The record leaves `done` on the same flow, as long as the final pull request is not merged.
- Keep the branches, the commits and the pull requests of the flow. The conductor changes only the story that is queued and the stories that wait for it. It uses the resume of story 4, so `conductstory.begin` starts no new plan for a finished run.
- `flow recover` gives one `continue` item with `AP flow conduct` for such a flow, and no worker item.
- Record the next try, with its time, for each wait. When no safe step is left, record the exact problem. This includes a conductor that the watchdog gave up.
- A stopped flow stays stopped: a requeue does not start it.
- Remove the fixed item `20261217-autopilot-conductor-ends-with-queued-stories.md` from `docs/backlog/`.
- **Done when:** tests cover a last story that a timer blocks, the end of the conductor, a requeue that starts the conductor and continues that story with its old sessions, a kill between the writes of a reopening, and a stopped flow that does not start.

### Story 7 — Give each long wait of a session an end
**Depends on:** 1

- Give the waits for a usage limit, a login and a lost network an end (`usage_wait`, `login_wait`, `network_wait`). This covers plan, run and design sessions, and the network also for a publish and a merge. The time starts at the first loss, and a restart keeps it.
- Resume at the known reset of a usage limit, with no chat and no model. When the reset comes after `usage_wait`, do not wait. When the reset is not known, try again each 15 minutes, as today, until the end.
- After the wait, follow the common rule. The owner action is the reset time with the resume command, or the login command.
- End an agent process that hangs. Tell three cases apart, with the last entry of the transcript, the output and the child processes: the session ended but its process lives, the agent works, and the agent gives no sign of work.
  - The session ended: after `agent_exit_wait`, end only that agent process. The runner then goes on with its tasks and commits kept.
  - No new output and no new transcript entry in `agent_wait`, also during a long command: end the agent process and its command.
- Each such end and each resume uses one try of the session (`plan`, `run` or `design`).
- Remove the fixed items `20261213-autopilot-agent-hangs-after-its-session.md` and `20261210-autopilot-conductor-resume-limit-at-reset.md` from `docs/backlog/`.
- **Done when:** tests with a fake agent and a fake clock cover a resume at the reset, a reset after `usage_wait`, an unknown reset, a login and a network that do not come back, a process that does not exit after its session, an agent with a long command that is not ended before `agent_wait`, and a command that hangs.

### Story 8 — End each flow with its final pull request, as a draft while a problem is open
**Depends on:** 3, 4, 5, 6, 7

- Read the sections from "The questions to the owner" to "The end of a flow with no conductor" first.
- Give each driver question that has no timer today the response time `recovery` and the last deadline `answer_wait`. This covers the epic questions of `conductasks.NO_TIMER`, the questions of a SIMPLE flow, the questions of the design stage and a decision with no story.
- Give each of these questions a recommended option when one lets the flow continue. Without a reply, take it, log it as a decision and write no problem. With no such option, write the problem and continue.
- Open the final pull request at each end that has a merged story. It is a draft while a problem is open, with the marked part at the top of its text.
- Build no guard: no pass of the watchdog for the request, no commit status, no merge date and no hold branch.
- After a requeue that solves the last problem, remove the marked part and mark the request ready.
- End the flow with the result `complete` or `incomplete`.
- Let the watchdog end a flow whose conductor it gave up, with the end pass.
- End a failed SIMPLE run as its `publish_choice` says. Never change this choice.
- Never bypass a check and never merge the final pull request. The stop answer and `flow stop` of the owner stop the flow, and the driver then opens no request.
- Change the rules of story 8 in "The rules that change".
- Remove the item `20261211-autopilot-simple-draft-of-failed-run.md` from `docs/backlog/`.
- **Done when:** tests with no reply of the owner show that each question ends, also with `recovery = never` and with no watcher. Tests also show a recommended option that the timer took and that keeps a normal request and the result `complete`, a recommended `Try again` that fails and gives one problem, an epic with one blocked story that ends with a draft that lists it, failed final checks that end with a draft, a requeue that makes the draft ready, a draft that a person marked ready and that the driver does not touch, a missing approval that keeps a normal request, a failed SIMPLE run for each `publish_choice`, a flow that the watchdog ends, and a stop answer of the owner that still stops the flow.

### Story 9 — Report each problem and prove the recovery with whole flows
**Depends on:** 8

- Show each problem of the flow in the final report, in the chat and in the terminal: what happened, what was tried and how many times, what was skipped, and the owner action. Join the notes of each problem by its id, and show each problem once with its newest state.
- List each recommended option that the driver took under "Decided without you", apart from the problems.
- List the conflicts that were resolved, the CI retries, the runs that the driver stopped waiting for, the checks that passed, and the checks and approvals that are still required.
- Say if the final pull request is a draft, and why.
- Give each owner action one line with its command or its link. Show a check as passed only when the host says so, and a skipped check as skipped.
- Own the recovery tests of the last acceptance criterion, as whole flows with a fake host: a conflict, two runner retries, a canceled run, a requeue after the end of the conductor, and an explicit stop of the owner.
- Update `report.md`, the update lines in `orchestrator.md` and the tables of the layout test.
- Prepare CLI 1.2.0 with its release notes, and raise the plugin version. No story pushes a tag.
- Remove the backlog item of this epic from `docs/backlog/`.
- **Done when:** the five recovery tests pass, each flow except the stopped one reaches its final pull request or reports a problem that needs the owner, and the report of each flow shows every problem with its tries and its owner action.

## 7. Open questions, settled per story

The plan of each story settles the questions of its rows and records the answer. The defaults are proposals, not decisions.

| # | Story | Question | Proposed default |
|---|---|---|---|
| 1 | 1 | Do the values of "The limits in the config" fit the evidence? | Yes. Four conflict jobs all reached the old limit of 20 minutes, so one decision start gets 40 minutes. The longest job in `tests.yml` can take 75 minutes, so `ci_wait` is 4 hours. |
| 2 | 1 | How many decision starts does one story get (30 today)? | 40. The sum of the normal starts is 30 with 3 fix attempts. So 10 starts are left for accepted retries. |
| 3 | 1 | Which range does each key have? | Retries from 0 to 50, delays from 0 to 1 day, waits from 1 minute to 7 days, `story_decision_starts` from 1 to 200. |
| 4 | 2 | How long can the section of the review findings be? | 100,000 characters. A longer list counts as not available, so the driver never gives a part of it. |
| 5 | 3 | Do the recorded answers of the two hosts agree with "The host interface of the CI wait"? | Yes. Check each field against a recorded answer of GitHub and of GitLab, also for a private GitHub repository with no branch rules. A field that is different changes the table, not the results. |
| 6 | 3 | How does the driver start a waiting job again when another job of the same CI run still works? | Wait until the other jobs end, inside `ci_wait`. Then cancel the waiting job and start only the jobs that did not run. |
| 7 | 3 | What can a user do whose host has no `gh` or `glab` support? | Without a proof, the stories stay `blocked`. A setting in the user config can name a host that has no required checks. The repository config cannot set it. |
| 8 | 8 | What happens when the owner stopped a run with `AP stop` and gives no reply? | The driver never resumes that run and publishes nothing for it. The story is `blocked`, and the owner action is `AP resume <session>`. |
| 9 | 8 | What happens at a runner text prompt that has no safe answer? | Block that story, or end the SIMPLE flow, and put the prompt into the owner actions. |
| 10 | 9 | Where do the problems stand in the report? | The owner actions stand directly under the result line. The problems are a table after "Decided without you". |
| 11 | 9 | Does the new plugin need CLI 1.2.0 as its minimum? | No. The plugin calls no new command. A report with no problem list says that the CLI is older. |

## 8. Decision log

| Decision | Alternatives considered | Why | Decided by |
|---|---|---|---|
| Each step uses one common rule: try, retry inside the limits of the config, then record the problem and continue. | A rule and a decision for each kind of problem, as in the first version of this epic. | One rule is simple to understand, to configure and to test. | User |
| The retry and start limits are settings. | Keep the constants. | Each repository has its own test times and runners. | User |
| With an open problem, the final pull request is a draft. The request and the report list the problems. | A ready request. No request and only a report. | The finished work is visible, and the draft shows that it is not ready. | User |
| A question with a recommended option is no failure. Without a reply, the driver takes the option and continues, with no problem record. | Count each question with no reply as a problem. | The recommended option is a normal decision of the flow. | User |
| The driver has no guard for the draft. | A pass of the watchdog that returns a ready request to draft. A hold branch. A failed commit status. A branch rule. | What a person does with the draft is the decision of that person. | User |
| A required check that cannot run is never bypassed. Its request stays open and unmerged, and other work goes on. | Let the whole flow wait for the owner. Merge without the check. | The other work goes on, and no rule is bypassed. | User |
| The driver never merges the final pull request and never shows a skipped check as passed. | None. | These are owner rules. | User |
| Three common keys, and a key of the same name for a step that needs its own value. | A separate set of keys for each limit. | A user can change all steps with three lines. | Agent |
| The limits live in `[limits]` of the autopilot config. | A new file. Environment variables. | The config has two layers already, and the setup knows it. | Agent |
| Failed final checks and a final conflict also make the request a draft. | A normal request when all stories are merged. | The common rule has no exception. | Agent |
| A missing approval does not make the request a draft. | Count it as an open problem. | No step failed, and a draft cannot get its approval in the normal way. | Agent |
| When the host has no draft requests, the driver opens a normal request with the warning. | Open no request. | The work and its problems must be visible in a request. | Agent |
| A story can merge into `epic/<slug>` when only a check that is not required could not run. | Block the story in each case. | The branch rules allow it. The final pull request runs all checks again. Without this, one missing runner blocks all later stories, as in the evidence. | Agent |
| A story merge needs a proof. A host that cannot be read is no proof. | Merge when the driver cannot read the checks, as today. | A required check could be open, and nobody would see it. | Agent |
| A failed check that is not required still holds the story merge. | Merge and only report it. | A real failure is work for the fix cycle, not for the final request. | Agent |
| The conductor merges the resolution of a conflict, after its checks. | The decision model merges it, as today. | Each story commit needs the same proof. | Agent |
| Each commit has one CI record with one deadline and one retry count. | A separate wait for each module. | Separate waits start again after a fix, so the whole wait has no end. | Agent |
| A blocked story keeps its conflict in a separate field. | Keep `conflicts` on the blocked story. | `conflicts` means that a fix goes on, so the epic would never end. | Agent |
| An answer of the timer gives one more attempt for each event of a story, one time only. | No limit for accepted retries. | Each accepted retry could start a new cycle, and this would make an endless loop. | Agent |
| Each question of the conductor has a last deadline that needs no watcher. | Only the response time. | A value `never` or a question that nobody shows would hold the flow with no end. | Agent |
| An ended flow is `done` with the result `complete` or `incomplete`. | A new flow state. | Many parts read the state `done` already: the hooks, the watchdog and `flow next`. | Agent |
| The watchdog ends a flow whose conductor it gave up. | Leave the flow `active` with a wake line. | No other process owns the flow then. | Agent |
| A problem is a set of notes with the key `problem` in the flow decision log. | A new state file. | The log and its mirror exist. | Agent |
| A failed SIMPLE run always follows its `publish_choice`. | Always open a draft. | The owner chose to push only or to publish nothing. | Agent |
| The stories also fix seven related backlog items. | Leave them for later plans. | They describe the same failures as this item. | Agent |

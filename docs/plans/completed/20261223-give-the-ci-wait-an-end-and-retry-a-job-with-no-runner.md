# Give the CI wait an end and retry a job with no runner

## Overview

This plan is Story 3 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`. The driver reads each CI job through one interface for GitHub and GitLab. It starts a job with no runner again. It ends each CI wait after `ci_wait`. It merges a story only with a proof.

```
host read ─► checks ─► runner step ─► result of the commit ─┬─ permits ─► merge
(cihost)     (ciwait)  (cicommit)                           ├─ failed ──► fix cycle
                                                            └─ no proof ► problem, `blocked`
```
**Note:** the story wait, the check of a fix and the final request use this one path.

## Context

- New: `cli/autopilot_driver/cihost.py` (host interface), `cli/autopilot_driver/cicommit.py` (CI record of a commit and runner tries)
- CI wait: `ciwait.py`, `conductci.py`, `conductend.py`, `conductstory.py`, `conductrec.py`
- Fix and merge: `conductfix.py`, `decide.py`, `decidecheck.py`, `decidejob.py`, `epicmerge.py`, `flows.py`, `data/decision-model.md`
- Final request: `epicready.py`, `conductepic.py`
- Limits and report: `retry.py`, `templates.py`, `report.py`
- Tests: `tests/autopilot_fakegh.py`, the end, fix, epic and ready test files
- Patterns: `retry` for all tries and problem records, `common.run_quiet` for host tools, ids and fixed text in notes
- Dependencies: `gh` and `glab` at run time. Standard library only, Python 3.9

## Decisions of this plan

Open questions of the epic:

| # | Question | Answer |
|---|---|---|
| 5 | Do the host answers agree with the table? | Mostly. The differences are in the next table. The results do not change. |
| 6 | How to start a waiting job while another job works? | GitHub: wait until the other jobs end, inside `ci_wait`. Cancel the run, then rerun only the jobs that did not run. GitLab: cancel and retry that one job. |
| 7 | A host with no `gh` or `glab` support? | No setting (recommended option, taken by the timer with no reply of the owner). An epic does not start on such a host (`steps.publish_access`). Add a backlog item. |

Changes to "The host interface of the CI wait":

| Field | Epic | Recorded answer and new rule |
|---|---|---|
| GitHub no runner | no `runner_id` | `runner_id` is 0 on an ended job and null on a queued job. 0, null and missing mean no runner. `started_at` is no proof. |
| GitHub job id | the Actions job id | A rerun gives each job a new id, also a job that did not run again. The copy keeps `started_at` and `completed_at`. |
| GitHub required | `isRequired`, branch protection, rulesets | Keep all sources. A check is required when one source says so. Read branch protection as `refUpdateRule.requiredStatusCheckContexts`. A rule that names no check, or a host that does not say, means required. |
| GitHub accepts a skip | merge state is not `BLOCKED` | The merge state must also be known. A missing or `UNKNOWN` state is no acceptance. |
| GitHub private free repository | not said | `rules/branches` gives 403 "Upgrade to GitHub Pro": there are no rulesets. |
| GitLab required | project flag and `detailed_merge_status` | The status shows one reason only, so do not use it. A missing project flag means required, and no accepted skip. |
| GitLab commit | `sha` of the pipeline | A merged results pipeline has another `sha`: the head must be a parent of it. The pipeline can be in the source project of a fork. |

Other decisions:

- The result of a commit is `passed`, `skipped`, `failed`, `unavailable`, `unfinished`, `skip-refused`, `unknown`, `none`, `closed` or `merged`. A merge can follow `passed`, `skipped`, `none` and `merged`.
- The result `manual` goes away. A manual GitLab job waits for something else.
- A cancelled job gets the runner tries, also when it ran (epic table).
- When a check failed and no check runs, the result is `failed`. A running check keeps the wait. A check that only waits for a runner does not hold back the failure, and no runner retry starts. A failed GitLab `allow_failure` job is no failure here.
- A head that is still missing or different at the end of `ci_wait` gives `unknown`, with the cause `other-head`.
- The end of `ci_wait` applies only to a read that the host answered. A lost network does not block a story here (Story 7 gives it an end).
- The story field `ci.t` stays the time of this read, because `conductfix.read_after` uses it. The start of `ci_wait` is in a map for each commit.
- The counts of the runner tries are in `retry.json`, because the common rule keeps them.
- A story with no proof is blocked with no question (story scope). The final request keeps the question `epic-user` until Story 8.
- The last look is a forced read of the same commit. It does not reset the CI record.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before the next task.
- A test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test imports `tests/autopilot_fence.py`. It uses a fake `gh`, a fake `glab` and a fake runner. It starts no real CI job and opens no real pull request.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line, and do not fix it.
- After each task, run only the test files of the changed modules.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all these tests must pass before the next task.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder from `mktemp -d`, in a variable with a new name, inside one shell call.
- Never delete or write `~/.local/state/autopilot`, a flow file, the state mirror or another worktree.
- Never run `rm` on this worktree, the state root, the mirror or a folder that a runner variable names.

## Implementation Steps

### Task 1: Read the checks through one host interface

**Files:**
- Create: `cli/autopilot_driver/cihost.py`, `tests/test_autopilot_cihost.py`, `tests/fixtures/ci/`
- Modify: `tests/autopilot_fakegh.py` (answers for `api` calls, and a fake `glab`), `plugin/skills/autopilot/references/driver.md` (Code Layout), `plugin/README.md` (Code Layout table)

- [x] Save recorded answers as fixtures: the two evidence runs of `svtlv/autopilot` (ended job, queued job, copied job after a rerun), a GraphQL answer with `isRequired`, and the public GitLab merge request and jobs. Put no private name into them. (The history of a run keeps no queued state. So the queued job is a public job of `pytorch/pytorch`, recorded while it waited. It has `runner_id` 0, so a queued job can have 0 too.)
- [x] `read(url, folder)` gives the state, the merge state, the head, the base and the checks. Each check has a name, a job, a run and one state: waits for a runner, waits for something else, runs, passed, failed, skipped, cancelled, or ended with no runner.
- [x] GitHub: use `gh pr view` with `baseRefName`. Read `actions/runs/<run>/jobs` (all pages) only when a check is not complete or is cancelled. A commit status and a check of another app have no job.
- [x] GitLab: use `glab mr view`, then `glab api` for the pipeline jobs and the project flags. Add one check with no job when the pipeline status is not explained by its jobs. Mark `allow_failure` jobs.
- [x] GitLab: read all pages of the pipeline jobs, from the project of the pipeline (`project_id`). For a fork, this is the source project. `cancel` and `retry` use the same project.
- [x] Verify the commit and the project of each job. GitHub: `head_sha` is the head of the request, and the run is in the repository of the request. GitLab: the job names the `sha` and the id of this pipeline, and its project is the target or the source project. A job that does not agree makes the read a failed read.
- [x] `rules(...)` gives for each check if it is required, the required names that have no check yet, and the accepted skip, or "not read".
- [x] GitHub required: a check is required when one of these says so: its `isRequired` (GraphQL, all pages), `refUpdateRule.requiredStatusCheckContexts`, or a `required_status_checks` rule of `rules/branches` (URL-encode the branch). The 403 upgrade answer means no rulesets.
- [x] Count a check as required when the host does not say it: `isRequired` is missing, or the check is not in the GraphQL answer.
- [x] Keep a list of rule types that require no check. A rule of another type that names no check (for example `workflows`) makes each check required, and then an empty check list is not `none`.
- [x] Map each required workflow of a `workflows` rule to a check: a check of a run whose workflow path (`actions/runs/<run>`, field `path`) is the path of the rule. Count an unmapped required workflow as missing proof: put it into the required names that have no check yet, also when unrelated checks pass. (One call reads all runs of the head: `actions/runs?head_sha=<head>`. For a workflow of another repository, the `workflow_url` of the run must also name a required workflow.)
- [x] GitHub accepted skip: the merge state is known and not `BLOCKED`. A missing or `UNKNOWN` state is no acceptance. GitLab: the two project flags. (GitLab: a pipeline that succeeded also meets the first flag, so a skipped job in it is accepted. An optional manual job is `skipped` and not required.)
- [x] Add `cancel` and `retry`: GitHub cancels a run and reruns one job; GitLab cancels and retries one job. Tell a temporary error from a refusal.
- [x] Add each new module to the Code Layout diagram and tables.
- [x] Test each state on both hosts, `runner_id` 0, null and missing, the fork pipeline, the merged results pipeline, a private repository with no rules, and a failed rules read.
- [x] Test the required sources: only `isRequired` says it, only a ruleset says it, a `workflows` rule, and a host that does not say it. Test a missing and an `UNKNOWN` merge state.
- [x] Test a required workflow with no check beside checks that pass, a second page of GitLab jobs, jobs in the source project of a fork, and a job of another commit or project.
- [x] Run `python3 -m unittest tests.test_autopilot_cihost tests.test_autopilot_layout`.

### Task 2: Give each check and each commit its result

**Files:**
- Modify: `ciwait.py`, `retry.py`, `tests/test_autopilot_ciwait.py`, `tests/test_autopilot_retry.py`

- [x] Add a pure function: checks, rules, head, recorded commit and limits give the result of the commit and the lists `skipped`, `unavailable`, `unfinished` and `permitted failures`.
- [x] With no failed check, a check that runs or waits keeps the wait. After `ci_wait`, it is `unfinished`. A required name with no check counts the same way.
- [x] With a failed check, only a running check keeps the wait. When no check runs, the result is `failed`, also while a check waits for a runner.
- [x] Order: `failed`, then a required `unavailable`, `unfinished` or refused skip. When each check was skipped, the result is `skipped`. An `unavailable` or `unfinished` check that is not required does not hold the merge.
- [x] A skipped required check with a missing or unknown merge state keeps the wait, so the driver reads it again inside `ci_wait`. After `ci_wait`, it is `skip-refused`.
- [x] Give no result for a head that is not the recorded commit, or for no head, inside `ci_wait`. `none` needs no required check, an empty list after `no_checks_wait` and, after a conflict, a known merge state.
- [x] When the host answers after `ci_wait` and the head is still missing or different, give the terminal result `unknown` with the cause `other-head`. Count no check of that read. This result blocks the story (Task 4).
- [x] `host_retries` + 1 failed reads in a row give `unknown`. A failed rules read is a failed read. An offline read counts nothing.
- [x] Add `ci_wait` to `ciwait.Limits` and `retry.ci_limits`. Clean check names with `retry.clean` before any store.
- [x] Test each result, a skipped required check (accepted, not accepted, unknown merge state and then known), a skipped optional check, `allow_failure`, a wrong head and the end of `ci_wait`.
- [x] Test a head that never matches and a head that is never there: before `ci_wait` there is no result, and after it the result is `unknown`.
- [x] Test a failed check beside a check that waits for a runner (`failed`), and beside a running check (wait).
- [x] Run `python3 -m unittest tests.test_autopilot_ciwait tests.test_autopilot_retry`.

### Task 3: Keep one CI record for each commit and retry a job with no runner

**Files:**
- Create: `cli/autopilot_driver/cicommit.py`, `tests/test_autopilot_cicommit.py`
- Modify: `conductrec.py` (field `commits`), `retry.py`, `templates.py`, `driver.md` and `plugin/README.md` (Code Layout)

- [x] `commits[sha]` holds the start of `ci_wait`, the errors, the last result, the check lists and, for each job, its try number and the last counted ended job. A restart or a renewed story record keeps the entry.
- [x] Migration: when `commits[sha]` is missing and a story (or epic) `ci` record has this commit and request, take its `t` as the start of `ci_wait`. Do not take over its stored result or its errors. Read the host again to get the proof. A record with no `sha` uses the published commit.
- [x] `look(...)` does at most one read of the host, when it is due, and returns the record with its result. A final result does not change until `reset`, except by a forced read.
- [x] Add the forced read `look(..., force=True)`. It reads the same commit at once and ignores the stored final result and the time of the next read. It keeps the start of `ci_wait` and the runner tries. It cancels and restarts no job. It stores its result in `commits[sha]`.
- [x] Count a runner try with `retry` (step `runner`, cause: commit and a hash of run and job name, try id: the try number). The try number grows only when the driver asks the host for a restart.
- [x] A queued job over `runner_wait`: GitHub cancels the run only when each open job of the run waits for a runner that long. GitLab cancels that job. Read the jobs again before a cancel. Never cancel a job that runs. (In the last try, the job stays in the queue: a runner can still come. The check is `unavailable` with no cancel.)
- [x] A job that ended with no runner or cancelled: record the failed try one time (GitHub: compare `started_at` and `completed_at`; GitLab: the job id). After `runner_retry_delay`, retry it when its run ended, one job of a run in each read. (GitLab starts each job alone, also when its pipeline still runs.)
- [x] With no try left, or a refused restart, the check is `unavailable`. Write the problem record, and write `solved` when the check later passes.
- [x] Start no cancel and no restart when a check of the commit failed. A failed GitLab `allow_failure` job does not count here.
- [x] Start no cancel and no restart after `ci_wait`. A check that ended with no runner, or was cancelled, is then `unavailable`. A check that still waits or runs is `unfinished`.
- [x] Before each cancel or retry request, save an intent in `commits[sha]`: the operation, the job, the try number and what the host shows now (GitHub: `run_attempt`; GitLab: the job id). Count the try with this number, then send the request, then save the result.
- [x] With an open intent, read the host first. When it shows the effect (a cancel, a higher `run_attempt`, or a newer GitLab job of the same name), close the intent and send nothing. Else send the same request again, with the same try number. A refusal counts only when one more read shows no effect. After `ci_wait`, send nothing.
- [x] Add the crash points `cicommit.intent` and `cicommit.requested`.
- [x] Add `runner_retries`, `runner_retry_delay`, `runner_wait` and `ci_wait` to `retry.EFFECTIVE` and `retry.ABOUT`. (The common key `wait` is in `EFFECTIVE` too, because `runner_wait` uses it. `templates.py` needs no change: it reads `ABOUT`.)
- [x] Test with a fake GitHub and a fake GitLab: a job that stays queued until `unavailable`; a job that runs longer than `runner_wait` and gets no retry; a retry that gets a runner; two retries that do not; a canceled run; a copied job after a rerun; a waiting job beside a running job; the end of `ci_wait` after a restart.
- [x] Test a forced read: it replaces a final result, and it keeps the start of `ci_wait` and the try counts.
- [x] Test a kill at each crash point, for a cancel and for a retry: the host gets no second effect, and the try counts one time.
- [x] Test that no retry starts after `ci_wait`, and that a failed `allow_failure` job does not stop a runner retry.
- [x] Test the migration of an old `ci` record: the start time stays, and the old `passed` is read again.
- [x] Run `python3 -m unittest tests.test_autopilot_cicommit tests.test_autopilot_retry tests.test_autopilot_layout`.

### Task 4: Merge a story only with the proof

**Files:**
- Modify: `conductci.py`, `conductend.py`, `conductstory.py`, `conductrec.py`, `flows.py`, `epicmerge.py`
- Modify: the conductor end test files

- [x] `conductci.poll` uses `cicommit.look`. Only a remote with no host (`remotes.connect_url` gives None) has no checks. A missing tool, an unreadable URL, no request or no support is a failed read. (`look` got `since`: a stored result that permits no merge, and that is older than the wait of the story, is read again. A fix can change the checks of the same commit.)
- [x] Remove the `no_wait` path of `conductend.publish_stage`. After a publish, each story with a remote host goes to the stage `ci`, also with no request URL.
- [x] Remove the `no_wait` path of `conductci.merge_ci`. `conductend.merge_now` runs only when `commits[sha]` of the published commit permits the merge, when the epic on the host has the commit, when the remote has no host, or for a merge that is already `merging`. Else call `recheck`. This includes an old story in the stage `merge` with no proof. (The check of a fix writes no `commits[sha]` until Task 6. So a story reads its checks one more time after `fixed`.)
- [x] `failed` starts the fix cycle, also for a check that is not required. `unavailable` uses no fix attempt.
- [x] When the `ci-failed` cycle of a story has no attempt left, ask no limit question. `conductend` gives `conductfix.handle` an `ask` that writes the problem and blocks the story with `no_proof: <sha>`. `conductfix.limit` saves `exhausted` first, so a kill repeats this block. The `merge-conflict` cycle and the epic keep their questions.
- [x] For `unavailable`, `unfinished`, `skip-refused`, `unknown` and `closed`: leave the request open, write the problem with its owner action, set the step `blocked` with `no_proof: <sha>`, and ask no question. Ask no new `ci-other` question, but still handle an old open one.
- [x] A story that is `behind` goes back to `ran`, as today, before a block for `other-head`.
- [x] Each block with `no_proof` also drops `conflicts` and `conflict_sha` in the same write (`set_step`, `drop`). So `conductend.ended` and `all_ended` become true for a repaired conflict. Keep `strict` in `commits[sha]`, so later reads still need a known merge state.
- [x] When each story ended and before the epic gate, do the last look (`conductend.last_look`): one forced read of the commit of each `no_proof` story with no mark.
- [x] Write the mark only after `look` stored the result. A kill before the mark reads again. An offline read gets no mark. (The record has the new field `offline`. An offline look holds the epic gate until the network is back. A look that finds checks that run again inside `ci_wait` holds it too.)
- [x] Merge each `no_proof` story whose stored result permits the merge, also one that has the mark already. So a kill between the mark and the merge loses nothing. (When `design merge` refuses such a story, the driver writes a problem, removes `no_proof` and asks nothing.)
- [x] After a merge of the last look, write `solved` for the problem of the story (`retry.solved`). `last_look` also does this for each `done` story with an open proof problem, so a kill after the merge loses nothing.
- [x] When the last look merged a story, do not run the epic gate in this pass. End the pass. The next pass reads `flow.json` again, and `advance` starts the dependents that `finish_merge` queued. Run the gate only when `all_ended` is true again.
- [x] `epicmerge.check_run` accepts a `no_proof` story only with the checked commit of the conductor. The manual `design merge` still refuses it. A merge and a requeue remove `no_proof`.
- [x] `Try again` of the owner resets the CI record of the commit. An answer of a timer does not.
- [x] Test: a failed optional check; a head that is not the recorded commit; a missing host tool that merges nothing; a blocked story beside an independent story that still merges, with its dependents; a last read that finds the proof.
- [x] Test the merge with skips: an accepted required skip merges, a refused required skip does not merge, and an optional skip merges.
- [x] Test: a publish with a missing tool merges nothing; a repaired conflict with no proof ends the stories; spent fix attempts block the story with a problem and no question.
- [x] Test a last look that finds the proof: the problem is `solved`, and the dependent stories run before the epic gate.
- [x] Test a kill between the stored result and the mark, and a kill between the mark and the merge. After the restart, the story merges one time, and `ci_wait` and the runner tries do not start again.
- [x] Run `python3 -m unittest tests.test_autopilot_cicommit tests.test_autopilot_conductor_end tests.test_autopilot_conductor_end_git tests.test_autopilot_conductor_fix`.

### Task 5: Let the conductor merge the resolution of a conflict

**Files:**
- Modify: `decidejob.py`, `conductfix.py`, `decide.py`, `decidecheck.py`, `conductend.py`, `data/decision-model.md`
- Modify: the decision and fix test files

- [x] Remove `design merge` from the commands of `merge-conflict`, from its event text and from `data/decision-model.md`.
- [x] At the first start, keep the published commit of the story and the head of the epic branch in the decision record. (`story_sha` and `epic_head`. `story_sha` is the published commit that conflicted. So a later attempt can use a resolution that an earlier attempt published already.)
- [x] `fixed` needs: a new published commit, the recorded epic head inside it, and no open merge in the story worktree. A story that is `done` already also passes.
- [x] An old record with no start facts needs the same proof. The published commit is not `conflict_sha` (the story commit that conflicted). It contains the head that the epic branch has now, and no merge is open.
- [x] After `fixed`, call `recheck`: a new CI record, the CI wait, the proof and then `design merge`. (The fix cycle ends before the merge. So a new conflict gets its own cycle, also on a remote with no host, where no checks run.)
- [x] Test: a resolution that merges only after its checks; a resolution with failed checks; a resolution with no published commit; an open merge; an old record whose new commit does not contain the epic head.
- [x] Run the changed decision and conductor fix test files.

### Task 6: Use the same wait for a fix check and for the final request

**Files:**
- Modify: `decidecheck.py`, `decide.py`, `decidejob.py`, `epicready.py`, `conductepic.py`, `conductci.py`, `cicommit.py`, `retry.py`
- Modify: `tests/test_autopilot_epic_ready.py`, the epic and fix test files

- [x] `checks_pass` reads through `cicommit.look`. `closed`, `unavailable`, `unfinished`, `skip-refused` and `unknown` need the user and start no attempt. So host reads that are used up during a fix use no more fix attempts. (A result counts only when it was read `POLL_S` or more after the end of the model: the host can still show the old checks.)
- [x] Replace `decidejob.CHECK_WAIT_S` with the time that is left of `ci_wait` for the commit. The time of an open decision counts in it.
- [x] `epicready.read` uses the same record. A missing proof asks `epic-user` and writes the problem. With no `gh` or `glab`, the request is not `ready`. Then remove `conductci.no_wait`, which has no caller left. (`conductasks.write_problem` writes the problem for a story and for the final request. A final request that can merge writes `solved`.)
- [x] Keep the rule of `epicready.reopen` with the common record. A stored result that permits the merge is not final while the merge state is not `clean` or `conflict`. `look` reads again after `host_retry_delay` and keeps the start of `ci_wait`. Each such read counts as a failed read, so the result ends as `unknown`.
- [x] Count the new heads that come only from a base merge. Do not count the `merged` answers of `epicsync.sync`: a kill after the merge loses one. Count in Git the base merge commits of `epicsync` at the top of the first-parent chain of `epic/<slug>`. Stop at the first other commit, or at the head in the record field `epic.base_since`.
- [x] After the common `retries`, sync the base no more and judge the last head. A fix and `Try again` set `base_since`, so the count starts again. (The branch is still pushed, so a kill after the last merge loses nothing. One note tells that the driver judges the last head.)
- [x] Test: the end of `ci_wait` in a fix check and after a restart; a final request with a required check that never runs; the limit of base heads.
- [x] Test: host reads used up during a fix start no new attempt; a passed result with an unknown merge state is read again; a kill at `epic-sync.merged` still counts that base merge.
- [x] Run `python3 -m unittest tests.test_autopilot_epic_ready tests.test_autopilot_conductor_epic tests.test_autopilot_conductor_fix tests.test_autopilot_epic_scenario`.

### Task 7: Show the checks that did not pass in the report

**Files:**
- Modify: `report.py`, `termreport.py`, `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_report.py`, `tests/test_autopilot_termwatch.py`

- [x] `report.report_data` gives the data for each story and for the final request with skipped checks, permitted failures and checks that did not run, and says if a check is required. (The field `checks`: one row for each check, with `story`, `pr`, `name`, `state` and `required`. The final request has the story `epic`. The rows of `driver.md` and `report.md` name the field.)
- [x] `termreport.render` shows one line for each of them. Clean each check name with `plain`. Never show a skipped check as passed. (Its own part "Checks that did not pass", after the pull requests, only when there is such a check.)
- [x] Test a skipped required and a skipped optional check in the data and in the terminal report.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_end tests.test_autopilot_report tests.test_autopilot_termwatch tests.test_autopilot_epic_stage`.

### Task 8: Update the documentation

**Files:**
- Modify: `AGENTS.md`, `plugin/skills/autopilot/references/driver.md`, the plugin version files
- Create: `docs/backlog/20261223-autopilot-epic-on-a-host-with-no-gh-or-glab.md`
- Modify: `docs/backlog/README.md`, `tests/test_autopilot_layout.py`

- [x] Replace the merge rules in `AGENTS.md` with the proof before a story merge.
- [x] Rewrite "The CI Wait" and "The End Stages" in `driver.md`, with the host table of this plan. Update "The Retry Limits" and the merge-conflict text.
- [x] `test_an_epic_does_not_start_with_no_request_tool` in `tests/test_autopilot_layout.py` requires the old text of the path with no CI wait and no pull request. Change that assertion to the new rule: a tool that goes away after the start of the epic merges nothing. Keep the assertions about the refusal of `design start`.
- [x] Add the backlog item for a host with no `gh` or `glab` support, with its index line. (The older item `20261210-autopilot-design-start-needs-gh.md` described the removed path, so its text changed too.)
- [x] Raise the plugin version to the next free one in each place that `AGENTS.md` names. (2.7.0: the branch of story 2 has 2.6.0 already. `plugin/README.md` has a new part "What Is New in 2.7.0".)
- [x] Run `python3 -m unittest tests.test_agents_md tests.test_autopilot_layout tests.test_release_versions tests.test_backlog_items` and `python3 scripts/validate_plugins.py`.

### Task 9: Verify acceptance criteria

- [x] Check that each "Done when" case of Story 3 has a test with a fake GitHub or a fake GitLab. (The skip, another head and a missing host tool had no full test with a fake GitLab. `tests/test_autopilot_cicommit.py` has them now for the two hosts.)
- [x] Add each new test file that waits for real processes to `INTEGRATION` in `scripts/run_tests.py`, with its reason. (No new file needs it. `test_autopilot_cicommit` starts no process, and `test_autopilot_cihost` starts a few short calls of the fake `gh` and `glab`.)
- [x] Run `python3 scripts/run_tests.py` (the unit run) and each changed integration test file. (The two changed integration files pass. In the unit run, 1792 tests ran and 2 failed under a load of 45 to 105 from other work: `test_the_real_cli_answers_through_the_hook` and `test_a_file_that_hangs_shows_its_log`. This plan changes no code of them. Each one passes with a longer time limit in a copy, and each one has a backlog item.)

## Post-Completion

- CI runs the full suite on the pull request.
- No agent has checked the GitLab fields that need project access. Check them on a real GitLab project.

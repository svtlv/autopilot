# Keep the conductor alive when a decision record cannot be read

## Overview

This plan is Story 2 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

A decision record (`decisions/<id>/decision.json`) can be missing or damaged. Today `decide.read_record` raises, so one bad read ends the whole conductor. This plan makes each read of a past decision safe.

The driver reads a failed record again with the common rule (step `record`). Then it asks the state mirror for this one record. With no valid copy, it recovers one time from the saved job file. The other stories go on in each case.

## Context

- Records and jobs: `decidestore.py`, `decide.py`, `decidejob.py`, `decidecheck.py`, `decidebudget.py`, `decidetries.py`, `decidelaunch.py`, all in `cli/autopilot_driver/`
- Mirror and retry: `mirror.py` (`missing`, `lost`, `NESTED`), `retry.py` (step `record`, `EFFECTIVE`, `ABOUT`)
- Callers of `decide.advance`: `conductprompt.py`, `conductfix.py`, `conductfail.py`, `changerun.py`, `changeresume.py`, `simpledecide.py`, `conductor.py` (the design check), `decidecli.py`
- Consumers of the fix results: `conductend.py`, `conductepic.py`
- Other job writer: `decidelegacy.rewrite_job`. Change batch: `changeapply.py` (`route`, `holds`).
- Stop path: `conductstop.py`. With no question, `stop_story` stops the whole flow for the SIMPLE story, the epic story and no story.
- Review findings: `supervisor/prompts.py` (`review`), `supervisor/scan.py` (`review_findings`)
- Module limit: 600 lines. `decide.py` has 597, `conductprompt.py` 582 and `changerun.py` 581.
- Dependencies: story 1 is merged into the epic branch, not into `master`.

## Decisions of this plan

| # | Question | Answer |
|---|---|---|
| 4 | How long can the review findings section be? | 100,000 characters of all findings together, ids and full texts. A longer list is not available. The driver never gives a part of it. |
| user | A lost record of `run-failed`, `ci-failed`, `merge-conflict`, `plan-change` or `design-format`, with no mirror copy? | The same rule as for a review: one new decision from the saved job, then block the story. |

Other decisions:

- The source of a recovery is `decisions/<id>/job.md`. The mirror keeps it. It holds the event, the ids and the event text.
- A missing `job.md` does not show that the source review is gone. For a prompt event, the caller gives the source from its session and its open prompt.
- A new section `## The State at the Start` of `job.md` holds the published commit (`ci-failed`, `merge-conflict`) or the plan hash (`plan-change`). For `ci-failed` of the epic, it holds the pushed head of `epic/<slug>`. The recovery compares it with the real state.
- No decision id comes a second time, also when a complete decision folder is lost: `decidestore.next_id` also reads the refs of the flow log. Else a caller could follow the decision of another story.
- A recovered decision gets a new id. The pointer file `decisions/<id>/replaced.json` links the old id to it. `decide.advance(ref)` follows the pointer before it reads the old record.
- The new record has the field `recovery` (the old ref), from its first save. Only this field identifies a replacement. `newest_decision` skips such a record.
- A record with `recovery` that settles `gave-up` is `unrecovered`, also for a reason of `decidecheck.REFUTED`. `decide` asks no driver question for it. When nobody needs its result (`abandoned`), it ends as `closed`. The reasons of `NEEDS_USER` and `NOT_FINAL` keep the path of today.
- `decisions/<id>/starts.json` keeps the counted starts of a decision and its story. So the story budget also counts a record that cannot be read. The story of a prompt comes from its session at the start, because that session can be gone later.
- A plan or design session with no records, also in the mirror, is a session that ended with no result. It gets the driver question of today, which blocks a story of `steps` when nobody answers (Task 6).
- The read retry uses `retry` step `record`, cause = decision id. The keys are `record_retries` (default 2) and `record_retry_delay` (default 5m). A read that works removes the tries.
- New modules: `decidelost.py` (the failed read and the recovery) and `decideask.py` (the driver question, moved out of `decide.py`).
- One more new module: `sessionstop.py`. It holds the stop rules that `conductheal.stop_old` and the recovery share.
- The problem of a `closed` end is marked solved at once, because the owner has nothing to do. An open problem would keep the final pull request a draft.
- A decision folder with no access takes no pointer. The view stays `unreadable`, and the owner gets one open problem of the class `record` until the access is back.
- A kill can leave the new decision with no start. The next pass of the recovery starts that same decision.
- The pointer keeps `abandoned: true` when a caller needs no result. A later pass with no `abandon` then also ends as `closed`.
- An `unrecovered` view names an old model that can still run in `session`. A caller starts no new model while it lives (Task 5).
- A finding with no text makes the whole list not available. When the prompt is closed or its session is gone, the event text says if the prompt was the findings question (`decidejob.read_findings`).
- A decision with no story, the SIMPLE story and the epic story are never blocked. They get one driver question with the options of today and no timer. Story 8 gives it an end. The SIMPLE story has two exceptions: a change request is refused, and a review prompt with no decision start left takes its fixed answer.

## Design

### The new views of `decide.advance`

| State | Meaning | The caller does |
|---|---|---|
| `unreadable` | The record cannot be read yet. | It waits. A model can still run. |
| `closed` | The work is done, or nobody needs it. | It records nothing more and goes on. It never stops a story. |
| `unrecovered` | The recovery ended with no result. | It blocks a story of `steps`. Else it asks the driver question. |

**Note:** the state `lost` keeps its meaning of today: a lost model session.

Each new view has the keys `id`, `ref`, `flow`, `event`, `subject`, `story`, `state`, `outcome`, `qid`, `driver_question`, `session`, `problem`, `abandoned` and `starts`. An unknown value is `None`, `{}` or `[]`. `session` is the newest session of the old ref that can still run.

### The read of a past decision

```
advance(ref) ─▶ restore a missing replaced.json from the mirror
                   ▼
                pointer `replaced`? ──yes──▶ follow it
                   │ no
                   ▼
             read decision.json ──valid──▶ today's path
                   │ missing, damaged or no access
                   ▼
             count a try (step record), only when its delay is over
                   ├─ tries left ─▶ `unreadable`
                   ▼ spent
             missing or damaged, and a valid mirror copy? ──yes──▶ restore it, today's path
                   │ no
                   ▼
             recover
```
**Note:** a failed read ends only this pass of one decision. The conductor never raises for it.

### The recovery, one time for each record

```
recover(old)
   │
   ├─ pointer `pending`, and a decision with `recovery` = old? ─▶ pointer `replaced`, follow it
   ▼
pointer `pending` (from now, no old session can resume)
   ▼
end the old model sessions
   │   not possible: count a try ─▶ `unreadable`; spent ─▶ problem, `unrecovered`
   ├─ old record readable again? ──────────▶ pointer `old`, use it
   ▼
cancel their questions and the old driver question (not possible: as above)
   ├─ the caller abandons ─────────────────▶ problem, `closed`
   ├─ the user gave a stop answer to one ──▶ problem, `unrecovered` with that question: the flow stops
   ├─ the real state shows the work done ──▶ problem, `closed`
   │   lookup failed: count a try ─▶ `unreadable`; spent ─▶ problem, `unrecovered`
   ├─ an answer waits in the inbox ────────▶ `unreadable`
   ├─ no source: no job.md, and no open prompt ─▶ problem, `unrecovered`
   ├─ no decision start is left ───────────▶ problem, `unrecovered`
   ├─ old record readable again? ──────────▶ pointer `old`, use it
   ▼
decide.start(recovery=old) ─▶ pointer `replaced`
         └─ no result of the new decision ─▶ `unrecovered`
```
**Note:** `closed` means "go on". `unrecovered` never guesses an answer. The old sessions stop before each end.

### When is the work done already?

| Event | Real state that gives `closed` |
|---|---|
| `design-prompt`, `plan-prompt`, `review-choice` | The session does not wait on the prompt. A session that is gone is a source that is gone. |
| `run-failed` | A newer run of the story is alive or done (`decidecheck.newer_run`). |
| `ci-failed` | The story is merged, or the published commit differs from the job. For the epic: the pushed head of `epic/<slug>` differs. |
| `merge-conflict` | `decidecheck.merged` is true (epic: `epicstory.fixed`), or the published commit differs from the job. |
| `plan-change` | `decidecheck.plan_changed` is true, and the model finished (`decidelost.finished`): a stopped model can leave half of an edit. |
| `design-format` | `decidecheck.design_ready` is true. |

A failed remote lookup gives `unreadable`, so a later pass looks again. It counts a `record` try. When the tries are spent, the view is `unrecovered`.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before the next task.
- A test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test imports `tests/autopilot_fence.py`. A test that starts a decision uses `tests/autopilot_route.py`, a fake `claude` on `PATH` and `AUTOPILOT_LAUNCH_METHOD=popen`.
- A test sets `record_retry_delay = 0s` and `decision_retry_delay = 0s` with `autopilot_fence.limits`.
- A test of a conductor pass fakes `conductlaunch.start`. A restart is a new call with the same state folder.
- Fix a small issue inside the scope now. Record any other real issue as one file in `docs/backlog/`, and do not fix it.
- After each task, run only the test files of the changed modules.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all these tests must pass before the next task.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Read a past decision without a crash

**Files:**
- Create: `cli/autopilot_driver/decidelost.py`, `tests/test_autopilot_decision_read.py`
- Modify: `decidestore.py`, `decidebudget.py`, `decide.py`, `conductprompt.py`, `conductfix.py`, `conductend.py`, `conductepic.py`
- Modify: `scripts/run_tests.py`, `plugin/skills/autopilot/references/driver.md` (Code Layout), `plugin/README.md` (Code Layout table)

- [x] Add `decidestore.valid(rec, flow, did)`: a dict with the same `id`, `flow` and `ref`, a known `event` and `state`, a `subject` dict, a `starts` list of dicts and a `job` path. Require only fields that a 2.2.1 record also has.
- [x] Add `decidestore.read_safe(flow, did)`: `(rec, None)` for a valid record, else `(None, 'missing' | 'damaged' | 'denied')`. `damaged` is no valid JSON or no valid record. `denied` is an access error. `common.read_json` gives one default for all of them, so read the file again to find the class. It keeps the `common.on_missing` call for a lost flow folder.
- [x] Add the failed read to `decidelost`, with each state of `retry.check`. `new` and `ready`: count one failed try with id `read-<used + 1>` (`retry.failed`). `waiting`: count nothing. `trying`: fail that same try, and add no try. `spent`: count nothing, and go on to the restore and the recovery. It gives `unreadable` while tries are left.
- [x] Count the starts of a record that cannot be read. `decidestore.save` writes `decisions/<id>/starts.json` (flow, story, subject session, number of starts) before `decision.json`, with `common.write_json`.
- [x] `decidebudget.story_starts`: take the larger number of the record and `starts.json`. With no valid record, take the story from `starts.json`. With neither file, count the decision sessions whose meta names this ref.
- [x] Make both reads of `decide.advance` safe: before `record_lock` and inside it. When the inner read fails, leave the lock first, then use the same path.
- [x] `conductprompt.catch_up`: take the event from the record. With no valid record, still call `advance(abandon=True)`. So a closed prompt gets its retry and its recovery.
- [x] `conductfix`: use `read_safe` at the `decidetries.due` check. An unreadable record skips that check.
- [x] `conductfix.checked`: with a ref whose record cannot be read, return `None`. The published commit of `flow.json` is only for no decision.
- [x] `conductfix.keep_sha`: use `read_safe` inside the record lock. With no valid record, write nothing and return `False`. Then `conductfix.gave_up` returns `WAIT`, so no verified commit is lost or merged.
- [x] Each caller of `checked` (`conductend`, `conductepic`) waits on `None`, so no unverified commit merges.
- [x] Test: one short read failure gives `unreadable`; the next pass reads again; a pass during the delay counts no try; a restart counts no try two times; a `spent` entry adds no try; a failed second read inside the lock raises nothing; `checked` gives `None` for a damaged record; `keep_sha` writes nothing for a damaged record; an unreadable record still counts in the story budget; another story goes on in the same pass.
- [x] Add the test file to `INTEGRATION` in `scripts/run_tests.py` with its reason when it starts real processes. (not necessary: it starts no process of the driver)
- [x] Run `python3 -m unittest tests.test_autopilot_decision_read tests.test_autopilot_decision tests.test_autopilot_conductor_fix tests.test_autopilot_layout tests.test_run_tests`.

### Task 2: Restore one record from the mirror

**Files:**
- Modify: `mirror.py`, `decidelost.py`
- Modify: `tests/test_autopilot_decision_read.py`, `tests/test_autopilot_mirror.py`

- [x] Add `mirror.restore_record(flow, did)`. It takes the record lock, then `restore.lock`. `common.file_lock` is not reentrant, so no caller holds the record lock at this call.
- [x] Copy only when `read_safe` says `missing` or `damaged` for the target, and `decidestore.valid` accepts the copy for the same decision id. Never copy after `denied`: the target can be a good record.
- [x] Read the target again under the locks. Never write over a readable record. Keep a damaged file as `decision.json.damaged` beside the new one, with `common.atomic_write`.
- [x] Log one `recovery` note in the flow log.
- [x] Call it from `decidelost` when the `record` tries are spent, before the recovery. `mirror.missing` gives nothing while `flow.json` exists.
- [x] Test: a missing record comes back while `flow.json` exists; a damaged record comes back and the damaged file stays; a readable record stays; an access error replaces no file; a copy with another id is not used; a copy with a missing field is not used.
- [x] Run `python3 -m unittest tests.test_autopilot_decision_read tests.test_autopilot_mirror`.

### Task 3: Recover once from the saved job

**Files:**
- Create: `decideask.py`, `sessionstop.py`
- Modify: `decidejob.py`, `decide.py`, `decidestore.py`, `decidelost.py`, `decidelaunch.py`, `decidecheck.py`, `decidetries.py`, `decidelegacy.py`, `conductprompt.py`, `conductfix.py`, `conductheal.py`, `conductstop.py`, `epicstory.py`, `flows.py`
- Modify: `driver.md` (Code Layout), `plugin/README.md`
- Modify: `tests/test_autopilot_decision_read.py`, `tests/test_autopilot_decision_job.py`, `tests/test_autopilot_decision.py`

- [x] Move `question_text`, `asked_before`, `drop_questions` and `ask` to `decideask.py`, so `decide.py` stays below 600 lines.
- [x] Update `tests/test_autopilot_decision.py`: patch `decideask.ask` and `decideask.drop_questions`, not the old names in `decide`.
- [x] Add the section `## The State at the Start` to `build_job`. Add `decidejob.parse_job(text)`: event, ids, state and event text. It gives `None` for another form. A test pins the format.
- [x] Add `replaced.json` with the states `pending`, `old`, `replaced`, `closed` and `unrecovered`. It holds the event, the subject and the new ref. Write it with `common.write_json`.
- [x] Before each read of a missing `replaced.json`, call `common.on_lost(path)`. So the mirror gives the pointer back before the driver follows the old record.
- [x] Follow a `replaced` pointer in `conductfix.checked` and `conductfix.keep_sha`: they read and write the new record.
- [x] `conductprompt.catch_up`: with no valid record, take the event from `job.md`.
- [x] Give `decide.start` the argument `recovery` (the old ref). `new_record` writes it in its first save. `newest_decision` skips a record with `recovery`, so another change request with the same event and subject cannot adopt it.
- [x] Take the source from `job.md`. With no usable `job.md`, take it from the caller: `decide.advance(ref, source=...)`. `conductprompt.follow` builds it from the session and its open prompt (event, subject, `event_text`). So a missing `job.md` alone never gives a source that is gone.
- [x] Recover under the record lock of the old id, in the order of the diagram. `decide.advance` gives `start` to `decidelost` as an argument, so no import cycle exists.
- [x] With a `pending` pointer, first adopt the decision whose `recovery` is the old ref. Do this before each other check, because the replacement can have used the last start of the story.
- [x] Find the old model sessions by `decision` in their meta. Stop them with `control`, as `conductheal.stop_old` does. This comes before the checks of the source and of `abandon`.
- [x] Cancel the questions of `decision-<ref>`. Also cancel the old driver question: its sender is `driver`, and its fixed text names `decision <ref>`.
- [x] Give the two waits an end with `retry` step `record`: cause `<id>:stop` (a session does not stop) and cause `<id>:lookup` (a remote lookup fails). Use the same states as for a failed read. When spent, the view is `unrecovered` and no model starts. For a live old session, the owner action is `AP stop <session>`, and no later retry starts a model while it lives.
- [x] Apply the table "When is the work done already?" before each new start.
- [x] Before a new start for a prompt event, check the inbox with `conductanswer.prompt_state` under `watch.answer_lock`. `pending` gives `unreadable` and starts no model. Compare the prompt ids as text. Move the function down when an import cycle appears.
- [x] A quiet flow (`decide.start` gives `None`) keeps the pointer `pending` and gives `unreadable`.
- [x] A record with `recovery` that settles `gave-up` asks no question, and its view is `unrecovered`, also for a reason of `decidecheck.REFUTED`. So `conductfix.gave_up` starts no further attempt for it. The reasons of `NEEDS_USER` and `NOT_FINAL` keep the path of today.
- [x] `decidelaunch.resume_refusal` reads the pointer first, with the same restore. It refuses a session of a decision with a `pending`, `replaced`, `closed` or `unrecovered` pointer.
- [x] Each `closed` and `unrecovered` end writes one problem with `retry.problem` (class `decision`, cause = old id), with the owner action for `unrecovered`.
- [x] Test: an open prompt starts one decision that counts as a story start; a closed prompt writes one problem; `ci-failed` and `merge-conflict` with the fix pushed give `closed` and start no model; a kill between `decide.start` and the pointer `replaced` starts no second decision, also when it used the last start; the old record that comes back before the start is used; a missing `job.md` with an open prompt still starts one decision; a source that is gone gives `unrecovered`; a restart does not recover again; no old session runs at each end; a resume is refused while the pointer is `pending`; a lost `replaced.json` comes back and the old record stays inactive; an answer in the inbox starts no model; the old driver question is cancelled; a refuted result of the new decision starts no attempt; a stop or a lookup that always fails ends as `unrecovered`; a second change request does not adopt the replacement of the first one.
- [x] Run `python3 -m unittest tests.test_autopilot_decision_read tests.test_autopilot_decision_job tests.test_autopilot_decision tests.test_autopilot_conductor_fix tests.test_autopilot_layout`.

### Task 4: Give the review findings to the decision model

**Files:**
- Modify: `decidejob.py`, `decide.py`, `conductprompt.py`, `decidelost.py`, `decidelegacy.py`
- Modify: `tests/test_autopilot_decision_job.py`, `tests/test_autopilot_conductor_prompt.py`, `tests/test_autopilot_decision.py`

- [x] Give `decide.start` the argument `findings`. `None` means no section. A list means that the section is necessary.
- [x] Pass a list only for the findings question of a plan review (`review.step == 'apply'`, not a design). The reviewer pick, a clarifying question, a draft review and the events with no prompt pass `None`.
- [x] Take the findings from `prompt['review']['findings']`, else from the plan session `state.json` (`review_findings`). The recovery uses the same source.
- [x] Add the section `## Review Findings` to `build_job`: `<id> <SEVERITY>: <full text>` in a fence that the text cannot end. `bounded` never cuts it.
- [x] An empty list, or a section over 100,000 characters, raises `JobError('findings')`. Add `findings` to `NO_RETRY`. `give_up` records the blocker as a problem.
- [x] Add the findings to the `outside` text that `safe_job` checks for a secret.
- [x] `decidelegacy.rewrite_job` also builds a job. When the prompt of the plan session is a findings question, give `safe_job` all findings from that session. Unavailable findings give the reason `findings`. Put the shared read of the findings below `decidelegacy`.
- [x] Test: a real `job.md` with more than 12,000 characters of findings holds each id with its full text; the event text is still cut; a list over 100,000 characters gives no job and one problem; a secret in a finding refuses the job; a reviewer pick starts with no findings section; a rebuilt 2.2.1 review job holds each finding.
- [x] Run `python3 -m unittest tests.test_autopilot_decision_job tests.test_autopilot_conductor_prompt tests.test_autopilot_decision`.

### Task 5: Use the result in each caller

**Files:**
- Modify: `conductprompt.py`, `conductfix.py`, `conductfail.py`, `changerun.py`, `changeresume.py`, `simpledecide.py`, `conductor.py`, `decidecli.py`
- Modify: `conductend.py`, `conductepic.py`, `conductstop.py`, `decidestore.py`, `decidelost.py`
- Create: `tests/test_autopilot_decision_ends.py` (one class for each caller, over the fixture of its own test file)
- Modify: `decide.py`, `decideask.py`, `conductanswer.py`, the module rows of `driver.md`

Each caller treats `unreadable` as a wait, also with `stop` or `abandon`. It handles the two ends:

| Caller | `closed` | `unrecovered` |
|---|---|---|
| `conductprompt.follow` | `did: closed` | Story of `steps`: `did: stop` with no user, so it blocks. Else: question, then `gave_up`. |
| `conductprompt.catch_up` | Nothing | Cancel its open driver question. |
| `conductfix.handle` | New result `CLOSED` | Story of `steps`: `stop_story`. Else: question, then `gave_up`. |
| `conductfix.settled` | Ended | Ended; cancel its question. |
| `conductfail.handle` | Return `None`: follow the newer run | Story of `steps`: `stop_story`. Else: question, then `gave_up`. |
| `conductfail.catch_up` | Ended | Cancel its question. |
| `conductor.check` | Read the verdict of the epic | Question, then `format_gave_up`. |
| `changerun.change_plan` | `take`, as after `fixed` | Story of `steps`: `conductstop.block`. SIMPLE story: refuse the change. |
| `changeresume.end_decisions` | Ended | Ended; cancel its question. |
| `simpledecide.revise` | Check the plan, as after `fixed` | Question, then `gave_up`. Never a flow stop. |
| `decidecli wait` | Ends the wait | Ends the wait |

- [x] Add `decidestore.ENDED = ('settled', 'closed', 'unrecovered')` and use it where a caller asks "is it over?".
- [x] Add `decidelost.ask(ref)`: one driver question with fixed text, the options of today and no timer. The pointer keeps the qid, and the view gives it as `driver_question`. So `Try the decision again` uses the path of today.
- [x] Never call `stop_story` with no question for the SIMPLE story, the epic story or no story.
- [x] `changerun.change_plan` has no conductor. For a story of `steps`, call `conductstop.block(flow, sid, reason, by='recovery')` and return `False`. `block` uses its own fixed words for `recovery`. The next `changeapply.route` pass sees that `holds` is false, and `abandon` puts back a half edit and releases the batch. The open changes go into the story text when the user queues the story again. When `block` returns `False`, the next pass tries again.
- [x] For the SIMPLE story in a batch, do not stop the flow and ask no question. Refuse the change with `no-decision`, put the old plan back and go on, as `changerun.gave_up` does today. Never start the change again automatically.
- [x] `CLOSED` in `conductend`: for a merged story, go on. Else call `recheck`, so the new commit gets its CI wait before a merge.
- [x] `CLOSED` in `conductepic`: `merge-conflict` uses `fixed`. `ci-failed` renews the cycles with no CI record, so the gate reads the new head.
- [x] Keep `conductprompt.py` and `changerun.py` below 600 lines. Put shared caller code in `decidelost` or `conductstop`.
- [x] Test: a closed prompt gives one problem and the story is not blocked; `unrecovered` blocks one story and the others go on; the SIMPLE story gets the question and the flow does not stop; `ci-failed` with `CLOSED` waits for CI before a merge; an `unrecovered` change batch blocks its story, restores the plan and starts no model; the same case of the SIMPLE story refuses the change only; no caller waits for ever; a restart after the block starts no model.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_prompt tests.test_autopilot_conductor_fix tests.test_autopilot_conductor_fail tests.test_autopilot_conductor_end tests.test_autopilot_conductor_epic tests.test_autopilot_conductor_simple tests.test_autopilot_change_run`.

### Task 6: Tests of the whole path

**Files:**
- Modify: `tests/test_autopilot_decision_read.py`, `tests/test_autopilot_decision_ends.py`
- Modify, for the faults that these tests found: `decidestore.py`, `decide.py`, `decideask.py`, `conductprompt.py`, `conductheal.py`, `conductstory.py`, `conductor.py`, the module rows of `driver.md`

- [x] Cover each case of "Done when": a short read failure; a missing record and a damaged record that the mirror gives back while `flow.json` exists; a record that never comes back; a source review that is gone; failures that repeat after a restart of the conductor.
- [x] Each case checks that the other stories go on.
- [x] Run `python3 -m unittest tests.test_autopilot_decision_read`.

### Task 7: Limits, documentation and version

**Files:**
- Modify: `retry.py`, `AGENTS.md`, `driver.md`, `plugin/README.md`, `README.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `tests/test_release_versions.py`
- Modify, for the new version and the list of the keys: `tests/test_agents_md.py`, `tests/test_autopilot_release.py`, `tests/test_autopilot_retry.py`

- [x] Add `record_retries` and `record_retry_delay` to `retry.EFFECTIVE` and `retry.ABOUT`.
- [x] Update `AGENTS.md` (the limits in force, the rule of a decision that cannot be read) and `driver.md` ("The Decision Model", the views, the pointer and `starts.json`).
- [x] Raise the plugin version to 2.6.0 in each place that `AGENTS.md` names.
- [x] Run `python3 -m unittest tests.test_autopilot_retry tests.test_autopilot_layout tests.test_release_versions tests.test_agents_md tests.test_backlog_items`.

### Task 8: Verify acceptance criteria

- [x] Check the "Done when" list of Story 2, item by item.
- [x] Check that each changed module has 600 lines or fewer.
- [x] Run `python3 scripts/run_tests.py` once. (1740 tests in 101 files. Two tests failed under a high load of the machine only; each one passed when it ran again. Both have a backlog item.)
- [x] Run `python3 scripts/validate_plugins.py`.

### Task 9: Update documentation

- [x] Check that `driver.md`, `AGENTS.md` and `plugin/README.md` name `decidelost`, `decideask`, the new keys and the findings section.
- [x] Check that "Decisions of this plan" still agrees with the code. (Three entries were not complete. They now agree, and so does the diagram of the recovery.)

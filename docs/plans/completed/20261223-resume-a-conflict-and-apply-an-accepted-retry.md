# Resume a conflict and apply an accepted retry

## Overview

This is story 4 of the epic `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

After this story:

- A story continues at its first stage that is not complete.
- The driver keeps or saves an open merge. It does not lose staged work.
- A blocked story with a conflict does not hold the end of the epic.
- An answer to a fix question gets an attempt, also after the last attempt.

```
queued again
     │
     ▼
run done, and no open change? ──no──▶ save an open merge ──▶ new plan, new run
     │ yes
     ▼
open the worktree ──▶ publish ──▶ checks ──▶ design merge ──▶ done
                                                 │ conflict
                                                 ▼
                                            fix attempt
```
**Note:** each stage does nothing when the real state shows that it is complete. With an open merge of the epic branch, a fix attempt comes before the publish.

### Choices of this plan

| Point | Choice |
|---|---|
| The "test result" of a commit | The CI result of that exact commit. The driver keeps only `passed`. |
| A queued story with an open change request | It gets a new plan and a new run, as today. A resume would lose the change. |
| Saved merge work | The driver puts it back before the next attempt. It restores a conflict file only when its three Git stages are the same. It restores another file only when its entries in both merge parents are the same. |
| Extra decision starts | The decision record holds the grant. Granted starts do not count in the story budget. |
| The driver continues a timed-out fix | The fix cycle stays. It gets no new attempts. |

## Context

- Files involved:
  - `cli/autopilot_driver/`: `flows.py`, `flowdone.py`, `epicmerge.py`, `epicsync.py`, `conductstop.py`, `conductend.py`, `conductci.py`, `conductfix.py`, `conductstory.py`, `conductepic.py`, `conductrec.py`, `conductpush.py`, `decide.py`, `decidebudget.py`, `decidecheck.py`, `retry.py`, `mirror.py`
  - New: `cli/autopilot_driver/openmerge.py`, `cli/autopilot_driver/conductprogress.py`
  - `cli/autopilot_driver/data/decision-model.md`
  - `plugin/skills/autopilot/references/driver.md`, the version files, `AGENTS.md`, `docs/backlog/`
- Related patterns:
  - The story record in `conductor.json` (`conductrec.update_story`) holds the state across a restart.
  - `retry.start`, `retry.failed`, `retry.problem` and `retry.solved` hold the common rule.
  - `common.atomic_write` and `write_json` write state. `mirror.NESTED` mirrors a folder of subfolders.
- Dependencies: story 1 (merged). No external library.
- Story 3 can run at the same time. It changes `conductci.py`, `conductend.py` and `decision-model.md`. Keep each edit small.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before you start the next task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- A test uses a fake host, a fake runner and a fake model. It starts no real CI job and opens no real pull request.
- A smoke command sets the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.
- Put a new test file that uses real Git repositories or processes into `INTEGRATION` in `scripts/run_tests.py`, with its reason.
- Add each new module to the diagram and the table of "Code Layout" in `driver.md`, in the same task.
- Fix a small issue inside the scope now. Record each other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Keep an active conflict and a saved conflict apart

**Files:**
- Modify: `cli/autopilot_driver/flows.py`, `cli/autopilot_driver/flowdone.py`, `cli/autopilot_driver/conductstop.py`, `cli/autopilot_driver/epicmerge.py`, `cli/autopilot_driver/conductend.py`, `cli/autopilot_driver/conductci.py`
- Modify: `tests/test_autopilot_flows.py`, `tests/test_autopilot_conductor_stop.py`, `tests/test_autopilot_conductor_end.py`

- [x] In `flows.set_step`, move `conflicts` and `conflict_sha` to `saved_conflict` when a story becomes `blocked` or `failed`. Use one write. Do not move a new conflict that the same call sets.
- [x] In `flows.set_step`, move `saved_conflict` back when the story becomes `queued`.
- [x] Remove `conductstop.DROPPED` and the `drop` parameter of `set_step`.
- [x] In `epicmerge.check_run`, accept a `blocked` story with a `saved_conflict` when its published commit is not the saved commit.
- [x] In `epicmerge.finish_merge`, remove `saved_conflict`.
- [x] Add `saved_conflict` to `flows.STATUS_STEP_KEYS`.
- [x] In `flows.set_step`, do not remove an active `conflicts` or `conflict_sha` when the story becomes `queued`.
- [x] Change `flowdone.conflicted`: it is true for active `conflicts` in a `blocked`, `queued`, `planning`, `running` or `merging` story. It still reads only the active fields.
- [x] Use this check for the strict CI read (`conductend.ci_stage`, `decidecheck`), `conductci.merge_ci` and `merge_stage`.
- [x] In `epicmerge.check_run`, refuse the conflicted commit for each story that this check names, not only for a `blocked` story.
- [x] Write tests: a queued and a running story with a restored conflict read CI strictly and wait for new checks.
- [x] Write tests: a timer block saves the conflict, `conductend.all_ended` is true, and a requeue moves the conflict back.
- [x] Write a test: `design merge` takes a later published resolution of a blocked story.
- [x] Run `python3 -m unittest tests.test_autopilot_flows tests.test_autopilot_conductor_stop tests.test_autopilot_conductor_end`. All tests must pass before task 2.

### Task 2: Continue or save an open merge

**Files:**
- Create: `cli/autopilot_driver/openmerge.py`, `tests/test_autopilot_openmerge.py`
- Modify: `cli/autopilot_driver/epicmerge.py`, `cli/autopilot_driver/epicsync.py`, `cli/autopilot_driver/conductpush.py`, `cli/autopilot_driver/conductend.py`, `cli/autopilot_driver/conductstory.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/conductfix.py`, `cli/autopilot_driver/mirror.py`, `cli/autopilot_driver/data/decision-model.md`, `plugin/skills/autopilot/references/driver.md`, `scripts/run_tests.py`
- Modify: `tests/test_autopilot_layout.py`, `tests/test_autopilot_epic_sync.py`, `tests/test_autopilot_conductor_end.py`

The rules for an open merge:

| Worktree | Open merge | Action |
|---|---|---|
| Story | A commit of the epic branch | Keep it. |
| Story | Other | Save it, then abort it. |
| Integration | A story merge, also a partly resolved one | Save it, then abort it. The open merge journal stays at its `merge` step and runs the merge again. |
| Integration | The base, and the fix cycle can continue | Keep it. The story merge waits. |
| Integration | The base with no attempt left, or an unknown merge | Save it, then abort it. |

- [x] In `openmerge`, read the merge head, the open files and the resolved files (`git ls-files --resolve-undo`).
- [x] Read the full index also: `--resolve-undo` does not show a staged change of a file with no conflict. Save each path that differs from `HEAD`, with its content and file mode, and each deletion.
- [x] Save `merge.json` and the file contents in `<flow folder>/merges/<owner>-<start commit>-<merge head>/`. The owner is the story id or `epic`, which names the worktree. The start commit is `HEAD`. Add `merges` to `mirror.NESTED`.
- [x] Put the kind of the merge (`base`, `story` or `other`) into `merge.json`. Never replace a verified save: add a number to a name that exists.
- [x] When a story merge continues after a save, name the save folder in the event text of its `merge-conflict` attempt.
- [x] Verify the saved copy before the abort. When the save fails, do not abort. Raise an error that names the files.
- [x] For a failed save, write a problem with `retry.problem` that names the files.
- [x] Restore: start the merge of the saved head. Restore each conflict file whose Git stages are the same. Restore each other staged file, mode and deletion when its entries in both merge parents are the same. Name each other saved file.
- [x] Replace both calls of `epicmerge.abort_leftover` with the rules of `openmerge`. Remove `abort_leftover`.
- [x] Remove `abort_leftover` from the list of names in `tests/test_autopilot_layout.py`.
- [x] Use the same save-then-abort function in `epicmerge.merge_commit` and `epicsync.merge_base`. They do not call `git merge --abort` directly.
- [x] In `decision-model.md`, event `merge-conflict`, steps 6 and 8: remove `git merge --abort`. The model leaves the merge open with its staged files, and `openmerge` applies the rules.
- [x] In the same event, tell the model to continue an open merge and to read the saved files.
- [x] Return a "waits" result from `conductpush.merge_story` when the base merge must continue first. `merge_now` asks no question for it.
- [x] Story merges also wait while the `merge-conflict` cycle of the epic is open, also after the model committed the merge. The cycle is open while it has a used attempt and is not `exhausted`. Apply this to `design merge` of a model too.
- [x] In `conductstory.conduct`, run the `merge-conflict` cycle of the epic until it ends. Do not ask the limit question there.
- [x] Add a `prepare` callable to `conductfix.handle`. It runs before a new attempt starts.
- [x] Use `prepare` in `conductepic.cycle` to restore the saved work of a `base` or `other` merge of the integration worktree. Name the restored files in the event text.
- [x] Use `prepare` in `conductend.fix` to restore the newest save of the story in its worktree, before its next fix attempt. Name the restored files and the save folder in the event text.
- [x] Do not restore over an open merge. Mark a restored save, and do not restore it again.
- [x] Write tests with real Git: an open merge with staged changes in the story worktree stays.
- [x] Write tests with real Git: the driver saves, aborts and restores an open merge in the integration worktree.
- [x] Write tests: a killed story merge runs again, a base merge makes the story merge wait, and a failed save aborts nothing.
- [x] Write tests with real Git: a staged change of a file with no conflict, a mode change and a deletion survive a save and a restore.
- [x] Write tests: two story worktrees with the same merge head keep two saves, and the next story fix attempt restores its save.
- [x] Write tests: a partly resolved story merge is saved and its journal continues. A story merge waits for a committed base fix that did not end.
- [x] Run `python3 -m unittest tests.test_autopilot_openmerge tests.test_autopilot_conductor_end_git tests.test_autopilot_conductor_end tests.test_autopilot_epic_sync tests.test_autopilot_layout`. All tests must pass before task 3.

### Task 3: Record the stage progress and continue after a timeout

**Files:**
- Create: `cli/autopilot_driver/conductprogress.py`, `tests/test_autopilot_conductor_resume.py`
- Modify: `cli/autopilot_driver/conductrec.py`, `cli/autopilot_driver/conductend.py`, `cli/autopilot_driver/conductci.py`, `cli/autopilot_driver/conductfix.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/decide.py`, `cli/autopilot_driver/decidecheck.py`, `plugin/skills/autopilot/references/driver.md`, `scripts/run_tests.py`
- Modify: `tests/test_autopilot_decide.py`, `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_conductor_fix.py`

- [x] Add the field `progress` to `STORY_DEFAULTS`: `conflict` (story commit and epic commit), `publish`, `tests` (commit and result) and `merge`.
- [x] Write each entry at its end stage, with the commit that the driver verified. `renewed` does not remove `progress`.
- [x] In `conductprogress`, check four facts separately: the local merge, the test result, the head of the request and the epic branch.
- [x] Give the first stage that is not complete: a fix attempt, `ran`, `ci` or `merge`.
- [x] When a fix decision gave up, check these facts before the driver waits for its question.
- [x] Check these facts also in `decide.after_end`, before it starts a new model, with a delay or with no delay. Keep `conductprogress` below `decide` in the imports.
- [x] When the commit of the fix is there, `after_end` starts no model. It settles the decision `gave-up` with the class `committed`. Add the class to `decidecheck.NO_QUESTION`. `conductfix.gave_up` handles this class before it reads a question, and does the next step.
- [x] When the commit of the fix is there, cancel the question. Go to `ran` with the same fix cycle, and record the used decision in the entry (`taken`).
- [x] In `conductci.poll`, compare the head that the host shows with the recorded `sha`. With another head, the result is `pending`. `ci_stage` then checks `conductpush.behind`, so a hand push still goes to `ran`.
- [x] Save a result in `progress.tests` only when the two commits are equal. With no head from the host, use the result as today, but do not save it.
- [x] `publish_again` and `recheck` keep the fix cycle and its used attempts in a recovery (`taken` is set). They write only the new CI record. `conductfix.handle` then counts the `taken` decision as used and starts the next attempt.
- [x] In `merge_stage`, try the merge first for a `taken` decision. A new conflict starts the next attempt of the same cycle.
- [x] For the epic, push a committed merge that the model did not push.
- [x] Use a kept `passed` result only for the same commit and the same request. Each other commit gets a new CI wait.
- [x] Write tests: a timeout between the local commit and the publish, and a timeout between the publish and the merge.
- [x] Write tests: a new commit does not use the old test result, and a restart continues at the same stage.
- [x] Write tests: a completed fix gets no automatic model retry, and a result of another host head is not saved.
- [x] Write a test: a recovery through `publish_again` and `recheck` keeps the cycle and its used attempts.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_resume tests.test_autopilot_conductor_fix tests.test_autopilot_conductor_end tests.test_autopilot_decide tests.test_autopilot_layout`. All tests must pass before task 4.

### Task 4: Continue a queued story whose run is done

**Files:**
- Create: `cli/autopilot_driver/conductstart.py` (`begin` and the stage `worktree` moved there from `conductstory.py`, which was over the limit of 600 lines)
- Modify: `cli/autopilot_driver/conductstory.py`, `cli/autopilot_driver/conductrec.py`, `tests/test_autopilot_conductor_resume.py`, `tests/test_autopilot_conductor_story.py`, `tests/test_autopilot_conductor_end.py`

- [x] A story can resume when its newest run session is `done` and it has no open change request.
- [x] In `conductstory.begin`, keep `plan_session`, `plan_file` and `run_session` for such a story. Mark it with `resume` in its record.
- [x] In the stage `worktree`, open the worktree, set the story to `running` and go to the stage `ran`. Start no plan and no run.
- [x] Make this safe after a kill between `open_step` and the state change.
- [x] Before the stage `ran`, check the story worktree for an open merge. Never publish over an open merge.
- [x] With an open merge of the epic branch, keep it and go to the stage `merge`. Set `conflicts` (the files of the merge) and `conflict_sha` (the published commit), so a `merge-conflict` attempt finishes it.
- [x] With another open merge, save and abort it with `openmerge`, then go to `ran`. When the save fails, ask the question `worktree`.
- [x] Update `test_a_requeue_waits_for_a_model_that_cannot_be_stopped` in `tests/test_autopilot_conductor_end.py`. After the model stops, it expects a resume of the completed run, not a new plan.
- [x] Write tests: a resume with an open merge publishes nothing before the merge ends.
- [x] For a story that needs new work, save and abort an open merge in its worktree first. When the save fails, ask the question `worktree`.
- [x] Write tests: a requeue keeps the sessions and starts no new plan or run.
- [x] Write a test: a timer blocks a conflict, a later tested publish resolves it, and the story merges.
- [x] Write tests: a failed run gets a new plan, and a new plan never starts on an open merge.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_resume tests.test_autopilot_conductor_story tests.test_autopilot_conductor_end`. All tests must pass before task 5.

### Task 5: Apply an accepted retry and use the common rule for fix attempts

**Files:**
- Create: `cli/autopilot_driver/fixtries.py` (the retry entry, the grant, the allowance and the problem of a fix cycle; `conductfix.py` would be over the limit of 600 lines with them)
- Modify: `cli/autopilot_driver/conductfix.py`, `cli/autopilot_driver/conductrec.py`, `cli/autopilot_driver/conductstart.py` (`begin` moved there in task 4), `cli/autopilot_driver/conductend.py`, `cli/autopilot_driver/conductepic.py`, `cli/autopilot_driver/decide.py`, `cli/autopilot_driver/decidebudget.py`, `cli/autopilot_driver/retry.py`
- Modify: `tests/test_autopilot_conductor_fix.py`, `tests/test_autopilot_conductor_stop.py`, `tests/test_autopilot_conductor_epic.py`, `tests/test_autopilot_decision.py` (the class `StoryBudget` tests `decidebudget`)
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/README.md`, `AGENTS.md` (the layout tests check the new module and the limits in force)

| Answer | No attempt left | No decision start left |
|---|---|---|
| Owner | One more attempt | Add the starts of this one attempt |
| Timer | One more attempt, one time for each event | No attempt |

- [x] Pass the author of the answer (`conductanswer.by_of`) to the next attempt: from a model question, from `Try the decision again` and from `Try again`.
- [x] In `conductfix.begin`, look for an existing decision before the limit check.
- [x] In `conductepic.wait_epic`, apply the same rule to `Try again` of the final request: pass the author and the question id to the next attempt, not only `renew`.
- [x] Add the field `allowance` to the story record: `{event: question id}`. Write it before the decision starts.
- [x] In the same write, put the pending grant (question id and author) into the cycle entry. Do this before the driver clears the question. Remove it when the ref of the decision is saved.
- [x] Put the question id into the decision record. An allowance is used only when a decision with its question id exists. After a restart with no such decision, start the attempt for the same question id.
- [x] A new cycle keeps `allowance`. A requeue of the owner clears it in `conductstart.begin`.
- [x] Add `grant` to `decide.start` and to the decision record. Use `1 + decision_retries` for an owner answer with no start left.
- [x] In `decidebudget`, do not count granted starts. `has_start` permits the starts of the grant.
- [x] Use one `retry` entry of the step `fix` for each cycle: the subject is the story, the cause is `<event>:<base>`, and the try id is the decision ref.
- [x] Call `retry.start` when the driver starts or finds the decision. For an old cycle with no entry, give its earlier refs as `earlier`.
- [x] Call `retry.failed` when the decision ends with no good fix: gave up, asked, refuted, or the checks fail again.
- [x] Let the view of the entry control the next attempt. It replaces the count check in `conductfix.begin`.

| View | Next attempt |
|---|---|
| `new`, `ready` | Start it. |
| `waiting` | Wait until `next`. The delay is `fix_retry_delay`. |
| `spent` | Start it only with a grant. Else ask the limit question. |

- [x] Add `fix_retry_delay` to `retry.EFFECTIVE`.
- [x] When the view is `spent` and there is no grant, write the problem `fix:<story>:<cause>` with `retry.problem`.
- [x] When the driver verifies a fix, call `retry.succeed` for the entry. Call `retry.solved` for each open `fix` problem of this story and event.
- [x] Update the fixture `EndTimer.limit_question` in `tests/test_autopilot_conductor_stop.py`. Use a wrong `fixed` outcome to use the attempts, not owner `Try the decision again` answers.
- [x] Write tests: an accepted retry after the last attempt, and an owner answer with no start left.
- [x] Write tests: the delay, the exhaustion and the success of the `fix` entry, and a retry answer for the final request.
- [x] Write a test: a kill between the allowance write and the decision start gives the attempt one time.
- [x] Write tests: a timer answer gives one extra attempt only, also after a new cycle and a restart.
- [x] Write tests: a requeue renews the allowance, and the problem appears one time.
- [x] Run `python3 -m unittest tests.test_autopilot_conductor_fix tests.test_autopilot_conductor_stop tests.test_autopilot_conductor_epic tests.test_autopilot_decide tests.test_autopilot_retry`. All tests must pass before task 6.

### Task 6: Verify acceptance criteria

- [x] Check that a test exists for each case:
  - a timeout between the local commit and the publish;
  - an open merge with staged changes in each of the two worktrees;
  - a conflict that a timer blocked, and that merges after a later tested publish;
  - a saved conflict that does not hold the end of the epic; (added: a test that the conductor ends with a saved conflict)
  - an accepted retry after the last attempt;
  - one extra attempt only for timer answers, also after a new cycle and a restart.
- [x] Run `python3 scripts/run_tests.py` (the unit run). Run no `--all` set locally. Result: 1660 tests in 99 files. 3 tests failed on a time limit, at a load average of 60 to 100 from other projects. One passed alone later. The other two passed in a copy with longer limits, and one of them also fails on the base commit.
- [x] Run each changed integration test file with `python3 -m unittest`. Result: `test_autopilot_conductor_resume`, `test_autopilot_openmerge` and `test_autopilot_epic_sync` passed, and also `test_autopilot_conductor_end_git`. In `test_autopilot_steps`, one command took longer than the 60 second limit of the test helper under the same load. All 9 tests passed with a longer limit.

### Task 7: Update documentation, backlog and version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `AGENTS.md`, `docs/backlog/README.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `SKILL.md`, `README.md`, `tests/test_release_versions.py`
- Modify: `plugin/README.md` (the news of 2.6.0 and the version), `plugin/skills/autopilot/references/recovery.md`, `docs/backlog/20261211-autopilot-requeue-after-the-conductor-ended.md` (its link to a deleted item), `tests/test_agents_md.py`, `tests/test_autopilot_release.py` (they check the version and its news)
- Delete: `docs/backlog/20261217-autopilot-fix-answer-after-last-attempt.md`, `docs/backlog/20261210-autopilot-requeue-open-merge.md`

- [x] In `driver.md`, update "The Story Stages", "The End Stages" and "The Retry Limits". Describe the resume, the saved conflict, the open merge and the extra attempt.
- [x] In `driver.md`, update "Change Requests" for the queued story that resumes.
- [x] In `AGENTS.md`, add the rules: only `openmerge` aborts a merge that can hold work, and only an accepted answer grants starts.
- [x] Remove the two backlog items with `git rm`. Remove their index lines, and correct the list numbers.
- [x] Raise the plugin version from 2.5.0 to 2.6.0 in each place that `AGENTS.md` names.
- [x] Set `PLUGIN_VERSION` to `2.6.0` in `tests/test_release_versions.py`.
- [x] Run `python3 scripts/validate_plugins.py`.
- [x] Run `python3 -m unittest tests.test_agents_md tests.test_autopilot_layout tests.test_release_versions tests.test_plugin_contract`. Result: all 244 tests passed. `tests.test_autopilot_release` and `tests.test_autopilot_import` also read these documents, and they passed.

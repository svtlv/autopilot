# Story 14: Prepare CLI 1.0.0 and plugin 2.3.0, with the decision budget for each story and an epic that is ready to merge before its flow ends

## Overview
Part A fixes the backlog item `20261210-autopilot-decision-budget-per-story`. The driver counts decision starts for each story, not for the whole flow. A story with no start left never sends a trivial prompt to the user. A timer that ends on a critical question blocks that story only, never the whole flow.

Part B (change c4) makes merges safe and makes the epic ready to merge before its flow ends:
- A story merges only after the CI checks of the commit that it merges (a fault that this epic showed).
- The final pull request is not the end. The flow becomes `done` only when the request can merge into the current base with no conflict and its checks passed (or the repository has no checks).
- The conductor merges the base into `epic/<slug>` and pushes. It fixes a conflict and failed checks with the existing decisions. It asks the user only when the fix attempts are used or only the user can act.

Part C is the release work of Story 14:
- CLI 1.0.0, plugin 2.3.0 and the range `>=1.0.0,<2.0.0`.
- The install guide in `README.md` and the release notes `docs/releases/v1.0.0.md`.
- The release steps of the owner in `AGENTS.md`.
- An end-to-end test of the archive, the fixed-model setup and a terminal flow.

The order is A, B, C. The release tasks stay as the epic describes them. The release notes name the changes of Part B.

## Context
- Epic: `docs/designs/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` (section "Story 14", open question 15).
- Backlog item: `docs/backlog/20261210-autopilot-decision-budget-per-story.md`. Its three acceptance criteria are "done when" points of this story.
- Budget code:
  - `cli/autopilot_driver/decidejob.py` (`MAX_FLOW_STARTS`)
  - `decide.py` (`flow_starts`, `first_start`, `after_end`, `settle`, `ask`); Task 1 moved the count into the new module `decidebudget.py` (`decide.py` is at its limit of 600 lines)
  - `conductprompt.py` has about 580 lines. Task 3 moved `take_answer` and the small helpers into the new module `conductanswer.py`; `conductprompt` keeps the same names (`session_folder`, `short`, `remember`, `logged`, `prompt_state`, `take_answer`, `answer_of`) as aliases. A test patches `remember` in `conductanswer` for `take_answer`, and in `conductprompt` for the other functions
  - `conductfail.py`, `conductfix.py`, `conductprompt.py`, `conductstory.py`, `conductrules.py`
  - `flowwatch.not_asked` and `flowtext.skipped_line` (the `⏩` line of `flow next`)
- Facts about the budget:
  - A plan-prompt or review-choice decision has no `story` in its subject. The count resolves the story from the session (`simplestory.story_of(info, meta)`: it needs the `flow.json` info and the `session.json` meta).
  - A driver question of a story has `Stop the flow` as its recommendation. The timer settles it with `answer.by == 'auto'`, and `conductor.stop` stops the whole flow.
  - `flows.set_step(flow, sid, 'blocked', reason=...)` ends one story and blocks only its dependents.
- Fact about the story merge (change c4, item 1): `conductend.merge_stage` calls `merge_now(conductor, sid, None if conflicted(step) else story['ci'])`. For a story with `conflicts` it gives no CI record. So `design merge` compares no commit and no request, and `recheck` never runs. Story 13 showed it: a conflict was repaired in the story branch and published, the user answered "Try again", and the driver merged at once while one check of the new commit had no result. A host also runs no checks for a request that has a conflict, so an old result `none` proves nothing.
- Epic end code (Part B):
  - `conductend.epic` calls `open_request`, then `closed`. `open_request` runs `steps.publish_epic`. That function ends with `close_epic(info)`, so the flow closes in the same step as the publish. Nothing reads the conflict state or the checks of the final request.
  - `flowdone` holds `close_epic`, `epic_published`, `flow_finished` and `keep_open`.
  - The story merge and CI paths to reuse: `conductfix` (cycle, `ATTEMPTS`, `entry_of`, `renew`), `conductci` and `ciwait` (`look_up`, `advance`, `MERGEABLE`, `poll_due`), `decidecheck` (`checks_pass`, `merged`), `remotes.view_argv(host, url, fields)`, `conductpush` (`offline`, `merge_story`), `steps.push_branch`, `common.crash_point`.
  - The decision events `ci-failed` (subject: story, pr) and `merge-conflict` (subject: story) exist. They take the subject story as an id of a step of `flow.json`. A merge conflict of a story is resolved by the model in the worktree of the epic.
  - The tests use `EpicRepo` (`tests/test_autopilot_steps.py`), `tests/autopilot_fakegh.py`, and the story merge and CI tests (`test_autopilot_conductor_end.py`, `test_autopilot_conductor_end_git.py`, `test_autopilot_conductor_fix.py`).
- Release facts:
  - `plugin/scripts/cli-versions.json` already holds `>=1.0.0,<2.0.0`, and `cli/autopilot_driver/data/VERSION` is already `1.0.0`.
  - Both manifests, the five `SKILL.md` files and the table of `README.md` still say 2.2.1.
  - The `description` of `plugin/skills/autopilot/SKILL.md` and of `plugin/skills/autopilot-run/SKILL.md` has a colon and a space in a plain (unquoted) value, so a strict YAML parser refuses it.
  - `release.yml` already passes `docs/releases/$TAG.md` with `--notes-file` and `--generate-notes`.
  - The `cc-stuff` marketplaces are named `svtlv-cc-stuff` (Claude and Codex). The plugin keeps the name `autopilot`.
  - The install commands exist in `cli/autopilot_driver/tools.py` (Homebrew tap, `install.sh`, `install-windows.ps1`).
  - Decision of story 9: Agrouter is the recommended choice of a new setup. Fixed models are the choice for a user who does not want Agrouter (no router, no key). The epic text (Story 9, open question 9 and the Decision log) already says this. No document may call Agrouter "optional".
- Dependencies: none new. The CLI stays Python 3.9+ and the standard library only.
- AGENTS.md rule: each new module of `autopilot_driver/` goes into the Code Layout diagram and table of `plugin/skills/autopilot/references/driver.md`. Each state write uses `common.atomic_write`, `write_json`, `append_jsonl` and `make_dirs`. A new conductor path that reads `steps` handles the virtual stories. A restart path of the conductor makes no commit of its own except the merge that this change allows on `epic/<slug>`.

## Decisions settled in this plan
| Point | Answer |
|---|---|
| Open question 15 (release notes and generated notes) | Keep the default. `release.yml` (story 11) already passes `docs/releases/<tag>.md` with `--notes-file` and adds `--generate-notes`. This story adds the file and a test of it. It does not change the workflow. Task 16 records the answer in the epic table. |
| Limit of decision starts | `MAX_STORY_STARTS = 30` for each story. The decisions of no story (design, flow) form one more group with the same limit. The limit of one retry for each event (`MAX_STARTS = 2`) stays. The arithmetic for one story with a retry of each decision: 8 plan prompts x 2 = 16, `run-failed` 2, one `ci-failed` cycle 2 x 2 = 4, one `merge-conflict` cycle 2 x 2 = 4. The sum is 26, so 30 leaves 4 starts. A SIMPLE flow (one story) and the design and flow group keep the 30 starts that they have now. |
| Count of an old flow | `decidebudget.story_of(rec, info)` takes `rec['story']`, else the story of the session of the subject. An old record is counted with no migration. |
| Prompt with no start left | The reviewer pick takes the default of the prompt. The findings question takes "All findings". Each other question prompt gets one queue question with the safe answer as its recommendation (the `ask_run` form). A plan draft keeps `accept`. A rule of the user still comes first. The same holds for a review prompt whose decision settled `gave-up` while no start is left (`budget`, or a retry that ran out of starts): it takes the answer with no driver question. |
| Timer on a story question | `by auto` with a stop answer blocks that story only (`blocked`, with a reason and the command to queue it again). Only an explicit answer `by user` stops the flow. This has no exception. The SIMPLE story, the `epic` story, the epic step, the design stage and a decision with no story have no other story that can go on. So a driver question of these with a stop recommendation has no recommendation and no timer (`recommend=None`, as `simpledecide.no_place`): it stays open until the user answers, and the flow does not stop. |
| Merge after the checks of the merged commit | A story with `conflicts` whose published commit is not `conflict_sha` goes back to the stage `ci` (`recheck`). It merges only after the checks of the new commit passed, or after the repository is known to have no checks. A result `none` counts as "no checks" only when the same lookup shows a clean merge state. A conflict that the `merge-conflict` decision resolved in the epic worktree, and a merge that the user did on the host (`in_epic`), keep their present path. The gate of the epic follows the same rule after each push to `epic/<slug>`. |
| The epic as a subject of the fix cycle | A virtual story with the id `epic` in the `stories` of `conductor.json`, with no entry in the `steps` of `flow.json`. A new module `epicstory.py` holds its id and the helpers `worktree_of`, `step_of` (the epic fields in the form of a step) and `is_epic`. `conductfix` and the two decisions run on it with no change of their cycle. `decide.folder_of`, `decidecheck.published` and `decidecheck.merged` use `epicstory` for this id. |
| Who closes the flow | `steps.publish_epic` gets the argument `close` (default true, for the manual `design publish`). The conductor passes `close=False`, and `flowdone.close_epic` runs only when the new gate says "ready". The flow stays marked `reopened` (`keep_open`) until then. |
| Consent | The approval of the epic is the consent for the merge of the base into `epic/<slug>` and the pushes to it. No question asks for them. Never a rebase, a force push, a write to the base branch, or a merge of the final request. |
| Who is not ready | An unknown conflict state, checks that still run, a result of an older commit, a `none` read during a conflict and a lost network are "wait": the gate reads again later (`netwait`, `ciwait.poll_due`). They are no failure and no question. |
| Agrouter in the docs | Recommended choice of a new setup, with fixed models as the choice for a user who does not want Agrouter. `README.md`, "What Is New" and the release notes say this, and the dependency part shows both choices. |
| Frontmatter of the skills | Each plain value of a `SKILL.md` frontmatter is strict YAML. The two `description` values with a colon and a space are quoted (or rephrased) with the same meaning and the same trigger phrases. A stdlib test guards it. |

## Development Approach
- **Testing approach**: Regular (code first, then tests) for each task.
- Complete each task fully before the next one.
- **Rule for every task: a test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. A shell command that runs the driver also uses a new `mktemp -d` folder and the isolation variables of "Autopilot Test Isolation" in `AGENTS.md`.**
- Fix a small side issue inside the scope now. Record any other real issue as one file in `docs/backlog/` with one index line in `docs/backlog/README.md`, and do not fix it.
- Patch a name in the module that looks it up. Each autopilot test imports `tests/autopilot_fence.py`. A test of a decision start uses `tests/autopilot_route.py`. The tests of Part B use a fake host (fake `gh`, a bare remote) and fake models, never a real one. Keep each test small and reuse the helpers of the story merge and CI tests.
- Per task, run only the test files of the changed modules. Run the unit run (`python3 scripts/run_tests.py`) once, in the last task.
- **CRITICAL: every task MUST include new/updated tests.**
- **CRITICAL: all tests must pass before starting next task.**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Count the decision starts for each story

**Files:**
- Modify: `cli/autopilot_driver/decidejob.py`
- Modify: `cli/autopilot_driver/decide.py`
- Modify: `tests/test_autopilot_decision.py` (and `tests/test_autopilot_decision_job.py` where it names the old limit)

- [x] Replace `MAX_FLOW_STARTS` (30 for the flow) with `MAX_STORY_STARTS = 30` (for each story). Keep `MAX_STARTS = 2`. Put the arithmetic of the decision table into the comment of the constant.
- [x] Add `decidebudget.story_of(rec, info)`: `rec['story']`, else `simplestory.story_of(info, meta)` with the `session.json` meta of the subject session, else `None`. `info` is the `flow.json` of the flow. (Done in the new module `cli/autopilot_driver/decidebudget.py`, because `decide.py` was at its limit of 600 lines. It reads the session through `decidecheck.session_files`, which now asks the state mirror first; the wrapper `decide.session_files` is removed.)
- [x] Replace `flow_starts(flow)` with `decidebudget.story_starts(flow, story)`. It loads the flow once (`flows.load_flow`) and gives this `info` to `story_of` for each record, with no reload for a record. It sums the `starts` of the records whose `story_of` equals `story`. `None` is the group of the design and flow decisions.
- [x] Add `decidebudget.starts_left(flow, story)`. It is true while `story_starts` is below `MAX_STORY_STARTS`. The legacy repair start still counts. (Also `decidebudget.has_start(rec, info=None)` for the story of one record.)
- [x] Use it in `first_start` and `after_end`, with the story of the record. The settle reason stays `budget`. (The call sites of `conductfail.begin` and `conductfix.begin` and the patch of `MAX_STORY_STARTS` in `tests/test_autopilot_conductor_end_git.py` changed here too, so the code works after this task. Task 2 keeps the texts and the tests of the cycles.)
- [x] Update the module docstring of `decide.py`.
- [x] Write tests: a story that spent its starts settles `gave-up/budget` and a start of another story still launches; the design and flow group counts apart; an old record with no `story` key counts for the story of its session; in a SIMPLE flow a record with a session and no story counts for the virtual story; `story_starts` loads the flow once for many records; the retry limit is still 2. (Class `StoryBudget` in `tests/test_autopilot_decision.py`.)
- [x] Run `python3 -m unittest tests.test_autopilot_decision tests.test_autopilot_decision_job`. It must pass before Task 2. (Also run: the layout, conductor fail, fix and end_git, agents_md and plugin_contract tests. All pass. The rows of `driver.md` and `plugin/README.md` name `decidebudget`.)

### Task 2: Use the story count in the failed-run and fix cycles

**Files:**
- Modify: `cli/autopilot_driver/conductfail.py`
- Modify: `cli/autopilot_driver/conductfix.py`
- Modify: `cli/autopilot_driver/conductstory.py` (texts of `ASKS` and `ask_text` for `run-budget`)
- Modify: `tests/test_autopilot_conductor_fail.py`, `tests/test_autopilot_conductor_fix.py`

- [x] In `conductfail.begin` and `conductfix.begin`, replace `flow_starts(flow) >= MAX_FLOW_STARTS` with `not decidebudget.starts_left(flow, sid)`. Keep the `run-budget` question and the limit question of the story. (Done in Task 1, because the code needed it: both `begin` functions call `decidebudget.starts_left(flow, sid)`.)
- [x] Change the notes and texts from "the flow budget" to "the budget of the story" (`MAX_STORY_STARTS`). (Done: the docstrings, the comment of `BUDGET`, the reason in `conductstory.ASKS`, the text of `ask_text` and the SIMPLE text `run-budget` name the budget of the story.)
- [x] Write tests: story A with spent starts gets the budget question, and story B still starts its `run-failed` and `ci-failed` decisions; the retry limit of one for each event is unchanged. (Class `StoryBudget` in `tests/test_autopilot_conductor_fail.py` and in `tests/test_autopilot_conductor_fix.py`.)
- [x] Run the two conductor test files. They must pass before Task 3. (Also run: story, simple, layout, agents_md and plugin_contract tests. All pass.)

### Task 3: No start left: answer a trivial prompt, ask a critical one

**Files:**
- Create: `cli/autopilot_driver/conductanswer.py` (`take_answer`, `no_start` and the small helpers that `conductprompt` re-exports; `conductprompt.py` had no room)
- Modify: `cli/autopilot_driver/conductprompt.py`
- Modify: `cli/autopilot_driver/conductrules.py`
- Modify: `cli/autopilot_driver/decidebudget.py` (`session_story`, `session_has_start`)
- Modify: `cli/autopilot_driver/decide.py` (`ask`: no driver question for a `review-choice` decision with no start left)
- Modify: `tests/test_autopilot_conductor_prompt.py`, `tests/test_autopilot_conductor_rules.py`, `tests/test_autopilot_decision.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (the code table rows of `conductprompt.py`, `conductrules.py` and `decide.py`, with their `it imports ...` lists)

- [x] Add `conductrules.no_start_answer(waiting, reason)`. It returns the answer triple, or `None`. The findings question (`review.step == 'apply'`) gets `patterns.REVIEW_ALL` ("All findings") through `choose`. The reviewer pick (`pick`) gets `fallback_answer`, the default of the prompt. (Done. `conductrules` sits below `supervisor/`, so the pick takes `review.default` through `choose`, not `fallback_answer`.)
- [x] In `conductprompt.review`, keep the order: a rule of the user first. If no decision exists and `decidebudget.starts_left` is false for the story of the session, call `take_answer` with the new value `NO_START`. Do not start a model. In `handle`, a prompt with the value `NO_START` is handled, as one with the value `RULE`. (Done. `conductprompt.py` had 598 of 600 lines, so `take_answer`, `no_start` and the small helpers moved into the new module `conductanswer.py`; `conductprompt` keeps the same names as aliases. The two modules are in the Code Layout of `driver.md` and in `plugin/README.md`.)
- [x] Handle a review prompt whose decision settled `gave-up` while `decidebudget.starts_left` is false for its story. The cause can be `budget`, or a retry that ran out of starts: (Done: `decide.ask`, `conductprompt.gave_up` and the new `out_of_starts`; `ask_run` ignores the decision ref of the key.)
  - `decide.ask` adds no driver question for a `review-choice` decision in this state, so no question reaches the user, also not for a short time.
  - `conductprompt.follow` and `gave_up` call `take_answer` with `NO_START` before they look for a driver question. An open driver question of this decision (an older version asked it) is cancelled.
  - After `Try the decision again`, `gave_up` checks `starts_left` first. With no start left it takes the `NO_START` answer and starts no decision. A new decision that settles `budget` at once takes the same path.
  - If the prompt does not offer the answer (`no_start_answer` gives `None`), the prompt gets the queue question with the safe answer of the next items, never the action `stop`.
  - A review prompt whose decision gave up while starts are left keeps its driver question. The reason is not a missing start.
- [x] Give `take_answer` a parameter `trivial=False`. Only the `NO_START` calls pass `True`. The paths `rule` and `default` keep their log entry with no new key. Add the key `trivial` in the call of `log_decision`, and not in the `entry` that `logged(flow, **entry)` compares: the "once" check stays the same for each value. (Done in `conductanswer.take_answer` and `log_answer`.)
- [x] Use one fixed reason that names the missing start and holds ids only (for example `no decision start is left for story <id>`). It does not start with `trivial:`: `qshow` and `termreport` read that prefix as an answer of a model. The entry has no key `decision`: `log_trivial` and `catch_up` match `decision` plus `trivial`, so they never take this entry as the line of a decision. `flow next` shows one `⏩` line through `flowwatch.not_asked`. (Done: `conductanswer.no_start_reason`.)
- [x] In `conductprompt.decision` (and the draft review path of `handle`), with no decision and no start left: a plan draft keeps its queue question with `accept` (`ask_draft`); each other question prompt gets one queue question with the safe answer as its recommendation (generalize the body of `ask_run`). Such a question never has a stop answer as its recommendation. (Done: `decision` and `ask_no_start`; `ask_run` takes the reason and recommends the position of the safe answer.)
- [x] Make a kill at any point between `post_answer` and the record give one answer and one log line. If the `closed` branch of `take_answer` finds the answer of autopilot for this prompt (`answer_of` of the session events) and the log lacks it, it writes the missing line. (Done: `answer_of` gives the sender, and the `closed` branch writes the missing line.)
- [x] Write tests: findings question with no start applies "All findings"; the reviewer pick takes the default; a rule of the user wins; the log has the answer once and `flowwatch.not_asked` shows it; a draft keeps `accept`; another prompt gets the queue question with the safe recommendation; a kill between the answer and its record (patch `remember` to raise once) gives one answer and one log line after the rerun. (Classes `NoStart` and `NoStartDesign` in `tests/test_autopilot_conductor_prompt.py`, and `NoStartAnswer` in `tests/test_autopilot_conductor_rules.py`.)
- [x] Write tests of the `gave-up` path: a findings question whose decision settled `budget` applies "All findings" with no question in the queue; the same for a retry that ran out of starts; `Try the decision again` with no start left starts no decision and takes the answer; a decision that gave up with starts left keeps its driver question; the entries of `rule` and `default` have no key `trivial`; `log_trivial` does not count the `NO_START` entry as its own. (Class `NoStartGaveUp`; the decision tests are in `StoryBudget` of `tests/test_autopilot_decision.py`.)
- [x] Update the rows of `driver.md` for the changed modules. Run the two prompt test files, `tests.test_autopilot_decision` and `tests.test_autopilot_layout`. They must pass before Task 4. (Also ran: the conductor, simple, story, fail, fix, end, kill and change_apply tests, `test_agents_md` and `test_plugin_contract`. All pass.)

### Task 4: A timer that ends blocks one story, never the whole flow

**Files:**
- Modify: `cli/autopilot_driver/conductprompt.py` (new `stop_story`; `handle` adds `by` to its `stop` result)
- Modify: `cli/autopilot_driver/conductstory.py` (`plan_session`, `wait_ask`, `ASKS` reasons)
- Modify: `cli/autopilot_driver/conductfail.py`, `cli/autopilot_driver/conductfix.py` (the stop answers and the stop of a decision that gave up)
- Modify: `cli/autopilot_driver/conductend.py` (`wait_ask`, `ask_epic`, `wait_epic`, `mark_ended`), `cli/autopilot_driver/conductasks.py` (the reasons)
- Modify: `cli/autopilot_driver/flows.py` (`set_step`: step fields to remove in the same write)
- Modify: `cli/autopilot_driver/decide.py` (`ask`), `cli/autopilot_driver/conductor.py`, `cli/autopilot_driver/conductsimple.py`, `cli/autopilot_driver/simpledecide.py` (the questions with no timer)
- Modify: `tests/test_autopilot_conductor_story.py`, `tests/test_autopilot_conductor_fail.py`, `tests/test_autopilot_conductor_fix.py`, `tests/test_autopilot_conductor_prompt.py`, `tests/test_autopilot_conductor_end.py`, and the test files of the conductor and of the SIMPLE flow that check these questions
- Modify: `plugin/skills/autopilot/references/driver.md` (the code table rows of each changed module, with their `it imports ...` lists)

- [x] Add `conductprompt.stop_story(conductor, sid, reason, q)`: (Done in new module `conductstop.py`, as `conductstop.stop_story(conductor, sid, reason, q=None, reask=None, by=None)`: `conductprompt.py` and `conductstory.py` are at the 600-line limit. `conductanswer` holds the pure readers `by_of`, `blockable`, `free_text` and `goes_on`. `handle` adds `by` to its `stop` result through `gave_up`.)
  - If `q['answer']['by']` is `user`, call `conductor.stop(reason)`. Nothing else stops the flow here.
  - If the story is the SIMPLE story or the virtual story `epic`, or there is no story, do not stop and do not block. Ask the question again with no timer (the item "no timer" below), and keep its new qid in the record.
  - Otherwise (a story of `steps`, and the timer, another auto answer or a cancelled question), call `flows.set_step(flow, sid, 'blocked', reason=...)` and write one note. The reason names the question, says that the timer took the stop and that only this story is blocked, and names the command to queue the story again.
  - Return `None`, so the other stories go on. A `FlowError` from a story that already ended is no error.
- [x] End a story with a `merge-conflict` or `ci-failed` question in the same way. `conductend.ended()` is false for a `blocked` step that has `conflicts`, so the block alone does not end the story: (`flows.set_step` has the new `drop` argument. Tests: `EndTimer` in `tests/test_autopilot_conductor_stop.py`.)
  - The write of `set_step` that blocks the step also removes `conflicts` and `conflict_sha`, as a requeue does. A kill never leaves a blocked step with `conflicts`. Now `ended()` is true.
  - The next pass calls `end_stage`, then `mark_ended`. For a story that is not `done`, `mark_ended` follows its open decision to its end (`conductfix.settled` with `stop=True`). Then it writes the stage `ended`, `ask: None` and the closed cycles of `fix` (`renewed(story)['fix']`) in one write.
  - A kill between the write of `flow.json` and the write of the record is safe: the next pass finds `ended()` true and does the second write. No later pass asks or stops the same story again.
- [x] Call it at every stop of a story: `conductstory.wait_ask`, the `stop` result of `plan_session`, `conductend.wait_ask`, `conductfail.asked` and `gave_up`, `conductfix.asked` and `gave_up`. (Done, with the `stop` result of a plan prompt too: `PromptTimer` tests it.)
- [x] No timer for a question that can only stop the whole flow. For the SIMPLE story, the `epic` story, the epic step (`EPIC_PUBLISH`), the design stage (`Conductor.ask`, `format_gave_up`) and a decision with no story: (`decidebudget.timed` and `conductstop.timer` decide the timer. `conductsimple.py` needed no change: only `simpledecide.py` asks there.)
  - `driver_question` and `decide.ask` add the question with `recommend=None` (kind `question`, with its options). It waits for the user, and the flow stays open.
  - Such a question also takes free text. A stop answer of the user stops the flow. Each other text counts as `Try again` (or the other option of that question), as `simpledecide.wait_place` does.
  - A question of a decision model whose recommended stop answer came by the timer does not stop the flow. The caller asks its own limit question with no timer. A plan revision of a SIMPLE flow ends with no change (`simpledecide.no_change`).
  - Keep the timer of a question whose recommendation stops nothing: the design review (`yes`), the plan draft (`accept`), the implement question and `epic-no-pr` (`Finish with no pull request`).
- [x] Add a sentence to the reasons of the driver questions of a story: "No reply blocks this story only." (`conductstop.reason_of` adds it for a story of `steps` only.)
- [x] Write tests: a spent story with a critical question: the timer takes "Stop the flow" (`by auto`) and only that story is `blocked`, with its reason, while a second story keeps running and the flow stays active; an answer `by user` stops the flow; the dependents of the blocked story are blocked, no other story; the epic ends with the other stories.
- [x] Write a test with a story that has `conflicts`: the timer takes "Stop the flow" on its `merge-conflict` limit question. The step is `blocked` with no `conflicts` and no `conflict_sha`, its record has the stage `ended`, no `ask` and no open cycle, the next passes ask nothing, and a requeue starts the story again. Run the same test with a kill between the two writes (patch the record write to raise once). Add the same check for a `ci-failed` question.
- [x] Write tests of the questions with no timer: a SIMPLE story, the epic step, the design stage and a decision with no story. With no reply the question stays open after the old deadline and the flow stays active. The stop answer `by user` stops the flow.
- [x] Update the rows of `driver.md` for the changed modules. Run the changed conductor test files and `tests.test_autopilot_layout`. They must pass before Task 5.

### Task 5: An epic larger than the old limit runs to its end

**Files:**
- Modify: `tests/test_autopilot_epic_scenario.py` (or a new class in it)
- Modify: `scripts/run_tests.py` only if a new file is added (it goes into `INTEGRATION` with its reason)

- [x] Add a scenario with the fake runner and fake decision models: 14 stories, each plan session with 3 prompts (a document review, a reviewer pick, a findings question). The sum is 42 starts: more than the old limit of 30 for the flow. (Class `LargerThanTheOldLimit` in `tests/test_autopilot_epic_scenario.py`. The runner became the function `runner_for(epic_text)`: with `FAKE_PLAN_REVIEW` its plan session also runs the plan review (the reviewer pick, the findings question), and with `FAKE_NO_QUESTION` it asks no planner question. So the three prompts of a story are its plan draft (the `plan-prompt` decision, `asked`), the pick and the findings question (`review-choice`, `answered`). The shared fake model of `test_autopilot_simple_scenario` got a `review-choice` branch. The 14 stories run in two waves of 7, so at most 7 plan sessions run at the same time. The epic text goes into the runner as ASCII (`!a`): Python 3.9 cuts a multi-byte character of a very long source line.)
- [x] Assert: the flow ends `done`. No question is answered by the user. No decision settles `budget`. No story is `blocked`. (The chat never calls `flow next`, so the timer takes each draft: every question has `answer.by == 'auto'`. Each decision record is `settled` with no `problem` and one start. Each story has 3 starts, the design decisions 2.)
- [x] Add a second case: one story spends its `MAX_STORY_STARTS` (30) starts. Write old decision records of this story into the temporary flow of the test, so no 30 models start. Its next decision settles `budget`, and no other story changes. (Class `OneStorySpendsItsStarts`: 3 stories, 15 old `run-failed` records of story 1 with 2 starts each, written while the user holds the design review question. Since Task 3, the conductor starts no decision for a prompt with no start left, so none settles `budget` here: the planner question goes to the queue with its safe answer (`runtime`), the draft keeps `accept`, the pick takes its default and the findings question takes "All findings", with the fixed reason `no decision start is left for story 1`. Stories 2 and 3 get 4 answered decisions each, and the flow ends `done`. `decide.start` still settles `gave-up/budget` for a call that comes anyway: `StoryBudget` in `tests/test_autopilot_decision.py`.)
- [x] Run the file alone. It must pass before Task 6. (4 tests pass in 175 s. Also ran: `test_autopilot_simple_scenario`, `test_autopilot_layout`, `test_agents_md` and `test_plugin_contract`. All pass. The file was already in `INTEGRATION`, so `scripts/run_tests.py` did not change.)

### Task 6: Correct the texts of the budget, record the rule, delete the backlog item

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, the old limit (line numbers before Task 3):
  - 1697 (no start left of a failed run) and 1867 (the limit question of a fix cycle): "the flow budget (`MAX_FLOW_STARTS`, 30)"
  - 1987: the row `run-budget`, `run-stopped` ("The flow budget is spent")
  - 2635 and 2636: "One flow has at most 30 decision starts (`MAX_FLOW_STARTS`)"
  - 2666 and 2667: "the budget of the flow" and "no budget" of a job of 2.2.1
  - 3167 (`decide.py`), 3172 (`decidejob.py`), 3194 (`conductfix.py`), 3200 (`conductfail.py`): the code table
- Modify: `driver.md`, the old stop default: the stop path of a timer answer at 1695, 1698, 1710 to 1713, 1862, 1866, 1872, 1892 and 1977
- Modify: `plugin/skills/autopilot/references/response-times.md`: lines 4 to 6, the row `recovery` (65), "The Queue Head Timer" (134 and 161). These say that the recommendation is taken when the time passes. Add that a timer never stops the flow: it blocks one story, or the question has no timer
- Check: `plugin/skills/autopilot/references/recovery.md` (129, "The recommendation changes nothing, so the other stories go on"). This text stays true. `orchestrator.md` (160, the line `⏱ <qid> no reply`) changes only if it disagrees with the new default. `orchestrator.md`, `recovery.md` and `response-times.md` have no text with the old limit
- Modify: `cli/autopilot_driver/data/decision-model.md` (310 and 341: a stop answer "stops the flow": only the stop answer of the user does)
- Modify: `AGENTS.md` (one driver rule: decision starts are counted for each story; a new path that starts a decision checks `decidebudget.starts_left`; a timer never stops the flow for one story)
- Delete: `docs/backlog/20261210-autopilot-decision-budget-per-story.md` (`git rm`)
- Modify: `docs/backlog/README.md` (delete its index line and renumber the list)

- [x] Correct each place of the list above. The limit is now 30 starts for each story, with one more group for the design and the flow. Then grep `MAX_FLOW_STARTS` and "flow budget" in the repository: no hit is left outside `docs/plans/`, `docs/designs/` and `docs/backlog/`. Keep the layout tests of `driver.md` true. (Done: `driver.md` has the new paragraph "The stop path of a story" and the budget rules; the rows of the SIMPLE questions, `epic-publish` and the fix cycle say that a timer blocks one story, or the question has no timer. `response-times.md`, `decision-model.md` and `AGENTS.md` (one new driver rule) say the same. The grep finds no old name. `tests/test_autopilot_upgrade_decision.py`, an INTEGRATION file that Task 4 broke, expects the SIMPLE question with no recommendation and no timer now.)
- [x] Check that no other file links the deleted item. Fix a link that does. (The item is removed with `git rm` and its index line is gone; the list is renumbered 1 to 70. Only `docs/plans/` names it.)
- [x] Run `tests.test_agents_md`, `tests.test_autopilot_layout`, `tests.test_backlog_items`. Update a test that counts the backlog items or names the old limit. (Also ran: `test_plugin_contract`, `test_autopilot_decision`, `test_autopilot_decision_job`, `test_autopilot_guide`, `test_autopilot_resources`, `test_autopilot_standalone`, `test_autopilot_upgrade_decision` and `scripts/validate_plugins.py`. All pass. No test counted the items or named the old limit.)

### Task 7: Bring the base into the epic branch (new module `epicsync.py`)

**Files:**
- Create: `cli/autopilot_driver/epicsync.py`
- Modify: `tests/test_autopilot_kill.py` (the kill test of `EPIC_SYNC_POINTS`; the file is in `INTEGRATION`)
- Create: `tests/test_autopilot_epic_sync.py` (add it to `INTEGRATION` in `scripts/run_tests.py` if it starts real Git processes with many repositories; give the reason)
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout diagram and table: the new module at its import level)

- [x] Write `sync(flow, info)` for the epic worktree under `steps.git_lock`: (Done in `cli/autopilot_driver/epicsync.py`. `sync` returns a dict: `result` (`current`, `merged`, `conflict`, `offline`), `merged`, `pushed`, `files` and `head`. Two small additions: `take_epic` first takes a remote epic branch that is ahead as a fast-forward (a user pressed "Update branch" on the host), so the push is not refused for it; an open merge in the epic worktree gives `conflict` again with no new merge, because a decision works on it.)
  - Fetch the base branch from the remote of the epic (`info['base_branch']`).
  - Base already in `epic/<slug>` (`merge-base --is-ancestor`): result `current`. If the local epic branch is ahead of its remote branch, push it (a normal push).
  - Else merge the remote base into the epic worktree with a normal merge commit (`git merge --no-ff --no-edit`, no rebase) and push with a normal push (`steps.push_branch`). Result `merged`.
  - A merge that stops on a conflict stays open in the epic worktree and gives `conflict` with the conflict files, as the story merge leaves it for the model. Nothing is pushed.
  - A lost network gives `offline` (`conductpush.offline`), not a failure.
- [x] The state of Git is the journal: a rerun after a kill finds the merge commit (ancestor check) and the push (remote check), so it merges once and pushes once. Add the registered tuple `EPIC_SYNC_POINTS = ('epic-sync.merged', 'epic-sync.pushed')  # test-only` to `epicsync.py`, as `steps.DESIGN_PUBLISH_POINTS`, with one `common.crash_point` call for each name: after the merge commit and after the push. (Done: `EPIC_SYNC_POINTS` and the two `common.crash_point` calls.)
- [x] Never write to the base branch, never rebase, never force. Refuse a dirty worktree that is not an open merge with a clear note. Apply `worktree.without_runner` to the paths of this dirty check only: files of the runner do not make the worktree dirty. The merge commit has no path list, so it has no filter. (Done. The dirty check also ignores the untracked copies of the repository configs and runner scripts, `steps.untracked_configs`: `copy_configs` puts them into each epic worktree, so a real epic worktree always has them.)
- [x] Write tests with a bare remote: (a) the base moved with no conflict gives `merged` and the remote epic branch holds the merge; the base is unchanged; (b) the base moved with a conflict gives `conflict` and pushes nothing; a base that did not move gives `current`; a changed runner file does not refuse the sync, and another changed file does; no force and no rebase (the history keeps the old commits). (Done: `tests/test_autopilot_epic_sync.py`, 14 tests, in `INTEGRATION` of `scripts/run_tests.py`. It covers merged, current, conflict, an open merge, a resolved merge that is pushed, a remote epic that is ahead, a diverged remote epic, the dirty cases, a base that is not on the remote and a lost network, also at the push.)
- [x] Write the kill test in `tests/test_autopilot_kill.py`. `crash_point` ends the process and reads `AUTOPILOT_CRASH_AT`, so an in-process test cannot use it. For each point of `EPIC_SYNC_POINTS`: a child process (a small program of the test that calls `epicsync.sync`, started with `run_cli(..., program=...)` as the toy operation) ends with `KILLED`. Then the same child runs with no crash point. Assert one merge commit, one push and a sound state folder. (Done: class `EpicSyncKill` in `tests/test_autopilot_kill.py`: one merge commit, one push, the base unchanged, a sound state folder, for each point.)
- [x] Run `tests.test_autopilot_epic_sync`, the new class of `tests.test_autopilot_kill` and `tests.test_autopilot_layout`. (Done: all pass. Also ran: `test_agents_md`, `test_plugin_contract`, `test_helper_script_layout`, `test_run_tests`, `test_autopilot_durable`, `test_autopilot_launcher`, `test_autopilot_guard` and `scripts/validate_plugins.py`. The Code Layout of `driver.md` and `plugin/README.md` name `epicsync`, and `driver.md` lists the two crash points.)

### Task 8: Merge a story only after the checks of the commit that it merges

**Files:**
- Modify: `cli/autopilot_driver/conductend.py` (`merge_stage`, `merge_now`, `recheck`, the docstring and its rule "The merge takes the published commit")
- Modify: `cli/autopilot_driver/conductci.py` (`poll`: the meaning of `none`)
- Modify: `cli/autopilot_driver/ciwait.py` or `remotes.py` (one function `merge_state(url, folder)`: `clean`, `conflict` or `unknown`, from `mergeable` and `mergeStateStatus` for GitHub and `has_conflicts` and `detailed_merge_status` for GitLab, through `remotes.view_argv`; Task 9 reuses it)
- Modify: `tests/autopilot_fakegh.py` (the fake answers the merge state)
- Modify: `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_conductor_end_git.py`, `tests/test_autopilot_conductor_kill.py` (the kill point)
- Modify: `plugin/skills/autopilot/references/driver.md` (the rule of the end stages)
- Modify: `docs/backlog/20261206-autopilot-design-merge-checks-ci.md`, `docs/backlog/20261209-autopilot-design-merge-after-publish-commits.md` and their lines in `docs/backlog/README.md`

- [x] In `merge_stage`, find the case of a story with `conflicts` whose `published_sha` is not its `conflict_sha` and that is not already in the epic (`in_epic` false): a conflict that a push repaired. Do not call `merge_now` with no CI record. Call `recheck(flow, sid)`: the stage `ci` with a new record for the new commit and its request. The story merges only after `ci_stage` gives a result in `ciwait.MERGEABLE` for that record. (Done. `conductend.py` is at its limit of 600 lines, so the rule lives in the new function `conductci.merge_ci(step, story, on_host)`: it returns `(found, ci)`, and `found` is False when the story needs `recheck`. `conductci.checked(story, step)` says that the CI record belongs to the published commit and request: the stage `merge` comes only after the checks of the record passed. `recheck` got the argument `why` for its note. `ci_stage` reads the checks `strict` for a story that is still `conflicted`.)
- [x] A result `none` counts as "no checks" only when the same lookup shows the merge state `clean` (`merge_state`). With `conflict` or `unknown` it is no result: `conductci.poll` keeps waiting (the host runs no checks for a conflicting request, or has not started them). A host that still says `conflict` for the new commit sends the story on to `design merge`, which finds the conflict by its present path. A repository with no `gh` or `glab` (`conductci.no_wait`) is known to have no checks and keeps its present path. (Done, with two choices. (1) `ciwait.merge_state(found, tool)` reads the JSON of the one lookup, and `look_up` puts `merge` into its result: a second call of `gh` would double the calls and could read another state. Task 9 reads `look_up(...)['merge']`. The request asks for `mergeable` and `mergeStateStatus`. (2) The rule is `strict` and only for a story that is still `conflicted`: `none` with `unknown` counts as a lookup with no answer (the count of failed lookups), so a host that never answers ends in `unknown` after 10 lookups and the user gets the question `ci-other`. `none` with `conflict` goes on to `design merge` after `NO_CHECKS_S`. A plain story keeps its rule, so an old host with no merge state never blocks it. The check of a `ci-failed` fix (`decidecheck.checks_pass`) reads strict too.)
- [x] Keep the present path for a conflict that the `merge-conflict` decision resolved in the epic worktree (`FIXED`: `merge_now` after the decision) and for a merge that the user did on the host (`in_epic`). (Done: `merge_ci` returns no CI record when `on_host()` is true or `no_wait` gives a reason; the `FIXED` branch is unchanged.)
- [x] Failed checks of the new commit give the `ci-failed` cycle as for any story, and no merge. (Done: the stage `ci` runs `ci_stage` as for any story.)
- [x] Make the recheck safe for a kill: the stage, the new CI record and the cleared conflict fields are one write. A kill between the answer `Try again` and the recheck gives one merge later, and no second `design merge` for the same commit. (Done: `recheck` writes the stage, the new CI record and the new fix cycles (`renewed`) in one `update_story`. The `conflicts` and `conflict_sha` of `flow.json` stay: a `blocked` step with no `conflicts` would count as ended.)
- [x] Correct the rule in the docstring of `conductend.py` and in `driver.md`: the merge takes the published commit, and only after the checks of that commit passed or the repository is known to have no checks. (Done: the docstring, "The End Stages" (the new paragraph "The merge follows the checks of its commit"), "The CI Wait" (the new row "Merge state") and the code table rows of `ciwait.py`, `conductci.py`, `conductend.py` and `decidecheck.py`.)
- [x] Write tests: (1) a conflict that a push repaired waits for its new checks and then merges; (2) failed new checks start the `ci-failed` cycle and do not merge; (3) a `none` read while the request had a conflict does not count as "no checks"; (4) a kill between the answer and the recheck gives one merge; (5) a conflict resolved by the decision in the epic worktree and a merge on the host keep their path. (Done: class `Repaired` in `tests/test_autopilot_conductor_end.py`, 11 tests (also the limit after 10 lookups, the host that says `conflict`, a kill after the write, the strict check of a fix, a repository with no checks); `tests/test_autopilot_ciwait.py` (the merge state, `look_up`, `advance`); the real-process test `test_a_kill_in_the_wait_of_a_repaired_conflict_goes_on_and_merges_once` in `EndKill` of `tests/test_autopilot_conductor_kill.py`. The fake `gh` answers the merge state (`autopilot_fakegh.answer`). Each new test fails with the old code.)
- [x] Check the two backlog items against the change, in the same commit. (Done: both items are kept, with the new title and index line; neither is deleted, because the manual `design merge` still has no check.) Both ask for a check in `design merge` itself. This task changes the path of the conductor only, so the manual `design merge` stays open:
  - `20261206-autopilot-design-merge-checks-ci.md`: record that the conductor merges only after the checks of the merged commit. Keep the criteria for the manual `design merge`, and name the manual command in the title and in the index line.
  - `20261209-autopilot-design-merge-after-publish-commits.md`: record that the conductor compares the remote tip with the published commit (`conductpush.behind`) and reads the checks again. Keep the criteria for the manual `design merge`.
  - If the final code also meets each criterion of an item for the manual command, delete that item with `git rm` and delete its index line.
- [x] Run the changed conductor test files, `tests.test_backlog_items` and `tests.test_autopilot_layout`. They must pass before Task 9. (Also ran: `test_autopilot_ciwait`, `test_autopilot_conductor_end`, `_fix`, `_fail`, `_story`, `_stop`, `EndKill` of `_kill`, `test_autopilot_conductor_end_git`, `test_agents_md`, `test_plugin_contract` and `test_helper_script_layout`. All pass.)

### Task 9: Read the final pull request: conflict state and checks (new module `epicready.py`)

**Files:**
- Create: `cli/autopilot_driver/epicready.py`
- Modify: `tests/autopilot_fakegh.py` (if Task 8 did not cover a case)
- Create: `tests/test_autopilot_epic_ready.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (layout: the new module)

- [x] Write `read(url, folder, sha)`: one lookup of the request (`ciwait.look_up`; its result holds the key `merge` that `ciwait.merge_state` reads, from Task 8), with the result as one of `ready`, `conflict`, `failed`, `wait` (with a reason class), `user` (a login, a missing right, a manual job, a closed request). (Done in `cli/autopilot_driver/epicready.py`: `read(url, folder, sha, record=None)` gives `{kind, why, ci, detail}`. The CI record is an extra argument, because the wait must survive a restart. Two choices where the plan disagrees with itself. (1) A repository with no `gh` or `glab` (`conductci.no_wait`) is `ready` with the reason in `detail`, as Task 11 says and as a story does; a login problem is `user` after 10 failed lookups. (2) A `none` read with the merge state `conflict` is `conflict`, since a host runs no checks for a conflicting request; a `none` with the state `unknown`, and any result of an older commit, are `wait`. The host head is read too: `ciwait.look_up` puts `head` (`headRefOid`, GitLab `sha`) into its result, so a host that lags behind the pushed branch gives `wait`, not `ready`.)
  - `ready`: the request is open, its merge state is `clean`, and the checks of the current head `sha` passed (`ciwait.MERGEABLE`: `passed`, `none`, `merged`), or the repository has no checks for this request (`conductci.no_wait`).
  - `conflict`: the host says the request conflicts with the base.
  - `failed`: the checks failed.
  - `wait`: the conflict state is unknown, the checks run, the lookup failed with no network, the result is of an older commit than `sha` (after each push to `epic/<slug>`), or a `none` was read while the merge state was not `clean`. It is no failure.
  - `user`: `manual`, `closed`, `unknown` results, a missing `gh` or `glab`, a login problem, or a closed request.
- [x] Reuse `ciwait.advance` and `poll_due` for the check timing, so a pass makes at most one lookup. (Done: one `look_up` at most in a pass, only when `poll_due`; `advance` runs `strict`; a stored `passed` with a merge state that is not `clean` is read again one `POLL_S` later.)
- [x] Keep the secret rules: the result holds no name of a check and no output of the tool. (Done: the verdict holds fixed words, the record counts and the reason of `no_wait` only; a test checks it.)
- [x] Write tests with the fake host: each result above; unknown conflict state gives `wait`; no checks with a clean state gives `ready`; a `none` during a conflict gives `wait`; a result of an older commit gives `wait`; a lost network gives `wait`; a closed request gives `user`. (Done: `tests/test_autopilot_epic_ready.py`, 17 tests; the fake `gh` can answer a head commit; `tests/test_autopilot_ciwait.py` covers `head_of`.)
- [x] Run `tests.test_autopilot_epic_ready`. (Done; also ran ciwait, layout, agents_md, plugin_contract, decision, conductor end, fix and end_git tests, and `validate_plugins.py`. All pass.)

### Task 10: The fix cycle of the epic (virtual story `epic`)

**Files:**
- Create: `cli/autopilot_driver/epicstory.py` (the id `epic`, `is_epic`, `worktree_of`, `step_of`)
- Modify: `cli/autopilot_driver/decide.py` (`folder_of`: the worktree of the epic for the id `epic`)
- Modify: `cli/autopilot_driver/decidecheck.py` (`published` and `merged` read the epic fields for the id `epic`; the check of a conflict fix: no open merge in the epic worktree, the base is in `epic/<slug>`, and the branch is pushed)
- Modify: `cli/autopilot_driver/conductfix.py`, `cli/autopilot_driver/conductrec.py` (the virtual story record), `cli/autopilot_driver/conductasks.py` (the texts of the limit questions of the epic: ids only)
- Modify: `cli/autopilot_driver/decidebrief.py` and `decidejob.py` only where they read a step of the story
- Modify: `tests/test_autopilot_conductor_fix.py`, `tests/test_autopilot_decision.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (layout: the new module)

- [x] Give the virtual story `epic` its record in `stories` of `conductor.json`, with the same `fix` entries as a story. `conductend.all_ended`, `conductstory.advance`, `watched` and `claim_stage` ignore it (they read `steps` of `flow.json`, or a stage that this record never has). (Done: `conductrec.story(rec, 'epic')` has the default stage `ended`, so `claim_stage` and `watched` see no work in it; `conductend.all_ended`, `conductstory.advance`, `changes_open` read `steps` only. `decidebrief` treats the id as a story with no section: the brief has the flow task, and the stage line leaves it out.)
- [x] The events `ci-failed` (subject: `story=epic`, `pr`=the final request) and `merge-conflict` (`story=epic`) run through `conductfix.handle` with the same `ATTEMPTS`, the same `decidecheck` checks of the real state and the same one question at the limit (`Stop the flow`, `Try again`; `Try again` runs `conductfix.renew`). The model works in the epic worktree and pushes to `epic/<slug>`. (Done in `conductfix` with no change of the cycle: `request_of`, `checked` and `settled` read the final request and the head of the branch. `decidecheck`: `ci-failed` reads the checks strict and gives no result (`pending`) for a host head that is not the head of `epic/<slug>`; `merge-conflict` reads `epicstory.fixed`. Module `epicstory.py`: `simplestory` and `conductrec` import it, so `decidecheck` uses no `epicsync` (it would be a cycle). The gate of Task 11 writes the CI record of the epic into `stories['epic']['ci']`, so `read_after` and `settled` find it.)
- [x] The question of the user is only for these cases: the attempts are used, or `USER` (a login, a missing right, a manual job, a closed request). The question has no timer. Only the stop answer of the user stops the flow (Task 4). (Done: the limit question has no timer: `conductstop.timer` and `decidebudget.timed` see no story of `steps`. `conductasks.epic_fix_text` is its text, with ids only. `conductend.ask` already works for the id; its `about` note still says `of story epic`: Task 11 moves the epic questions to their own function, and it gives the right words.)
- [x] Update the text of the decision model (`data/decision-model.md`) and the event text (`conductfix.event_text`) for an epic: the work goes to `epic/<slug>`, with no rebase and no force push, and with no write to the base. (Done: the section "The Epic as the Subject" of `data/decision-model.md`, and `conductfix.epic_text`: the work goes to `epic/<slug>` with a normal push, no `AP publish`, no `AP design merge`, no rebase, no force push, no write to the base.)
- [x] Write tests: (b) a conflict starts one decision, the fake model resolves and pushes, the check passes; (c) failed checks start one `ci-failed` decision and the check passes after the fix; (d) the attempts are used and one limit question exists; a decision that the driver finds wrong counts as an attempt. (Done: class `EpicCycle` in `tests/test_autopilot_conductor_fix.py`, over a real epic worktree with a bare remote (`tests/autopilot_epicgit.py`); class `EpicSubject` in `tests/test_autopilot_decision.py` for the folder, the step form, the driver question with no timer, the budget, the brief, `epicstory.fixed` and the strict checks.)
- [x] Run the changed test files and `tests.test_autopilot_layout`. (Done: the changed files, the neighbors of the conductor and the decision, `test_autopilot_layout`, `test_agents_md`, `test_plugin_contract`, `test_helper_script_layout` and `scripts/validate_plugins.py` pass. The rows of `driver.md` and `plugin/README.md` name `epicstory`.)

### Task 11: The conductor gate: ready to merge before `done`

**Files:**
- Modify: `cli/autopilot_driver/steps.py` (`publish_epic(..., close=True)`; the manual command keeps the old close)
- Modify: `cli/autopilot_driver/conductend.py` (`epic`, `open_request`, `closed`; the record field `epic` gets `ready`, `sync`, `ci`)
- Modify: `cli/autopilot_driver/flowdone.py` (`close_epic` is called only by the gate for the conductor; `flow_finished` stays false while the flow is `reopened`)
- Modify: `cli/autopilot_driver/conductrec.py`, `cli/autopilot_driver/conductasks.py`
- Modify: `tests/test_autopilot_conductor_end.py`, `tests/test_autopilot_conductor_end_git.py`, `tests/test_autopilot_conductor_kill.py` (the kill points of the new stage)
- Modify: `plugin/skills/autopilot/references/driver.md` (the Code Layout diagram, and the code table rows of each changed module: `conductend.py` now imports `epicsync`, `epicready` and `epicstory`, so its `it imports ...` list changes; also `steps.py`, `flowdone.py`, `conductrec.py` and `conductasks.py`)

- [x] Rewrite the order of `epic`: `keep_open`; `epicsync.sync` before the publish; the publish with `close=False`; then in each pass the gate:
  1. `epicsync.sync` again (fetch the base). If the base has new commits, merge and push. After each push to `epic/<slug>`, the old checks and any `none` read before it do not count: a new `ci` record starts for the new head (case g).
  2. `epicready.read` of the final request for the current head.
  3. `ready`: `flowdone.close_epic` (the flow becomes `done` only now). The note names the request.
  4. `conflict`: the cycle `merge-conflict` for `epic` (a conflict of the base merge in the worktree, or a conflict that the host reports).
  5. `failed`: the cycle `ci-failed` for `epic`. After a fix, read the conflict state and the checks again.
  6. `wait` or offline: change nothing, and read again in a later pass. `user` or no attempt left: one driver question of the epic step (`ask_epic`) with no timer, and the flow is not `done`.
  Done in the new module `conductepic.py` (the epic step moved out of `conductend.py`, which kept the 600-line limit). The CI record and the fix cycles of the epic live in `stories['epic']` (Task 10), not in new fields of the record field `epic`; that field holds only the question ({pr, ask}). `flowdone.py` and `conductrec.py` needed no change.
- [x] A restart of the conductor continues at the same place: Git and the host are the state (a merge that exists is not merged again, a push that exists is not repeated, a decision that exists is found first, a question that is open is reused). Done: tests `Restart` of `tests/test_autopilot_conductor_epic.py`.
- [x] A manual `design publish` keeps its old result and its close (the user has no conductor then). A flow with a story that is not `done` keeps its draft and no gate, as now. Done: `publish_epic(close=True)` is the default; the gate passes `close=False`. Test class `Manual`.
- [x] A repository with no `gh` or `glab`, or with no request (`conductci.no_wait`): the gate gives `ready` after the sync, and the note names the reason. Done: the gate gives `ready` after the sync, with a note.
- [x] Write tests with the fake host and the fake models:
  (a) the base moved with no conflict: merged, pushed, `done`;
  (b) the base moved with a conflict: one decision, the correction is pushed, the request can merge, `done`;
  (c) failed checks: corrected, `done`;
  (d) the attempts are used: one question with no timer, the flow is not `done`, and with no reply the flow does not stop;
  (e) no checks: `done`;
  (f) a kill in the middle: one merge, one push and one decision. After the merge and after the push: a real conductor process in `tests/test_autopilot_conductor_kill.py` with `AUTOPILOT_CRASH_AT` set to each point of `epicsync.EPIC_SYNC_POINTS`; the test removes the variable, then the watchdog pass starts the conductor again. Between the decision and its record: an in-process test that patches `conductfix.save` to raise once, with no crash point;
  (g) the base moves again during the checks: the cycle runs again;
  also: an unknown conflict state, a `none` read during a conflict and a lost network keep the flow open with no question; a stop of the flow during the gate leaves the request as it is. Done: `tests/test_autopilot_conductor_epic.py` (a to g and the extra cases), `EpicKill` in `tests/test_autopilot_conductor_kill.py` (real process, both points of `EPIC_SYNC_POINTS`); the fakes of `test_autopilot_conductor_end*.py` and `test_autopilot_epic_scenario.py` read the final request too.
- [x] Update the rows of `driver.md` in this task. Run the changed conductor test files and `tests.test_autopilot_layout`. They must pass before Task 12. Done: diagram, rows and the text of "The epic step" in `driver.md`; `conductepic` in `plugin/README.md`. Tests of the changed conductor files and the layout tests pass.

### Task 12: Show the stage in `flow next`, `flow status` and `flow recover`

**Files:**
- Modify: `cli/autopilot_driver/flowwatch.py`, `cli/autopilot_driver/flowtext.py`, `cli/autopilot_driver/flowcmd.py` (or the module that prints `flow status`), `cli/autopilot_driver/recover.py`, `cli/autopilot_driver/recovertext.py`, `cli/autopilot_driver/termreport.py`
- Modify: `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot_recover.py`, `tests/test_autopilot_termflow.py` only where it checks the end lines
- Modify: `plugin/skills/autopilot/references/driver.md` (the code table rows of each changed module, with their `it imports ...` lists)

- [x] The gate writes each news line once, as a note with fixed text and ids (`epic_stage` in the flow log): `final checks`, `base merged into the epic branch`, `conflict corrected`, `checks corrected`, `ready to merge`, `waiting for the host`. (Done in the new leaf module `cli/autopilot_driver/epicstage.py` (it imports `common` only; the file `Files` list above did not name it, and it is the one place of the ids, labels and texts). `epicstage.write` skips a line that has the id and the ref of the last line, so a repeated wait gives one line and a new wait after a fix is news. The start line `final checks` uses `ever`: once for the flow. A fix line has the decision as its ref and a merge line the merge commit, and the fix line is written before the record write, so a kill between the two repeats no line. `conductepic.stage` calls it. A line that needs the user is `final checks` with the ref `user`.)
- [x] `flow next` shows each as an update line. `flow status` shows the stage `final checks` of the epic and its reason. `flow recover` reports a lost conductor of this stage with the same restart item as before, and never starts a chat worker. (Done: `flowwatch` reads the new lines after the cursor `epic_stages` and shows `◆ <line>: <reason>`; `epic_stages` is in `DONE_NEWS`, so a `done` flow reports its `ready to merge` line once. `flowcmd.cmd_flow_status` adds `epic_stage` (`stage`, `news`, `ready`, `reason`, `since`; null before the gate). `recover.at_stage` adds `final checks of the epic: <line>` to the text of the `continue` item and to the reason of a live conductor; the action, the command and the folder do not change, and no start is made.)
- [x] The terminal report (`termreport`): the **Pull request** line says `ready to merge`, or the reason when the user must act. (Done: `termreport.epic_state` ends the `Epic:` line with ` · ready to merge`, or ` · not ready: <line> · <reason>`; the text goes through `plain`. An epic with no gate line, as after a manual `design publish`, keeps its old line.)
- [x] Write tests: each line appears once, also after a restart of the conductor; `flow status` and `flow recover` name the stage. (Done: class `Stages` in `tests/test_autopilot_conductor_epic.py` (the lines of the real gate: a restart, a kill between a fix line and its record, a conflict fix, the user case, the view) and the new `tests/test_autopilot_epic_stage.py`, 18 tests (the write rules, `flow next` with its cursor and a `done` flow, `flow status`, `flow recover`, the terminal report). Each reader test fails when its reader is switched off.)
- [x] Update the rows of `driver.md` for the changed modules. Run the changed test files and `tests.test_autopilot_layout`. (Done: the diagram (`account · epicstage`), the new row `epicstage.py`, the rows of `conductepic`, `flowwatch`, `flowcmd`, `recover` and `termreport`, the rows of `flow status`, `flow next` and `flow recover`, and the list of lines in "The epic step"; `plugin/README.md` names `epicstage`. Ran the changed files, `test_autopilot_flowwatch`, `_recover`, `_termwatch`, `_termflow`, `_flowcmd`, `_report`, `_conductor_end`, `_epic_scenario`, `EpicKill`, the layout, agents_md, plugin_contract and helper_script_layout tests, and `validate_plugins.py`. All pass.)

### Task 13: Skills and documents: the rule of the final report

**Files:**
- Modify: `plugin/skills/autopilot/SKILL.md`, `plugin/skills/autopilot-design/SKILL.md`
- Modify: `plugin/skills/autopilot/references/orchestrator.md` ("End the Flow"), `report.md` (the **Pull request** line), `driver.md` (the stage, the new modules, the rules), `control.md`, `plugin/README.md`
- Modify: `AGENTS.md` (a driver rule for the story merge and the epic gate: a merge after the checks of its commit; no `done` before the request is ready; no write to the base, no rebase, no force; and the existing rule of the restart path, see below)
- Modify: `tests/test_autopilot_layout.py`, `tests/test_plugin_contract.py` (`CONTRACT`) only when a document names a new command or option

- [x] State the rule in the skills and documents: the chat writes the final report only for an epic that is ready to merge. A conflict, a failed check or a necessary push on the epic branch is work to do, not an open item and not a question. (Done in `SKILL.md` of `autopilot` (Step 4 and Step 6) and of `autopilot-design` (Step 3), in `orchestrator.md` (the table of the conductor, the update lines `◆` and `FLOW done`, and "End the Flow"), `report.md` ("The Final Report"), `control.md`, `driver.md` ("The Done State": the gate and the manual `design publish` are two separate ends) and `plugin/README.md`.)
- [x] State the rule for the gap: if a conflict appears between `done` and the report, correct it first, then write the report. (Done in "End the Flow" of `orchestrator.md`: read `epic.pr` and `epic_stage` with `flow status`, merge the base into `epic/<slug>` with a normal merge, correct the conflict or the failed check, push, wait for the checks, then write the report. No rebase, no force push, no write to the base, and no question.)
- [x] The **Pull request** line of `report.md` says "ready to merge", or gives the reason when the user must act. (Done in the layout of `report.md`.)
- [x] Amend the existing AGENTS.md rule "a restart path makes no commit and no fetch, pull, rebase or merge of the base". It names one exception now (the batch of change requests). Change "One exception" to "Two exceptions" and add the second one: the epic gate (`epicsync`) fetches the base, merges it into `epic/<slug>` and pushes it, also after a restart of the conductor. It runs only when each story ended, so no session resume needs the old inputs. It makes no rebase. (Done: "Two exceptions" in the restart rule of `AGENTS.md`, with the epic gate (`epicsync`) as the second one; a new driver rule states the story merge and the epic gate.)
- [x] Keep each guarded document in `GUARDED` and each report in `REPORTS`. Keep the layout tests of `driver.md` true. (Done: no new `.md` file, so `GUARDED` and `REPORTS` stay as they are; the layout tests pass.)
- [x] Run `tests.test_autopilot_layout`, `tests.test_plugin_contract`, `tests.test_agents_md`. (Done: also ran `test_helper_script_layout`, `test_validate_plugins`, `test_plugin_marketplace`, `test_autopilot_guide`, `test_backlog_items` and `scripts/validate_plugins.py`. All pass. New tests: `test_the_final_report_of_an_epic_waits_for_a_request_that_can_merge` in `FlowEndAndNetworkDocs` and `test_the_driver_rules_of_the_story_merge_and_the_epic_gate` in `tests/test_agents_md.py`. `CONTRACT` needed no entry: no document names a new command or option.)

### Task 14: Versions 1.0.0 and 2.3.0, strict YAML in the skills, and an agreement test

**Files:**
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json` (2.3.0)
- Modify: `plugin/skills/*/SKILL.md` (five files: `metadata.version` 2.3.0, and strict YAML in the frontmatter)
- Modify: `README.md` (the version column), `plugin/README.md` (add "What Is New in 2.3.0": the CLI split, the budget for each story, the merge after the checks of the merged commit, the epic that is ready to merge before its flow ends, and the two model choices: Agrouter recommended, fixed models for a user who does not want it)
- Create: `tests/test_release_versions.py` (only the checks that `scripts/validate_plugins.py` and `tests/test_validate_plugins.py` do not have)
- Create or modify: a frontmatter test with the standard library only (in `tests/test_validate_plugins.py` or `tests/test_release_versions.py`)

- [x] Set 2.3.0 in both manifests and in the five skills. Do not change `watchdogjob.LEGACY_VERSION` (2.2.1). Keep `VERSION` at 1.0.0 and `cli-versions.json` at `>=1.0.0,<2.0.0`. (Done: both manifests, the `metadata.version` of the five skills and the version column of `README.md` say 2.3.0. `watchdogjob.LEGACY_VERSION` stays 2.2.1, `VERSION` stays 1.0.0 and `cli-versions.json` stays `>=1.0.0,<2.0.0`. `plugin/README.md` has the new part "What Is New in 2.3.0" (the CLI split, the budget for each story, the merge after the checks of its commit, the epic that is ready to merge, the two model choices). `tests/test_autopilot_release.py` now keeps the 2.2.1 part by its own heading and checks the 2.3.0 part of the manifest version.)
- [x] Make the frontmatter of each `SKILL.md` strict YAML. The `description` of `plugin/skills/autopilot/SKILL.md` and of `plugin/skills/autopilot-run/SKILL.md` has a colon and a space in a plain value. Quote each value (or rephrase it) with no change of its meaning and no change of its trigger phrases. Check the other three files and the `metadata` block too. (Done: the `description` of `autopilot` and `autopilot-run` is single-quoted, with each apostrophe doubled. A phrase such as `"autopilot: wake flow"` is a trigger phrase, so rephrasing was not possible. The other three files and the `metadata` blocks had no problem.)
- [x] Write the frontmatter test: for each `SKILL.md`, a plain (unquoted, not block) frontmatter value holds no `: ` and no ` #`. Use the standard library only (no YAML package). Check that the test fails on a sample with a colon and a space. Check that the trigger phrases of each description are unchanged (`"/autopilot-run"`, `"$autopilot-run"`, and the quoted phrases that the skill conventions require). (Done: class `SkillFrontmatter` in `tests/test_release_versions.py`, with a small stdlib reader. It fails on a sample with a colon and a space or a space and a hash, and on the old `autopilot` and `autopilot-run` files. `TRIGGERS` holds the quoted phrases of each description.)
- [x] Write the agreement test with the new checks only: the plugin version is 2.3.0 in the manifest and in the `metadata` of each skill; the version in the table of `README.md` equals the manifest; `VERSION` is 1.0.0 and is in the range of `cli-versions.json`; `build_release.check_tag('v1.0.0')` passes. Do not test again that the two manifests agree or that no marketplace entry has `version`, `sha` or `ref`: `scripts/validate_plugins.py` checks both, and `tests/test_validate_plugins.py` tests it. (Done: class `Versions` in `tests/test_release_versions.py`. It also checks that `LEGACY_VERSION` stays 2.2.1.)
- [x] Run `python3 scripts/validate_plugins.py` and the test files `test_release_versions`, `test_validate_plugins`, `test_plugin_marketplace`, `test_plugin_find_cli`, `test_autopilot_version`, `test_agents_md`. (Done: all pass. Also ran `test_autopilot_release`, `test_autopilot_import`, `test_autopilot_layout`, `test_helper_script_layout`, `test_plugin_calls_cli`, `test_upgrade_doc`, `test_run_tests` and `test_backlog_items`.)

### Task 15: Write the install guide in README.md

**Files:**
- Modify: `README.md`
- Modify: `plugin/README.md` ("Install" status text: the CLI release now exists; the requirements)
- Modify: `docs/designs/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` only if a text on Agrouter disagrees with the decision of story 9 (the checked text agrees: Story 9, open question 9 and the Decision log)
- Create or modify: a test in `tests/test_agents_md.py` (the README checks)

- [x] Replace the "not published yet" text. Write these parts, in short sentences and with a diagram and a Note under it: (Done in `README.md`: the parts and their versions with a diagram, the install of the CLI (Homebrew, `install.sh`, `install-windows.ps1`), the plugin from `svtlv-cc-stuff` or `svtlv-autopilot` (add only one), the update of each part, the terminal path and the chat path, and the dependency table with both model choices. Each diagram has a Note. The commands equal those of `tools.native_install` and of the finder. The link to `docs/upgrade-from-2.2.1.md` is in the update part. `plugin/README.md`: the Install status text, the `svtlv-cc-stuff` install and update commands, and the CLI update command.)
  - What Autopilot is and its two parts, with two versions: the CLI (1.0.0, tag `v1.0.0`) and the plugin (2.3.0, no tag).
  - Install the CLI: Homebrew (`brew tap svtlv/autopilot https://github.com/svtlv/autopilot.git && brew install --cask autopilot`), `install.sh`, `install-windows.ps1`. Take the exact commands from `cli/autopilot_driver/tools.py` and the install scripts, and keep one text.
  - Install the plugin: `svtlv-cc-stuff` (Claude and Codex), or the direct marketplace `svtlv-autopilot`. A user adds only one of the two marketplaces.
  - Update each part: the CLI (`brew upgrade --cask autopilot`, or run the install script again); the plugin from `svtlv-cc-stuff` (`claude plugin marketplace update svtlv-cc-stuff` and `claude plugin update autopilot@svtlv-cc-stuff`; for Codex `codex plugin marketplace upgrade svtlv-cc-stuff`, then `codex plugin add autopilot@svtlv-cc-stuff` again) and from `svtlv-autopilot` (the commands that exist).
  - The terminal path (`autopilot setup`, `autopilot flow start --watch`) and the chat path (the skills).
  - The dependencies, with both model choices side by side in a table: Ralphex (`ralphex.windows` or `ralphex`; an epic needs v1.7.0-windows.7 or newer) is required. Choice 1, recommended: Agrouter (`agrouter` and a classifier key) chooses the model for each step. Choice 2: fixed models, for a user who does not want Agrouter (no router, no key). `autopilot setup` asks for the choice, and a change needs `--replace`.
  - A link to `docs/upgrade-from-2.2.1.md`.
- [x] Grep `README.md`, `plugin/README.md`, the skills and the references for "optional" near Agrouter, and correct each text so that it agrees with the decision. Orca stays optional. (Done: no document called Agrouter optional, so no text changed. Orca stays optional.)
- [x] Keep what `tests/test_agents_md.py` checks: the accepted range, `find_cli.py`, `session-start`, the four update commands of `svtlv-autopilot`. (Done: the range, `find_cli.py`, `session-start` and the four update commands of `svtlv-autopilot` stay in both READMEs.)
- [x] Add tests: each command of the README that starts with `autopilot` is a real command of the parser (reuse the scanner of `tests/test_upgrade_doc.py`); the `cc-stuff` update commands and the install commands are present; the Homebrew and script commands equal those of `tools.py`; the README names both model choices and says "recommended" for Agrouter; no checked document calls Agrouter optional. (Done: class `InstallGuide` in `tests/test_agents_md.py`, 15 tests. The scanner of `tests/test_upgrade_doc.py` checks each `autopilot` command; a bare `autopilot setup` is the terminal guide that the parser takes. The install commands equal `tools.native_install` (with a patched `NATIVE` entry) and `find_cli.INSTALL`; the checker for "optional" runs over both READMEs, the skills, the data texts and the upgrade guide.)
- [x] Run `tests.test_agents_md`, `tests.test_upgrade_doc`, `tests.test_plugin_contract`. (Done: all pass. Also ran `test_autopilot_release`, `test_release_versions`, `test_autopilot_layout`, `test_helper_script_layout`, `test_plugin_marketplace`, `test_validate_plugins`, `test_plugin_calls_cli`, `test_backlog_items`, `test_plugin_find_cli`, `test_autopilot_guide` and `scripts/validate_plugins.py`.)

### Task 16: Write the release notes of v1.0.0

**Files:**
- Create: `docs/releases/v1.0.0.md`
- Modify: `docs/designs/20261215-move-the-autopilot-cli-and-plugin-to-the-autopilot-repositor.md` (row 15 of the open questions: add "Answer (story 14): ..." as in row 9)
- Create: `tests/test_release_notes.py`

- [x] Write the notes in short sentences: what 1.0.0 is, how to install, the two versions, and the recovery steps copied from `docs/upgrade-from-2.2.1.md` (the notes use no relative link). (Done in `docs/releases/v1.0.0.md`: the parts "Two Versions", "Install" (the install commands of the README, one text), "What Changed", "Upgrade From the 2.2.1 Plugin" and "Entries for the cc-stuff Marketplaces". The recovery part is the text of the upgrade document with each heading one level deeper, so a test can compare the two. The notes have no relative link.)
- [x] Name the changes of the CLI and the plugin that matter to a user: the decision budget for each story; a story merges only after the checks of the commit that it merges; the epic that is ready to merge (the base merged into the epic branch, a conflict and failed checks corrected, the flow `done` only when the final request can merge); the two model choices (Agrouter is the recommended choice of a new setup, and fixed models are the choice for a user who does not want Agrouter). (Done: the parts "The CLI is a program of its own", "Two model choices", "A decision budget for each story", "A story merges after the checks of the commit that it merges" and "An epic is ready to merge before its flow ends" (the stage `final checks`, the rule of the final report).)
- [x] Add the exact entries for the `cc-stuff` pull request, as two JSON code blocks: (Done: the last part of the notes has the two blocks and the text about the old local entries. The description of the Claude entry equals the one of `.claude-plugin/marketplace.json`, and the policy and the category of the Codex entry equal those of `.agents/plugins/marketplace.json`.)
  - A Claude entry: `name: autopilot`, a `source` with `source: git-subdir`, `url: https://github.com/svtlv/autopilot.git` and `path: plugin`, and the `description`.
  - A Codex entry: the same `source`, the `policy` (`installation: AVAILABLE`, `authentication: ON_INSTALL`) and `category: Productivity`.
  - Neither entry has `ref`, `version` or `sha`.
  - Add the text: remove the old local `./autopilot` entries and the Autopilot files of `cc-stuff` in that same pull request.
- [x] Write tests: the file exists and its name matches `TAG_PATTERN` and `VERSION`; the JSON blocks parse, use `git-subdir` and `path: plugin`, and have no `ref`, `version` or `sha`; the recovery section equals the one in `docs/upgrade-from-2.2.1.md`; the notes name the merge rule, the epic change and both model choices, and do not call Agrouter optional; `release.yml` still passes the file with `--notes-file` and `--generate-notes`. (Done: `tests/test_release_notes.py`, 23 tests in the classes `Notes`, `Entries`, `Recovery` and `Content`. It also checks that each command of the notes is a command of the parser, that the install commands are those of the README, and that the limit of starts in the notes is `decidejob.MAX_STORY_STARTS`. The file is fast, so it is in the unit run.)
- [x] Run `tests.test_release_notes`, `tests.test_release_workflow`, `tests.test_upgrade_doc`. (Done: all pass. Also ran `test_agents_md`, `test_backlog_items`, `test_run_tests`, `test_release_versions`, `test_build_release`, `test_helper_script_layout` and `scripts/validate_plugins.py`. Row 15 of the open questions of the epic has "Answer (story 14)".)

### Task 17: Write the release steps of the owner in AGENTS.md

**Files:**
- Modify: `AGENTS.md` (section "Release Pipeline", the "Owner steps" bullet and a new subsection)
- Modify: `tests/test_agents_md.py`

- [x] Write the steps in order: allow Actions to open pull requests; protect the `v*` tags; merge the story pull requests so that `master` holds 1.0.0; push `v1.0.0`; wait for the release job and merge the cask pull request (start its CI by hand); merge the `cc-stuff` pull request that Task 16 describes. (Done: the new subsection "Release Steps of the Owner" in the "Release Pipeline" of `AGENTS.md`, with 10 numbered steps of the first release (Actions permission, tag ruleset, merge, `check-tag`, tag push, jobs, release files, cask pull request with a CI start by hand, `cc-stuff` pull request, install check by hand). The old "Owner steps" bullet points to it.)
- [x] Write the steps of a later CLI release (version bump, tag) and a later plugin release: bump the plugin version in both manifests and the skills, merge to `master`, and no tag. A change of the plugin that needs a new CLI command merges only after that CLI release and raises the minimum in `cli-versions.json`. (Done: the lists "A later CLI release" (version rule, notes, new major range, steps 4 to 8, pre-release tag, no change in `cc-stuff`) and "A later plugin release" (both manifests, `metadata.version`, table of `README.md`, no tag, minimum raised only after the CLI release).)
- [x] Update the layout line that says story 14 copies the upgrade document. (Done: the layout line and the notes bullet say that the notes of 1.0.0 hold a copy of the upgrade document.)
- [x] Write a test that the section names each step and the commands, and that `missing_paths` is empty. (Done: class `OwnerReleaseSteps` in `tests/test_agents_md.py`, 8 tests: the three lists, the order of the 10 steps, the cask and the two entries, the tag against `build_release.check_tag`, the later releases, the commands, `missing_paths` empty, the old text gone. A swapped order, a missing subsection and a changed plugin rule each make a test fail.)
- [x] Run `tests.test_agents_md`. (Done: 46 tests pass. Also ran `test_upgrade_doc`, `test_release_notes`, `test_release_versions`, `test_release_workflow`, `test_plugin_contract`, `test_backlog_items`, `test_helper_script_layout`, `test_build_release`, `test_install_scripts` and `scripts/validate_plugins.py`. All pass.)

### Task 18: End-to-end test of the archive, the setup and a terminal flow

**Files:**
- Create: `tests/test_release_end_to_end.py`
- Modify: `scripts/run_tests.py` (add it to `INTEGRATION`, with its reason)

- [ ] Work in one new `mktemp -d` folder. Use the isolation set of `build_release.smoke_env(work)`, plus its own `AUTOPILOT_BIN_DIR`, `AUTOPILOT_INSTALL_DIR`, `AUTOPILOT_DATA_DIR`, `LOCALAPPDATA` and `AUTOPILOT_NO_PATH_UPDATE=1`. The test sets `AUTOPILOT_MIRROR_FENCE`, `AUTOPILOT_WATCHDOG=off`, `AUTOPILOT_WAKE=off` and `AUTOPILOT_LAUNCH_METHOD=popen`.
- [ ] Build the archives with `build_release.build` into the work folder. Install the archive of this OS with the install script of the OS (`install.sh`, or `install-windows.ps1` on Windows), with `AUTOPILOT_RELEASE_DIR` and `AUTOPILOT_VERSION=v1.0.0`.
- [ ] Assert: the installed launcher prints `autopilot 1.0.0`; the archive and the install folder hold no `plugin/` file; no plugin folder is on the path of the child.
- [ ] Run `autopilot setup` with the fixed models, with the fake `ralphex.windows`, `claude` and `gh` programs of `test_autopilot_setup_flow` on a temporary `PATH`. Assert the written config (the fixed models, no key).
- [ ] Build the terminal-flow part on `EndToEnd` of `tests/autopilot_endtoend.py`. It already holds the fake runner, the bare remote, the fake `gh` and the fake model CLIs. Use `ScenarioCase` of `test_autopilot_simple_scenario` (a subclass) for the prompts of the runner, the waits and the end of the processes. Write no second copy of these fakes.
- [ ] Start the terminal flow with the installed launcher (`flow start --watch --task ...`), never with the checkout. `Terminal` of `test_autopilot_termflow` calls `cli.main` of the checkout in the test process, and `ap` runs `DRIVER`. So run the launcher as a child process with an open input pipe (as `test_ctrl_c_ends_the_watch_process_while_its_input_is_open` starts its watch), and send each answer through the pipe. Set `AUTOPILOT_DRIVER_DIR` to the `lib/` folder of the install, and give the child no `PYTHONPATH`. Add the variables of `EndToEnd` to the isolation set above, with no path of the checkout.
- [ ] Assert that the installed driver did the work: the conductor process and the supervisor run the entry file below the install folder (`lib/autopilot.py`), and no command of the flow names `cli/autopilot.py` of the checkout. Assert that the flow reaches its pull request. Stop each process that the test starts.
- [ ] Mark the test so it runs on the three systems in CI. It reads no real home, and it never writes the real state folder.
- [ ] Run the file alone.

### Task 19: Verify acceptance criteria

- [ ] Run the unit run: `python3 scripts/run_tests.py`. Also run `python3 -m unittest tests.test_release_end_to_end tests.test_autopilot_epic_scenario tests.test_autopilot_epic_sync tests.test_autopilot_epic_ready`.
- [ ] Run `python3 scripts/validate_plugins.py` and `claude plugin validate ./plugin` if the host is present.
- [ ] Run `python3 scripts/build_release.py build --out <new mktemp -d folder>` and `smoke`. Check that the archives carry 1.0.0.
- [ ] Check the three acceptance criteria of the backlog item, the merge rule of Task 8, the cases (a) to (g) of Part B and the "done when" of Story 14 against the tests.
- [ ] Run the layout checks of the project (`python3 -m unittest tests.test_helper_script_layout tests.test_autopilot_layout`).

### Task 20: Update the documentation

- [ ] Check `README.md`, `plugin/README.md`, `AGENTS.md`, `driver.md` and `docs/backlog/README.md` against the final code. `CLAUDE.md` only includes `AGENTS.md`, so change `AGENTS.md`.
- [ ] Run `python3 -m unittest tests.test_agents_md tests.test_backlog_items`.

## Post-Completion
Owner steps, outside the plan (no story and no agent does them):
- Allow Actions to open pull requests, protect the `v*` tags, and push `v1.0.0` after the merge.
- Merge the cask pull request and start its CI by hand.
- Open and merge the `cc-stuff` pull request with the two entries of `docs/releases/v1.0.0.md`.
- Run `claude plugin install` and `codex plugin add` by hand once from `svtlv-cc-stuff`, and record the result.
- Run one real epic with a real host once (the base moves during the flow), and check that the final request is ready to merge before the flow ends.

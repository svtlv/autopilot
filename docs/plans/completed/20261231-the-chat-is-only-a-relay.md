# Story 7: The chat is only a relay

## Overview

This is Story 7 of `docs/designs/completed/20261229-let-autopilot-do-all-the-work-of-a-flow.md`. It includes the change requests c1, c4, c5 and c9 of the user.

In a flow, the chat does only three things: it runs an `AP` command, shows its text, and relays a question or an answer. The driver writes all text that the user reads.

```
today:  driver ─► short question + file path ─► chat reads, judges, explains, corrects ─► user
after:  driver ─► full explanation + context + question ─► chat shows it unchanged ─► user
                                                        done ─► the owner merges and handles a later conflict
```

**Note:** the first line is the behavior of today. The second line moves all text and all work to the driver.

What changes:

- The question before implementation holds the full explanation (epic, SIMPLE plan or draft).
- The explanation always describes the revision that the question asks about.
- Each question for the owner holds its context: what happened, why now, each effect, and the effect of no reply.
- At the end of a flow, the chat shows the reports of all parallel flows and marks each one.
- The documents remove all correction work, judgement and chat explanations from a flow.

**Test rule (c9). It applies to each task and each review fix. Keep this text in the plan.**

- After a task or a review fix (Claude or Codex), run `python3 scripts/run_tests.py`.
- Then run only the slow test files of the changed code: `python3 -m unittest tests.test_<module>`.
- Do not start the full test run again.
- Run `python3 scripts/run_tests.py --all` one time only, in Task 10. When a test fails there, fix it and run only its file again.
- CI runs the full set on the pull request. The story merges only when CI passes.

## Context

- Driver: `cli/autopilot_driver/`
  - Explanations: `epicexplain.py`, `simpleexplain.py`, `conductprompt.py` (`ask_draft`).
  - Questions: `questions.py`, `qshow.py` (`plain_form`), `flowwatch.py`, `flowtext.py`.
  - Question sources: `conductor.py`, `conductasks.py`, `conductstory.py`, `conductepicask.py`, `simpledecide.py`, `decideask.py`, `loginwait.py`, `termwatch.py`.
  - Format and report: `design.py`, `data/design-format.md`, `data/decision-model.md`, `reportgroup.py`, `reportline.py`, `flowdone.py`, `updateblock.py`.
- Plugin: `plugin/skills/` (`autopilot`, `autopilot-design`, `autopilot-plan`, `autopilot-run`) and `plugin/skills/autopilot/references/`.
- Size limit: a module has at most 600 lines. `conductor.py` and `conductstory.py` are at 600, and `questions.py` is at 599. Move code to a new module before you add lines there.
- A new module makes no import cycle. The layout tests check the module size and the import cycles.
- Each new module goes into the Code Layout diagram and table of `driver.md`. No test checks this, so Tasks 3, 4 and 5 have a step for it.
- The runner (`ralphex --design`) has its own epic template. This story does not change the runner.

### Decisions of this plan

| # | Decision | Reason | By |
|---|---|---|---|
| 1 | The new epic parts are required only before the approval. `design start`, `set_design` and `flow rebuild` do not require them | An accepted epic of an older flow must still start | agent |
| 2 | The design prompt asks the runner for the new parts | The `design-format` model then has work only for a miss | agent |
| 3 | A SIMPLE plan gets no new plan check. The explanation prints what the plan has | A plan that the user gives must still run | agent |
| 4 | A changed epic cancels the start question. The driver checks the epic and asks again | A yes approves one revision only | agent |
| 5 | A changed plan or draft writes the explanation again in the same question | It binds no approval to a revision | agent |
| 6 | "The text that the owner saw last" is the source of the last `question shown` with an explanation | It comes from a real show | agent |
| 7 | Context is fixed text plus one cleaned `Last error` line (no secrets, no local paths, cut) | The owner needs the cause. The line is data, not an instruction | agent |
| 8 | `mark-reported --flow F --group` marks only the flows that the last group report showed | A flow that ends later keeps its report line | agent |
| 9 | Open question 8 (real test epic): the owner does it after the release. One backlog item records it | It needs a released CLI and real models | epic default |
| 10 | `flow recover` adds the question of a `blocked` item of a flow | The chat writes no details file, and no new option is necessary | agent |

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next one.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests of the task must pass before the next task.** See the test rule in the Overview.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue in scope. Record any other issue as one item in `docs/backlog/`, with one index line.
- A test that starts real processes goes into `INTEGRATION` of `scripts/run_tests.py`, with its reason.
- A new use of `AP` in a document gets its entry in `CONTRACT` of `tests/test_plugin_contract.py`, in the same task.

## Validation Commands

- `python3 scripts/run_tests.py`
- `python3 scripts/validate_plugins.py`

Test rule (c9), for each task and each review fix:

- Run the unit run above and only the slow test files of the changed code (`python3 -m unittest tests.test_<module>`).
- Do not start the full run again after a review fix.
- The full run (`--all`) happens one time, in Task 10. Fix a failure and run only its file again.
- CI runs the full set again on the pull request.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The epic format holds each part of the explanation

**Files:**
- Modify: `cli/autopilot_driver/design.py`, `cli/autopilot_driver/data/design-format.md`, `cli/autopilot_driver/data/decision-model.md`, `cli/autopilot_driver/designsession.py`, `cli/autopilot_driver/conductor.py`, `cli/autopilot_driver/decidecheck.py`
- Modify: `tests/test_autopilot_design.py` and each epic fixture of the tests

- [x] Add the story fields `**Why:**` and `**Owner sees:**`. They stay part of the story scope.
- [x] Require the columns `Proposed default` and `Effect` in the Open questions table.
- [x] Require the columns `Alternatives considered`, `Why` and `Decided by` in the Decision log.
- [x] Require the section `Risks and owner actions`.
- [x] Add `check_design(..., full=True)` for these parts. Use it in the conductor check step, `design check` and `design_ready` only.
- [x] Describe the parts in `data/design-format.md`. Append one fixed sentence that asks for them to the design prompt.
- [x] Write tests: each missing part is one problem; an accepted epic with no new part still passes `design start`; the design prompt holds the request.
- [x] Run the unit run and `python3 -m unittest tests.test_autopilot_conductor tests.test_autopilot_epic_scenario`. Also run each other slow test file whose epic fixture this task changes.

### Task 2: The full explanation of an epic

**Files:**
- Modify: `cli/autopilot_driver/epicexplain.py`, `cli/autopilot_driver/mirror.py`
- Modify: `tests/test_autopilot_epic_explain.py`

- [x] Replace the short form. Print the goal, the non-goals, "Today" and "Target architecture" in full, with its diagram and Note.
- [x] For each story, print what it changes, why, what the owner will see, and when it is done.
- [x] Print the order of the stories and what runs in parallel.
- [x] Print each open question with its proposed default and the effect. Print each decision made without the user, with alternatives and reason.
- [x] Print the risks and the actions of the owner. A missing part gives one fixed line.
- [x] Add "What changed since the text that you saw": the changed, new and removed parts, with a few changed lines. Compare with `epic-seen.md` (add it to `mirror.MIRRORED`).
- [x] Write tests: each part above for a test epic; a second revision names its changes; no seen copy gives no change part.
- [x] Run the unit run.

### Task 3: The full explanation of a SIMPLE plan and of a draft

**Files:**
- Modify: `cli/autopilot_driver/simpleexplain.py`, `cli/autopilot_driver/plancmd.py`, `cli/autopilot_driver/mirror.py`
- Create: `cli/autopilot_driver/qexplain.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout)
- Modify: `tests/test_autopilot_simple_explain.py`

- [x] Plan explanation: print the full Overview and Context, each task with its files and all its steps, the tests, and Post-Completion as actions of the owner.
- [x] Round 2 and later name the changes since the previous round.
- [x] Add one fixed sentence to the plan prompt: goal, non-goals, today, after, risks, and a diagram with a Note when it helps. Add it in `start_plan`, not in `plan_prompt`: `designsession.start_create` also uses `plan_prompt`.
- [x] Create `qexplain.py`: it writes `draft-explain-<n>.md` for an epic draft or a plan draft, with no model and with a link to the draft. Add the name to `mirror.NUMBERED`.
- [x] Add `qexplain.py` to the Code Layout diagram and table of `driver.md`.
- [x] Write tests: the plan parts; an epic draft; a plan draft; a draft with missing parts; a design prompt with no plan request.
- [x] Run the unit run and `python3 -m unittest tests.test_autopilot_conductor_simple`.

### Task 4: The question text holds the explanation of its revision

**Files:**
- Modify: `cli/autopilot_driver/qexplain.py`, `questions.py`, `qshow.py`, `flowwatch.py`, `flowtext.py`, `epicexplain.py`, `simpledecide.py`, `conductor.py`, `conductprompt.py`
- Create: `cli/autopilot_driver/conductreview.py` (move the design-review methods of `conductor.py` here)
- Create: `cli/autopilot_driver/qsource.py` (the source revision and the story of a question)
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout)
- Create: `tests/test_autopilot_question_explain.py`

- [x] First, before new lines in `questions.py` (599 of 600 lines): move `QuestionError`, `design_review` and `question_story` to `qsource.py`. `questions.py` imports them again, so their callers do not change.
- [x] A start, implement or draft question stores `explain`: source, blob and file. `questions.add` writes it for each draft question, also the one of a decision model.
- [x] `plain_form` prints the full file before the question and its options. `open_block` stays short. The format problems of a draft stay in the question.
- [x] A changed epic while the start question is open: cancel the question, check the epic again, write the explanation again and ask again.
- [x] A changed plan or draft: write the explanation again. `flow next` reports the question again with the mark `CHANGED`.
- [x] `qexplain.refresh` finds the change: it compares the blob of the source with `explain.blob`. `conductprompt.py` calls it on each pass for a draft question, `simpledecide.py` for the implement question, and `question shown` calls it too.
- [x] The source of a draft is `edited_file`, the file that the user sees; with none, it is `draft_file`. When the two files differ, the text says that `accept` takes the draft with no edit.
- [x] When the source changed and no new explanation exists yet, the text prints one fixed line in place of the old explanation.
- [x] `question shown` saves the seen copy. `question add --approve-design` with no details writes the explanation itself. Remove the text that tells the chat to explain.
- [x] Add `conductreview.py` and `qsource.py` to the Code Layout diagram and table of `driver.md`.
- [x] Write tests: the printed start question holds the full explanation; a changed epic gives a new explanation and a new question; a second show holds it too; the same for implement and draft.
- [x] Run the unit run and `python3 -m unittest tests.test_autopilot_questions tests.test_autopilot_epic_scenario tests.test_autopilot_conductor tests.test_autopilot_conductor_simple tests.test_autopilot_simple_decide tests.test_autopilot_flowwatch tests.test_autopilot_termwatch`.

### Task 5: Each question holds its context

**Files:**
- Create: `cli/autopilot_driver/qcontext.py`
- Modify: `questions.py`, `qshow.py`, each caller of `questions.add`, `cli/autopilot_driver/data/decision-model.md`
- Modify: `cli/autopilot_driver/conductprompt.py`, `conductor.py`, `conductstory.py`, `conductepicask.py`, `conductend.py`, `simpledecide.py`, `conductsimple.py`, `recover.py`
- Modify: `plugin/skills/autopilot/references/driver.md` (Code Layout), `tests/test_autopilot_recover.py`
- Create: `tests/test_autopilot_question_context.py`

- [x] Store `context` in each question: what happened, why now, one effect for each option, and the effect of no reply.
- [x] Use fixed text. Add one `Last error` line where a cause exists (decision 7).
- [x] `qcontext.py` holds the context text of each `why` key of each `ASKS` and `EPIC_ASKS` table. It imports no conductor module.
- [x] Each caller of `driver_question` gives `why`, the story and the session: `Conductor.ask`, `conductstory.ask` (also for `simpledecide` and `conductsimple`), `conductepicask.ask_epic` and `conductend.ask`. `driver_question` takes the text from `qcontext`.
- [x] `conductor.py` and `conductstory.py` have 600 of 600 lines. Change only lines that exist there, or move code out first.
- [x] In a flow, `flow recover` adds the question of each `blocked` item that needs a step of the user, with the options of `recovery.md`. The driver writes the details (the whole item) and the context. A quiet or held flow gets no question. An item with an open question, or with the answer `Not now`, gets no new one.
- [x] `questions.add` builds the context for a command of a decision model (from its record), for the triage question and for a session prompt.
- [x] `plain_form` prints the context, the effect of each option and the recommended option with its reason.
- [x] `decision-model.md`: the `--reason` and each `--option` of a model say what follows.
- [x] Write tests: a question of each kind (start, draft, implement, failed run, merge conflict, stopped run) holds each context part.
- [x] Write a layout test: each `questions.add` call of the package gives a context. Each `why` key has its own context text, with no generic text in its place.
- [x] Write tests for the question of a `blocked` item of `flow recover`.
- [x] Add `qcontext.py` to the Code Layout diagram and table of `driver.md`.
- [x] Run the unit run and `python3 -m unittest tests.test_autopilot_conductor_story tests.test_autopilot_decision tests.test_autopilot_recover`.

### Task 6: Group reports, the update block and draft answers

**Files:**
- Modify: `cli/autopilot_driver/reportgroup.py`, `flowdone.py`, `reportline.py`, `updateblock.py`, `flowtext.py`, `qshow.py`, `questions.py`, `watch.py`
- Modify: `tests/test_autopilot_reportgroup.py`, `tests/test_autopilot_reportline.py`, `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot_question_explain.py`, `tests/test_autopilot.py`

- [x] `report --group` saves the flows that it showed in full, each with its end key.
- [x] Add `mark-reported --flow F --group`: it marks each saved flow that still has that end. Keep a running flow unmarked.
- [x] The `REPORT` line and the wake line name this command when they name `--group`.
- [x] The update block of a flow asks for no sentences of the chat. A run with no flow keeps its text.
- [x] Remove the `trivial:` exception of `unshown_warning`: an agent answer to a draft that nobody saw gets the warning.
- [x] Write tests for each step above.
- [x] Run the unit run and `python3 -m unittest tests.test_autopilot_report_ends tests.test_autopilot tests.test_autopilot_flowwatch`.

### Task 7: The watch documents give the chat only three steps

**Files:**
- Modify: `plugin/skills/autopilot/references/orchestrator.md`, `report.md`, `monitoring.md`, `response-times.md`
- Modify: `plugin/skills/autopilot/SKILL.md`, `plugin/skills/autopilot-design/SKILL.md`
- Modify: both `plugin.json` files, `metadata.version` of each `SKILL.md`, `README.md`, `plugin/README.md`
- Modify: `tests/test_plugin_contract.py`, `tests/test_plugin_find_cli.py`

- [x] A question: run `AP question shown`, show the full `text` unchanged, relay the reply. When the host cuts the output, read the rest first.
- [x] Remove the trivial judgement, "Critical or Trivial" for a flow, each explanation of the chat and each "short form".
- [x] Remove the 1 to 3 sentences below the update block of a flow.
- [x] Remove "A `complete` epic". Say that the owner merges the request and handles a later conflict.
- [x] End of a flow (c4): run the command that the line names, show all reports in full, then mark each shown flow.
- [x] `mark-reported --group` is new in CLI 1.4.0. Put `AP --version` and 1.4.0 before this instruction in the same section. Add the option to the `REPORT` pattern of `tests/test_plugin_find_cli.py`, with a good case and a bad case.
- [x] In `plugin/README.md`, row "The flow is `done`": remove the sentence that the chat corrects a conflict or a failed check. Say that the owner handles it.
- [x] With a CLI older than 1.4.0: show the text of the question, give the upgrade step, and do no manual work.
- [x] Set the next free plugin version (2.27.0 when no other merge takes it), with a "What Is New" part.
- [x] Run the unit run and `python3 -m unittest tests.test_plugin_calls_cli tests.test_plugin_contract`.

### Task 8: Recovery and control follow the same rule in a flow

**Files:**
- Modify: `plugin/skills/autopilot/references/recovery.md`, `control.md`, `limits.md`, `plan-revision.md`, `driver.md`
- Modify: `plugin/skills/autopilot-run/SKILL.md`, `plugin/skills/autopilot-plan/SKILL.md`
- Create: `tests/test_plugin_relay.py`
- Modify: `tests/test_plugin_contract.py` (entries that change)

- [x] In a flow, the driver and the `run-failed` model do the recovery. The model asks the user and changes no plan and no code.
- [x] Limit "Known Problems", "Diagnosing Unknown Failures" and the hand fixes to a run with no flow. A commit by hand is an action of the owner.
- [x] In a flow, a plan change goes through `AP change add`. A request to explain the changes is side work.
- [x] A router fallback in a flow: show the line only.
- [x] In a flow, a `blocked` item of `flow recover` has a question of the driver. Remove the details file and the `question add` of the chat from `recovery.md`. With a CLI older than 1.4.0 (`AP --version`), show the item and give the upgrade step.
- [x] Remove the correction text of "Reattach". In `driver.md`, remove it from "The Done State" and from "The epic step" ("Until the final report, the chat corrects it").
- [x] Write the test: no flow instruction tells the chat to run `git`, `gh` or `glab`, or to edit a plan or code file. Each exception is one section for a run with no flow, with its reason. An unused exception fails.
- [x] Write the test for a chat that comes back to a `done` flow: the text of `flow next`, of `flow recover` and of "Reattach" gives no correction step.
- [x] Run the unit run and `python3 -m unittest tests.test_plugin_contract`.

### Task 9: The whole-flow test

**Files:**
- Create: `tests/test_autopilot_relay_scenario.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`, with the reason)

- [x] Use a new temporary folder, the fake host, the fake runner and the fake models.
- [x] Start an epic flow and a SIMPLE flow that run in parallel. Act as the chat with `AP` commands only.
  The SIMPLE flow starts after `design start` of the epic: before it, one flow takes the files of the other one (`docs/backlog/20261231-autopilot-parallel-flows-move-files.md`).
- [x] Check that the start and implement questions hold the full explanation and the context.
- [x] Run to `done`. Then merge the requests in the fake host, as the owner.
- [x] Check that one `report --group` shows both flows, and that one mark command marks both.
- [x] Check that no process or model starts for a request after `done`.
- [x] Run `python3 -m unittest tests.test_autopilot_relay_scenario` and the unit run.

### Task 10: Verify acceptance criteria

- [x] Run the full test run one time: `python3 scripts/run_tests.py --all`. Fix a failure and run only its file again.
- [x] Run `python3 scripts/validate_plugins.py` and `claude plugin validate ./plugin`.
- [x] Check that the contract tests and the whole-flow test pass.
- [x] Check each point of the story and of c1, c4, c5 and c9 against the code and the documents.

### Task 11: Release notes, backlog and documentation

**Files:**
- Create: `docs/releases/v1.4.0.md`, `docs/backlog/20261231-autopilot-relay-real-chat-check.md`
- Modify: `AGENTS.md`, `plugin/skills/autopilot/references/driver.md`, `docs/backlog/README.md`, `docs/backlog/20261229-autopilot-message-bus-for-all-agents.md`
- Delete: `docs/backlog/20261229-autopilot-chat-is-only-a-relay.md`

- [x] Write the release notes of CLI 1.4.0. Name the check of the owner with a real chat at low effort.
- [x] In the notes and in the release steps of `AGENTS.md`: push the tag directly after the merge of the final request.
- [x] Add the backlog item for the owner check. Remove the P1 item, its index line and each link to it.
- [x] `driver.md`: the question text, the explanation, the context, `mark-reported --group` and the full design check. Also change the two quotes of the update block marker ("add 1 to 3 short plain sentences") to the new text of Task 6.
  The quote in the `next` example stays, because its session has no flow. The text of a flow is below the example. A test compares both quotes with the code.
- [x] `AGENTS.md`: each new question path gives a context; the explanation follows the revision of its source.
- [x] Run the unit run and `python3 -m unittest tests.test_plugin_contract`.

## Post-Completion

These steps are for the owner. No agent does them.

- Merge the final request, then push the tag `v1.4.0` at once.
- Run one real test epic with a chat model at low effort. The log must show only `AP` commands from the chat.

# Let autopilot do all the work of a flow

| | |
|---|---|
| Status | Not started. |
| Date | 2026-12-29 |
| Scope | The CLI driver (`cli/autopilot_driver/`, `VERSION` 1.4.0), the plugin (`plugin/`), `AGENTS.md`, `docs/releases/`, `docs/backlog/` and the tests. |
| How it was made | The task is the backlog item `20261229-autopilot-chat-is-only-a-relay.md`, six related items and one gap in the update offer. `ralphex --design` read the items and the code. The owner answered two design questions. The owner then revised the draft: the driver does nothing with the final request after a flow is `done`. |
| Next step | Each story in [Implementation stories](#6-implementation-stories) becomes its own plan in `docs/plans/`. The plan of a story settles its open questions. This file is in `docs/designs/` because the runner treats every file in `docs/plans/` as a plan. |

<!-- autopilot:steps -->
| Story | Title | Depends on | State | Plan | Branch | PR |
|---|---|---|---|---|---|---|
| 1 | Finish all work of the epic gate before done | none | done | `docs/plans/20261229-finish-all-work-of-the-epic-gate-before-done.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-1-finish-all-work-of-the-epic-gate-before` | [#54](https://github.com/svtlv/autopilot/pull/54) |
| 2 | Skip a limited Codex review | none | done | `docs/plans/20261229-skip-a-limited-codex-review.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-2-skip-a-limited-codex-review` | [#52](https://github.com/svtlv/autopilot/pull/52) |
| 3 | Print the status of all stories | none | done | `docs/plans/20261230-print-the-status-of-all-stories.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-3-print-the-status-of-all-stories` | [#53](https://github.com/svtlv/autopilot/pull/53) |
| 4 | Print the final report with one command | 2 | done | `docs/plans/20261230-print-the-final-report-with-one-command.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-4-print-the-final-report-with-one-command` | [#55](https://github.com/svtlv/autopilot/pull/55) |
| 5 | A report model writes the explanation before done | 1, 4 | done | `docs/plans/20261231-a-report-model-writes-the-explanation-before-done.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-5-a-report-model-writes-the-explanation-be` | [#57](https://github.com/svtlv/autopilot/pull/57) |
| 6 | Offer updates of autopilot and its plugin | none | done | `docs/plans/20261230-offer-updates-of-autopilot-and-its-plugin.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-6-offer-updates-of-autopilot-and-its-plugi` | [#56](https://github.com/svtlv/autopilot/pull/56) |
| 7 | The chat is only a relay | 1, 2, 3, 4, 5, 6 | done | `docs/plans/20261231-the-chat-is-only-a-relay.md` | `feature/let-autopilot-do-all-the-work-of-a-flow-7-the-chat-is-only-a-relay` | [#58](https://github.com/svtlv/autopilot/pull/58) |
<!-- /autopilot:steps -->

## 1. Goal

Autopilot does all the work of a flow while the flow is in progress. The chat only runs `AP` commands, shows their text, and relays questions and answers. So the owner can think about a task with a high reasoning effort and then run the flow with a low effort. When a flow is `done`, the final request belongs to the owner only. The setup gate also offers an update of autopilot and of its plugin before new work.

### Non-goals

- No work on the final request after `done`. The driver does not read it for conflicts or failed checks, does not open the flow for them, and starts no process or model for them.
- No correction by the chat, before or after `done`. After `done`, the owner merges the request and handles a later conflict.
- No change of the look for the clean-up of merged branches (`cleanwatch`).
- No merge of the final request by the driver.
- No new gate for a SIMPLE flow. It ends at its publish, as today.
- No change of the work before a flow starts: the task text and the triage recommendation stay with the chat.
- No change of side work. A request of the user that is no flow step still goes to a subagent of the chat.
- No update that installs with no yes of the user.
- No tag and no release by a story or an agent.

## 2. Today

**The epic gate.** When each story ended, `conductepic` merges the base into `epic/<slug>`, publishes, and reads the request. A conflict or a failed check starts a fix with a decision model. When the request is ready, the flow is `done`. So a conflict that the owner causes while stories run comes to the gate, and the driver corrects it.

**A gap at the end of the gate.** The CI record keeps a ready result for a head commit, and `cicommit.look` then reads the host no more for that head. The last step before `done` (`ready`) checks the request, its base, its head and the stories. It does not check the conflict state or the checks. The base comes into the branch at most one time for each poll interval, and after `retries` such merges it stays out. So a late conflict can stay with a flow that is `done`.

**After the end.** A `done` flow is quiet. The watchdog reads its final request only for the clean-up. `orchestrator.md` ("A `complete` epic"), `report.md`, `driver.md` ("The Done State") and the `autopilot` skill tell the chat to correct a later conflict or failed check.

**Report.** `AP report` gives JSON. The chat writes the report from it and from the branch changes. `termreport.render` prints a fixed text with no model, but only for a terminal watcher.

**Status.** `monitoring.md` gives the chat a layout for the status of all stories. The chat fills it from `AP flow status` and the run logs.

**Review limit.** `rule: skip-review` acts only on a run that failed on a long limit. On a short limit, the runner waits. Without the rule, a limit that resets after `usage_wait` ends in a question of a decision model.

**Other judgements of the chat.** The chat decides if a draft review is trivial. It explains a draft before a question.

**Updates.** `updates.UPDATE_SOURCES` compares only ralphex and agrouter. No path compares the CLI or the plugin with a newer version. `find_cli.py` names the plugin commands only for the marketplace `svtlv-autopilot`.

**Known faults in the same code.** Six backlog items: the gate does not read a newer merged final request; a push of the user to the epic branch starts a fix model; `retries = 0` keeps the base out of the epic branch; a lost flow log hides problem notes; a `done` flow with no report gets no reminder; a weekly Codex limit stops a run.

## 3. Target architecture

All work on the final request happens before `done`. The gate reads the base, the conflict state and the checks one more time as its last step. The driver writes all text that the user reads. After `done`, no new process and no new model acts for the request.

```
 flow in progress                                                        flow done
 stories ─► epic gate ─► ready ─► report model ─► last look ─► `done` ─► the owner merges and
                 ▲                                   │                   handles a later conflict
                 └── base moved, conflict, failed ◄──┘
                     check: decision model

 driver ──► update lines · status text · report text ──► chat shows them
```
**Note:** the gate goes back to its correction work until the last look is clean. Only then the flow is `done`.

**The last look.** It reads the host again, also for a head that has a saved ready result. A moved base, a conflict or a failed check sends the gate back to its work. The limits of today apply: `fix_retries` for each event and `story_decision_starts` for the epic. The limit `retries` applies to the base merges only. GitHub does not run the checks again when only the base moves. So with the default of open question 1, a later move of the base can reach `done` with no check against the new base. When the fix attempts are used, the gate first asks `Stop the flow` or `Try again`, and a timer takes `Try again` one time (`EPIC_ASKS`). When that does not help and the user gives no answer, the flow ends `incomplete` with the action of the user. A change that comes after the last look belongs to the owner.

**Update lines.** The gate shows its work with its news lines, as today. They stop at `FLOW done`.

**The report.** One command renders it from the saved records when it runs. So it has the final result (`complete` or `incomplete`) and the problem, draft and clean-up rows of that time. For a flow with code changes, the driver starts one headless report model before the flow is `done`. The model writes the summary and the explanation with diagrams, and the driver saves only this text. The command puts the text into the fixed template. When the model fails, or the host cannot meet the read limits of section 5, the report has no explanation. A correction of the last look adds template lines and starts no second model. A stopped flow gets the template only.

**The reminder.** The end of a flow gives one line that names the report command. `flow next` prints it with `FLOW done`. When no chat watches, the driver sends it one time as a wake line. No process waits for an answer, and nothing repeats the line. A chat that watches but is at its usage limit gets no wake line, only the text of `flow next`. This case stays open.

## 4. Components

| Component | Change | Owns |
|---|---|---|
| `conductepic`, `cicommit`, `epicsync`, `epicready`, `steps` | Changed: the last look before `done`, and a manual `design publish` that does not pass the gate | The end of the epic gate |
| `prhost`, `mergedrequest`, `decidecheck`, `retry` | Changed: the four fixes of the gate and of the problem log | Their own paths |
| `supervisor`, `conductfail`, `conductstory`, `conductrules` | Changed: the driver ends a limited external review, and a later run uses the reviewer again | The review rule |
| Report command (new), `termreport`, `reportfacts`, `flowwatch` | New and changed: one command that renders the report from the records, and the line at the end | The report text |
| Report model (new), with the watchdog, stop, pause, recover and account switch paths | New: a session kind with no tools that writes before `done` | The saved text of the model |
| `conductprompt`, `epicexplain` | Changed: the driver explains each draft that it asks about | The explanation file of a question |
| Status command (new) | New: prints the status of the stories of one or of all flows | Nothing: it reads saved records |
| `updates`, `doctor` | Changed: they also compare the CLI and the plugin | The update cache |
| Plugin documents and `find_cli.py` | Changed: the chat only runs commands, shows text and relays. New update steps | The chat instructions |

## 5. Security

- **Consent.** The approval of the epic covers the merges into `epic/<slug>` and the pushes to it, only until the flow is `done`. The driver never rebases, never forces a push, never writes to the base and never merges the final request.
- **After the end.** No new read of the host, no new process and no new model for the request. The read for the clean-up stays as it is.
- **Credentials.** No change. The gate uses the `gh` or `glab` login of the user.
- **Report model.** Its input holds repository text, which is untrusted. It does not use the launch of a decision model (`decidecommand`), which gives write rights. The driver puts all input into the prompt, and the model reads no file. On Claude Code, it starts with no tool, no MCP server, no hook and no project file, in a new empty folder. The driver takes its answer from the output. A Codex read-only sandbox can still read local files, so a Codex executor gets the template only. Each other host that cannot meet these limits also gets the template. The driver removes control characters, secrets and local paths from the output. The output is never a wake line.
- **Wake lines.** The reminder holds fixed text and ids only.
- **Update check.** It reads public GitHub data with a generic client name and no login. It installs nothing without a yes.

## 6. Implementation stories

Each story ships alone and keeps the system working. A pull request that changes `plugin/` raises the plugin version. Stories can run in parallel, so each such pull request takes the next free version number when it merges. The first story that merges and adds a command or an option (3, 4 or 6) sets `VERSION` to 1.4.0. A new instruction for a command of CLI 1.4.0 has its version check. With an older CLI, the chat shows the upgrade step and does no manual work in its place. The CLI range does not change.

```
1 epic gate ──────────────────────────┬──▶ 5 report model ──┐
2 review limit ──▶ 4 report command ──┘                     │
1, 2, 4 ────────────────────────────────────────────────────┼──▶ 7 relay documents
3 status text ──────────────────────────────────────────────┤
6 update offer ─────────────────────────────────────────────┘
```
**Note:** stories 1, 2, 3 and 6 need no other story. Story 4 needs 2. Story 5 needs 1 and 4. Story 7 needs all other stories.

### Story 1 — Finish all work of the epic gate before done
**Depends on:** none

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- The last step before `done` reads the base, the conflict state and the checks again, also for a head with a saved ready result. A conflict or a failed check goes to the decision `merge-conflict` or `ci-failed`, with the limits of today.
- Add a test with two epics: the owner merges the first one while the second one is still in progress. The second one merges the base, corrects the conflict and ends `ready to merge`, with no action of a chat.
- Add a test for a base that moves after the ready result and before `done`.
- The last look cannot use `cicommit.look(force=True)` as it is, because that call keeps the stored result when the host gives no answer. A read with no answer is a wait, so an old ready result never passes. Add a test.
- A manual `AP design publish` no longer makes a flow with a conductor `done` (`steps.publish_epic` with `close=True`, `flowdone.close_epic`). It publishes only, and the gate ends the flow after its last look. The driver names this command as an owner action while an epic question is open (`mergedrequest.report`). A flow with no conductor record ends as today. Correct this rule in `AGENTS.md` and `driver.md`, and add a test.
- The gate reads a newer merged final request when the recorded one lacks a part.
- A push of the user to the epic branch starts no new fix model. The gate reads the checks of that commit.
- With `retries = 0`, the gate merges the base at least one time.
- The driver restores a lost flow log before it reads or writes problem notes.
- Remove each fixed item and its index line: `20261228-autopilot-newer-merged-final-request-is-not-read`, `20261224-autopilot-user-push-to-the-epic-before-try-again`, `20261224-autopilot-zero-retries-keeps-the-base-out`, `20261224-autopilot-problem-notes-miss-a-lost-log`.
- The last look compares the base commits, not only the name of the base branch. Test it with `retries = 0` and with a second change of the base.
- The new lookup of a merged request is only for the final request of an epic with a missing part. It checks the repository, the branch, the base, the age, the contents and the proof of the request before it accepts it. `prhost.find` keeps its behavior for the requests of stories and SIMPLE flows.
- The news line `ready to merge` comes after the last look, not before it. Test the lines when a late failure cancels the ready state and the driver corrects it.
- **Done when:** the new tests of the last look and of the manual publish pass, and the four items are removed with a passing test for each of their criteria.

### Story 2 — Skip a limited Codex review
**Depends on:** none

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- With `rule: skip-review`, the driver also ends the wait of an external review for a short usage limit.
- With no rule, a Codex review limit that resets after `usage_wait` lets the run go on with no external review and no question.
- Only a limit of Codex counts. Claude also works in the external review phase, because it evaluates the findings. The runner line names the tool (`LIMIT_WAIT_RE`, group 2). A Claude limit never skips the review.
- This story covers runs only. A plan review and a design review that wait for a Codex limit are out of scope.
- A run after the reset uses the reviewer again, also a later run of the same story.
- The records name each run that had no external review.
- `AP report` gives these runs, with a test, before the backlog item goes. Story 4 shows them in the new report.
- Remove `20261225-autopilot-review-with-claude-when-codex-is-limited` and its index line.
- **Done when:** a test with a fake runner passes for a short limit with the rule, a long limit with no rule, a Claude limit in the review phase and a later run after the reset.

### Story 3 — Print the status of all stories
**Depends on:** none

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- One command prints the status in the layout of "The Status of All Stories": first line, table, diagram, Note and side task lines.
- It works for one flow and for several flows. It uses no model and reads saved records only.
- Titles come from the repository, so the command removes control characters.
- `monitoring.md` tells the chat to run the command and to show its text.
- Set `VERSION` to 1.4.0 when no story did this before.
- **Done when:** the command prints the layout for two flows from test records.

### Story 4 — Print the final report with one command
**Depends on:** 2

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- One command renders the complete final report from the saved records when it runs, in the layout of `report.md`, with the runs that had no external review. It uses no model.
- `termreport` does not have several parts of this layout, such as the explanation, the model tables, the decision models and the open items. Add them. The explanation is empty until story 5.
- The end of a flow with no `reported` time gives one line with the report command: in `flow next`, or as one wake line when no chat watches. A flow with that time gets none.
- One record for each end of the flow says that this line was given. `flow next` and the wake path share it. Test a second call, a change of the watcher and `mark-reported`.
- The terminal watcher (`termwatch.finish`) prints the same report as the command. Test a stopped flow, a failed end and an older flow with missing records.
- `report.md` and `orchestrator.md` tell the chat to print, show and mark the report.
- A chat that watches but is at its usage limit gets no wake line. Keep this case open in one new backlog item. Remove `20261209-autopilot-done-flow-report-no-wake-up` and its index line.
- Set `VERSION` to 1.4.0 when no story did this before.
- **Done when:** the command prints a full report from test records, and both cases of the line at the end have a passing test.

### Story 5 — A report model writes the explanation before done
**Depends on:** 1, 4

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- For a flow with code changes, the driver starts one report model. It gets a model and an effort as a decision model does, but it has its own launch with the read limits of section 5. The report lists this start.
- The driver collects the input, saves only the text of the model before the flow is `done`, and runs no model or process of the report after the end.
- The driver ends a model that is still running at its time limit, before it closes the flow. A conductor that starts again finds the model that it started, and starts no second one. Test both.
- The driver saves the commit that the explanation describes. When a later correction changed the code, the report names this commit and lists the later corrections.
- The new session kind has its rule in the watchdog, stop, pause, recover and the account switch.
- The last look of the gate comes after the report model. A failed or slow model holds no end.
- The security rules of section 5 apply to the launch and to the output of the model.
- **Done when:** tests with fake CLIs show the report with and without the model text, the launch with no tools on Claude Code and the template on Codex.

### Story 6 — Offer updates of autopilot and its plugin
**Depends on:** none

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- `doctor --updates` also compares the CLI with its newest GitHub release, and the plugin with its newest version on the default branch of its repository.
- For the CLI, the check skips a pre-release. `updates.latest_release` skips only drafts today, and a tag with a suffix makes a pre-release.
- The skill gives its loaded version, its host and its marketplace to `doctor`, because the CLI reads no file of `plugin/`. The marketplace comes from the path of the skill folder. When the path names none, `doctor` gives no plugin command and names `install.md`.
- The CLI and the plugin have their own keys, because `cli` in `doctor` is ralphex. The user can skip each one alone, so `--skip-updates` also gets the loaded plugin version.
- The gate asks the same timed update question. Skip, offline and the cache act as for the other tools.
- `install.md` and `preflight.md` give the upgrade step for each install way of the CLI and for each plugin host, with the real marketplace name. `find_cli.py` gives the same names.
- A yes to the update question gives setup the accepted updates. Setup runs the upgrade of each one and then checks its version.
- After a plugin update, the chat says that a new session loads it.
- With active sessions, the gate recommends to continue.
- A new option of `doctor` has its version check.
- Set `VERSION` to 1.4.0 when no story did this before.
- **Done when:** tests show the offer, the skip, the offline and the cached case for the CLI and for the plugin.

### Story 7 — The chat is only a relay
**Depends on:** 1, 2, 3, 4, 5, 6

- Each task: a test uses its own new folder from `mktemp -d` and never deletes or writes the autopilot state folder, a flow file or another worktree. Fix a small issue in scope; record any other one as one item in `docs/backlog/`.
- `orchestrator.md`, the skills, `monitoring.md` and `report.md` give the chat only these steps for a flow: run an `AP` command, show its text, relay a question or an answer.
- Remove the correction work of "A `complete` epic" from `orchestrator.md`, `report.md`, `driver.md` and the `autopilot` skill. They say that the owner merges the request and handles a later conflict.
- The chat no longer judges a review as trivial and writes no explanation of its own. The driver gives the text of each question. `orchestrator.md` no longer asks for 1 to 3 sentences of the chat below the update lines.
- A draft question that reaches the chat goes to the user, and its timer takes `accept`, as today. `conductprompt.ask_draft` adds such a question with no model and no explanation. The driver writes a short explanation with no model, as `epicexplain` does for an epic, and attaches it with a link to the draft. The format problems stay in the question.
- `recovery.md`, `control.md` and `limits.md` follow the same rule for a flow with a conductor. A single run with no conductor keeps its steps.
- In such a flow, the driver and the `run-failed` decision model do the recovery. The model changes no plan and no code: it asks the user. A change of the plan that the user wants goes through `AP change add`. A fix that needs a commit by hand is an action of the owner.
- So in a flow the chat does no fix of "Diagnosing Unknown Failures", no hand fix of `control.md` and no router config fix of `limits.md`. For a router fallback, it shows the line. A request to explain the changes is side work.
- `control.md` ("Reattach") also tells a chat to correct a conflict after `done`. Remove this too, and test the text for a chat that comes back to a `done` flow.
- A test checks that no flow instruction tells the chat to run `git` or a host command, or to edit a plan or code file.
- A whole-flow test with a fake host runs from the approval to `done` and the merge of the request by the owner, with `AP` commands only.
- Write `docs/releases/v1.4.0.md`. It names the owner check with a real chat at low effort.
- A merge into `master` releases the plugin at once, but CLI 1.4.0 comes only with its tag. So `docs/releases/v1.4.0.md` and the release steps of `AGENTS.md` tell the owner to push the tag directly after the merge of the final request.
- Add one backlog item that records this check until the owner does it.
- Remove `20261229-autopilot-chat-is-only-a-relay` and its index line. The owner changed its first four criteria (section 8).
- **Done when:** the plugin validation, the contract tests and the whole-flow test pass, and the P1 item is removed.

## 7. Open questions, settled per story

The plan of each story settles the questions of its rows and records the answer. The defaults are proposals, not decisions.

| # | Story | Question | Proposed default |
|---|---|---|---|
| 1 | 1 | The base moved, and the limit of base merges is used. Does the last look merge it? | Yes, one more time for each end. So the checks run with the new base. A later move is judged by the conflict state and the checks of the head |
| 2 | 1 | Does the last look count as a try of the host? | No. It is one forced read. A read with no answer waits and never uses the stored result, so the flow is not `done` |
| 3 | 2 | How does the driver end a runner that waits in place? | As `skip-review` does today. On Windows, it restarts the run with no external review |
| 4 | 2 | Which limit text counts as a Codex review limit? | Only a limit in the external review phase whose runner line names Codex (`LIMIT_WAIT_RE`, group 2) |
| 5 | 5 | Which limits does the report model have? | One start for each end of the flow, no retry, the time of `decision_wait`. It is not part of `story_decision_starts`. The plan sets the largest input, and a larger one gets the template |
| 6 | 5 | Which ends get a report model? | Each end that a conductor makes for a flow with code changes. The end pass, a stopped flow and an end by hand get the template only |
| 7 | 6 | Where does the newest plugin version come from? | The `plugin.json` on `master` of `svtlv/autopilot`, because the marketplaces follow `master` |
| 8 | 7 | The acceptance criterion of a real test epic needs a released CLI and real models. Who does it? | The owner, after the release. One backlog item records the check until then |
| 9 | 5 | Which launch gives the report model its read limits on each host? | Claude Code: `claude -p` with `--tools ""`, `--strict-mcp-config` and `--safe-mode`, in a new empty folder. Codex: no model, because its read-only sandbox can read local files |

## 8. Decision log

| Decision | Alternatives considered | Why | Decided by |
|---|---|---|---|
| After a flow is `done`, the final request is the responsibility of the owner only. The driver does not read it for conflicts or failed checks, opens no flow and starts nothing | A watch that opens the flow again (the first answer, now replaced). A state before `done`. A repair job | The owner changed the first answer | user |
| While a flow is in progress, also in the gate before `done`, the driver corrects each conflict and failed check. The chat never does this work | Keep the correction in the chat | The chat is only a relay | user |
| The first four acceptance criteria of the P1 item change to: (1) after `done`, the driver does nothing with the final request; (2) before `done`, a decision model corrects each conflict and failed check, with build, tests and push, and the chat runs no `git` or host command; (3) when one of two conflicting epics is merged while the other is in progress, the driver corrects the other before `done`; (4) `flow next` shows this work as update lines while the flow is in progress, and the documents say that the owner handles the request after `done` | The criteria with a watch until the request is merged or closed | The item can be removed when the rest is done | user |
| The report model writes before `done`. The reminder is one line at the end, with no process that waits | A report model or a reminder process after the end | No model and no process of the report runs after the end | user |
| The driver saves only the text of the model before `done`. The command renders the report from the records when it runs | Save the complete report before `done` | The result, the problem rows and the clean-up rows are set at the end, after that save | agent |
| The report model has its own launch with no tools. A Codex executor gets the template only | The launch of a decision model. A Codex read-only sandbox | The input is untrusted, and both alternatives give rights or file reads that the model does not need | agent |
| A manual `design publish` does not make a flow with a conductor `done` | Keep the close by hand | Each end of a success has the last look | agent |
| In a flow, the driver and the `run-failed` decision model do the recovery. A fix by hand is an action of the owner | The chat edits, tests and commits. A decision model that changes code | The chat is only a relay, and the event makes no commit today | agent |
| The look for the clean-up of merged branches stays as it is | Extend it for conflicts and checks | The owner said so | user |
| A report model of the driver writes the summary and the explanation. The report comes without it when the model fails | A fixed template only. A template with the existing story and request texts | The report keeps an explanation with diagrams | user |
| The last step of the gate reads the base, the conflict state and the checks again | Keep the saved ready result | A late conflict must not reach `done` | agent |
| A SIMPLE flow gets no new gate | A CI and conflict wait for a SIMPLE flow | The item and its evidence are about epics, and no chat step corrects a SIMPLE request | agent |
| The CLI range does not change. With an older CLI, the chat shows the upgrade step and does no manual work | A minimum of 1.4.0 in the same change | It follows the rule of `AGENTS.md` and the last owner choice on this point | agent |
| The chat no longer judges a review as trivial. A draft question that reaches the chat goes to the user, with an explanation of the driver | Keep the judgement in the chat. A second model that judges it | The task says that the chat makes no judgement of its own, and the timer keeps the flow moving | agent |
| The skill gives the plugin version, the host and the marketplace to `doctor` | The CLI reads the plugin files. The chat selects the upgrade step | The CLI reads no file of `plugin/`, and the loaded version is the one that counts | agent |
| The last look and the four gate and log fixes are one story | One story for each | They are small and change the same gate | agent |

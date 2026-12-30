---
worth: yes
added: 2026-12-29
where: plugin/skills/autopilot/references/orchestrator.md:633
finding_key: autopilot-chat-is-only-a-relay
priority: P1
---
# Let autopilot do all the work of a flow, so the chat only runs commands and shows text

## Goal

The owner thinks about a task with the chat at a high reasoning effort, and then changes the chat to a low effort for the flow. This works only when autopilot does all the work. The chat then runs `AP` commands, shows their text, and relays questions and answers. It makes no correction and no judgement of its own.

```
now:     flow done ─► conductor ends ─► base moves ─► the CHAT merges, corrects, pushes and waits for CI
wanted:  flow done ─► the DRIVER watches the final request ─► decision model corrects ─► chat shows the lines
```

**Note:** the first line is the rule of the skill today. The second line moves the work to the driver.

## Evidence

Three epics ran at the same time in one repository on December 28 and 29, 2026 (CLI 1.2.0, plugin 2.14.0). The code and the skill of CLI 1.3.0 and plugin 2.21.0 still have the same rules.

| Work that the chat did | Cause |
|---|---|
| It merged the base into two epic branches, corrected a conflict, pushed, and waited for the checks. The flows were already `done` | "A `complete` epic" in `plugin/skills/autopilot/references/orchestrator.md:633` tells the chat to do this. `conductepic.epic` returns at once for a `done` flow (`conductepic.py:135`), so no conductor looks at the final request again |
| It would also have to correct a conflict in 29 files, 7 of them production code, when the owner merges the first of two finished epics | The same. Epics that run together often conflict, because each one is checked only against the base of its own end |
| It wrote the final report: it read about 500 KB of JSON from `AP report`, wrote its own script for the tables, and selected the important decisions | "End the Flow" and `report.md` give the report to the chat. The terminal already has a report with no model (`termreport.render`), but the chat does not use it |
| It read the run log and ran `AP skip-review` for each run that reached a short Codex limit. Later it set the rules back to Codex | `rule: skip-review` works only for a run that failed on a long limit. For a short limit, the runner waits and tries again |
| It made the status tables of all stories from `AP flow status` JSON and the run logs | "The Status of All Stories" in `monitoring.md` gives the layout to the chat |

The owner decided on December 29, 2026: a conflict, a failed check and the report are the responsibility of autopilot. The chat only takes the result and shows it.

## Direction

Keep the final request of a `complete` epic under watch until it is merged or closed. Use the decisions `merge-conflict` and `ci-failed` that the epic gate has now. The approval of the epic stays the consent for these pushes. Only the owner merges the final request.

The design must say how a `done` flow does this work: a new state after `done`, or a flow that opens again (`flowreopen`). It must also say which limit stops the tries.

## Acceptance criteria

- [ ] After an epic is `complete`, the driver watches its final request until the request is merged or closed. It does this with no chat open.
- [ ] When the base moves and the request gets a conflict or a failed check, a decision model of the driver corrects it, runs the build and the tests, and pushes. The chat runs no `git` and no host command.
- [ ] Two finished epics that conflict with each other need no work of the chat: after the owner merges the first one, the driver corrects the second one and shows `ready to merge` again.
- [ ] `flow next` shows this work as update lines, also after `done`. It tells the user when the request is ready again and when it needs an action of the user.
- [x] The driver makes the complete text of the final report. One command prints it, and the chat shows it with no change.
- [x] One command prints the status of all stories in the layout of `monitoring.md`, for one flow and for several flows.
- [x] With `rule: skip-review`, the driver also ends the wait of an external review for a short usage limit, and it uses the reviewer again after the reset.
- [ ] `orchestrator.md` gives the chat only these steps: run an `AP` command, show its text, relay a question or an answer. The section "A `complete` epic" has no correction work for the chat.
- [ ] A test epic runs from the approval to the merged request with a chat model at low reasoning effort, and the log shows only `AP` commands from the chat.

## Related work

- Go on with a Claude review when Codex resets after `usage_wait` (done: the driver skips the limited review)
- Wake the chat for a done flow with no final report (done: the watchdog sends one line with the report command)
- [Send the report line to a chat that watches but is at its usage limit](20261230-autopilot-limited-chat-gets-no-report-line.md)
- [Apply recommendations to routine questions throughout a flow](20261215-autopilot-answer-routine-questions.md)

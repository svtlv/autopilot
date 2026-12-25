---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/changerun.py (asked, unrecovered)
finding_key: autopilot-change-batch-ignores-a-stop-answer
priority: P3
---
# Let a stop answer to a question of a change request stop the flow

## Evidence

The decision model of a change request (`plan-change`) can ask the user a question. When the user answers it with a stop word (`Stop the flow`), the flow does not stop:

- With a readable record, `changerun.asked` gives the answer to a new decision model as text.
- With a lost record, `changerun.unrecovered` does not read `driver_question` of the view. It blocks the story, or it refuses the change of a SIMPLE flow. The other stories go on.

`AGENTS.md` and "A Lost Decision Record" in `plugin/skills/autopilot/references/driver.md` say that such an answer stops the flow. The callers with a conductor obey this rule (`conductstop.unrecovered`). The batch has no conductor in `change_plan`, so it needs a way to give the stop to its caller.

## Acceptance criteria

- [ ] A stop answer of the user to a question of a `plan-change` decision stops the flow, with a readable and with a lost record.
- [ ] The plan comes back from its copy, and no model starts.
- [ ] A test covers a story of an epic and the story of a SIMPLE flow.

## Related work

- Story 2 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`.

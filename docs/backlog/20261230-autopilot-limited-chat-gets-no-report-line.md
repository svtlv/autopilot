---
worth: later
added: 2026-12-30
where: cli/autopilot_driver/reportline.py:115
finding_key: autopilot-limited-chat-gets-no-report-line
priority: P3
---
# Send the report line to a chat that watches but is at its usage limit

## Evidence

Each end of a flow gives one line with the command of the final report. A chat that watches gets it from `flow next`. When no chat watches, the watchdog sends one wake line.

A chat can be at its usage limit while its `flow next` still runs in the background. The flow then has a live watcher, so the watchdog sends nothing (`reportline.watched`). When the flow ends, `flow next` prints the `REPORT` line and writes `given`. The chat has no quota to read it. After the reset, no wake line comes, and a new `flow next` gives no `REPORT` line. The user can still ask for the report.

Found on 2026-12-30 in the design of the epic "Let autopilot do all the work of a flow" (story 4). The value is open: the driver does not know that the chat is limited. It must have a source for this fact, or the chat must confirm that it showed the report (`mark-reported`).

## Acceptance criteria

- [ ] A flow that ends while its watching chat is at its usage limit gives the report line again after the reset.
- [ ] A chat that showed the report gets no second line.
- [ ] A test covers both cases.

## Related work

- [Wake a chat that hits a limit while no runner is limited](20261208-autopilot-chat-only-limit-no-wake-up.md): the same unknown reset time of the chat.

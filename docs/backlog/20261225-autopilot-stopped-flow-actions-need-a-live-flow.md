---
worth: yes
added: 2026-12-25
where: cli/autopilot_driver/reportfacts.py
finding_key: autopilot-stopped-flow-actions-need-a-live-flow
priority: P3
---
# Give a stopped flow no owner action that needs a live flow

## Evidence

`reportfacts.owner_actions` gives the action of each open problem, in each state of the flow. After the owner stops a flow, the flow never opens again (`flowreopen`). An action can still say `Try again` or `AP design step <id> --flow <flow> --state queued`. The driver refuses both. The whole flow test of the stop answer found this (`tests/test_autopilot_recovery_flows.py`).

The problem stays a fact of the report. The text of its action is the open point.

## Acceptance criteria

- [ ] The report of a stopped flow asks only for actions that the owner can do.
- [ ] The report of a flow that ended `incomplete` keeps its requeue command.

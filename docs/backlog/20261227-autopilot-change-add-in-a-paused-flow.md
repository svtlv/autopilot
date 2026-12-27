---
worth: yes
added: 2026-12-27
where: cli/autopilot_driver/changes.py
finding_key: autopilot-change-add-in-a-paused-flow
priority: P2
---
# Record a change request that comes while a flow is paused

## Evidence

`changes.refusal` refuses a new change for each state in `flows.QUIET_STATES`. This set holds `pausing` and `paused`. So `change add` records the change as `refused` with the class `flow-stopping`. `flow resume` does not apply it. A change that was recorded before the pause stays and applies after the resume. A review of the pause found this; the plan of the pause does not say what a new change must do.

## Acceptance criteria

- [ ] `change add` records a change of a `pausing` or `paused` flow.
- [ ] The driver applies it after `flow resume`.
- [ ] A stopped or done flow still refuses a change.
- [ ] A test pauses a flow, adds a change, resumes the flow and finds the change applied.

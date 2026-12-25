---
worth: yes
added: 2026-12-25
where: cli/autopilot_driver/endpass.py
finding_key: autopilot-design-rejection-after-a-lost-conductor
priority: P3
---
# Stop the flow for a rejected design when the conductor is lost

## Evidence

A live conductor stops the flow when the user answers no to the design-review question (`conductor.py:421`). The end pass looks for stop words only (`endpass.stop_answer`). The answer `no` is no stop word. So a flow whose conductor the watchdog gave up ends `done` and `incomplete`, not `stopped`. No story started, so no pull request opens.

Story 9 of the retry epic covers the stop answer only.

## Acceptance criteria

- [ ] After a rejected design review, the end pass stops the flow.
- [ ] A timer answer and an approved design do not stop it.

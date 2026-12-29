---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/endpass.py
finding_key: autopilot-draft-rejection-after-a-lost-conductor
priority: P3
---
# Stop the flow for a rejected design draft when the conductor is lost

## Evidence

A live conductor stops the flow when the user rejects the draft of the design session (`conductor.draft_rejected`). The end pass reads `endpass.stop_answer`. It skips each question of a session prompt, and the design draft is one. The answer `reject` is also no stop word. So a flow whose conductor the watchdog gave up ends `done` and `incomplete`, not `stopped`. No story started, so no pull request opens.

## Acceptance criteria

- [ ] After a rejected design draft, the end pass stops the flow.
- [ ] A rejected draft of a story plan and an accepted design draft do not stop it.

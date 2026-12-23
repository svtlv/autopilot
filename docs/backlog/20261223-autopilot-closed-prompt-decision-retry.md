---
worth: later
added: 2026-12-23
where: cli/autopilot_driver/conductprompt.py (catch_up)
finding_key: autopilot-closed-prompt-decision-retry
priority: P3
---
# Start no retry of a decision whose prompt is closed

## Evidence

A decision of a runner prompt can wait `decision_retry_delay` before its retry. The user can answer the prompt in that time. `conductprompt.catch_up` still advances the decision, so the retry starts a model for a closed prompt.

The other followers call `decide.advance` with `abandon`. This one does not: if the same prompt shows again, `follow` reads the abandoned decision, which has no driver question, and takes it as a stop answer.

The unknown that decides the value of a fix: whether a prompt of one session can show again after it was closed.

## Acceptance criteria

- [ ] A retry that waits starts no model when its prompt is closed.
- [ ] A prompt that shows again gets an answer and never a stop.
- [ ] A test covers both cases.

## Related work

- None recorded.

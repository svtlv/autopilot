---
worth: yes
added: 2026-12-16
where: cli/autopilot_driver/recover.py:241
finding_key: autopilot-resume-item-ignores-queued-stop
priority: P3
---
# Do not give a resume item for a lost session with a queued stop

## Evidence

An `AP stop` that a kill cut leaves `{"stop": true}` in the inbox of a lost session. The watchdog skips that session (`watchdog.not_allowed`). `Part.resume` of `recover.py` still gives the item `AP resume <session>`, and `control.resume_session` does not read the inbox. The new session starts with no stop, so the stop of the user is lost.

The same case for a decision model is fixed: `recoverchat.decision_items` gives a `blocked` item (`guard.stop_request`).

## Acceptance criteria

- [ ] `flow recover` gives a `blocked` item, not `resume`, for a lost session whose inbox holds a stop request (`guard.stop_request`).
- [ ] A test covers the item with a stop in the inbox.

## Related work

- `docs/plans/20261216-upgrade-from-the-old-plugin.md`

---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/decide.py (end_head)
finding_key: autopilot-owner-commit-before-the-next-pass
priority: P3
---
# Do not take a commit of the owner as the fix before a conductor saw the end of a model

## Evidence

`end_head` reads the tip of the branch when a pass of a conductor first sees the end of a start, not when the model ended. So a commit of the owner between the end of the model and that pass counts as the commit of the model.

With a live conductor, the window is one pass (2 seconds). With no live conductor, the window lasts until the watchdog or the user starts one. The value decision needs one fact: does an owner commit in this window occur in real flows?

## Fix

Record the tip at the end of the model, for example by the supervisor of the session.

## Related

- `20261224-autopilot-owner-commit-before-a-decision-resume.md`: the same record, after an `AP resume`.

---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/decide.py (end_head)
finding_key: autopilot-owner-commit-before-a-decision-resume
priority: P3
---
# Do not take a commit of the owner as the fix after `AP resume` of a decision

## Evidence

`end_head` compares the tip at the end of a start with the tip before that start. A resume of the session keeps the tip of the first launch. So a commit that the owner makes after the first end and before the resume moves the branch. The end of the resumed session then records it as the commit of a model.

The case needs three steps: the model ends, the owner commits, and then somebody runs `AP resume`.

## Fix

Record the tip at the time of the resume. Do not lose a commit that the resumed model makes before the next pass of the conductor.

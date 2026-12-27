---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/decidebudget.py (story_starts)
finding_key: autopilot-budget-misses-a-lost-decision-folder
priority: P3
---
# Count the decision starts of a decision whose folder is gone

## Evidence

`decidebudget.story_starts` reads the folders that exist in `decisions/`. For a folder with no record and no `starts.json`, `kept_starts` counts the sessions of the models. But when the complete folder `decisions/<id>/` is gone, no code asks for this decision, so its starts do not count.

A check with one lost folder showed it: `story_starts` gave 0, and `kept_starts` gave 1. With `story_decision_starts = 1`, `starts_left` was true. So the story can start more models than its limit. The limit bounds the cost only: no work is lost.

## Acceptance criteria

- [ ] The budget of a story also counts each decision that only the `decide` sessions of the flow name.
- [ ] A decision with a folder counts one time.
- [ ] A test removes a complete decision folder and reads the budget.

## Related work

- Story 2 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`: the budget of a decision whose record cannot be read.

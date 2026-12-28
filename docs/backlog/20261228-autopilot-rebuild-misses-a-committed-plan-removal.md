---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/rebuild.py
finding_key: autopilot-rebuild-misses-a-committed-plan-removal
priority: P3
---
# Count the ticks of a plan that a later commit removed in `flow rebuild`

## Evidence

`rebuild.story_plans` lists the plans with the difference between the fork and the story branch (`git diff --diff-filter=AM`). A plan that the branch added, ticked and then removed or moved out of the plans folder in a later commit is not in that list. So the story gets the state `planning`, and a new plan session can do finished work again. A removal with no commit and a staged move make the story `running`.

## Acceptance criteria

- [ ] A story with a ticked plan that a later commit removed gets no new plan session.
- [ ] A plan that the runner moved to `completed/` stays one plan.

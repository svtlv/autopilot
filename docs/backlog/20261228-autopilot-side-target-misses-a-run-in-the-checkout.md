---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/cleanup.py
finding_key: autopilot-side-target-misses-a-run-in-the-checkout
priority: P3
---
# Read the run branch of a SIMPLE flow that runs in the checkout as a target of side work

## Evidence

`cleanup.side_targets` takes the run branch from `run.branch` and `publish.branch` of `flow.json`. A run in the checkout of the flow with no pull request has its branch in `no_request.branch` only. `flowclean.works` reads this field, and `side_targets` does not. The step of the owner (`cleanfacts.words`) reads `run.branch` and `epic.branch` only.

So a `done` side task whose branch is merged into this run branch stays with the code `unmerged`. The report tells the owner to merge it into the base. With the publish choice `push`, the side work stays until the owner merges the run branch into the base. No work is lost.

## Acceptance criteria

- [ ] In the repository of the flow, `side_targets` also gives the branch of `no_request`.
- [ ] The step of the owner in the report (`cleanfacts.words`) names the same branch.
- [ ] A test has a SIMPLE flow with `no_request.branch` and no `run`, and a side branch that is merged into that branch.

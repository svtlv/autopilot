---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/cleanup.py
finding_key: autopilot-side-target-misses-a-run-in-the-checkout
priority: P3
---
# Read the run branch of a SIMPLE flow that runs in the checkout as a target of side work

## Evidence

`cleanup.side_targets` takes the run branch from `run.branch` of `flow.json`. Only `runcmd.record_run` writes this field, and only `run --new-worktree` calls it. A run in the checkout of the flow, on a new branch, has its branch in `publish.branch` or `no_request.branch` only. `flowclean.final_branches` and `flowclean.works` read these fields, and `side_targets` does not.

So a `done` side task whose branch is merged into this run branch stays with the code `unmerged`. The report tells the owner to merge it into the base. With a pull request, the clean-up after its merge removes the side work. With the publish choice `push`, the side work stays until the owner merges the run branch into the base. No work is lost.

## Acceptance criteria

- [ ] In the repository of the flow, `side_targets` also gives the recorded final branch and the branch of `no_request`.
- [ ] The step of the owner in the report (`cleanfacts.words`) names the same branch.
- [ ] A test has a SIMPLE flow with `publish.branch` and no `run`, and a side branch that is merged into that branch.

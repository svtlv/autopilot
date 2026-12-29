---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/mergeproof.py
finding_key: autopilot-side-work-in-an-unpushed-run-branch
priority: P3
---
# Give a correct step for side work that is merged into a run branch that the driver never pushed

## Evidence

A SIMPLE flow with the publish choice `off` never pushes its run branch. In a repository with a remote, `mergeproof.targets` reads each target from the remote, so this run branch is no target. A side branch that is merged into the run branch stays with the code `unmerged`.

This follows the rule of the merge proof: a local branch proves nothing when the repository has a remote. No work is lost. But the report tells the owner to merge the side work into the run branch, which already has it.

## Acceptance criteria

- [ ] The step of the owner in the report does not ask for a merge that the run branch already has. It says that the run branch is not on the remote.
- [ ] Decide if the local run branch of a `push` or `off` flow can be a proof. The clean-up keeps this branch as the result of the flow. A change also changes the rule of `AGENTS.md`.
- [ ] A test has a SIMPLE flow with `off` and a remote, and a side branch that is merged into the run branch.

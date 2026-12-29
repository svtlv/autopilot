---
worth: yes
added: 2026-12-29
where: cli/autopilot_driver/flowclean.py
finding_key: autopilot-report-row-stays-after-a-manual-delete
priority: P3
---
# Remove the report row of a kept branch that the owner deleted by hand

## Evidence

The clean-up keeps some work with no removal try: a result branch, a story that waits for a requeue and a final branch with no request. `flowclean.clean` saves only why the work stays. `cleanfacts.pieces` reads the parts that stay from the records.

So the report still lists the branch and the worktree after the owner removes them with the Git commands of its step. A new `AP flow cleanup` changes nothing.

## Acceptance criteria

- [ ] `AP flow cleanup` records that a kept part is gone, when a read proves it.
- [ ] The report then has no problem row for this branch.
- [ ] A failed read keeps the row.
- [ ] A test removes a result branch by hand and runs the clean-up again.

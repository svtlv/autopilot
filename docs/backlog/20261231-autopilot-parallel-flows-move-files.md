---
worth: yes
added: 2026-12-31
where: cli/autopilot_driver/worktree.py (session_changes)
finding_key: autopilot-parallel-flows-move-files
priority: P2
---
# Keep the files of another flow in the checkout when a flow moves its own files

## Evidence

A flow moves "its" files from the checkout into its worktree. `session_changes` counts each file that changed after the start of the flow and is not committed. It does not ask which flow wrote the file. So with two flows that start in one checkout, the first one that moves takes the files of the other one.

```
epic flow ──► epic file ─┐
                         ├─► one checkout ─► the first move takes the two files
SIMPLE flow ──► plan ────┘
```

**Note:** the epic file and the plan are not committed while their questions are open. The two flows see both files as their own.

A trial version of `tests/test_autopilot_relay_scenario.py` showed this on December 31, 2026, with real conductors. The epic waited for the start question, and the SIMPLE flow waited for the implement question. Then the user answered both.

| Step | Result |
|---|---|
| The yes to the epic | `design start took the changes of the flow to epic/digest (moved: docs/designs/20261201-digest.md, docs/plans/20261210-cache.md)` |
| The start of the SIMPLE run | `plan file not found: docs/plans/20261210-cache.md`, then the question `run-start` |

`Try again` cannot help, because the plan is now in the branch of the epic. With the answers in the other order, the run would take the epic file: the implement question listed it below "Files that move to the new worktree". No test ran this order.

The scenario test starts the SIMPLE flow after `design start`, so it does not show the defect.

## Acceptance criteria

- [ ] `design start` and the start of a run in a new worktree leave a file that another open flow recorded (its plan, its epic or its backlog items) in the checkout.
- [ ] The implement question does not list such a file as a file that moves.
- [ ] A file that no flow recorded has one clear rule, and the question or the flow log names it.
- [ ] A test answers the start question and the implement question of two flows in one checkout, in the two orders. Both flows end `done`.

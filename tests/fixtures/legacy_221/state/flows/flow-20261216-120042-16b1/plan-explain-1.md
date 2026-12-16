# Add the cache

The reader gets a cache. It is fast.

## Summary

- **[Goal](docs/plans/20261201-cache.md:3)**, the first two sentences of this file.
- **[1 task](docs/plans/20261201-cache.md:6)**, with 2 steps. The runner does one task at a time.
- **1 file** in the file lists of the plan.
- **1 test step**, in 1 of the 1 task.
- **Place: a new worktree in @WORKSPACES@/repo/Add-the-cache from main**, recommended.
- **3 decisions made without the user**, in the last part.

## Explanation

### The Tasks

| Task | Title | Files | Steps |
|---|---|---|---|
| [1](docs/plans/20261201-cache.md:6) | the store | `src/cache.py` | 2 |

### The Files

| File | Change | Tasks |
|---|---|---|
| `src/cache.py` | Create | 1 |

### The Tests

| Task | Test step |
|---|---|
| 1 | write tests |

### The Run

```
plan ─► 1 task ─► reviews ─► push ─► pull request into main
```

**Note:** each arrow points to the next step. The runner makes one commit for each task. The reviews start after the last task.

| Place | Use | Why |
|---|---|---|
| a new worktree in @WORKSPACES@/repo/Add-the-cache from main | recommended | planned on the default branch: the run gets its own worktree and branch in workspaces/, and this checkout stays on main |
| a new branch in this checkout (@REPO@) | possible | — |

When done, I push the branch and open a pull request into main.

### Decisions Made Without the User

| Decision | By | Why |
|---|---|---|
| started the conductor (popen) | autopilot | driver_steps = on: the driver runs the plan, the run and the publish of the simple flow |
| the conductor started (by flow-start) | autopilot | driver_steps = on: the driver runs the plan, the run and the publish of the simple flow |
| the flow started with the plan docs/plans/20261201-cache.md: no plan session | autopilot | plan check: ready |

[Read the full plan](<@REPO@/docs/plans/20261201-cache.md>).

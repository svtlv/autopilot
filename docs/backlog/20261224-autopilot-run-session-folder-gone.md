---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/conductstory.py (watch_run)
finding_key: autopilot-run-session-folder-gone
priority: P3
---
# End the wait for a run session whose folder is gone

## Evidence

The conductor reads the state of the run session of a story in each pass (`conductstory.watch_run`). A session with no `session.json` and no `state.json` has no status, so the pass does nothing. With no copy in the state mirror, the story stays in the stage `run`, and no question comes.

A plan session and a design session with no records get a driver question (`conductheal.gone`). A run session does not, because the questions of a run do not fit. `run-stopped` tells the user to run `AP resume`, which needs the lost records. `run-failed` starts a decision that reads the log of the lost session.

The commits of the lost run stay in the worktree of the story. A new run of the same plan can continue from them.

## Acceptance criteria

- [ ] A run session with no records, also in the state mirror, gets an end: a new run of the same plan, or one driver question.
- [ ] No second run starts while the runner of the lost session can still live.
- [ ] A test covers a story of an epic and the story of a SIMPLE flow.

## Related work

- Story 2 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`: the same case of a plan session and of a design session.

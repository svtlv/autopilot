---
worth: later
added: 2026-12-23
where: cli/autopilot_driver/retry.py
finding_key: autopilot-simple-run-edits-the-limits
priority: P3
---
# Stop a SIMPLE run from changing its own limits

## Evidence

The limits come from `<repo>/.autopilot/config`, where `<repo>` is the `repo` of `flow.json` (`retry.repo_of`). The driver reads them again at each check. A story runs in its own worktree, so its edit of the file has no effect. A SIMPLE run can work in the flow checkout. There the agent of the run can edit the file, and the new value applies to its live session. For example, a higher `run_retries` gives the same session more restarts.

The unknown that decides the value of a fix: whether the owner wants the limits of a flow to stay as they were at its start.

Found while the retry rule was built (plan `20261223-build-one-retry-rule-with-its-limits-in-the-config.md`).

## Acceptance criteria

- [ ] An edit of `.autopilot/config` by a SIMPLE run in the flow checkout does not change the limits of its flow.
- [ ] A test covers this case.

## Related work

- None recorded.

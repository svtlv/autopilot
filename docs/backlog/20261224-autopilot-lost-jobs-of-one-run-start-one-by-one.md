---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/cicommit.py:Runners.ask
finding_key: lost-jobs-of-one-run-start-one-by-one
priority: P3
---
# Start the lost jobs of one GitHub run together

## Evidence

The driver starts one job of an ended run in each read. The run is then open again, so the next lost job waits until the first job ends. A run with several long matrix jobs that got no runner can need more than `ci_wait`. The last jobs then end as `unavailable` or `unfinished`, and the story is blocked although runners are available.

## Acceptance criteria

- [ ] All lost jobs of an ended run that are ready for a try start with one request (`actions/runs/<id>/rerun-failed-jobs`), or in a different way that does not wait for each job.
- [ ] Each job keeps its own count of tries, and a kill sends no request twice.

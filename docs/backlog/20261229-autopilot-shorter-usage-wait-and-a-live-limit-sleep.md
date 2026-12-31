---
worth: yes
added: 2026-12-29
where: cli/autopilot_driver/supervisor/core.py
finding_key: autopilot-shorter-usage-wait-and-a-live-limit-sleep
priority: P3
---
# Apply a shorter usage_wait to a live sleep for each limit

## Evidence

The user can make `usage_wait` shorter while the driver sleeps for a limit. For the Codex limit of an external review, `skip_in_wait` ends the wait at once. For each other limit, the live supervisor sleeps until the reset and starts the runner again.

A lost supervisor is different. The watchdog resumes it at once, and the new supervisor fails the run.

## Acceptance criteria

- [ ] One rule applies to a live and to a lost supervisor for each limit.
- [ ] `limits.md` gives the rule.
- [ ] A test makes `usage_wait` shorter during a live sleep for a limit that is no review limit.

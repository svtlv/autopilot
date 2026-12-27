---
worth: later
added: 2026-12-23
where: cli/autopilot_driver/watchdog.py:48
finding_key: autopilot-chain-restart-limit-is-not-a-setting
priority: P3
---
# Make the restart limit of a lost session chain a setting

## Evidence

The watchdog restarts a lost session chain at most `watchdog.MAX_RESTARTS` (3) times with no progress. The other limits of a restart come from `[limits]` through `retry`, for example `run_retries` and `conductor_retries`. So the user cannot change this one. The scope of the retry rule did not name it.

The unknown that decides the value of a fix: whether 3 restarts are too few or too many in real flows.

## Acceptance criteria

- [ ] A key of `[limits]` sets this limit, with 3 as its default.
- [ ] A test covers the configured value and the default.

## Related work

- None recorded.

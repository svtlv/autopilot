---
worth: yes
added: 2026-12-25
where: plugin/skills/autopilot/references/report.md:249
finding_key: autopilot-report-reference-names-log-dir
priority: P3
---
# Name no `log_dir` as a cause of an agrouter log that is not found

## Evidence

`report.md` says that `router_log.found` is false for no agrouter or no `log_dir`. The change "Read agrouter's default log when no config sets log_dir" (commit `7b08687`, on `master`) makes `ini.router_log_path` read the default folder `.agrouter/logs`. After that change, a missing `log_dir` is no cause.

The branch of the retry epic did not have this change when Story 9 ran, so Story 9 did not copy the fix.

## Acceptance criteria

- [ ] When `ini.router_log_path` has the default folder, `report.md` names two causes only: no agrouter, or no log file.

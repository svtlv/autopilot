---
worth: later
added: 2026-12-16
where: cli/autopilot_driver/timing.py:86
finding_key: autopilot-tests-read-the-repository-config
priority: P3
---
# Stop the tests from reading `.autopilot/config` of the checkout

## Evidence

`timing.autopilot_config` reads the global config (`AUTOPILOT_CONFIG`) and then `<git root>/.autopilot/config`. A test that runs in the folder of the checkout, in the same process, finds the git root of this repository. So it reads the committed file `.autopilot/config` and not a file of its own.

The audit of Story 1 (a `sys.addaudithook` on `open`, with the whole `--all` set) shows about 170 such reads. They come from `timing.load_policy` and `timing.driver_steps`, for example through `questions.add`, `decide.command_for` and the `setUp` of `test_autopilot.py`, `test_autopilot_restore.py`, `test_autopilot_netwait.py` and `test_autopilot_report.py`.

Today the file holds only comments, so the results do not change. A value that someone commits there (a response time under `[timeouts]`, or `driver_steps = off`) changes the result of many tests with no change in those tests. `tests/test_autopilot_import.py` lists the file in `OUTSIDE_READS` so that a move of the file does not go unseen.

Found while Story 1 verified its acceptance criteria (plan `20261215-import-the-code-and-the-tests-and-run-ci.md`).

## Acceptance criteria

- [ ] A test that reads the config of a repository uses a temporary repository, or `tests/autopilot_fence.py` points the repository lookup to a folder with no `.autopilot/config`.
- [ ] A test fails when the committed `.autopilot/config` holds `driver_steps = off` or a `[timeouts]` value.
- [ ] `.autopilot/config` leaves `OUTSIDE_READS` in `tests/test_autopilot_import.py`.

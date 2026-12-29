---
worth: later
added: 2026-12-29
where: scripts/run_tests.py:39
finding_key: unit-run-process-limit-flow-tests
priority: P3
---
# Make the unit run pass with the two flow test files on Linux

## Evidence

`python3 scripts/run_tests.py` exits 1 on Linux, on commit `b6a6c43`. All tests pass, but two files go over `UNIT_PROCESSES` (200):

- `tests/test_autopilot_flow_pause.py` starts 372 processes.
- `tests/test_autopilot_flow_resume.py` starts 1613 processes.

CI does not see it: each Linux and macOS job runs `--all`, and only the unit run has the limit.

## Acceptance criteria

- [ ] The unit run passes on Linux.
- [ ] Each file starts fewer processes, or it is in `INTEGRATION` with its reason.
- [ ] A story pull request still runs these tests on Windows, or the change says that it does not.

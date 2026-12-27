---
worth: later
added: 2026-12-24
where: tests/test_run_tests.py:260
finding_key: hang-test-fails-under-load
priority: P3
---
# Stop the test of a hanging test file from failing on a busy machine

## Evidence

`RunTests.test_a_file_that_hangs_shows_its_log` sets `LIMIT_S` of `scripts/run_tests.py` to 3 seconds. The child process must start Python and print `the last words` in this time. The class is in `ALONE` already, but that helps only against the load of the test run itself. On a machine with a load average of about 105 from other work, the log of the child stays empty and the test fails. It fails also when it runs alone. With a limit of 25 seconds it passes at the same load.

## Acceptance criteria

- [ ] The limit of the test starts only after the child printed its line, so a slow start of Python changes nothing.
- [ ] The test does not take longer on a machine with a normal load.

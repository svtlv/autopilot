---
worth: later
added: 2026-12-24
where: tests/test_run_tests.py:260
finding_key: run-tests-hang-test-fails-under-load
priority: P3
---
# Stop the hang test of the test runner from failing on a busy machine

## Evidence

`RunTests.test_a_file_that_hangs_shows_its_log` sets `LIMIT_S` of `scripts/run_tests.py` to 3 seconds. The child process must start Python, import the test file and print `the last words` in that time. At a load average between 50 and 117 on 4 CPUs, the child printed nothing in 3 seconds, and the test failed: `'the last words' not found`. The class is in `ALONE` already, but the load came from other projects on the same machine. At a load of about 40, the test passed three times out of three.

The open question: is a test that depends on the load of other programs worth a change? CI has no such load.

## Acceptance criteria

- [ ] The test proves that the log of a file that hangs is shown, and the start time of Python does not change its result. For example, the time limit starts after the child printed its line.
- [ ] No test raises a time limit.

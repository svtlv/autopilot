---
worth: later
added: 2026-12-24
where: tests/test_autopilot_side_views.py:95
finding_key: test-time-limits-fail-under-load
priority: P3
---
# Stop the time limits of the tests from failing on a busy machine

## Evidence

Two tests failed at a load average between 60 and 100 on 4 CPUs. Other projects on the same machine made the load.

- `Lines.test_the_start_line_comes_once_with_a_report_and_ends_no_wait` (`tests/test_autopilot_side_views.py`) permits 5 seconds of wall clock time for one `flow next`. The call took 9.1 seconds. The test passed later when it ran alone.
- `Merge.test_a_later_publish_resolves_the_conflict_of_a_blocked_story` (`tests/test_autopilot_steps.py`) runs `AP publish` through `FlowRepo.ap` of `tests/test_autopilot_flows.py`, which permits 60 seconds. It failed two times. The second time, it used 15 seconds of CPU time in 331 seconds. With 600 seconds for each command, all 9 tests of the file passed.

One more test failed at a load average between 10 and 13. `Hook.test_the_real_cli_answers_through_the_hook` (`tests/test_plugin_calls_cli.py`) is in `ALONE`. It still failed in one unit run and in one of three runs of its file. The finder gives `--version` 4 seconds. With less load, the call took 0.3 to 0.7 seconds.

The open question: is a test that depends on the load of other programs worth a change? CI has no such load.

## Acceptance criteria

- [ ] The side line test proves that a start ends no wait, and the start time of a process does not change its result. For example, it counts the waits and reads no clock.
- [ ] The tests of `FlowRepo.ap` still end when a command hangs.
- [ ] No test raises a time limit.

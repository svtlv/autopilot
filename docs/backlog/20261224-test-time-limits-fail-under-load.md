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

On 2026-12-30, two worktrees ran `scripts/run_tests.py --all` at the same time on 4 CPUs (load 10 to 17). Autopilot runs stories in parallel, so this can occur again.

- The limit `LIMIT_S` (1200 seconds) of `scripts/run_tests.py` ended parts 1 and 2 of `test_autopilot_kill.py`, `test_autopilot_steps.py`, `test_autopilot_mirror.py` and `test_autopilot_epic_scenario.py`. Parts 3 and 4 of the kill test passed at 1132 and 1139 seconds.
- A wait of 90 seconds in `test_autopilot_simple_scenario.py` ended with no question. `ProbeRealProcess` of `test_autopilot_launch.py` failed one time, with no proof of the cause.
- Each of these passed on a later run with less load. Kill parts 1 and 2 took 311 and 346 seconds, and the epic scenario took 458 seconds alone.

On 2026-12-31, `StoryKill.test_a_kill_in_the_plan_stage_and_in_the_run_stage` (`tests/test_autopilot_conductor_kill.py`) failed one time in a full run (load 11 to 18). It passed alone in 14 seconds. After a wait of 1 second, the test reads the state of the conductor record one time and expects `waiting`. A pass that changes a story record writes `running` (`end_pass` of `conductstory.py`), and the next pass writes `waiting` again. On a busy machine, the read can come between the two passes.

On 2027-01-01, `StoryEndRule.test_the_live_conductor_waits_until_each_story_ended` of the same file failed in a full run in the same way. The two tests and `StoryEndRule` now wait for the state `waiting`.

On 2027-01-01, a full run on 4 CPUs (load 14 to 20) had two failed runs. `LIMIT_S` ended `test_autopilot_epic_scenario.py`. `Runs.test_a_slow_model_hits_the_time_limit` (`tests/test_autopilot_decision_kill.py`) failed, and its class is now in `ALONE`. Both files passed alone: 586 and 24 seconds.

The open question: is a test that depends on the load of other programs worth a change? CI has no such load.

## Acceptance criteria

- [ ] The side line test proves that a start ends no wait, and the start time of a process does not change its result. For example, it counts the waits and reads no clock.
- [ ] The tests of `FlowRepo.ap` still end when a command hangs.
- [x] The conductor kill test waits for the state `waiting`, and it does not read the state only one time.
- [ ] No test raises a time limit.

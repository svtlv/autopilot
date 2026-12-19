---
worth: later
added: 2026-12-17
where: tests/test_plugin_calls_cli.py:318
finding_key: hook-test-fails-under-load
priority: P3
---
# Stop the hook test from failing on a busy machine

## Evidence

`Hook.test_the_real_cli_answers_through_the_hook` runs the real CLI through `hook.sh`. The finder gives `--version` 4 seconds (`VERSION_TIMEOUT_S` in `plugin/scripts/find_cli.py`). On a machine with a load average near 30, `--version` takes 3 to 6 seconds. The finder then fails open, the hook prints nothing and the test fails with a JSON error. The same test fails on the commit before the plan "Remove the worker flags and the claim step". With `VERSION_TIMEOUT_S = 30` it passes. It fails with `JSONDecodeError: Expecting value` at a load of about 31, also when the file runs alone.

## Acceptance criteria

- [ ] The test passes in the unit run on a busy machine, with no change of the time limit of the finder: put `test_plugin_calls_cli.Hook` in `ALONE` of `scripts/run_tests.py`, with the reason in a comment.
- [ ] No test raises a time limit.

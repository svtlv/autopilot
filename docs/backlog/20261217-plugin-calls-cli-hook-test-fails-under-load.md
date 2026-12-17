---
worth: later
added: 2026-12-17
where: tests/test_plugin_calls_cli.py
finding_key: plugin-calls-cli-hook-test-fails-under-load
priority: P3
---
# Make the Hook test of test_plugin_calls_cli stable under load

## Evidence

Seen on 2026-12-17 in the unit run of the verify plan of Story 2. `Hook.test_the_real_cli_answers_through_the_hook` (event `prompt`) fails with `JSONDecodeError: Expecting value` while the machine load is about 31. It fails also when the file runs alone. The change of Story 2 does not touch this test or the hook.

## Acceptance criteria

- [ ] The test passes under a high machine load, with no longer time limit

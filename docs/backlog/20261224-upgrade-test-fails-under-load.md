---
worth: later
added: 2026-12-24
where: tests/test_autopilot_upgrade.py:ActiveFlow
finding_key: upgrade-test-fails-under-load
priority: P3
---
# Find why the upgrade test of a lost conductor fails sometimes on a busy machine

## Evidence

`test_a_lost_conductor_goes_on_to_the_request` failed in 2 of 7 runs on 2026-12-24, with the same driver code and a load of about 60 on 4 cores. The message is `no question 1: Implement the plan now?`. A wait of 400 s in place of 90 s did not help, so a longer time limit is no fix.

In the run with 400 s, the record of the conductor had a driver question with `why: plan` for the resumed plan session. So the driver took this session as failed or as a session with no plan, and it waited for the user. The runs with saved session logs all passed, so the reason of that end is not known.

## Acceptance criteria

- [ ] The session log of a failed run shows why the resumed plan session ended with no plan.
- [ ] A fault of the driver gets a fix and its own test. A fault of the fake runner gets a fix in the test.

## Related work

- [20261224-test-time-limits-fail-under-load.md](20261224-test-time-limits-fail-under-load.md): other tests that fail under load.

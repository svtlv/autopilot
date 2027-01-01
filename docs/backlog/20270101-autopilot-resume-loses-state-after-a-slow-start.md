---
worth: yes
added: 2027-01-01
where: cli/autopilot_driver/control.py:249
finding_key: autopilot-resume-loses-state-after-a-slow-start
priority: P2
---
# Restore the state of a lost session also when the new supervisor starts slowly

## Evidence

`AP resume` of a lost session with no flow can lose the state of that session: the queued stop, the restart counters, the open prompt and the limit wait. It occurs when the new supervisor needs more than 5 seconds to start.

1. `launch_supervisor` (`sessionlaunch.py`) waits `PLAIN_WAIT_S` (5 seconds) for a session with no flow that starts with the `popen` method. After that time it returns, and the supervisor is not registered.
2. `resume_session` (`control.py`) calls `end_lost`, which writes `stopped` and `resumed as <new>` into the old session.
3. The new supervisor starts and calls `prior_state` (`supervisor/restore.py`). `session_lost` is now false for the old session, so the supervisor restores nothing and logs no `restored` event.

`KilledWithAQueuedStop` of `tests/test_autopilot_resume_kill.py` showed this on 2027-01-01 (load 14 to 19 on 4 CPUs). The test failed with `the event restored : not reached in 60s`. The new session started 9 seconds after its launch. It ran the review again with no `stop_after`, so the stop of the user had no effect. The class also failed at the base commit `fcd2004`. Other runs of the class passed: then, the resume took 8 to 13 seconds.

A session of a flow and a job of `systemd` or `launchd` wait `REGISTER_WAIT_S` (60 seconds), and a start that takes longer fails. So this fault does not occur there.

## Acceptance criteria

- [ ] A supervisor that registers after the end of the launch wait restores the state of the session that it resumes.
- [ ] A test delays the registration of the new supervisor and finds the queued stop in the new session. It does not depend on the load.
- [ ] A session that ended for another reason still gives no state.

## Related work

- [Let `AP stop` stop a session whose supervisor has not registered yet](20261207-autopilot-stop-during-start.md): the same short wait.
- [Stop the time limits of the tests from failing on a busy machine](20261224-test-time-limits-fail-under-load.md): other failures under load.

---
worth: yes
added: 2026-12-30
where: cli/autopilot_driver/doctor.py
finding_key: autopilot-doctor-sessions-miss-a-waiting-conductor
priority: P3
---
# Show a running conductor to the update question

## Evidence

`doctor` reports `active_sessions_all` from the folder `sessions/`. A conductor is no session: it runs from `<flow folder>/conductor/` and holds the lock `conductor.lock`. A flow that waits for CI, or for an answer with no live session, is not in the list. The setup gate then can recommend an upgrade of the CLI, and the upgrade can break that conductor.

## Acceptance criteria

- [ ] `doctor` reports a live conductor of each repository, also with no live session.
- [ ] The update question recommends to continue while one runs.
- [ ] A test holds the lock of a conductor in a temporary state folder and finds it in the report.

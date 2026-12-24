---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/agentproc.py:247
finding_key: autopilot-hang-check-shared-folder
priority: P3
---
# Find a hung agent also when another chat writes in the same folder

## Evidence

A code review found this on 2026-12-24. It is not seen in a real run.

The cheap check `agentproc.quiet` reads each transcript of the run folders, also of other sessions. `look` finds the transcript of the agent only after `quiet` is true. A run with no worktree shares its folder with the chat of the user. A chat that writes more often than each `agent_exit_wait` keeps `quiet` false, so the driver does not end a hung agent.

## Acceptance criteria

- [ ] The writes of another session do not stop the check of the agent of the run
- [ ] The process table is still not read in each pass
- [ ] A test covers a run folder with a second active transcript

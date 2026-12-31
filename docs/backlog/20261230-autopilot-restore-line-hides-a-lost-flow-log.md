---
worth: yes
added: 2026-12-30
where: cli/autopilot_driver/mirror.py
finding_key: autopilot-restore-line-hides-a-lost-flow-log
priority: P2
---
# Bring back a lost flow log before a command writes into it

## Evidence

When `decisions.jsonl` alone is lost and `flow.json` exists, a new line starts a new short log. The mirror keeps the long log, but no read brings it back then. A restore of another record writes such a line (`mirror.lost`, `mirror.restore` of a session, `mirror.restore_record`), and so does each note of the driver. `flowrules.rules` reads the log with no restore, so the driver can ignore a rule of the user. `AP status` and the restore of a lost question file bring back the flow log first, but the other paths do not.

## Acceptance criteria

- [ ] A write or a read of a lost flow log brings it back from the mirror first.
- [ ] A test loses the flow log and `conductor.json`, runs a command that is not `status`, and the rule of the user is in force.

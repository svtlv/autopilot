---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/retry.py (_notes)
finding_key: autopilot-problem-notes-miss-a-lost-log
priority: P3
---
# Restore a lost flow log before the driver reads its problem notes

## Evidence

`retry._notes` reads `decisions.jsonl` of the flow with no call of `common.on_lost`. `retry._load` and `decidestore.next_id` make this call for their files.

A check with the state mirror on showed it. A flow had one open problem, and then only `decisions.jsonl` was removed. `retry.problems` gave no problem. After `common.on_lost`, it gave the problem again.

So an open problem can be absent from the report, and `retry.solved` writes no note for it. When a new line makes the log again first, the mirror gives the old lines back no more. No work of a story is lost.

## Acceptance criteria

- [ ] The driver asks the state mirror for a lost `decisions.jsonl` before it reads the problem notes.
- [ ] A new line never makes the log again before that restore.
- [ ] A test removes only `decisions.jsonl` with the mirror on, and it reads the open problem.

## Related work

- Story 1 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`: the problem record.

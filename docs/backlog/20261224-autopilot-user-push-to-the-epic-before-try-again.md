---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/decidecheck.py:197
finding_key: autopilot-user-push-to-the-epic-before-try-again
priority: P3
---
# Start no fix model after a push of the user to the epic branch

## Evidence

The user pushes a fix of the final request to `epic/<slug>` from another clone. Then the user answers `Try the decision again`. `checks_pass` reads the checks of the local head of the epic worktree. The host shows the newer head, so the result is `pending`, and `conductfix.gave_up` starts a new decision model. A story does not do this: `conductpush.new_on_remote` ends its cycle. The code reading found this; no test reproduces it.

## Acceptance criteria

- [ ] After such a push, no new decision model starts for the final request, and the gate reads the checks of the pushed commit.
- [ ] A test with a real epic worktree and a bare remote covers this case.

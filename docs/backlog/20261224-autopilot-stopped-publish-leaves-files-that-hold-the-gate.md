---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/epicdirty.py
finding_key: autopilot-stopped-publish-leaves-files-that-hold-the-gate
priority: P3
---
# Finish a stopped publish before the epic gate waits for a clean worktree

## Evidence

`design publish` writes the backlog items of the stories that did not merge, then commits them (`steps.publish_epic`). It also moves a finished design in one commit (`designmove`). A rerun of the publish finishes each of the two. A kill between the write and the commit leaves files that are not committed. The epic gate sees these files before the publish (`epicdirty.look`), so it waits and then asks `epic-publish`. It does not start the publish that commits them. The user must commit or restore them by hand. Before the step `worktree`, the same happened only when the next sync of the base came first. The code reading found this; no test reproduces it.

## Acceptance criteria

- [ ] After a kill between the write and the commit of a publish, the conductor finishes the publish with no action of the user.
- [ ] A file that the user changed still holds the publish.
- [ ] A test with a real epic worktree covers this case.

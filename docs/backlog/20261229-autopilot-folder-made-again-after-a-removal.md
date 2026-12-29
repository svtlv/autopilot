---
worth: yes
added: 2026-12-29
where: cli/autopilot_driver/flowclean.py
finding_key: autopilot-folder-made-again-after-a-removal
priority: P3
---
# Remove an empty worktree folder that comes back after its removal

## Evidence

`removal.Removal` removes a leftover folder that holds folders only. It looks at the folder only during a removal that is not complete.

`flowclean.clean` skips each work for which `is_finished` is true. So the driver does not look again at a folder that a hook or a process makes again after a complete removal. An empty `.remember/logs/` folder can then stay, and the report has no row for it.

## Acceptance criteria

- [ ] A later clean-up looks at the recorded folders of finished work.
- [ ] It removes a folder only when it holds no file, has no worktree entry and no other record names it.
- [ ] A test makes the folder again after a complete removal and runs the clean-up.

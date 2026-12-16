---
worth: later
added: 2026-12-16
where: cli/autopilot_driver/cli.py:105
finding_key: remove-the-worker-flags-of-the-chat-commands
priority: P3
---
# Remove the `--worker` flags of the chat commands

## Evidence

Story 4 of the move epic removed the chat worker claims (`flow claim`, `flow release`), the briefs and the restart count of a lost worker. No flow starts a chat worker now. But the flag `--worker LABEL` is still on `next`, `wait`, `question wait`, `question add --from`, `design check`, `design start`, `design step`, `design worktree`, `design merge`, `design publish`, `publish` and `backlog add`. These commands renew a worker lease (`flows.with_lease`, `flows.worker_lease`). `next --worker` and `wait --worker` also keep their own watch lease (`worker.json`) and cursor (`worker-seen.json`), and `grouped.py` shows no routine event to such a worker.

The command `route-agent --type watch` (kept in story 4) still names a subagent that blocks in `next --worker`. So story 4 kept the flags, as the conductor, the decision model and the kept commands do not pass them, but a subagent of the old path could.

## Acceptance criteria

- [ ] No command takes `--worker`. `flows.with_lease` and the watch lease of `next --worker` are gone, or only the conductor claim `driver` (`conductlease.py`) uses them.
- [ ] The `--worker` rows and texts of `driver.md` and the `--worker` cases of the tests (`wait --worker`, `question wait --worker`) are gone, with `route-agent --type watch` if that command goes first.

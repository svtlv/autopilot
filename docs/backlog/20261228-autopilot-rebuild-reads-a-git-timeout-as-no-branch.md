---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/rebuild.py
finding_key: autopilot-rebuild-reads-a-git-timeout-as-no-branch
priority: P3
---
# Stop `flow rebuild` when a Git check of a story branch gives no answer

## Evidence

`rebuild.has_branch` and `steps.is_ancestor` take each exit code that is not 0 as "no". `common.run_quiet` gives no exit code for a command that runs past its time limit. So in `rebuild.story_record` one slow Git command keeps a story with work in the state `queued`, with no branch in its record. A failed `git worktree list` also reads as "no worktree".

## Acceptance criteria

- [ ] A Git command of `story_record` that gives no answer stops `flow rebuild` with a `FlowError`.
- [ ] A branch that is not there still gives a `queued` story.

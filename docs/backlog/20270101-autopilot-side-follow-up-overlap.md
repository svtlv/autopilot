---
worth: yes
added: 2027-01-01
where: cli/autopilot_driver/busfacts.py (_side_stories), plugin/skills/autopilot/references/orchestrator.md (the follow-up of a side task)
finding_key: autopilot-side-follow-up-overlap
priority: P3
---
# Count the worktree of a side task follow-up for the overlap check

## Evidence

The follow-up of a worktree task is a new side task with `--dir <path of that worktree>`. A task with `--dir` has no folder and no files on the message bus. So the follow-up changes files in the worktree, and no live story gets an overlap message for them. The first task is `done`, so its files are not in the check.

## Acceptance criteria

- [ ] A follow-up task in the worktree of a side task has the branch and the changed files of that worktree in `who`.
- [ ] A story that changes one of these files gets one overlap message, and the follow-up gets one too.
- [ ] A `--dir` task in a folder that is no worktree of a side task stays with no files.

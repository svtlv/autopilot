---
worth: yes
added: 2026-12-27
where: cli/autopilot_driver/epicmerge.py (check_run)
finding_key: autopilot-design-merge-after-a-host-merge-and-a-newer-run
priority: P3
---
# Let `design merge` end a story that was merged on the host before a newer run

## Evidence

Found in the review of the merge check of a stopped story, by reading the code. No test shows it yet.

## Problem

The user merges the request of a story on the host. A newer run of the story then ends and adds no commit. `design merge` takes the merge of the host into the integration worktree (`take_remote`). The story is not `merging`, so this is no retry, and `check_run` asks for `run publish <session> --step <sid>`. That publish finds no commit ahead of the epic and records nothing. Each try gives the same error.

## Wanted

`design merge` ends the story, or its error gives a step that works.

## Notes

`check_run` handles the same state for the retry of an interrupted merge only (`in_epic` in `epicmerge.py`).

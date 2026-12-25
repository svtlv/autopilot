---
worth: yes
added: 2026-12-25
where: cli/autopilot_driver/readiness.py:94
finding_key: autopilot-draft-reasons-name-local-files
priority: P3
---
# Keep the names of local files out of the "Draft because" section

## Evidence

`publish` adds the draft reasons of a stopped run to the pull request body. Two reasons name files of the run folder: `uncommitted work: <tasks> (<files>)` and `uncommitted changes: <files>`. In the first one, `<files>` can also hold untracked files, so a name of a local file reaches the request. For a SIMPLE flow, this is the text of the final request.

Story 9 of the retry epic removes local data from the marked part of the request only (`finalpr.private`).

## Acceptance criteria

- [ ] The request body holds the number of the files, not their names.
- [ ] The output field `draft_reasons` and the publish log keep the names.

## Related work

- `finalpr.private` in `cli/autopilot_driver/finalpr.py` removes local paths from the problems of a request.

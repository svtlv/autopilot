---
worth: yes
added: 2027-01-01
where: cli/autopilot_driver/busfacts.py (_live_record)
finding_key: autopilot-simple-story-lists-files-of-another-flow
priority: P3
---
# Keep the files of another flow out of the live record of a SIMPLE story

## Evidence

A SIMPLE story can work in the checkout of the user. Two open flows can share this checkout. `_live_record` removes only the unchanged files of the baseline of the flow. It does not remove the files that the other flow recorded (`otherflows.left`), as the move paths do. So `who` can show a design or backlog file of flow B under flow A, and flow A can get a wrong overlap message.

A code review found this on 2027-01-01 by a read of the code. No test reproduced it.

## Acceptance criteria

- [ ] With two open flows in one checkout, the live record of a SIMPLE story has no file that only the other flow recorded.
- [ ] The story gets no overlap message for such a file.

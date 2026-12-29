---
worth: yes
added: 2026-12-28
where: cli/autopilot_driver/mergeproof.py
finding_key: autopilot-patch-proof-ignores-whitespace
priority: P3
---
# Compare the whitespace of a cherry-picked commit in the merge proof

## Evidence

The proof `patch` of the clean-up uses `git cherry`, and its patch ID ignores whitespace. In a test with Git 2.54, one branch moved a line to an indent of 8 and the target moved the same line to an indent of 0. `git cherry` printed `-` for the commit of the branch: it reads the two commits as equal. The clean-up can then remove a side branch whose only commit is such a change. The patch ID also leaves out a change of the file mode of an existing file. A merge commit, a squash and a fast-forward do not use this proof.

`git patch-id --verbatim` (Git 2.39) keeps the whitespace: it gave two different IDs in the same test.

## Acceptance criteria

- [ ] A commit counts as cherry-picked only when a commit of the target has the same patch with its whitespace and file modes.
- [ ] A Git with no `patch-id --verbatim` gives no `patch` proof, or keeps the old one with a written reason.
- [ ] A test has a commit that changes only whitespace, and another change of the same line in the target.

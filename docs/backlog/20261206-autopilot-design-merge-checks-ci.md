---
worth: yes
added: 2026-12-06
where: cli/autopilot_driver/epicmerge.py
finding_key: autopilot-design-merge-checks-ci
priority: P2
---
# Check the CI result before a manual `design merge`

## Evidence

`design merge` merges a story when its pull request exists. It does not read the CI result. In the epic `autopilot-limit-recovery`, CI failed on the pull requests #5 to #10, and all of them were merged. Nobody saw it, because the local tests ran only on macOS. Two real Windows defects went in that way: a lock file that stayed after its release, and a `design start` that failed with "nothing to commit".

## Acceptance criteria

- [ ] `design merge` reads the checks of the story pull request (`gh`, `glab`) and refuses a merge while a check fails or runs.
- [ ] A repository with no checks, and a host with no tool, merge as today.
- [x] The worker rules tell the story worker to wait for the checks and to fix a failure. (Story 9: "Story Worker" in `worker.md`.)
- [ ] Tests cover passed, failed, running and missing checks.

## Related work

- Story 14 (change c4): the conductor merges a story only after the checks of the commit that it merges (`conductend.merge_stage`). A story with a conflict that a push repaired goes back to the stage `ci` first (`conductci.merge_ci`), and a `none` of such a story needs a clean merge state (`cihost.merge_state`). The criteria above stay open for the manual command `design merge`, which makes no such check.
- Story 3 of `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md`: `design merge` refuses a story that is blocked with no proof (`no_proof`). It still reads no checks.
- `cihost.read` reads the checks of a pull or merge request, and `cicommit.look` keeps the CI record of its commit. `design merge` can use them.
- After a failed CI wait, `flow recover` gives no merge command. But the claim of the new worker removes that result. If this worker is then lost, `flow recover` gives the merge command again.

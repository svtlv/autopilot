---
worth: yes
added: 2026-12-24
where: cli/autopilot_driver/cihost.py:github_rules
finding_key: autopilot-skipped-check-and-a-missing-review
priority: P2
---
# Accept a skipped required check on GitHub when only a review is missing

## Evidence

A code review of the CI wait found this on 2026-12-24. `cihost.github_rules` says that GitHub accepts a skipped required check when `mergeStateStatus` is known and is not `BLOCKED`. The epic `docs/designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md` gives this rule ("The host interface of the CI wait").

GitHub also gives `BLOCKED` for a missing review or an open conversation. So one passed check and one skipped required check, on a branch that needs a review, give `skip-refused`. Two passed checks give `passed` with the same `BLOCKED`. Then a story is `blocked`, or the final request asks `epic-user`. The action text ("run the skipped check, or change the rule of the branch") names the wrong cause. The driver merges nothing by mistake.

The GitHub documentation says that a required check permits the merge with the status `success`, `skipped` or `neutral` ([Troubleshooting required status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks)). A workflow that a path filter skips makes no check at all, and `Rules.missing` holds that case already.

The rule is a decision of the epic about what permits a merge, so the owner must change it. The recommended answer: on GitHub, a check with the conclusion `skipped` is always accepted.

## Acceptance criteria

- [ ] The owner decided which skipped required checks permit a merge on GitHub.
- [ ] A final request with a missing review and one skipped required check follows that decision, and its text names the correct cause.
- [ ] A required name with no check still holds the merge.
- [ ] Tests cover a missing review, a missing required name and the state `UNKNOWN`.

## Related work

- `plugin/skills/autopilot/references/driver.md`, "The Host Interface": the row "The host accepts a skipped required check".

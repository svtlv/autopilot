---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/epicdirty.py:pushed_request
finding_key: autopilot-request-merged-while-a-publish-is-open
priority: P3
---
# Finish a flow whose request the owner merged while its publish was still open

## Evidence

The request from the pushed commits records `published_all` false. When the owner merges this request, cleans the worktree and answers `Try again`, the gate first merges the base into `epic/<slug>`. That gives a new head. The publish then sees a merged request without this commit, opens no request and asks `epic-user`, also when the merged request has the work of each story. The owner must run `design publish` by hand.

A related case: somebody merges a story request while a `ci-failed` model runs. The publish of the model records no request, so the check of the fix stays `pending` until the end of `ci_wait`.

## Acceptance criteria

- [ ] A merged final request that has each done story, the backlog changes and the design move ends the flow with no new request.
- [ ] A story request that is merged during a fix does not wait for the end of `ci_wait`.

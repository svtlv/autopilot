---
worth: yes
added: 2026-12-24
where: cli/autopilot_driver/conductepic.py:base
finding_key: autopilot-base-merge-push-gets-no-retry
priority: P2
---
# Retry the push of the base merge after a temporary server error

## Evidence

The epic gate merges the base into `epic/<slug>` and pushes it (`epicsync.locked`, `steps.push_branch`). A server error such as HTTP 503 on this push gives a `FlowError`. `conductepic.base` then asks `epic-publish` at once. This question has no timer, so one temporary error stops the flow until the owner answers. The publish retry (step `publish`) covers the push inside `design publish`, but not this push. The design names `epicsync` under the common rule.

## Acceptance criteria

- [ ] A temporary server error of the push or of the fetch in `epicsync.sync` gets new tries with the step `publish`, and asks only after the last one.
- [ ] A success of the sync does not solve an open problem of the pull request creation.
- [ ] A test covers a server error that ends and one that stays.

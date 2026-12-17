---
worth: later
added: 2026-12-16
where: cli/autopilot_driver/flows.py:187
finding_key: remove-the-step-of-the-claim-and-end-old-worker-claims
priority: P3
---
# Remove the step of the claim and end the claims of old chat workers

## Evidence

`flows.claim(flow, worker, stage, step=None)` has one production caller: `conductlease.Leases.claim`, and it passes no step (`grep -rn "claim(" cli/autopilot_driver`). So each claim has the step `None`. Only the tests pass a step (`tests/test_autopilot_recover.py`, `Recover.claim`). The readers of a claim step are dead: the step check of `flows.claim`, `waiting.waiting_stories`, the claim fallback of `recover.Flow.story_of` (with its `workers` field), the step branch of `flowtext.place_of` and the step test in `flowcmd.settle_stop`.

A flow that autopilot 2.1.0 started can still hold `active` claims under chat-worker labels. `flow claim` and `flow release` are gone, and `flows.claim` no longer marks such a claim `lost` or `released`. Only `flow stop` and `settle_stop` end it. `flow status` still shows it as `working`, though no chat worker exists.

## Acceptance criteria

- [ ] `flows.claim` takes no `step`, and the dead readers above are gone, with the tests that pass a step.
- [ ] A claim of a label other than `driver` ends when the conductor first claims the flow, or `flow status` skips it.

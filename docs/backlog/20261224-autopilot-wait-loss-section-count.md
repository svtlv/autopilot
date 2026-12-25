---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/supervisor/waits.py:75
finding_key: autopilot-wait-loss-section-count
priority: P3
---
# End a wait of a session also when a new attempt has fewer sections

## Evidence

A code review found this on 2026-12-24. It is not seen in a real run.

`past_loss` needs `sections() > lost_at[kind]`. `lost_at` is the section count of the attempt that had the loss. The next attempt starts its count at 0. A loss at section 10 stays until the new attempt has 11 sections, or until a finished task or a commit. So a long review with no commit can keep an old start of the wait. A second loss after `network_wait` then fails the run with no pause.

With the default waits of 24 hours, this is not likely.

## Acceptance criteria

- [ ] A new attempt that goes past the point of the loss ends the wait, also with fewer sections than the old attempt
- [ ] An attempt that fails again at the same point keeps the old start
- [ ] A test covers both cases

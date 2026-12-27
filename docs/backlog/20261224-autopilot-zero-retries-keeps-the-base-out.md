---
worth: later
added: 2026-12-24
where: cli/autopilot_driver/conductepic.py:249
finding_key: autopilot-zero-retries-keeps-the-base-out
priority: P3
---
# Merge the base into the epic branch one time when `retries` is 0

## Evidence

`conductepic.base` computes `takes = epicsync.base_merges(info, limit, ...) < limit` with `limit = retry.base_limit(flow)`. This is the key `retries` of `[limits]`. With `retries = 0`, `takes` is always false. Then the epic gate never merges the base into `epic/<slug>`, also not the first time. The final request can be behind its base, and a host that needs an up-to-date branch refuses its merge. The config text describes `retries` as new tries after the first try.

## Acceptance criteria

- [ ] With `retries = 0`, the epic gate merges the base at least one time.
- [ ] `driver.md` gives the number of base merges for each value of `retries`, and a test covers 0.

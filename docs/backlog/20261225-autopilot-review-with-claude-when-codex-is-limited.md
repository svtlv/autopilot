---
worth: yes
added: 2026-12-25
where: cli/autopilot_driver/conductfail.py:158
finding_key: autopilot-review-with-claude-when-codex-is-limited
priority: P2
---
# Go on with a Claude review when Codex resets after `usage_wait`

## Evidence

The owner wants a flow to go on with a Claude review when Codex is not available, and to use Codex again when it is back. A weekly Codex limit can reset later than `usage_wait` (54 h in the flow of the retry epic).

The flow does not do this by itself. The run fails at once (`supervisor/limits.py`, `wait_out_limit`). Without a rule of the user, the conductor starts a `run-failed` decision, and its model asks the user with the recommendation `resume after the reset` (`conductfail.event_text`).

Only `rule: skip-review` makes the conductor start the run again with `--external-review-tool=none`. The rule is off until the user writes it. No start of a run reads the Codex limit (`capabilities.codex_status`), so each later run starts its Codex review again.

Found in Story 9 of the retry epic (change c8, point 5).

## Acceptance criteria

- [ ] When the Codex limit of an external review resets after `usage_wait`, the run goes on with no external review, with no rule and no question.
- [ ] A later run uses Codex again when its limit is over.
- [ ] The report says which runs had no Codex review.

## Related work

- "The rules of the user" in `plugin/skills/autopilot/references/driver.md`: `rule: skip-review` gives this behavior now.

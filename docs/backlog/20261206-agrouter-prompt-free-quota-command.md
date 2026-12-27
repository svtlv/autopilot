---
worth: yes
added: 2026-12-06
where: cli/autopilot_driver/quota.py
finding_key: agrouter-prompt-free-quota-command
priority: P3
---
# Add the Autopilot caller step for prompt-free agrouter quota data

## Evidence

Story 5 of the epic [`docs/designs/completed/20261206-autopilot-limit-recovery.md`](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261206-autopilot-limit-recovery.md) added `AP quota-probe`. The epic named agrouter's quota data as probe step 2. The probe does not have this step, because agrouter 1.0.x gives no way to read its quota check without a prompt:

| Way to read the quota | Why autopilot cannot use it |
|---|---|
| The classifier (decision mode) | It spends classifier tokens, and 1.0.x prints no `readiness` in the plain decision JSON. |
| The check `sdk-control-usage-v1` | It is an undocumented control protocol (stream-json `initialize` and `get_usage`, `skip_behaviors`, `--settings` flags). A copy in autopilot would be a second code base for the same protocol. |
| A command of its own | None exists. |

So the probe has three steps: the limit episode, the CLI's own record on disk, and one cheap `claude -p` call (at most once in 10 minutes for one account). The cheap call spends tokens. A prompt-free agrouter step would answer before it.

## Dependency (svtlv/agrouter)

The [agrouter source record](https://github.com/svtlv/agrouter/blob/27055ff315ecd91e8ce625dd9359862d7ae054b4/docs/backlog/20261206-prompt-free-quota-command.md) is proposed in [PR #27](https://github.com/svtlv/agrouter/pull/27). The command has not shipped. Keep this P3 caller item open and blocked on that interface. The source contract below is context, not a second Autopilot deliverable:

- `agrouter quota --cli claude --json` (and `--cli codex`) prints the availability of the account without any model call or classifier call: `status` (`available`, `limited`, `unknown`), the reset time of a limited window, and the reason of an unknown answer.
- The plain decision JSON of `agrouter` carries the same `readiness` object, so a caller that already runs the router reads it with no second process.
- The command honors `CLAUDE_CONFIG_DIR` and `CODEX_HOME` of its environment, so it answers for the account of the caller.

The source implementation belongs in [the agrouter backlog](https://github.com/svtlv/agrouter/tree/master/docs/backlog). This item covers only the Autopilot caller step and its fallback behavior.

## Acceptance criteria

- [ ] Autopilot `cli/autopilot_driver/quota.py` adds a new step between the limit episode (step 1) and the disk record (step 2) that calls the command. A missing command, an older agrouter or an `unknown` answer is "no answer" and the probe goes on. Update the order in `cli/autopilot_driver/quota.py`, `plugin/skills/autopilot/references/limits.md` and [the epic](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/designs/completed/20261206-autopilot-limit-recovery.md).
- [ ] Tests: the new step answers `limited` and `free` from a fake `agrouter`; a missing or failing `agrouter` goes on to the next step; the step starts no model call.

## Related work

- [Agrouter PR #25](https://github.com/svtlv/agrouter/pull/25) brought the measured Max usage-reply fix into `master` before this review. It removed the former broad usage-probe item. That completed parser work does not provide a quota command. The separate [Ultra evidence record](https://github.com/svtlv/agrouter/blob/27055ff315ecd91e8ce625dd9359862d7ae054b4/docs/backlog/capture-the-ultra-usage-reply.md), proposed in PR #27, keeps that reply unverified. Do not treat every subscription plan as verified or an unknown reply as available.
- [Share limits, quota checks and a run cap per account across projects](20261206-autopilot-multi-project-account-limits.md): a shared quota check per account.

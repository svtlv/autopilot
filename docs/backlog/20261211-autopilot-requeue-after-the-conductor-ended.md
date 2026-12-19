---
worth: yes
added: 2026-12-11
where: cli/autopilot_driver/conductrec.py:245
finding_key: autopilot-requeue-after-the-conductor-ended
priority: P0
---
# Retry and continue until the final pull request is ready

## Evidence

The conductor record of an epic becomes `done` when each story ended in `flow.json`: `done`, `failed`, or `blocked` with no merge conflict ("The Story Stages" in `driver.md`). A record in `conductrec.FINAL` never starts again.

The user can queue a failed story again with `AP design step <id> --flow <flow> --state queued`. After the record is `done`, nothing runs that story:

- the watchdog starts no conductor for a `done` record (`conductwatch.watch_pass`)
- `AP flow conduct --flow <flow>` prints `conductor: idle` for a `done` record
- `conductrec.owns` is false, so `flow recover` gives the items of the old worker path (`new-worker` and a worker brief) for the story. No chat starts a worker now: Story 14 removed that path from the docs.

Story 12 found the gap (a re-queued failed story after the conductor ended has no conductor). Story 14 turned the key `driver_steps` on by default, so each epic meets it now. `driver.md` names this item.

Found in Task 6 of Story 14 (plan [`20261211-autopilot-story-14-rewrite-the-orchestrator-and-the-docs-and-turn-the-driver-on.md`](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/plans/completed/20261211-autopilot-story-14-rewrite-the-orchestrator-and-the-docs-and-turn-the-driver-on.md)).

## Acceptance criteria

- [ ] Keep working until the final epic or feature pull request is ready for review. Preserve the existing branches, commits and pull requests when a worker or chat ends. Do not merge the final pull request without approval.
- [ ] Treat merge conflicts as work for Autopilot. Resume an unfinished merge without discarding staged changes. Resolve conflicts, run the applicable checks, and proceed without a routine owner decision.
- [ ] When CI cannot obtain a runner, retry the affected job up to two times with a delay. If it still cannot run, stop waiting on that canceled or unavailable run and continue the work. Keep this result distinct from a test failure. Do not mark a check as passed or bypass a required check or branch rule.
- [ ] Recheck required checks before merge. If a required check still cannot run, leave the pull request open and report what is outstanding. Continue work that does not depend on that check.
- [ ] When a story returns to `queued` after the conductor ended, start a conductor on the same flow. A temporary limit or an unanswered routine question must not silently end the whole flow. Record the next retry or give the exact blocker when no safe step remains.
- [ ] The final report lists conflicts resolved, CI retries, canceled or unavailable runs that the driver stopped waiting for, the checks that passed, and any checks or approvals still required.
- [ ] Test recovery after a conflict, two CI runner retries, a canceled run, and a requeue after the conductor ended. Verify that each flow either reaches its final pull request or reports a blocker that requires owner action. Verify that an explicit owner stop still stops the flow.

## Related work

- [Remove the worker-path code of the driver](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/backlog/20261211-autopilot-remove-the-worker-path-code.md): the worker items that this flow still gets
- [Let the conductor continue a flow that `flow rebuild` made from the branches](20261211-autopilot-rebuild-has-no-conductor.md): the same missing start for a rebuilt flow
- [Check the worktree of a requeued story for an open merge](20261210-autopilot-requeue-open-merge.md)

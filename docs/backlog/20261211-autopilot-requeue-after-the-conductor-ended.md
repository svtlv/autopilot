---
worth: yes
added: 2026-12-11
where: cli/autopilot_driver/conductrec.py:245
finding_key: autopilot-requeue-after-the-conductor-ended
priority: P1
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

### Recovery investigation: interrupted decision lookup

On December 19, 2026, the svtlv conductor exited with `DecisionError: unknown decision` while it processed a past review decision. `conductprompt.catch_up` reads the decision record without handling that exception. The read failure stopped the entire conductor, not only the affected review.

The watchdog restarted the conductor. The same decision record was readable after the restart and showed a settled answer. The cause of the earlier read failure is not known. The error can mean a missing record or a record the reader could not parse. Do not assume that the record was deleted.

The Story 10 review also stopped earlier. The decision log says the review model received option numbers but could not see the findings they referred to. The timer then blocked the story. Include the actual findings in the decision input, not only the available answers.

A second conductor in the same recovery window failed with the same exception during `decide.advance`. It had already read the reference in `catch_up`. The decision was readable after recovery. Handle failures at both the initial lookup and the advance call. Do not assume that a successful first read makes a second read safe. A replacement conductor later exited during `decide.advance` on a different past review decision. The CLI could read that decision after the exit. Test repeated failures across restarts, not only a single failed lookup.

### Recovery investigation: merge, publication, and CI

- The original conflict job and the recovery job each used two attempts. All four reached the 20-minute limit. The recovery job made a local merge commit, but it did not publish it. Its logs did not identify the last command or whether the tests finished. The question timer then blocked the story. Verify the local merge, test outcome, remote PR head, and integration branch separately.
- A temporary GitHub GraphQL error stopped PR creation after the branch had already been pushed. The driver did not retry publication. Requeueing the story started a new plan and run when only PR creation was incomplete.
- A Windows test failure and a macOS job that did not get a runner used the same fix budget. When the timer selected the retry of the macOS job, the driver reported that no fix attempt remained. It did not apply the answer. A later timer blocked the story.
- After both Scheduler suites passed on the resolved commit, Autopilot published it. `design merge` still refused because the stop timer had removed the stored conflict reference from the blocked story. Restoring the historical conflict reference let `design merge` complete, update the remote epic branch, and release the dependent stories. A user must not have to edit a flow record to resume this stage.
- The temporary recovery helper had a shell syntax error. Its syntax check stopped it before it ran tests or wrote to GitHub. The corrected helper ran both Scheduler suites. This was a recovery-tool error, not a driver error.

### Recovery investigation: final epic publication

On December 19, all six Autopilot story PRs merged into the epic branch. The conductor could not merge the base branch into the epic branch because the epic worktree had uncommitted changes. It asked whether to stop or try again. The worktree later became clean, but the question stayed open and the conductor did not open the final PR. The question listed possible causes instead of showing the recorded blocker.

## Acceptance criteria

- [ ] Keep working until the final epic or feature pull request is ready for review. Preserve the existing branches, commits and pull requests when a worker or chat ends. Do not merge the final pull request without approval.
- [ ] Treat merge conflicts as work for Autopilot. Resume an unfinished merge without discarding staged changes. Resolve conflicts, run the applicable checks, and proceed without a routine owner decision.
- [ ] When CI cannot obtain a runner, retry the affected job up to two times with a delay. If it still cannot run, stop waiting on that canceled or unavailable run and continue the work. Keep this result distinct from a test failure. Do not mark a check as passed or bypass a required check or branch rule.
- [ ] Recheck required checks before merge. If a required check still cannot run, leave the pull request open and report what is outstanding. Continue work that does not depend on that check.
- [ ] When a story returns to `queued` after the conductor ended, start a conductor on the same flow. A temporary limit or an unanswered routine question must not silently end the whole flow. Record the next retry or give the exact blocker when no safe step remains.
- [ ] When a past decision record is missing or unreadable, retry the lookup and check the state mirror. If the record remains unavailable, record the failure for that review and continue unrelated ready stories. Use the source review to recover the affected decision. Do not guess an answer, repeat an action already recorded, or terminate the conductor. Test a transient read failure, a permanently missing record, and a later successful read.
- [ ] Give the decision model the actual review findings, with their identifiers and text. If the findings are not available, recover them from the plan session or report that blocker. A list of option numbers alone is not enough.
- [ ] Record progress at the conflict, test, publication, and merge stages. After a timeout, resume at the first incomplete stage on the verified commit. Keep existing test results only if they apply to that exact commit. Test a timeout between local commit and publication, and a conflict-stop timer followed by publication of a tested resolution. The latter must merge without a manual state edit.
- [ ] Retry temporary PR creation failures with a limit and delay. Look for an existing PR for the same branch before each retry. Do not repeat a finished plan or run to retry publication.
- [ ] If uncommitted changes block final PR publication, preserve them and report the exact files and failed stage. Recheck the worktree with a retry limit and delay. When it becomes clean, retry the base merge and open or reuse the final PR without a routine stop-or-retry question. Test that all story results remain in the final PR and that an explicit owner stop still takes effect. Ask the owner only if a decision is necessary to proceed safely.
- [ ] Apply an accepted retry decision even when the code-fix budget is exhausted. A CI job that did not get a runner must not consume a code-fix attempt. Respect the separate runner retry limit.
- [ ] The final report lists conflicts resolved, CI retries, canceled or unavailable runs that the driver stopped waiting for, the checks that passed, and any checks or approvals still required.
- [ ] Test recovery after a conflict, two CI runner retries, a canceled run, and a requeue after the conductor ended. Verify that each flow either reaches its final pull request or reports a blocker that requires owner action. Verify that an explicit owner stop still stops the flow.

## Related work

- [Remove the worker-path code of the driver](https://github.com/svtlv/cc-stuff/blob/05cea8310581043dd118ad640e8fe4732211f13c/docs/backlog/20261211-autopilot-remove-the-worker-path-code.md): the worker items that this flow still gets
- [Let the conductor continue a flow that `flow rebuild` made from the branches](20261211-autopilot-rebuild-has-no-conductor.md): the same missing start for a rebuilt flow
- [Check the worktree of a requeued story for an open merge](20261210-autopilot-requeue-open-merge.md)

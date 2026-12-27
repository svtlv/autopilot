---
worth: yes
added: 2026-12-27
where: cli/autopilot_driver/flows.py:173
finding_key: autopilot-resume-a-stopped-flow
priority: P2
---
# Continue a stopped flow in its own worktrees

## Evidence

A stop is final today. `flow stop` and the answer `Stop the flow` set the flow to `stopped`, and nothing starts it again:

- `flows.launch_problem` refuses each new runner of a flow in `STOP_STATES`, also `AP resume` of its sessions
- `conductrec.FINAL` holds `stopped`, so no restart continues the conductor record
- `flow stop` cancels the open questions

The files stay on the disk: the epic, the plans, the branches, the commits and the worktrees. Only the flow cannot use them.

On December 24, 2026, the owner of the svtlv epic "Human-friendly Telegram commands" (14 stories) asked for a pause. The first run stopped after its step, and the driver asked `Resume it with AP resume ..., or stop the flow?`. The owner answered `Stop the flow`. Three stories were almost complete, and eleven had not started.

Later that day the owner asked to continue. The flow refused, so the chat used a workaround:

- one new SIMPLE flow for each of the three stories
- a second epic with a second design file for the other eleven stories
- a second integration branch `epic/<slug>-part-two` with its own worktree, and one more pull request

The owner expected the same flow, the same epic branch and the same worktrees, also after a stop.

A pause of a whole flow has no command of its own. The question after a paused run offers only `Stop the flow` and `I resumed the run`, and the first option reads like a pause.

## Acceptance criteria

- [ ] One command continues a stopped flow, for example `AP flow resume --flow <flow>`. The request "continue" in a chat uses it. A new flow starts only when the owner asks for one.
- [ ] The flow keeps its ID, epic file, `epic/<slug>` branch, story branches, worktrees, plans, sessions and decision log. It makes no second epic and no second integration branch.
- [ ] A story with an unfinished run continues at its first open task in its own worktree. A story whose tasks are done continues with its open review, publish or merge. A done story does not run again. A queued story starts when its dependencies are done.
- [ ] Uncommitted changes in a kept worktree stay. The driver reports them and does not discard or overwrite them.
- [ ] A worktree that was removed is made again from its branch. When the branch is gone too, the driver names the story and asks one question.
- [ ] A question that the stop cancelled is asked again when its answer is still necessary.
- [ ] A stopped flow never starts by itself. The watchdog, a wake-up, a requeue and a timer leave it stopped. Only the owner continues it.
- [ ] The owner can pause a whole flow with one command. The question after a paused run offers `Keep the flow paused`, and `Stop the flow` says that the flow can be continued later.
- [ ] A change of the settings, such as another reviewer, applies to the runs that start after the resume.
- [ ] Tests cover a stop during a task, a stop during a review, a stop with an open merge, uncommitted changes, a removed worktree and an epic with queued stories.
- [ ] `control.md`, `orchestrator.md` and `driver.md` describe the resume.

## Related work

- [Retry and continue until the final pull request is ready](20261211-autopilot-requeue-after-the-conductor-ended.md): it keeps the rule that a stopped flow stays stopped, and that a requeue does not start it. This item adds the explicit resume by the owner.
- [Check the worktree of a requeued story for an open merge](20261210-autopilot-requeue-open-merge.md): a resumed story can have the same open merge
- [Let the conductor continue a flow that `flow rebuild` made from the branches](20261211-autopilot-rebuild-has-no-conductor.md)

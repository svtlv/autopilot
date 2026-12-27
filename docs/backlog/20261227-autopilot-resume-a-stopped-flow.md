---
worth: yes
added: 2026-12-27
where: cli/autopilot_driver/flows.py:173
finding_key: autopilot-resume-a-stopped-flow
priority: P1
---
# Continue a stopped flow, end with one pull request, and clean up after the merge

**Critical:** a successful flow ends with exactly one pull request into the base branch that the owner chose. It holds the complete work, also after a stop and a resume.

The worktrees of a flow have one life: a stop keeps them, a resume uses them again, and the merge of the final pull request removes them.

## Evidence

### A stop is final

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

### One epic ended with two final pull requests

The epic had 14 stories and one base branch, `epic/multi-user-digest`. The owner expected one pull request into that branch. The result was a chain:

```
part two (11 stories) ─► PR #253 ─► epic/<slug> (3 stories) ─► PR #254 ─► epic/multi-user-digest
```

The flow of part two ended `done` with `ready to merge` for PR #253, but that request did not go into the base branch of the owner. The second request did not exist yet. The owner had to ask what the extra branches and worktrees were, and then had to ask the chat to bring everything into the base branch.

### The clean-up stops before the end

The driver removes the worktree of a story after its merge ("Clean-up of Merged Work" in `driver.md`). Nothing removes the worktrees of the epic. After the merge of the final pull request, the owner had to ask the chat for the clean-up on December 27, 2026. The chat did these steps by hand:

- It removed the two epic worktrees and their local branches. `flow cleanup` refuses the run part of a complex flow (`cleanup.clean_run`: `design merge removes the worktree of each story`).
- It removed two side worktrees with 4.2 GB, mostly build output. They stayed after their tasks were `done`, because `side clean` runs only on a command.
- It removed one side branch with Git. `side clean` kept it, because its three commits were on no other branch. Their cherry-picked copies were in the merged code (`git cherry` showed `-` for each one).
- It removed six empty story folders of three epics. Each held only an empty `.remember/logs/` folder.

Four story clean-ups of this flow (Stories 6, 6b, 9 and 10) also kept the worktree at first, because the decision model of the merge still worked in it.

## Acceptance criteria

### Resume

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

### One final pull request (critical)

- [ ] A successful flow ends with exactly one open pull request into the base branch that the owner chose at the start. It holds every story of the epic, also the stories from before a stop.
- [ ] A stop, a resume, a restart of the conductor or a new chat never adds a second final pull request. The driver looks for the request of the flow and uses it again.
- [ ] The pull request of a story goes only into the integration branch of its flow. The driver merges it, and the owner has no work with it.
- [ ] The flow is not `done` while finished work is outside the final request, or while the request has a different base branch.
- [ ] When work must continue in a new flow, for example after a lost state, the new flow takes over the integration branch and the base branch of the old one. It makes no chain of integration branches.
- [ ] The final report names one pull request as the only step for the owner.
- [ ] Tests cover an epic with a stop and a resume, a flow that takes over an old integration branch, and a repeated publish. Each one ends with one final request that holds all stories.

### Clean-up

- [ ] When the final pull request of a flow is merged, the driver removes its worktrees and local branches without a request: the epic, the stories, the run of a SIMPLE flow and the side tasks. It also deletes the remote branches that the host kept.
- [ ] The driver finds a merge that the owner makes later on the host, also when no chat watches the flow and the flow is `done`.
- [ ] A squash merge counts as merged when the branch tip is the head commit of the merged request, as `clean_run` does it today.
- [ ] `flow cleanup` does the same for a complex flow, so the owner can also start it by hand.
- [ ] A commit counts as merged when the merged branch has the same change (the patch ID), so a cherry-picked side branch does not stay.
- [ ] When a live session blocks the clean-up of a story, the driver tries again after that session ends.
- [ ] A folder that is left after `git worktree remove` goes when it holds no file.
- [ ] The current safety checks stay. Uncommitted changes, untracked files, a live session or a commit that is not merged keep the worktree, and the driver names the reason once.
- [ ] A stopped or failed flow and a flow with an open or closed pull request keep all worktrees, so that a resume can use them.
- [ ] The driver removes only worktrees and branches that the flow made. It never touches the main checkout, another flow or a `--dir` folder.
- [ ] Tests cover a merge commit, a squash merge, a merge with no chat, a cherry-picked side branch, a worktree with changes and a stopped flow.

### Documents

- [ ] `control.md`, `orchestrator.md`, `driver.md` and `report.md` describe the resume, the one final pull request and the clean-up. The final report gives no clean-up command that the driver refuses.

## Related work

- [Retry and continue until the final pull request is ready](../designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md): this finished epic works until the final request is ready, keeps the rule that a stopped flow stays stopped, and does not start it on a requeue. This item adds the explicit resume by the owner and the rule of one final request.
- [Check the worktree of a requeued story for an open merge](../designs/completed/20261223-retry-and-continue-until-the-final-pull-request-is-ready.md): the same epic did this with `openmerge`, and a resumed story can have the same open merge
- [Let the conductor continue a flow that `flow rebuild` made from the branches](20261211-autopilot-rebuild-has-no-conductor.md)

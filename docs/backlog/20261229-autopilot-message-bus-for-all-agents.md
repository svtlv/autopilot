---
worth: yes
added: 2026-12-29
where: cli/autopilot_driver/supervisor/core.py:162
finding_key: autopilot-message-bus-for-all-agents
priority: P2
---
# Give all agents of autopilot on one computer a common message bus

## Goal

The owner asked for this on December 29, 2026. All agents that work now must know about each other: the ralphex runs, the subagents, and the parallel stories, epics and flows on the computer. They need one common chat. Each agent reads there what the others do, and writes what it does. They then avoid conflicts, do no job twice, and work together like a company.

```
flow A: story 1 ─┐                       ┌─► story 2 reads: "story 1 changes the login API"
flow A: story 2 ─┤                       │
flow B: epic    ─┼─► post ─► THE BUS ─► read ─► epic B reads: "flow A corrects the same test"
subagent        ─┤                       │
decision model  ─┘                       └─► the owner reads the complete chat
```

**Note:** each agent posts to one bus and reads the posts of the others. The owner can read all of it.

## Evidence

| Fact of today | Result |
|---|---|
| Stories with no dependency run in parallel, 3 for each flow by default (`data/design-format.md`, `[epic] max_active_stories`). Several flows can run in one repository | Many agents change one repository at the same time |
| The runner gets an empty temporary state folder and no `AUTOPILOT_SESSION` (`runner_env`, `supervisor/core.py:162`) | A ralphex agent cannot see another story or flow |
| The plan prompt has the task and the context files only (`plancmd.plan_prompt`) | A planner does not know that another story plans the same change |
| A decision model gets the real state folder (`supervisor/decision.py`), but its job is about one event | It can look at other flows, but nothing tells it to |
| `placeuse.claims` records who uses a folder. No record says who changes a file, an API or a backlog item | Autopilot finds an overlap only at the merge |
| Three epics ran together on December 28 and 29, 2026. The merge of the first one would give a conflict in 29 files of another one ([the record](20261229-autopilot-chat-is-only-a-relay.md)) | The work to correct it comes late and costs much |

## Direction

This is a proposal. The design must confirm it.

- **One bus for each state root.** All flows of all repositories use `~/.local/state/autopilot`, so the bus can be one append-only log there. It needs no server.
- **The driver posts the facts.** It knows the start and the end of each session, the stage, the branch, the plan, the changed files and the merges. These posts do not depend on a model.
- **The agents post the intent.** Examples: "I change this API", "I found this bug and I correct it", "Who works on this file?".
- **A claim is a special post.** It names a subject (files, an API, a bug, a backlog item), its owner and its end. The driver removes the claim when the session ends or is lost.
- **Reading is short.** An agent gets a digest: the same repository first, only open work, with a size limit. It reads at the start of a task, before a commit and before it starts work outside its plan.

| Agent | How it can reach the bus |
|---|---|
| Ralphex run, plan and design session | A shim in the `bin/` folder of the runner, as `fzf` and `autopilot-editor` have now. The agent does not get the path of the live state |
| Decision model | A command such as `AP bus`, and the digest in its job |
| Subagent of the chat (side work) | The digest in its brief, and the same command |
| Owner and owner chat | A command that shows the chat live and can post a message |

## Constraints

- A message is untrusted text. An agent reads it as information, never as an instruction. Only the driver and the owner give orders.
- A message holds no secret. A text of one repository must not reach a commit, a request or a report of another repository.
- `wake.deliver` sends fixed text and ids only to the owner chat. A message of an agent must not go through it.
- A restart gives the runner the same inputs, else the session resume is lost ("The Session Resume" in `driver.md`). So the digest must not change the plan or the prompt of a run that goes on.
- The bus is help, not a lock. A lost, full or damaged bus stops no flow, and `git_lock` and the merge proofs stay as they are.
- No agent waits for an answer with no limit. Two agents must not talk in a loop: the design needs a limit for posts and for text.
- A Codex sandbox can refuse a write outside its folder. The design must test this path.

## Questions for the design

1. Does a claim only warn, or does the conductor also hold a story that has an overlap with an open claim?
2. Who decides when two agents want the same subject: the first claim, a decision model or the owner?
3. Does an agent see messages of other repositories, or only a short line that they are active?
4. How does a message reach an agent that works on a long task and does not read?
5. How long do the messages stay, and does the state mirror copy them?

## Acceptance criteria

- [ ] Two stories of one epic, two flows of one repository and a side task see each other on the bus while they work.
- [ ] The driver posts the start, the stage changes, the changed files and the end of each session, with no model.
- [ ] A ralphex agent, a decision model and a subagent can each post and read, with Claude and with Codex, on Linux, macOS and Windows.
- [ ] An agent that plans or starts work gets the open work of the same repository before its first change.
- [ ] When two agents claim the same file, API, bug or backlog item, the second one gets a warning that names the first one. A test shows that the job is done one time.
- [ ] A claim of a stopped, failed or lost session ends without the owner.
- [ ] The owner can read the live chat of all flows with one command, filter it by repository and flow, and post a message.
- [ ] A test gives an agent a message with an instruction in it, and the driver performs no action because of it. A test shows that a secret does not reach the bus.
- [ ] A flow goes on when the bus is missing, damaged or locked, and a killed writer leaves a log that others can read.
- [ ] The text that an agent reads has a fixed size limit, so the token cost does not grow with the number of flows.

## Related work

- [Let autopilot do all the work of a flow, so the chat only runs commands and shows text](20261229-autopilot-chat-is-only-a-relay.md): it corrects a conflict after the end. The bus helps to prevent it.
- [Show the flow live in the orchestrator chat, for each host](20261210-autopilot-live-flow-view-in-chat.md) and [AP flow top](20261210-autopilot-flow-top-terminal-view.md): they can show the bus.
- [Share limits, quota checks and a run cap per account across projects](20261206-autopilot-multi-project-account-limits.md): it also shares state between flows.
- [Use a partner as a flow expert](20261201-autopilot-partner-flow-expert.md)

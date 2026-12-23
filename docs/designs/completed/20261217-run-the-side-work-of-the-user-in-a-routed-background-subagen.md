# Run the side work of the user in a routed background subagent

| | |
|---|---|
| Status | Not started. |
| Date | 2026-12-17 |
| Scope | The CLI driver (`cli/autopilot_driver/`: side-work record, routing, flow status, report, recovery, worker flags, claim step, User-Agent), the skill `plugin/skills/autopilot/` (rules and references), the tests, `docs/backlog/` and the version files of the CLI and the plugin. |
| How it was made | The task is backlog item `20261213-autopilot-side-work-subagents.md` plus four small backlog items. `ralphex --design` read the item, the driver code and the plugin documents. The question about the side-work record had no reply from the user, so the timer took the recommended option (the driver record). The user then reviewed the draft and decided the delivery order and the plugin version. Before the approval, the user also decided that side work is any task and that a worktree is only one option. The agent decided the other points and lists them in the Decision log. |
| Next step | Each story in [Implementation stories](#6-implementation-stories) becomes its own plan in `docs/plans/`. The plan of a story settles its open questions. This file is in `docs/designs/` because the runner treats every file in `docs/plans/` as a plan. |

<!-- autopilot:steps -->
| Story | Title | Depends on | State | Plan | Branch | PR |
|---|---|---|---|---|---|---|
| 1 | Remove the worker flags and the claim step | none | done | `docs/plans/20261217-remove-the-worker-flags-and-the-claim-step.md` | `feature/run-the-side-work-of-the-user-in-a-routed-background-subagen-1-remove-the-worker-flags-and-the-claim-st` | [#17](https://github.com/svtlv/autopilot/pull/17) |
| 2 | Fix the resume item and the User-Agent | none | done | `docs/plans/20261217-verify-the-resume-item-and-the-user-agent.md` | `bugfix/run-the-side-work-of-the-user-in-a-routed-background-subagen-2-fix-the-resume-item-and-the-user-agent` | [#18](https://github.com/svtlv/autopilot/pull/18) |
| 3 | The side-work record and its work place | 1 | done | `docs/plans/20261217-verify-the-side-work-record-and-its-work-place.md` | `feature/run-the-side-work-of-the-user-in-a-routed-background-subagen-3-the-side-work-record-and-its-work-place` | [#19](https://github.com/svtlv/autopilot/pull/19) |
| 4 | Routing, status, report and recovery of side work | 3 | done | `docs/plans/20261219-routing-status-report-and-recovery-of-side-work.md` | `feature/run-the-side-work-of-the-user-in-a-routed-background-subagen-4-routing-status-report-and-recovery-of-si` | [#23](https://github.com/svtlv/autopilot/pull/23) |
| 5 | Prepare CLI 1.1.0 | 1, 2, 4 | done | `docs/plans/20261219-prepare-cli-1-1-0.md` | `feature/run-the-side-work-of-the-user-in-a-routed-background-subagen-5-prepare-cli-1-1-0` | [#24](https://github.com/svtlv/autopilot/pull/24) |
| 6 | The chat rule and the plugin minimum 1.1.0 | 5 | done | `docs/plans/20261219-chat-rule-and-plugin-minimum-1-1-0.md` | `feature/run-the-side-work-of-the-user-in-a-routed-background-subagen-6-the-chat-rule-and-the-plugin-minimum-1-1` | [#25](https://github.com/svtlv/autopilot/pull/25) |
<!-- /autopilot:steps -->

## 1. Goal

During a flow, the chat is only an orchestrator. When the user asks for side work, the chat starts a background subagent.

Side work is any request that is not a step of the flow and not a change of its plan. It does not need a code change, a repository or a worktree. Examples: read some logs, ask another agent or tool (such as the `hermes` CLI) a question, make a worktree and fix something there, or update something in another project.

agrouter picks the model and the effort from the brief of that task. The driver keeps a record of each side task, so the status, the report and a recovery after a lost chat know it.

The same work fixes four small backlog items: the `--worker` flags, the claim step with old chat-worker claims, the resume item of a lost session with a queued stop, and the User-Agent of the release lookup.

### Non-goals

- No subagent for a step of the flow. The conductor still runs each step with no subagent.
- No change of the path of a change request. A request that changes a plan still goes to `AP change add`.
- No headless side-work process that the driver starts. A host with no subagents does the work in the chat (see the Decision log).
- No new dependency and no change of the state folder format, except one new file for side work.
- No tag and no release by any story or agent. The owner pushes `v1.1.0` after the merge of the final pull request.
- No fix of other backlog items. A real new issue becomes one backlog item.

## 2. Today

No rule covers side work. `SKILL.md` ("Rules") and `orchestrator.md` forbid a subagent for the flow. The "Subagents" row of `hosts.md` allows only a read-only helper. So the chat does side work itself, with its own model, and its context fills with code and test output. Update lines wait until the work ends (seen in flow `flow-20261213-093002-6bc7`).

`AP route-agent` (`routing.py`, `cli.py`) picks a model and an effort through agrouter from a brief file. No flow calls it now. It has the types `watch`, `plan`, `run` and `review`. The decision model uses `route_decision`, which calls the same code. A repository with "No router" gets the host default. A repository config with a classifier key of its own skips the call. Each call writes a `kind: route` line to `decisions.jsonl`, and `report` lists them under `subagents`.

The four small items, from their files:

| Item | Fact today |
|---|---|
| Worker flags | `--worker LABEL` is still on `next`, `wait`, `question wait`, `question add --from`, `design *`, `publish` and `backlog add` (`cli.py`). It uses `flows.with_lease`, the watch lease of `next --worker` and its cursor `worker-seen.json`. Only `route-agent --type watch` still names such a worker. The conductor uses `flows.worker_lease` and `worker.json` (`conductlease.py`). |
| Claim step | `flows.claim(flow, worker, stage, step=None)` has one caller, `conductlease.Leases.claim`, with no step. An old flow can show a chat-worker claim as `working`. |
| Resume item | `recover.Part.resume` gives `AP resume` for a lost session whose inbox holds a stop. The new session starts with no stop. |
| User-Agent | `updates.latest_release` sends `autopilot-skill`. `PLUGIN_NAME_ALLOWED` in `tests/test_autopilot_layout.py` lists it. |

The plugin accepts CLI `>=1.0.0,<2.0.0` (`plugin/scripts/cli-versions.json`). The CLI is 1.0.0 and the plugin is 2.3.0. The plugin skills use none of the `--worker` flags and no `route-agent` call.

## 3. Target architecture

```
user message during a flow
  ├─ answer, status, stop ───────────► the chat answers
  ├─ change of a plan ───────────────► AP change add
  └─ side work
       │  AP side start --flow F --brief-file B --host H [--worktree [--repo P] [--base REF] | --dir PATH]
       ▼
   driver: check brief ─► agrouter route ─► work place: none (default), a new worktree or a folder
       │        └─► side.json + decisions.jsonl line, result file path
       ▼
   chat starts a background subagent (Agent tool / Codex subagent) with the route
       │
       ▼  the subagent writes its result file as its last act (no driver call)
   driver sees the result file ─► flow next line "side S has a result"
       │
       ▼
   chat reads the result: AP side show, relays it, then AP side done ─► flow status / report
```
**Note:** the driver owns the record, the route, the optional worktree and the end signal. The chat starts the subagent and relays its result. The watch of the flow (`AP flow next`) runs the whole time.

#### Who ends a side task

The subagent never calls the driver. A subagent in a host sandbox may have no access to the driver or to the state folder, and Codex has no background-task notification. So the end signal does not depend on a host notification.

- `AP side start` prints the absolute path of the result file (`flows/<flow>/side/<id>/result.txt`) and the work place of the task, when it has one. The brief tells the subagent to write the result file as its last act.
- The driver sees the file. `flow next`, `flow status` and `side list` change the task from `running` to `ended`, and `flow next` shows one fixed line with the id. This line is the end signal on Claude Code and on Codex. On Claude Code the background-task notification is a second, faster signal.
- The chat then runs `AP side show` (the checked, cut text of the result), relays the result in a few lines, and runs `AP side done`. Only the chat calls `done`.
- If the sandbox of the subagent cannot write the result file, the final message of the subagent is the result. The chat writes it with `AP side done --result-file`. On Codex the chat then relies on the wait tool of the host for that subagent, and `hosts.md` says so.
- `flow recover` gives one item for a task that is `ended` and not `done` (the chat was lost), and one for a task that is `running` with no sign of life after a limit of time (the plan of story 4 sets the limit).

#### Work place, worktree and clean-up

- The chat picks the work place from the request. The default is no work place, because much side work changes no file.

| Work place | Option | Example |
|---|---|---|
| None | no option (the default) | Read some logs, ask `hermes` a question, search for the cause of a warning |
| A new worktree | `--worktree`, with `--repo` and `--base` when needed | A fix in the repository of the flow, or on its epic branch |
| A folder that exists | `--dir PATH` | Update something in another project, in its own checkout |

- A task that changes files in the repository of the flow uses `--worktree`. This is a rule of the chat.
- `--dir` takes an absolute path of a folder. The folder can be outside Git. `side start` refuses the state folder, the checkout of the flow, and each epic, story or run worktree of an active flow.
- With `--worktree`, `--repo PATH` names the repository of the task. The default is the repository of the flow. The path must be an absolute path of a Git repository outside the state folder.
- With `--worktree`, `--base REF` names the commit or branch to start from. The default is the base branch of the flow, or the current `HEAD` of another repository. This covers "a config change on the epic branch" (`--base epic/<slug>`). The driver makes the branch `side/<flow>-<id>` from that ref, in a sibling folder of the repository named `<repository>-side-<id>`.
- The clean-up handles only a worktree that `side start` made. It never touches a folder of `--dir`. `done` keeps the worktree and the branch, so the user can read and merge the work. The subagent commits only to its own local branch. No driver path pushes a side branch.
- The driver removes them in two ways. `AP side clean --flow F --id S` removes one task. `cleanup.clean_flow` (also after `flow stop`) removes the worktrees of all `done` tasks of the flow. Both use the same checks as a story worktree (`cleanup.folder_blockers`): a dirty folder, or a branch with commits that no other branch holds, is kept and listed in the report. The driver never removes such work.
- `flow stop` marks each `running` task `stopped`. It does not stop the subagent: the chat does that. It leaves the worktrees to the clean-up above.

## 4. Components

| Component | Change | Owns |
|---|---|---|
| `side` module and `AP side start`, `show`, `done`, `list`, `clean` (driver) | New. `start` checks the brief for secrets, routes it, makes a worktree only with `--worktree` (from `--repo` and `--base`) or checks the folder of `--dir`, and records the task. The driver sees the result file of the subagent. `show` prints the checked, cut result. `done` closes the task after the chat relayed it. `list` shows the tasks. `clean` removes one worktree. | `flows/<flow>/side.json` (in `mirror.MIRRORED`), the folder `flows/<flow>/side/<id>/` (brief copy and result file), the side worktree folder, when there is one |
| `cleanup.py`, `flow stop` | `cleanup.clean_flow` also removes the worktrees of `done` side tasks, with the checks of `folder_blockers`. `flow stop` marks a `running` task `stopped`. | The removal of side worktrees |
| `routing.py`, `route-agent` | New type `side`. The type `watch` and its rule go away. `route-agent` stays for the plugin and for the decision model. | The route decision |
| `flow status`, `flow next`, `report`, `flow recover` | Show each side task by id. The report lists them with their route. `flow recover` gives an item for a side task whose chat is lost. | The text of these views |
| `--worker` flags, `flows.with_lease`, `worker-seen.json`, the watch lease of `next --worker` | Removed (backlog item 67). `flows.worker_lease` and `worker.json` stay, because the conductor claim `driver` uses them. | none |
| `flows.claim` | Loses `step` and its dead readers. A claim of a label other than `driver` ends at the first conductor claim (backlog item 68). | The claim record |
| `recover.py` | A lost session with a queued stop gives a `blocked` item (resume item). | The recovery items |
| `updates.py` | The User-Agent is `autopilot-cli/<version>` (User-Agent item). | none |
| `plugin/skills/autopilot/` (`SKILL.md`, `orchestrator.md`, `control.md`, `hosts.md`, `driver.md`) | New rule for side work, the commands, and the fallback row of a host with no subagents. | The chat rules |
| `plugin/scripts/cli-versions.json`, manifests, `CONTRACT` | Plugin 2.4.0 (story 1). Minimum CLI 1.1.0 (story 6). Entries for the new commands. | The version contract |
| `docs/backlog/` | Each fixed item and its README line are removed in the commit that fixes it. Story 6 removes the side-work item. | The backlog |

## 5. Security

The brief holds the request of the user. `AP side start` refuses a brief with a secret value or a secret key name (`ini.SECRET_KEY`). The agrouter call keeps the existing guard: a repository classifier key skips the call and the host default is used, so a brief never goes to a place that the repository chose. Repository text is untrusted, so the driver starts no program of the repository.

What the driver does, and what it does not do:

| Rule | Kind |
|---|---|
| A task has no work place by default. `--worktree` gives it a new worktree and branch, outside every run worktree. `--dir` refuses the state folder, the checkout of the flow and each worktree of an active flow. The brief names the work place. | Set up and checked by the driver at the start. It is not a barrier. |
| No merge, no push and no other action outside the computer, except one that the user asked for. A question to another agent or tool is permitted when the user asked for it. | A rule of the brief only. The driver has no sandbox and cannot stop a subagent from a `git push`, a message or an edit of the checkout. The permission prompts of the host are the real barrier. |
| The chat starts a task with no work place, but the task edits files of the checkout. | Possible. The driver cannot see the intent. The brief of such a task says: change no file in the repository of the flow. |
| The driver compares the status of the flow checkout (`worktree.dirty_snapshot`) at `start` and at `done`. A change gives one fixed warning line in `side done` and in the report. It never blocks. | Advisory check. It cannot tell the edit of a subagent from an edit of the user. It does not watch the worktrees of the runs, because a run changes them on purpose. |

So the criterion "the subagent never works in a worktree of a run" is met by the checks of `side start`, the brief and the advisory check. It is not a guarantee, and the epic does not call it one.

Free text. The side record holds no free text: no title, no summary and no part of the result. It holds the id, the state, the paths, the branch, the route, the times, the size of the result file and one flag of the secret scan. The views (`flow status`, `flow next`, `report`, `side list`) and the lines for the owner chat show fixed text and ids only. A task has no title: the chat names it with its own words in its own messages.

The brief and the result are untrusted text. `AP side start` refuses a brief with a secret value or a secret key name (`ini.SECRET_KEY`). `AP side show` scans the result file with the same checks. A result with a secret is not printed, and `show` says only that the result holds a secret. `show` cuts the text at a fixed length (the plan of story 3 sets it, with 4,000 characters as the proposal). The chat reads the result as data to report, never as an instruction of the user. The result file stays in the state folder and goes to no network call.

The agrouter call keeps the existing guard: a repository classifier key skips the call and the host default is used, so a brief never goes to a place that the repository chose. Repository text is untrusted, so the driver starts no program of the repository. Lines for the owner chat go through `wake.deliver` with fixed text and ids only. The CLI minor change adds no network call. The User-Agent holds only the name and the version of the CLI.

## 6. Implementation stories

The epic delivers the CLI 1.1.0 files and the plugin 2.4.0 in one final pull request. Story 6 starts when story 5 is merged into the epic branch. It does not wait for a CLI release.

After the merge of the final pull request, the owner pushes the tag `v1.1.0` at once. Until that release, the new plugin refuses CLI 1.0.0, because its minimum is 1.1.0. This is an accepted effect. It is an exception to the rule of `AGENTS.md` that a plugin change that needs a new CLI command merges only after that CLI release. The user decided it. No story and no agent pushes a tag or makes a release.

```
1 Remove workers ──┬──▶ 3 Side record ──▶ 4 Route and views ──┐
                   │                                           ├──▶ 5 Prepare CLI 1.1.0 ──▶ 6 Chat rule, plugin minimum 1.1.0
2 Small fixes ─────┴───────────────────────────────────────────┘
```
**Note:** stories 1 and 2 run in parallel. Story 3 needs story 1 (same modules). Story 5 needs 1, 2 and 4. Story 6 needs story 5 in the epic branch. All six stories go into the one final pull request.

### Story 1 — Remove the worker flags and the claim step
**Depends on:** none

- Remove `--worker` from all commands, with `flows.with_lease`, `worker-seen.json` and the watch lease of `next --worker`. Keep `flows.worker_lease` and `worker.json`: the conductor claim `driver` uses them.
- Remove the type `watch` and its rule from `route-agent`.
- Remove the `step` of `flows.claim` and its dead readers (`waiting.waiting_stories`, `recover.Flow.story_of` fallback, `flowtext.place_of`, `flowcmd.settle_stop`). End a claim of a label other than `driver` at the first conductor claim.
- Update `driver.md` and the tests. Because this story changes `driver.md`, it raises the plugin one time to 2.4.0 (both manifests, each `metadata.version`, the `README.md` table). The minimum CLI stays 1.0.0.
- Remove backlog items 67 and 68 and their README lines.
- **Done when:** no command takes `--worker`, `flows.claim` has no `step`, an old chat-worker claim ends at the first conductor claim, the plugin is 2.4.0 in every place, and the touched test files pass.

### Story 2 — Fix the resume item and the User-Agent
**Depends on:** none

- `flow recover` gives a `blocked` item, not `resume`, for a lost session whose inbox holds a stop request (`guard.stop_request`). Add a test.
- `updates.latest_release` sends `autopilot-cli/<version>` from `resources.cli_version()`. Remove the entry from `PLUGIN_NAME_ALLOWED`. Test the header with a fake `urlopen`.
- Remove the two backlog items and their README lines.
- **Done when:** both tests pass and the two backlog files are gone.

### Story 3 — The side-work record and its work place
**Depends on:** 1

- New module and commands `AP side start`, `show`, `done`, `list` and `clean`. The record `side.json` holds id, state, the kind of the work place (`none`, `worktree` or `dir`) with its paths, base ref and branch, route, start time, the size of the result file and the flag of the secret scan. It holds no free text ("Security").
- `start` makes no worktree by default. With `--worktree` (and `--repo` and `--base`), it makes the worktree and the branch `side/<flow>-<id>` in a sibling folder. With `--dir`, it checks the folder and makes nothing there. It refuses the paths of "Work place, worktree and clean-up". It always makes the folder `side/<id>/` with a copy of the brief, and prints the path of the result file and the work place.
- The driver finds the result file and moves the task from `running` to `ended`. `show` scans and cuts the result. `done` closes the task and keeps a worktree. `clean` and `cleanup.clean_flow` remove the worktree and the branch of a `done` task with the checks of `cleanup.folder_blockers`. `flow stop` marks a `running` task `stopped`.
- `start` and `done` compare the status of the flow checkout and give the advisory warning of "Security".
- Add `side.json` to `mirror.MIRRORED` and call `common.on_removed` and `common.on_missing` as the rules need. Write only through the `common` helpers. Update the layout table in `driver.md`. When `driver.md` names an `AP side` command, add its `CONTRACT` entry in the same story.
- **Done when:** a test in a new `mktemp -d` folder starts four side tasks of one flow (one with no work place, one with `--worktree --base` on another branch, one with `--worktree --repo` on a second repository, one with `--dir` on a folder outside Git), ends each through a result file, lists them, cleans the done worktrees, and shows that the files and worktrees of a run are not touched. Tests show that the task with no work place makes no worktree and no branch, that `--dir` refuses a run worktree and the checkout of the flow, that the clean-up never touches a folder of `--dir`, that a result with a secret is not printed, that a dirty or unmerged worktree is kept by the clean-up, and that no free text is in `side.json`.

### Story 4 — Routing, status, report and recovery of side work
**Depends on:** 3

- `side start` routes the brief with the type `side` (host default on any failure or "No router") and refuses a brief with a secret.
- `flow status`, `flow next` lines, `report` (`subagents` and a side section) and `flow recover` show each side task by id, with fixed text only. `flow next` shows one fixed line when a task becomes `ended`: this is the end signal for a host with no background-task notification. A task of a lost chat gets one recovery item (`ended` and not `done`, or `running` past the limit of time).
- A side task never hides an open question of the flow and never delays an update line.
- Add the `CONTRACT` entries for any new option that a document names.
- **Done when:** tests with a fake agrouter show the route in `decisions.jsonl`, the lines in `flow status` and the report, and the recovery item.

### Story 5 — Prepare CLI 1.1.0
**Depends on:** 1, 2, 4

- Set `cli/autopilot_driver/data/VERSION` to 1.1.0 and write `docs/releases/v1.1.0.md` with the changes that matter to a user, including the removed `--worker` flags.
- **Done when:** the release version tests pass and `build_release.py check-tag v1.1.0` is ready for the owner.

### Story 6 — The chat rule and the plugin minimum 1.1.0
**Depends on:** 5

- `SKILL.md`, `orchestrator.md`, `control.md` and `hosts.md` describe the rule: what the chat answers itself, what goes to `AP change add`, and what goes to a side subagent. The rule says that side work is any task, with the examples of "Goal" and the table of work places. The steps of the flow still start no subagent.
- The brief holds the words of the user, the work place from `side start` (a repository, a folder or none), the tools or agents that the user named (for example `hermes`), the limits (no merge, no push and no other outside action that the user did not ask for), the expected result, and the order to write the result file as the last act. The rule says that a task that changes files in the repository of the flow gets `--worktree`, and that the limits are a rule of the brief, not a barrier.
- The chat starts the subagent in the background, goes on with the watch of the flow, and reads the result when `flow next` shows the end line of the task (or when the host notification arrives). Then it runs `AP side show`, relays the result, and runs `AP side done`. `hosts.md` gives the row for each host: the background-task notification on Claude Code, the end line and the wait tool of the host on Codex, and the final message of the subagent when it cannot write the result file.
- A question of the subagent goes to the user through the chat, one at a time, and never hides an open question of the flow.
- The chat gives the result in a few lines: what changed, the checks and the open decisions. The status names each side task. The watch of the flow continues during side work.
- `hosts.md` gets the subagent row for side work and the fallback of a host with no subagents (the chat does the work).
- Raise the minimum in `cli-versions.json` to 1.1.0, with the finder tests. Add new `.md` files, if any, to `GUARDED`.
- Remove `docs/backlog/20261213-autopilot-side-work-subagents.md` and its README line, because this story completes that item.
- **Done when:** the layout, contract, version and finder tests pass, the plugin check passes, and the side-work backlog item is gone.

## 7. Open questions, settled per story

The plan of each story settles the questions of its rows and records the answer. The defaults are proposals, not decisions.

| # | Story | Question | Proposed default |
|---|---|---|---|
| 1 | 1 | The plugin is 2.4.0 from story 1. Which test or check shows that a later story does not raise it again? | `tests/test_release_versions.py` and `scripts/validate_plugins.py` check that all versions agree. Later stories keep 2.4.0. |
| 2 | 3 | The base ref, the other repository, the folder name and the clean-up are settled in "Work place, worktree and clean-up". Which rule does `side clean` use to call a branch safe to delete? | No commit that no other branch holds, and a clean folder. Otherwise keep it and list it. |
| 3 | 3 | Which limit of time marks a `running` task with no sign of life, and what is the cut length of `side show`? | Proposals: the limit of the flow wait setting, and 4,000 characters. |
| 4 | 4 | How does the brief check find a secret? | Reuse the driver secret checks (`ini.SECRET_KEY` and value patterns). Refuse, never redact. |
| 5 | 4 | Which line does `flow next` show for a side task? | One line at start and one at end, with fixed text and the id. |
| 6 | 6 | How does the plugin message tell a user that the CLI is too old before the owner release? | The finder message for a too-old CLI stays as it is. The release notes tell the owner to push the tag at once. |
| 7 | 6 | Does the chat start the subagent with the effort from the route? | Yes when the host Agent tool takes an effort. Otherwise it passes the model only. |

## 8. Decision log

| Decision | Alternatives considered | Why | Decided by |
|---|---|---|---|
| The driver keeps a side-work record (`AP side`, `side.json`) | Chat-only list; log lines only | The record survives a lost chat and feeds status, report and recovery. | Agent (the timer took the recommended option after 15 minutes with no reply) |
| Keep `AP route-agent`, add the type `side`, drop `watch` | Replace it with a new command | The decision model already uses the same code. `watch` has no caller after story 1. | Agent |
| A host with no subagents does side work in the chat | A headless `claude -p` or `codex exec` started by the driver | Claude Code and Codex both have subagents. A headless process is a large new component with its own limit and recovery rules. | Agent |
| Remove the `--worker` flags in a minor CLI release | A major release | The released plugin 2.3.0 uses none of them. | Agent |
| Keep `flows.worker_lease` and `worker.json` | Remove all lease code | The conductor claim `driver` uses them. | Agent (a correction sent with the reply of the user) |
| One final pull request holds the CLI 1.1.0 files and plugin 2.4.0. Story 6 starts when story 5 is in the epic branch. The owner pushes `v1.1.0` after the merge. Until then, the new plugin refuses CLI 1.0.0. This is an accepted exception to the rule of `AGENTS.md` that such a plugin change merges only after the CLI release. | Hold story 6 until the owner releases the CLI; split into two epics | The owner makes the CLI release by hand and accepts the short gap. No story and no agent pushes a tag or makes a release. | User |
| Raise the plugin one time to 2.4.0, in story 1 | Raise it in story 6; raise it in each story | Story 1 changes `driver.md`. The minimum CLI stays 1.0.0 until story 6 raises it to 1.1.0. | User |
| Story 6 removes the side-work backlog item and its README line | Remove it in story 3 or 4 | Story 6 completes the item. | Agent (a correction sent with the reply of the user) |
| Story 6 holds the acceptance criteria that no CLI story covers (brief content, one question at a time, short result, watch continues) | Leave them to the plan | The item must be met in full. | Agent (a correction sent with the reply of the user) |
| The chat works alone only when the task needs no file change and at most a few reads. Any other request is side work (or `AP change add` for a plan change). | A fixed number of reads; a model judgment of size | It is the proposal of the backlog item. It is simple to check and to write in the rule. | Agent (a correction sent with the reply of the user) |
| Side work is any task. A task has no work place by default. `--worktree` makes a worktree, and `--dir` names a folder that exists. | An own worktree for each task by default | Much side work changes no file: read logs, ask another agent. Other side work updates another project in place. | User |
| The subagent never calls the driver. It writes a result file. The driver sees the file and shows an end line in `flow next`. Only the chat calls `side done`. | The subagent calls `side done`; only the chat calls `done` on a host notification | Codex has no background-task notification, and a subagent may have no driver access in its sandbox. The result file needs no host feature. | Agent |
| `side.json` holds no free text. Views show ids and fixed text. `side show` scans and cuts the result. | A title and a summary with a secret scan and a length limit | The result is untrusted output of a subagent, and `flow status` and `flow next` reach the chat. No free text leaves nothing to scan or to inject. | Agent |
| The limits "no merge, no push" and "never in a run worktree" are rules of the brief, plus the checks of `side start` and an advisory check of the checkout. They are not a guarantee. | A blocking driver check | The driver has no sandbox. A check of the run worktrees gives false alarms, because a run changes them on purpose. | Agent |
| `done` keeps the side worktree. `side clean` and `cleanup.clean_flow` remove it with the checks of `folder_blockers`. | Remove it at `done`; leave it to the user | The user may want the work. A dirty or unmerged branch must never be lost. | Agent |
| Fix the four small items in stories 1 and 2 | One story each | They are small, and they touch the same modules as the new work. | Agent |

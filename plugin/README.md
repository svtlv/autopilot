# autopilot

Take a task from description to a pull request, with you in the loop.
autopilot drives the [ralphex](https://github.com/svtlv/ralphex) plan runner
(the `ralphex.windows` build) and the
[agrouter](https://github.com/svtlv/agrouter) model router from Claude Code
or Codex. In version 2 a background driver, the conductor, does the work
of a flow. The chat starts the flow, and then it is only a relay. It shows you the
text of the driver, brings you the questions one at a time, takes your change requests
and shows the final report. It starts no subagent for a step of the flow. It starts a
background subagent only for side work that you ask for.

```
 task ─► chat: triage ─► AP flow kind ─► conductor (AP flow conduct, a background process)
                                           ├─ SIMPLE ─► plan ─► explain ─► implement? ─► run ─► publish ─┐
                                           └─ COMPLEX ─► design ─► design review ─► design start         │
                                                 └─► stories (parallel): plan ─► run ─► publish ─► merge │
                                                       └─► one pull request into the base ───────────────┤
 you ◄──► chat ◄── AP flow next ◄── update lines · queue questions ◄──────────────────────────────────────┘
 you ──► chat ──► AP change add ──► the conductor applies the change at the next safe point
 you ──► chat ──► AP side start ──► background subagent (side work, beside the flow)
```
**Note:** the chat starts the flow with `AP flow start` and `AP flow kind`.
Then it watches `AP flow next`, shows the update lines and the queue
questions, and takes the change requests. It sends side work to a background
subagent with `AP side start`. The conductor does each step and
keeps it on disk, so a lost chat or a killed conductor loses no work. Triage
picks the path. A SIMPLE flow is one plan, run and publish. The publish opens a pull request when you choose it and a host tool is present. A COMPLEX
flow first writes an epic (a design document), then runs one plan per
story, in parallel where the stories do not depend on each other.

The terms are the same in every skill, question, update line and report:

| Term | Artifact | Where |
|---|---|---|
| Epic | a design document | `docs/designs/<YYYYMMDD>-<slug>.md` |
| Story | one implementation step of the epic = one ralphex plan | `### Story <id> — <title>` in the epic, then `docs/plans/<YYYYMMDD>-<slug>.md` |
| Task | one `### Task N:` section of a plan | inside the plan file |

## Skills

| Skill | Claude Code | Codex | What it does |
|---|---|---|---|
| Full run | `/autopilot:autopilot [task \| plan.md]` | `$autopilot` | Starts the flow and watches it: triage, then the conductor runs the SIMPLE or the COMPLEX path, then the chat shows the report of the driver. A plan file skips triage and goes to a SIMPLE flow, whose conductor checks it first. Asks for a description when none is given. |
| Epic | `/autopilot:autopilot-design [task \| --convert file]` | `$autopilot-design` | Writes an epic the way the runner's plan mode writes a plan: clarifying questions one at a time, a draft (accept, revise, edit, reject), then `docs/designs/<YYYYMMDD>-<slug>.md` with one story per future plan, checked with `design check`. `--convert` turns an svtlv design into an epic. |
| Plan only | `/autopilot:autopilot-plan [task \| --redesign file]` | `$autopilot-plan` | Starts the runner's interactive planning and relays every question and draft (accept, revise, edit, reject). Ends with `docs/plans/<name>.md`. `--redesign` turns a design doc or an unsuitable plan into a runnable plan, leaving the original untouched. |
| Run only | `/autopilot:autopilot-run <plan.md> [-- flags]` | `$autopilot-run` | Checks the plan against the runner's format (tasks, checkboxes, tests); an unsuitable one is redesigned with autopilot-plan first. Executes it, reports phase, task and current activity every few minutes, quotes every error and restarts failed attempts automatically. |
| Setup | `/autopilot:autopilot-setup [tools\|key\|repo\|reconfigure]` | `$autopilot-setup` | Checks first. Then it guides you through the tools, the classifier and its key, this repository's configs, ralphex notifications and a final check by use. After a new tool version, it asks about each changed setting one time. See [Setup](#setup). |

In another agent host, name the skill in your request, for example
"use the autopilot-run skill on docs/plans/cache.md".

Flags after `--` go to the runner unchanged, for example
`/autopilot:autopilot-run docs/plans/cache.md -- --tasks-only` (Codex:
`$autopilot-run docs/plans/cache.md -- --tasks-only`). `-- --worktree`
means a new worktree, which autopilot makes in `<parent>/workspaces/<repo>/<Summary>`.
A plan or run session that belongs to a flow sends its critical questions
to the flow's question queue and posts nothing to you. The conductor starts
these sessions: you do not start them.

## What Is New in 2.31.0

Version 2.31.0 adds the `PostToolUse` hook. An agent now sees a direct, overlap or owner message
during a task, with no `autopilot-bus read`.

```
new message ─► supervisor ─► outbox/new ─► hook (after a tool call) ─► context of the agent
                                              │
doctor ◄─ state.json ◄─ supervisor ◄─ outbox/hook-claude or hook-codex
```
**Note:** the supervisor writes the text. The hook shows it one time and leaves a mark, and
`doctor` reads the mark to say if the hook ran.

| Topic | Before | Now |
|---|---|---|
| A message during a task | The agent saw it only when it called `autopilot-bus read` | The hook also shows it after the next tool call, one time |
| Which messages | — | Direct messages, overlap messages and messages of the owner |
| A hook that does not run | Nothing said it | `autopilot doctor` gives a warning for Claude Code or for Codex |
| Codex | — | Update the plugin, start `codex`, run `/hooks` and trust the autopilot hooks |

The driver part of this change needs CLI 1.5.0. The minimum CLI version of the plugin stays
1.1.0. Nobody has used the hook with a real Claude Code or Codex yet. The rules are in
[driver.md](skills/autopilot/references/driver.md), "The Agents on the Bus".

## What Is New in 2.30.0

Version 2.30.0 documents the team chat of the decision models and the side tasks. They now use
the message bus as the agents of a run do.

```
agent of a run ──┐
                 ├─► autopilot-bus ─► outbox ─► supervisor ─┐
decision model ──┘                                          ▼
side task ───────────► autopilot-bus ─────────────────► the log ─► autopilot bus
the driver ──────────► start and end of a side task ───────┘
```
**Note:** a decision model uses the same path as the agent of a run. A side task has no
supervisor, so its command writes the log itself, with the same limits and secret filter.

| Topic | Before | Now |
|---|---|---|
| Decision model | It did not see the chat | It reads and posts with the address of the story of its event |
| Side task | It did not see the chat | Its brief holds the chat rules and the path of its own `autopilot-bus` |
| `autopilot bus who` | Stories only | Stories and live side tasks |
| Two agents change the same file | Stories only | A side task with a worktree counts too |

The chat now gives a subagent the `brief_file` that `side start` prints, because this file holds
the rules. A Claude decision model with narrow rights cannot run the command, and it works with
no chat. This change is in the CLI too, so it needs CLI 1.5.0. The minimum CLI version of the
plugin stays 1.1.0. The rules are in [driver.md](skills/autopilot/references/driver.md), "The
Agents on the Bus" and "The Team Chat of a Side Task".

## What Is New in 2.29.0

Version 2.29.0 documents changes of the driver for work that runs in parallel. When two
stories change the same file, you can see it before the merge. And a flow leaves the files of another
open flow in the checkout.

```
story A changes app.py ─┐
                        ├─► the driver compares ─► one `overlap` message to each story ─► autopilot bus
story B changes app.py ─┘
```
**Note:** the driver compares the changed files of the live stories of one repository. It does
this at each stage change, and about one time in a minute while an agent works on a story.

| Topic | Before | Now |
|---|---|---|
| Two stories change the same file | The merge showed it | Each of the two stories gets a message on the bus. `autopilot bus --kind overlap` shows these messages |
| Two flows start in one checkout | The first flow that moved its files also took the new files of the other flow | It leaves each file that another open flow recorded, and the flow log names this file |

No story waits or stops because of an overlap. The skills do the same work as before. The two
changes are in the CLI, so they need CLI 1.5.0. The minimum CLI version of the plugin stays
1.1.0. The rules are in [driver.md](skills/autopilot/references/driver.md), "The Message Bus"
and "The Files of Another Flow".

Version 2.29.0 also documents the team chat of the agents. An agent that designs, plans, implements or
reviews now reads the message bus and posts in it. So it sees what the other stories do, and it
can ask about common work before the merge.

```
agent of a story ─► autopilot-bus say ──► the driver adds the author and checks the text ─► the log
agent of a story ◄─ autopilot-bus read ◄─ new messages of the repository, and direct ones ◄─┘
you, in a terminal ─► autopilot bus say ──────────────────────────────────────────────────► the log
```
**Note:** an agent never writes the log itself. The driver sets the author, so no agent can post
as another story or as you.

| Topic | Before | Now |
|---|---|---|
| What an agent sees | Only its own run | The live stories of the repository, the new messages and a search in the old ones |
| What an agent posts | Nothing | Short messages to its repository or to one story: 500 characters, 20 in an hour, 6 direct ones in an hour between two stories |
| `autopilot bus say` | It works everywhere | It works only when you type it in a terminal. The chat cannot post for you |
| A run whose output reader fails | The run could show `running` with no end | The driver stops the runner and starts it again. This uses one restart |

An agent never waits for a reply, and a message never changes a plan. When the chat does not work,
each run goes on without it. The agents of a plan review or a design review get no rules for the
chat.

The team chat is in the CLI too, so it needs CLI 1.5.0. Its rules are in [driver.md](skills/autopilot/references/driver.md), "The Agents on the Bus".

## What Is New in 2.28.0

Version 2.28.0 documents the message bus: one log for all flows of your computer. The driver
posts there what each story does. You read the log in a terminal and post in it.

```
story of a flow ─► the driver posts: start, each stage, end ─┐
you ─► autopilot bus say ────────────────────────────────────┴─► the log ─► autopilot bus
```
**Note:** the driver posts from its own records. It uses no model for that, and no agent has
to post. When a sandbox blocks the state folder in your home, each repository has its own log.

| Topic | Before | Now |
|---|---|---|
| What the stories of different flows do | `autopilot status` shows the open flows of one repository | `autopilot bus` shows the messages of all flows, and `autopilot bus who` shows each live story |
| Which story changed a file | A search in Git | `autopilot bus --search <file>` names the story, the branch, the request and the commit |

The skills do the same work as before. The command is in the CLI, so it needs CLI 1.5.0. The
minimum CLI version of the plugin stays 1.1.0. The rules are in
[driver.md](skills/autopilot/references/driver.md), "The Message Bus".

## What Is New in 2.27.1

Version 2.27.1 comes with a change of the driver. A failed notification of ralphex prints a
warning with the request URL, and this URL can be a webhook URL or hold the bot token. The
driver now writes `[hidden]` in place of the notification secrets when it reads the runner
output. It does not hide a very short value, or a plain word that a line shows without its
full URL.

```
runner output ─► secret filter ─► output.log, events, failure reasons, reports, diagnosis text
```
**Note:** all runner text goes through the filter first, so each later reader gets clean text.

The filter is in the CLI, so it needs CLI 1.5.0. The minimum CLI version of the plugin stays
1.1.0. An older CLI does not hide these secrets. A secret that an old log already holds stays
there, so change that secret. The rules are in "Secrets in Runner Output" of
`skills/autopilot/references/driver.md`.

## What Is New in 2.27.0

Version 2.27.0 makes the chat only a relay. In a flow, the chat runs an `AP` command, shows
its text as it is, and relays a question or an answer. The driver writes all text that you
read. So a chat with a low reasoning effort is sufficient for a flow.

```
before:  driver ─► short question + file path ─► chat reads, judges, explains, corrects ─► you
now:     driver ─► full explanation + context + question ─► chat shows it unchanged ─► you
                                                        done ─► you merge, and handle a later conflict
```
**Note:** the first line is the old behavior. The second line moves all text and all work to
the driver.

| Topic | Before | Now |
|---|---|---|
| The question before implementation | A short form of the explanation, with a link | The question holds the full explanation of the epic, the plan or the draft, for the revision that it asks about |
| The other questions | The question, the options and the recommendation | Also what happened, why now, the effect of each option and the effect of no reply |
| The review of a draft | The chat could judge it as trivial and answer it | The chat judges nothing. Each question of the queue comes to you |
| The update lines | 1 to 3 sentences of the chat below the block | Only the lines of the driver |
| Flows that ran in the same time | One mark for the flow of the line, so the other flows gave their reports again | One command shows all reports, and one command marks each shown flow |
| A failed or lost run of a flow | The chat could look for the cause, repair the code and ask with its own text | The driver goes on or asks you, and the chat relays the question. A change of the plan or the code is a change request. A commit by hand is your step |
| A conflict or a failed check after `done` | The chat corrected it before the report | You handle it. The driver and the chat change nothing after `done` |

A run or a plan with no flow keeps its rules: there, the chat still selects the
recommendations and explains the plan.

The new texts are in the CLI, so they need CLI 1.4.0. The minimum CLI version of the plugin
stays 1.1.0. With an older CLI, the chat shows the text of the question as it is, gives the
upgrade step and does no manual work. The rules are in
[orchestrator.md](skills/autopilot/references/orchestrator.md).

## What Is New in 2.26.0

Version 2.26.0 documents the explanation in the final report. For a flow with code
changes, the driver starts one model before the flow is `done`. This model writes what
changed and how it works, with ASCII diagrams.

```
work ends ─► report model ─► last look at the request ─► done ─► the report shows the text
                  └─ no model, an error or the time limit ─► done ─► the same report, no explanation
```
**Note:** the flow waits for the model, but no failure of the model holds the end. The
command that prints the report starts no model.

| Topic | Before | Now |
|---|---|---|
| What changed in the code | The changed files, the stories and the tasks | Also a summary, an explanation and diagrams. A fixed line says that a model wrote them and which commit they describe. The report lists each later commit |
| The end of a flow | It came directly after the last work | It can wait for the model, for at most `decision_wait` of `[limits]` (60 minutes by default) |
| Model use of the report | None | One start for each end of a flow with code changes, with no retry. The table "Decision models" shows it |

Not each flow gets an explanation. The row "A flow with code changes ends" in
[The End of a Flow](#the-end-of-a-flow) says when you get one.

The model start is in the CLI, so it needs CLI 1.4.0. The minimum CLI version of the
plugin stays 1.1.0. The rules are in [driver.md](skills/autopilot/references/driver.md),
"The Report Model".

## What Is New in 2.25.0

Version 2.25.0 adds updates of autopilot to the setup gate. The gate offered an update of
ralphex and agrouter only. Now it also offers an update of the CLI and of the plugin.

```
new work ─► find_cli.py plugin ─► AP doctor --updates ─► one timed question
                                                          ├─ upgrade ─► setup: CLI, then plugin
                                                          ├─ continue
                                                          └─ skip ────► no new offer of this release
```
**Note:** the finder tells `doctor` which plugin version and marketplace the chat loaded.

| Topic | Before | Now |
|---|---|---|
| A new CLI or plugin release | No offer | An offer, with the upgrade commands of your install |
| Skip a release | All offered releases | All of them, or one tool by name |
| A live session in another repository | Not read | The question recommends to continue |

The check is in the CLI, so it needs CLI 1.4.0. The minimum CLI version of the plugin stays
1.1.0. With an older CLI, the chat shows the upgrade step. A new session loads an updated
plugin.

## What Is New in 2.24.0

Version 2.24.0 documents the final report that one command prints. The chat no longer
writes the report: it runs the command and shows its text as it is.

```
flow ends ─┬─ a chat watches ─► `REPORT` line of flow next ─┐
           └─ no chat ────────► one wake line of the watchdog ┴─► AP report --text / --group ─► the text
```
**Note:** each end of a flow gives this line one time. The command uses no model and reads
saved records only.

| Topic | Before | Now |
|---|---|---|
| The final report | The chat read the records and wrote it | The CLI prints the complete text, with the stories, the tasks, the models and the open items |
| Flows that ran in the same time | One report for each flow, on request | The last one that ends gives the reports of all of them (`--group`) |
| A flow that ends with no chat | No line, so no report | The watchdog sends one wake line with the command |
| A new chat at an ended flow | It could write the report again | With no `REPORT` line, it gives no new report. You can still ask for it |
| The terminal watcher | Its own shorter text | The same text as the command |
| A saved report file | The chat saved `report.md` in the session folder | No file. Run the command again |
| Sessions and limits in the report of a terminal | Shown | Only in the JSON of `report` |

The command is in the CLI, so it needs CLI 1.4.0. The minimum CLI version of the plugin
stays 1.1.0. With an older CLI, the chat shows the upgrade step and writes no report.

## What Is New in 2.23.0

Version 2.23.0 documents the command `AP status`. The chat runs it for a status request
and shows its text as it is.

```
"status of all stories" ─► AP status --flow <flow> ─► first line, table, diagram, Note
```
**Note:** the command uses no model and reads saved records only.

| Topic | Before | Now |
|---|---|---|
| A status request | The chat read the records and made the layout | The CLI prints the layout |
| All open flows | One request for each flow | `AP status` prints each flow that is not `done` |

The command is in the CLI, so it needs CLI 1.4.0. The minimum CLI version of the plugin
stays 1.1.0. With an older CLI, the chat shows the upgrade step.

It also documents the last look at the final pull request of an epic. The driver
reads the request again directly before the flow is `done`.

```
the request can merge ─► a new commit on the base or the epic branch? ── yes ─► take it, new checks
                              │ no
                              ▼
                         read the conflict and the checks again ── a problem ─► correct it
                              │ clean                           ── no answer ─► wait
                              ▼
                         `ready to merge` ─► flow `done`
```
**Note:** each problem goes back to the driver. The driver makes the last look again before
the flow ends.

| Topic | Before | Now |
|---|---|---|
| A conflict or a failed check that comes late | The flow could be `done` with it | The driver corrects it first |
| The host gives no answer at the end | The driver used the last result | The driver waits and reads again |
| `retries = 0` in `[limits]` | The base did not come into the epic branch | The base comes in one time |
| You push a correction to the epic branch | A model could still start for the old commit | The driver takes your commit before the next fix attempt and reads its checks. If a question of the fix is open, push first, then answer `Try the decision again`. For a conflict, your commit must have the newest base |
| You merge a new final pull request before `Try again` | The driver read only the old one | The driver also reads the newer one |
| `design publish` by hand | It ended the flow with no look at the checks | It only publishes. The conductor ends the flow |
| A lost log of the flow | The open problems were not in the report | The log comes back from the copy in the Git folder |

The change is in the CLI, so it needs CLI 1.4.0. The minimum CLI version of the plugin
stays 1.1.0. An older CLI keeps its old behavior.

## What Is New in 2.22.0

Version 2.22.0 documents how the driver skips a limited Codex review. A late usage
limit of the reviewer no longer stops a run with a question.

```
Codex limit in the external review ─► reset after `usage_wait`, or `rule: skip-review`?
                                          │ yes                         │ no
                                          ▼                             ▼
                              the run goes on, no review      the run waits, then reviews
```
**Note:** only Codex limits count. A Claude limit never skips the review.

| Topic | Before | Now |
|---|---|---|
| A short limit with `rule: skip-review` | The run waited | The review ends at once |
| A reset after `usage_wait`, no rule | The run failed, and you got a question | The same run goes on with no external review |
| A Claude limit in the review phase, with the rule | A long one skipped the review | The review is never skipped |
| The report | It did not name these runs | It names each run with no external review |

The change is in the CLI, so it needs CLI 1.4.0. The minimum CLI version of the plugin
stays 1.1.0. An older CLI keeps its old behavior.

## What Is New in 2.21.0

Version 2.21.0 completes the documents of the pause, the resume, the one final pull
request and the clean-up of merged work. The final report shows what stays.

```
end of the flow ─► clean-up ─┬─ work stays ──────────► "Problems": the reason and your step
                             └─ only the final work ─► one line: what is left
```
**Note:** the line comes only for a `complete` flow with a final pull request that is
not merged.

| Topic | Before | Now |
|---|---|---|
| Pause and continue in the chat | A stopped flow did not start again | "pause" runs `flow pause`, and "continue" runs `flow resume` |
| Work that stays | Some of it was not in "Problems", such as a story that waits for a requeue | Each worktree and branch that stays is there. The expected final work is the one exception |
| What is left | No line | The terminal and the chat report name the final pull request and its worktree |
| An older CLI | Some texts gave a command that it refuses | Each command of 1.3.0 has a version check, and the chat shows the upgrade step |

The new commands and report lines are in the CLI, so they need CLI 1.3.0. The minimum
CLI version of the plugin stays 1.1.0.

## What Is New in 2.20.0

Version 2.20.0 documents the clean-up of merged work. The driver removes each worktree
and branch that the flow made, when its work is merged. You do nothing for it.

```
stories and side work merged ─► clean-up ─► final pull request ─► clean-up ─► `done`
                                                                               │ you merge
                                                                               ▼
                                         the watchdog finds the merge ─► the rest goes
```
**Note:** only the final pull request stays, with its branch and worktree. After you merge
it, these go too.

| Topic | Before | Now |
|---|---|---|
| Merged stories and side work | A blocked story clean-up waited for a second merge command. Side worktrees stayed until a command | The driver cleans them before the final pull request opens and at each end of the flow |
| The final branch and worktree | You ran `flow cleanup` for a simple flow. For an epic, you removed them by hand | The watchdog looks for the merge each hour for 14 days, then once a day. `flow cleanup` does it at once, also for an epic |
| Proof of the merge | The commit was in the base, or it was the head of the merged request | Also a cherry-pick counts. Each removal needs a proof for the exact commit, on this computer and on the remote |
| Work that stays | The flow log had the reason | The final report has a row for each branch, and "Owner actions" has your step |
| `side clean` | A branch that was merged into any branch went | It goes only when it is merged into the epic branch, the run branch, the base or its start branch. In another repository, only the start branch counts. The remote branch goes too |
| `--dir` and `--repo` of a side task | Refused the worktrees of active flows | Also refuse the worktrees of stopped and paused flows, and of `done` flows with a clean-up left |

The driver never removes work that is not merged, changes that are not committed, or a
branch that it did not make. A paused or stopped flow keeps all its files. A pull request
that you closed with no merge removes nothing.

Two new keys of `[limits]` set the times: `final_check_retry_delay` (1 hour) and
`final_check_wait` (14 days).

The change is in the CLI, so it needs CLI 1.3.0. The minimum CLI version of the plugin
stays 1.1.0. An older CLI refuses `flow cleanup` for an epic.

## What Is New in 2.19.0

Version 2.19.0 documents three corrections of the publish.

- A kill during the publish of an epic no longer leaves files that hold the end of the
  epic. The driver records each file before it writes it, then finishes the publish. A
  file that you changed still holds the publish.
- When you merge the final pull request early, the driver adds no base merge and opens
  no new request. A complete request ends the flow. For a request that does not have all
  of the epic, the driver asks you one question. When you merge a story request during a
  fix, the check ends at once. The driver does not merge a commit that the request does
  not have.
- `AP design merge` now stops when the story branch on the remote has commits that are
  not published. It also stops when it cannot read the remote.

The change is in the CLI, so it needs CLI 1.3.0. The minimum CLI version of the plugin
stays 1.1.0.

## What Is New in 2.18.0

Version 2.18.0 documents one final pull request for each flow. The driver records the
request and uses it again after a stop, a resume or a restart. A closed request blocks
a new one, also when you publish by hand: open it again on the host. A flow with a
pull request is `complete` only after the driver reads the request and proves its base,
its head and each story merge.

`flow rebuild --take-over` lets a new flow continue the integration branch of a paused
or stopped flow, with the same request. Do this only when you want a new flow. It needs
CLI 1.3.0. The final report of a simple flow with no pull request gives the branch and
the reason.

`flow rebuild` takes the base from `--base`, the old record or the requests on the host,
and no longer from the current branch. With an uncertain base or an unreadable host, it
writes nothing. A SIMPLE run on another branch publishes into the base branch of the flow.

The change is in the CLI, so it needs a CLI that has it. The minimum CLI version of
the plugin stays 1.1.0.

## What Is New in 2.17.0

Version 2.17.0 documents three changes for a lost or stopped flow.

- `flow rebuild` writes the conductor record and starts the conductor. You run no
  story by hand.
- After a lost conductor, a `no` to the design review now stops the flow.
- The report of a stopped flow asks for `flow resume`. It does not ask for an
  action that a stopped flow refuses.

The changes are in the CLI, so they need CLI 1.3.0. The minimum CLI version of
the plugin stays 1.1.0. An older CLI rebuilds a flow with no conductor.

## What Is New in 2.16.0

Version 2.16.0 adds a pause and a resume of a flow. `flow pause` holds a flow: each
runner finishes its current task, and the questions, change requests and side tasks
stay. `flow resume` continues a paused or stopped flow with the same epic, branches,
worktrees, plans and sessions. Only you can do this.

The question about a run that you stopped has a new option, `Keep the flow paused`.
It has no recommended answer and no time limit. `flow stop` now refuses a `done`
flow. A session that you stopped with `AP stop` stays stopped after `flow resume`.

The change is in the CLI, so it needs a CLI that has it. The minimum CLI version of
the plugin stays 1.1.0.

## What Is New in 2.15.0

Version 2.15.0 documents a new merge check for a stopped story. `AP design merge`
now takes a stopped story when its publish found the pushed commit ready. The change
is in the CLI, so it needs CLI 1.3.0. The minimum CLI version of the plugin stays
1.1.0. An older CLI refuses each stopped story.

```
publish ─► story record: published_ready = {sha, reasons}
                              │
design merge (stopped run) ───┼─ same commit, no reason ──► merge
                              ├─ reasons ──► resume, publish, then merge
                              └─ no record or other commit ──► publish again
```
**Note:** the merge check reads the record of the publish. It does not read the
draft state of the request.

The table is for a story that is `running` or `merging`. `AP design merge` refuses
a `blocked` story, unless a merge conflict blocked it.

| Story | Before | Now |
|---|---|---|
| Run `done` and published | Merges | Merges, with no change |
| Run `stopped`, the publish found no reason for a draft | Refused | Merges |
| Run `stopped`, the publish found reasons | Refused | Refused. The error gives the reasons and the steps |
| Run `stopped`, published by an older CLI | Refused | Refused. Publish the story again |

The CLI also corrects one fault. With `log.showSignature` in your Git config, the
driver read the signature lines of Git as data. It now tells Git to leave them out.

The rules are in [driver.md](skills/autopilot/references/driver.md), in the
`publish` and `design merge` rows.

## What Is New in 2.14.0

Version 2.14.0 documents the new final report. It shows each problem of a flow and
each action that you must do. The change is in the CLI, so it needs a CLI that has
it. The minimum CLI version of the plugin stays 1.1.0. With an older CLI, the report
says that the CLI gives no problem list.

```
result ─► owner actions ─► 1. decided without you ─► 2. problems ─► 3. goal and work ─► 4. open items
```
**Note:** this is the order of the final report. The terminal uses the same order for the first three parts. It then gives the waiting backlog items and the limits, not "Open items".

| Part of the report | Before | Now |
|---|---|---|
| Your actions | In "Open items" | "Owner actions", directly under the result line, one line for each action with its command or link |
| Problems | In "Open items" | A table: what happened, the tries, the skipped work, the state and your action |
| Final pull request | A link | The link, the draft state and its reason |
| Conflicts and CI retries | No list | Each story with a conflict, and each CI job with more than one try |
| Checks | Only the checks that did not pass | Each check with its state, also a passed one, and each required item that is still missing |

Two `[limits]` defaults of the CLI 1.2.0 change. They come from the times of a
real epic.

| Limit | Before | Default now | Key |
|---|---|---|---|
| Time of one decision model start | 40 min | 60 min | `decision_wait` |
| Delay before a new start of a CI job with no runner | 5 min | 30 min | `runner_retry_delay` |

**Note:** a common `retry_delay` in your config does not change the second value.
Set `runner_retry_delay` to change it.

The CLI also corrects two faults:

- The list of problems in the final pull request holds no local path. For files that
  are not committed in the epic worktree, it gives only their number. The report of
  the flow keeps each name.
- Your stop answer also stops a flow whose conductor the watchdog gave up. Before,
  such a flow could end `incomplete` with a draft request.

The rules are in [report.md](skills/autopilot/references/report.md) and in
[driver.md](skills/autopilot/references/driver.md), "The end pass".

## What Is New in 2.13.0

Version 2.13.0 documents that each flow ends. Before, a question of a simple flow,
of the design stage or of the final pull request waited for you with no end. The
change is in the CLI, so it needs a CLI that has it. The minimum CLI version of the
plugin stays 1.1.0.

```
no reply ─┬─ recommended option ─► the driver takes it one time and goes on
          └─ no option, or it was taken before ─► one problem ─► the flow ends

end of the flow ─┬─ no open problem ─► normal pull request ──────────► `complete`
                 └─ open problem ────► draft with a list of problems ─► `incomplete`
```
**Note:** the top part shows a question with no other story to go on. The bottom part
shows the end of an epic with a merged story. Only you stop a flow, and only you
merge the final pull request.

| Case | Before | Now |
|---|---|---|
| A question of a simple flow, of the design stage or of the final pull request gets no reply | The flow waited with no end | The timer (`recovery`, 15 minutes) takes the recommended option one time, such as `Try again`. When that fails too, the flow ends `incomplete` |
| A question with `recovery = never`, or with no chat | It waited with no end | It ends after `answer_wait` (24 hours) in `[limits]` |
| A story of an epic is blocked or failed | The final pull request was a draft with no list of problems | The draft starts with `Do not merge yet` and lists each open problem with your action |
| The final checks fail, and no fix attempt is left | You got a question with no timer | The final pull request becomes a draft with the list |
| A run of a simple flow fails, and you do not reply | Nothing was published | The driver follows your publish choice: a draft, a pushed branch or nothing |
| The watchdog gives up the conductor | The flow stayed open | The driver ends the flow `incomplete` (the end pass) |
| You queue the last blocked story again, and it merges | The draft was marked ready | The same, and the driver removes the list of problems |

A missing approval is no problem: the pull request stays a normal one. The driver does
not change a draft that you marked ready.

The rules are in [driver.md](skills/autopilot/references/driver.md), "The end of a part
with no reply", "The epic step", "The end pass" and "The Done State", and in
[response-times.md](skills/autopilot/references/response-times.md).

## What Is New in 2.12.0

Version 2.12.0 documents the end of each long wait of a run, a planning session
and a design session. The change is in the CLI, so it needs a CLI that has it. The
minimum CLI version of the plugin stays 1.1.0.

```
a usage limit, a lost login or a lost network ─► the run waits ─┬─ it is over ──► the same step goes on
                                                                └─ 24 hours ───► the run is `failed`, and
                                                                                 a problem names your action
```
**Note:** the time starts at the first loss. A restart of the driver does not start
it again.

| Case | Before | Now | Key in `[limits]` |
|---|---|---|---|
| A usage limit with a reset more than 6 hours away | The run failed, and the chat asked you | The run waits and goes on at the reset, with no chat and no question | `usage_wait` (24h) |
| A usage limit with a reset after the end of the wait | The same | The run fails at once. A problem names the reset time and the command | `usage_wait` |
| A usage limit with no known reset, also in a runner that waits in place | The run waited with no end | The wait ends, and the run is `failed` | `usage_wait` |
| A login that stopped working | The run waited with no end | The wait ends | `login_wait` (24h) |
| A lost network of a run | The wait ended after 24 hours | The same, and you can set the time | `network_wait` (24h) |
| A lost network of a publish or a merge | The conductor tried again with no end | The wait ends with a problem and a question | `network_wait` |
| An agent process that does not exit after its session | The run waited with no end | The driver ends this process, and the run goes on | `agent_exit_wait` (10m) |
| An agent process with no sign of work, also in a long command | The same | The driver ends the process and its commands, and the run goes on | `agent_wait` (4h) |

The start at a known reset and the end of an agent process use one restart of the
session each. When a good command of your project can run for more than 4 hours
with no output, set a larger `agent_wait`.

With `rule: skip-review`, the external review is now skipped only for a reset after
the end of `usage_wait`. For a nearer reset, the run waits and then does the review.

The rules are in [driver.md](skills/autopilot/references/driver.md), "The Retry
Limits", "The Expired Login", "The Lost Network" and "The Hung Agent", and in
[limits.md](skills/autopilot/references/limits.md).


## What Is New in 2.11.0

Version 2.11.0 documents how a flow goes on after its conductor ended. Before,
a story that you queued again then stayed `queued`, and nothing ran it. Now the
driver opens the flow again and starts a conductor. The change is in the CLI,
so it needs a CLI that has it. The minimum CLI version of the plugin stays
1.1.0.

| Situation | What the driver does |
|---|---|
| You queue a story again (`AP design step <id> --flow <flow> --state queued`) | It opens the flow and starts a conductor. The story keeps its branch, commits and sessions. |
| A kill stops this | `flow recover` gives one `continue` item: `AP flow conduct --flow <flow>`. The watchdog can also finish it. |
| You resume or start a run in an ended flow | It opens the flow again. A simple flow gets its conductor back. |
| The flow is paused or stopped, or its final pull request is merged or cannot be read | It refuses and writes nothing. When it cannot read the request, check the network and the `gh` or `glab` login, then run the command again. |
| A try waits for its delay, or a story cannot go on | It records the time of the next try, or the exact blocker with the next command. |

A decision model also changes. The driver takes a commit as its fix only when
the model made it. A commit that you make is taken only when you answer the
question of that decision.

The rules are in [driver.md](skills/autopilot/references/driver.md), "How an
ended flow opens again".

**Note:** each row is one situation. A requeue also gives the story new tries.
The limit `story_decision_starts` stays, because it is a budget.

## What Is New in 2.10.0

Version 2.10.0 documents two changes of the final steps. A publish that fails
with a temporary server error gets new tries. Changes that are not committed in
the epic worktree no longer stop the epic at once. The change is in the CLI, so
it needs a CLI that has it. The minimum CLI version of the plugin stays 1.1.0.

```
publish ─► temporary server error ─► wait ─► read the request ─► publish again
epic    ─► dirty worktree ─► wait ─┬─ clean ───────► merge the base, then publish
                                   └─ still dirty ─► draft request from the pushed commits
```
**Note:** the driver keeps your files. A new try repeats the publish only.

| Case | Before | Now |
|---|---|---|
| A push or pull request fails with a server error | You got a question at once. With no reply, the story was blocked | The driver tries again 2 times, 5 minutes apart (`publish_retries`, `publish_retry_delay`) |
| A request that a person closed | A new publish could open a second one | The driver opens no new one. A story is `blocked`; a SIMPLE flow and the epic ask you |
| A request that was merged without the last commit | A new publish could open a second one | The driver opens no new one, and it asks you |
| Uncommitted changes in the epic worktree | You got a question at once | The driver looks again 2 times (`worktree_retries`, `worktree_retry_delay`) |
| The worktree stays dirty | The epic had no final pull request | The driver opens a draft request from the pushed commits, then it asks you |

The commands `publish` and `design publish` by hand can open a new request after
a closed or merged one. Since 2.18.0, this is true only for a story or a run with no
flow: a closed final request blocks a new one. The rules are in
[driver.md](skills/autopilot/references/driver.md), "The End Stages".

## What Is New in 2.9.0

Version 2.9.0 documents what happens when the driver cannot read a decision
record: the file with the state of one decision model. Before, one such file
ended the conductor of the flow. Now the conductor and the other stories go on.
The change is in the CLI, so it needs a CLI that has it. The minimum CLI version
of the plugin stays 1.1.0.

| Step | What the driver does |
|---|---|
| 1. Read again | It reads the record 2 more times, with 5 minutes between two reads. The keys are `record_retries` and `record_retry_delay` in `[limits]`. |
| 2. Take the copy | It takes the record from the state mirror, the copy of the flow state in the Git folder. |
| 3. Start one new decision | With no copy, it reads the real state. When the work is still open, one new decision model starts. This happens one time for each record. |
| 4. End | With no result, it blocks that one story of the epic and names the command that queues the story again. A simple flow, the design stage and the final pull request of an epic have no story to block: there you get a question with no timer. In a simple flow, a change request is refused with no question. |

The decision model of a plan review also gets more now. Its job file has the
section "Review Findings" with each finding and its full text. When the findings
are not available, or have more than 100,000 characters, no model starts for
them.

The rules are in [driver.md](skills/autopilot/references/driver.md), "A Lost
Decision Record".

**Note:** the table shows the order of the steps. The driver goes to the next
step only when the step before it gives no record. It never guesses an answer.

## What Is New in 2.8.0

Version 2.8.0 documents how a story of an epic goes on after a merge conflict, a
time limit or your answer to a question. The change is in the CLI, so it needs a
CLI that has it. The minimum CLI version of the plugin stays 1.1.0.

```
you queue a story again ─┬─ its run is done ──► publish ─► checks ─► merge
                         └─ each other case ──► a new plan ─► a new run
```
**Note:** a story with a finished run keeps its plan and its run. The driver does
only the work that is left. A change request that the run does not have needs a
new plan.

| Case | Before | Now |
|---|---|---|
| You queue a story with a finished run again | It got a new plan and a new run | It goes on at the publish, the checks or the merge |
| No reply to the question about a merge conflict | The driver forgot the conflict, and a later fix could not merge | The story is `blocked`, and its conflict is saved. A later fix can merge, and the epic does not wait for the story |
| A stopped decision model leaves a merge open | The driver aborted the merge and lost its staged files, or a new plan started on top of it | The driver keeps the merge, or saves its files and gives them to the next fix attempt |
| A decision model reaches its time limit after its commit | A new model started | The driver publishes, tests and merges that commit |
| You accept a retry after the last fix attempt | The driver did not use your answer: it asked the limit question | The driver starts one more attempt, each time |
| No reply, and the recommended answer is a retry | The same | One more attempt, one time for each event of a story |

`fix_retry_delay` in `[limits]` has an effect now: it is the time before the next
fix attempt (0 by default). A fix cycle that has no attempt left writes a problem
record.

The rules are in [driver.md](skills/autopilot/references/driver.md), "The Story
Stages" and "The End Stages".

## What Is New in 2.7.0

Version 2.7.0 documents the new CI wait of an epic. The driver merges a story
only with a proof that the checks of its exact commit permit the merge. Each
wait has an end. The change is in the CLI, so it needs a CLI that has it. The
minimum CLI version of the plugin stays 1.1.0.

```
publish ─► the driver reads each check ─┬─ the checks permit the merge ─► merge
                                        ├─ a check failed ──────────────► a fix, then the checks again
                                        └─ no proof ────────────────────► this story is `blocked`, the others go on
```
**Note:** the driver reads the checks of a story, of a fix and of the final pull
request in the same way.

| Case | Before | Now |
|---|---|---|
| A check that never ends | The story waited with no end | The wait ends after `ci_wait` (4 hours) |
| A CI job that gets no runner, or is cancelled | The story waited, or a fix attempt started | The driver starts the job again, 2 times by default (`runner_retries`). It uses no fix attempt |
| `gh` or `glab` is missing, or nobody can read the checks | The story merged with no CI wait, or you got a question | Nothing merges. The story is `blocked`, and a problem names your action |
| A skipped check | It counted as passed | A required one needs the acceptance of the host. The report shows each skipped check |
| A failed check with no fix attempt left | You got a question | The story is `blocked` with a problem and no question |
| The fix of a merge conflict | The decision model merged the story | The driver waits for the checks of the new commit, then it merges |

To start a job with no runner again, the driver first cancels it. It does this
when the job waits for a runner for 30 minutes (`runner_wait`). GitHub cancels a
whole run only, so the driver cancels a run only when each open job of it waits
that long. It never cancels a job that runs. The login of `gh` or `glab` must
have the right to cancel and to start CI jobs (a fine-grained GitHub token:
Actions, read and write). With no such right, the check gets no new start. To
switch the new starts off, set `runner_retries = 0`.

Before the final pull request, the driver reads the checks of each blocked story
one more time. When they permit the merge now, it merges the story.

The rules are in [driver.md](skills/autopilot/references/driver.md), "The CI
Wait" and "The End Stages". The limits are in the `[limits]` section of the
autopilot config.

## What Is New in 2.6.0

Version 2.6.0 documents one retry rule. Its limits are in the `[limits]`
section of the autopilot config (`~/.config/autopilot/config`, then
`<repo>/.autopilot/config`). The rule is in the CLI, so it needs a CLI that has
it. An older CLI ignores the section. The minimum CLI version of the plugin stays
1.1.0.

| Limit | Before | Default now | Key |
|---|---|---|---|
| Time of one decision model start | 20 min | 40 min | `decision_wait` |
| Delay before a new start of a decision model | none | 5 min | `decision_retry_delay` |
| Decision starts of one story | 30 | 40 | `story_decision_starts` |
| Attempts of one fix cycle | 2 | 3 | `fix_retries` (2) |
| Failed CI lookups in a row | 10 | 31 | `host_retries` (30) |
| Watchdog starts of a conductor with no progress | 3 | 5 | `conductor_retries` |

`AP doctor` warns for a bad or unknown key. `AP report` shows each value and its
source. A decision that gets no result writes a problem record. The key list is
in [driver.md](skills/autopilot/references/driver.md), "The Retry Limits".

**Note:** the old values are those of the CLI 1.1.0. A value in your config
wins over the default.

## What Is New in 2.5.0

Version 2.5.0 makes the number of active stories of an epic a setting.

| Change | What it does | Details |
|---|---|---|
| Limit of active stories | `[epic] max_active_stories` of the autopilot config sets how many stories of an epic plan, run or merge at the same time. The default is 3. The repository file wins over the user file. A change applies at the next pass of the conductor and stops no active story. | [driver.md](skills/autopilot/references/driver.md) |
| Setup | Setup and reconfigure offer the setting when `AP config-summary` shows `max_active_stories`. | [Setup](#setup) |

**Note:** the CLI 1.1.0 ignores the key and keeps 3. A later CLI reads it.
The minimum CLI version does not change. More stories at the same time use
the limit of the account faster.

A later CLI also changes one default. With fixed models, the Claude decision
model is `opus:medium`, not `sonnet:medium`. A repository that has a value
keeps it, unless you run setup with `--replace`.

## What Is New in 2.4.0

Version 2.4.0 removes the old chat-worker path from the CLI. The conductor
runs each step, so no chat command needs a worker label.

| Change | What it does | Details |
|---|---|---|
| No worker flag | No chat command takes a worker flag now. `next`, `wait`, `question wait`, `design` and `publish` run for the chat of the flow. | [The Conductor and Its Chat](#the-conductor-and-its-chat) |
| No `watch` type in `route-agent` | The command `route-agent` accepts the types `plan`, `run`, `review` and `side`. A decision model never gets `side`. | [driver.md](skills/autopilot/references/driver.md) |
| Old claims end | A claim has no step. A claim of an old chat worker ends at the first conductor claim. | [The Conductor and Its Chat](#the-conductor-and-its-chat) |
| Side work | `side start`, `side show`, `side done`, `side list` and `side clean` run a task of the user in a background subagent. The task has no work place, a side worktree (`--worktree`) or a folder (`--dir`). | [orchestrator.md](skills/autopilot/references/orchestrator.md) |
| The rule of the chat | The chat answers a small task itself, sends a change of a plan to `change add` and sends any other task to a background subagent. The watch of the flow never stops. | [orchestrator.md](skills/autopilot/references/orchestrator.md) |
| `SIDE` lines | `flow next` prints `SIDE s1 started` and `SIDE s1 ended` as action lines outside the update block. | [driver.md](skills/autopilot/references/driver.md) |
| Side items in recovery | `flow recover` lists a side task that is running or ended. | [driver.md](skills/autopilot/references/driver.md) |
| The `side` field of the report | The final report names each side task by id and state, with fixed text only. | [driver.md](skills/autopilot/references/driver.md) |
| Clean-up of side worktrees | `side clean` removes a side worktree only after the checks for open work and unique commits. `side done` keeps it. | [driver.md](skills/autopilot/references/driver.md) |

**Note:** the minimum CLI version is now 1.1.0 (`cli-versions.json` is
changed), because the side commands are new in the CLI 1.1.0. An active flow
continues after the upgrade.

## What Is New in 2.3.0

Version 2.3.0 is the first plugin release with a separate CLI. The CLI
has its own version line: it is 1.0.0 now. The plugin and the CLI come
from the same repository, and each has its own release.

| Change | What it does | Details |
|---|---|---|
| The CLI is a separate part | The driver is now the installed `autopilot` command (CLI 1.0.0). The plugin holds no copy of it. A skill finds the command through `find_cli.py` and accepts the CLI versions in `plugin/scripts/cli-versions.json` (`>=1.0.0,<2.0.0` in 2.3.0). Install the CLI first. | [Install](#install) |
| The decision budget is for each story | The driver counts the decision starts for each story (at most 30 for each story), and the design and the flow form one more group. A story with no start left sends no trivial prompt to you: the driver takes the safe answer. A timer that ends blocks that one story. It never stops the whole flow. | [The Conductor and Its Chat](#the-conductor-and-its-chat) |
| A story merges after the checks of its commit | The conductor merges a story only after the checks of the commit that it merges have passed, or the repository has no checks. A conflict that a push repaired goes back to the checks first. | [The Conductor and Its Chat](#the-conductor-and-its-chat) |
| An epic is ready to merge before its flow ends | The conductor merges the base into `epic/<slug>`, corrects a conflict and failed checks, and pushes. The flow is `done` only when the final pull request can merge. The final report comes only then. | [The End of a Flow](#the-end-of-a-flow) |
| Two model choices | Agrouter is the recommended choice of a new setup. Fixed models are the choice for a user who does not want Agrouter (no router, no key). | [Setup](#setup) |

**Note:** the five changes are in the table above. The first one changes
how you install the plugin. The other four change what a flow does. A flow
that is active continues after the upgrade, but a step that the upgrade
stopped needs a recovery. See
[Upgrade From the 2.2.1 Plugin](https://github.com/svtlv/autopilot/blob/master/docs/upgrade-from-2.2.1.md).

## What Is New in 2.2.1

| Change | What it does | Details |
|---|---|---|
| Setup finds a misplaced classifier setting | A classifier `url`, an `api_key` or an unknown `classifier_provider` in the repository `.agrouter/config` is now a required item (`router_place:<key>`) of `AP setup-check`, `AP doctor` and the gate for new work. The item names the correct file and the fix. Before, setup showed "ready", and each decision model started with the host default and a `⚠` line (`config`). | [The Gate for New Work](#the-gate-for-new-work) |

**Note:** the repository names only the provider. The address and the key
come from your own `~/.config/agrouter/config`. A repository with a `url`
in its file must comment that line out before its next new flow. An active
flow continues.

## What Is New in 2.2.0

Version 2.2.0 moves the work of a flow from subagents to the driver. The
chat starts a flow, watches it and talks to you. A background process of
the driver does each step. `AP` is the driver; see
[Driver Commands](#driver-commands).

| Change | What it does | Details |
|---|---|---|
| Driver runs the steps | The conductor (`AP flow conduct`) runs each step of an epic: the design, each plan, each run, the publish, the CI wait, the merge and the final pull request. It runs a SIMPLE flow up to the publish, and the flow ends there. If the publish makes a pull request, you merge it. | [The Conductor and Its Chat](#the-conductor-and-its-chat), [Driver Commands](#driver-commands) |
| Decision model | At an event that needs a decision, the driver starts a short model session (`claude -p` or `codex exec`). `AP decide start`, `AP decide wait` and `AP decide show` are debug commands. | [Driver Commands](#driver-commands) |
| Change requests | You can add a change request to a flow while its epic is designed or its stories plan or run. A SIMPLE flow takes changes while it plans and runs. `AP change add` records it. `AP change list` and `AP change show` show it. The conductor applies it to the draft, the plan or the run that it targets. The driver refuses a change when the run of the story is finished (`run-finished`, also during the publish, the CI wait and the merge) or when the story is merged (`story-merged`). A change for a failed or blocked story waits until you queue that story again (`AP design step <id> --flow <flow> --state queued`). The story then gets a new plan and a new run with the change. If the conductor ends first, the change stays open. | [Driver Commands](#driver-commands) |
| Ralphex design step | The plan runner writes the epic (`ralphex --design`) and reviews it (`--design-review`). `AP design create` and `AP design review` start these sessions. | [Skills](#skills), [Driver Commands](#driver-commands) |
| Epic gate | An epic needs `ralphex.windows` v1.7.0-windows.7 or newer. With an older runner, `AP setup-check` shows the item `epic_runner` and the flow refuses an epic. SIMPLE flows are not affected. | [The Gate for New Work](#the-gate-for-new-work), [Requirements](#requirements) |
| Design model | The new key `design_model` of `.ralphex/config` pins the model of the design sessions. Setup offers it. | [Setup](#setup) |
| Routing of a decision model | When the repository has a router, agrouter routes each start of a decision model. A retry of the same job, brief and executor reuses an earlier route that agrouter gave. If the executor changed (for example from Claude to Codex), agrouter routes the retry again. A failed route is not reused: the retry asks agrouter again. Without a router, the model starts with the `[decision]` model of the autopilot config for its host (source `config`), else the host default. When the route fails, the model starts with the host default. The chat gets one `⚠` line with a fixed reason. The report model uses the same choice (route type `review`), and its failed route sends no `⚠` line. | [How It Works](#how-it-works) |
| No story worker agent | The agent `autopilot:story-worker` is removed. No flow starts a subagent, and the line `WORKER NEEDED` is gone. A lost session or a dead conductor is a case for `flow recover` and the watchdog. | [The Conductor and Its Chat](#the-conductor-and-its-chat), [The Watchdog](#the-watchdog) |
| Four fixes | A wrapped line of agent text no longer gives a false `⚠ failed` update. The reason of an agrouter warning stays in the update line. `AP extend` on a held prompt moves the timer of its queue question, and `AP next` does not call a held prompt `still needs input`. A missing `--text-file` gives an error line, not a traceback. | [How Questions Are Shown](#how-questions-are-shown) |

**Note:** each row names one change and the part of this file that
explains it. The 2.1.0 changes stay valid; they are in the next part.

Invocation names for both hosts:

| Host | Skills |
|---|---|
| Claude Code | `/autopilot:autopilot`, `/autopilot:autopilot-design`, `/autopilot:autopilot-setup` |
| Codex | `$autopilot`, `$autopilot-design`, `$autopilot-setup` |

The commands to install and to update are in [Install](#install). The
other skills are in [Skills](#skills).

### Upgrade Notes

These notes are for the update from 2.1.0 to 2.2.0. For the update from 2.2.1
to the CLI, active flows continue: see
[Upgrade From the 2.2.1 Plugin](https://github.com/svtlv/autopilot/blob/master/docs/upgrade-from-2.2.1.md).

1. The chat contract changed. The chat starts a flow, watches
   `AP flow next`, shows the queue questions and takes the change
   requests. It starts no subagent.
2. End each active flow before the upgrade. A flow that 2.1.0 started has
   no `conductor.json`, so no conductor continues it and no chat restarts it.
   The backlog item `20261212-autopilot-adopt-a-flow-from-2-1-0.md` asks
   for a path that adopts such a flow.
3. An epic needs `ralphex.windows` v1.7.0-windows.7 or newer. Run
   `/autopilot:autopilot-setup` (Codex: `$autopilot-setup`) to upgrade the
   runner. Setup also offers the new key `design_model`.

## What Is New in 2.1.0

Version 2.1.0 makes a long run safe against a usage limit, a kill, a
sleep and a change of account. It adds no config key. The config stays
`[timeouts]` only. `AP` is the driver; see [Driver Commands](#driver-commands).

| Change | What it does | Details |
|---|---|---|
| Limit recovery | At a usage limit of Claude Code or Codex, the chat sleeps until the reset. Then `AP flow wake` wakes it. Every autopilot process resumes at its exact step. | [After a Kill](#after-a-kill), [The Session Resume](#the-session-resume) |
| State mirror | The driver keeps a copy of its state in the Git folder. `AP flow rebuild` brings a lost flow back from it. | [Lost State](#lost-state) |
| Recovery plan | `AP flow recover` names the one action that continues a flow after a kill. It changes nothing, with three exceptions ([After a Kill](#after-a-kill)). `AP resume` starts a lost session again. | [After a Kill](#after-a-kill) |
| Watchdog | A user job restarts a lost supervisor. `AP watchdog status` shows it and `AP watchdog stop` ends it. | [The Watchdog](#the-watchdog) |
| Account check and switch | `AP account` shows the account of the environment. `AP quota-probe` asks if it is free. A flow follows a change of account at any stage. | [After an Account Change](#after-an-account-change) |
| Ralphex session resume | A restarted runner continues its own session, also through the generated Codex wrapper. | [The Session Resume](#the-session-resume) |
| Visible questions | Each timed question is plain text, with a push notice. `AP question shown` prints it. No dialog blocks the chat. | [How Questions Are Shown](#how-questions-are-shown) |
| Clear setup | `AP setup-check` checks the setup by use. `AP notifications` sets up the ralphex notices. `AP config-changes` asks about each changed setting one time. | [Setup](#setup), [The Gate for New Work](#the-gate-for-new-work) |
| Network wait | After a sleep, a run, a CI wait and the chat wait for the network and go on by themselves. | [Sleep and Network Loss](#sleep-and-network-loss) |
| Safety deadline | A runner prompt that no worker puts into the queue gets a deadline of 3 times the `runtime` time. | [The Conductor and Its Chat](#the-conductor-and-its-chat) |

**Note:** each row names one change and the part of this file that
explains it. All commands are in [Driver Commands](#driver-commands).
To update from version 2.0.0, see [Install](#install).

## The Conductor and Its Chat

```
 you ◄──► chat ◄── AP flow next ◄── driver state: <state>/flows/<flow>/
            │ starts the flow · shows questions · AP change add         ▲
            ▼                                                           │ question add · conductor.json · flow.json
      conductor (AP flow conduct) ── ralphex sessions · decision models · publish · merge
            ▲
            └── the watchdog starts a dead conductor again
```
**Note:** the chat only shows text and relays questions. The conductor
runs each step and keeps it in `conductor.json`. The driver keeps the flow
state, the question queue and the story states on disk, so a killed conductor
or a lost chat loses no work.

| Situation | Behavior |
|---|---|
| A new task | The flow starts in triage. The first question is "One story or an epic?" with a recommendation: an epic when the task has two or more parts that can ship alone, needs an architecture decision first, or is too large for one plan of about ten tasks. 15 minutes without a reply takes the recommendation. |
| Several parts ask at once | Every question for you goes into the flow's question queue. You see one question at a time, oldest first. Only the question on screen has a timer, and it starts when the chat shows it. Each open question also ends after `answer_wait` (24 hours by default), also one that nobody saw. Two exceptions: the question about a run that you stopped waits for you, and no question ends in a paused or stopped flow. A runner prompt that no queue question holds gets a safety deadline of 3 times the `runtime` time (30 minutes by default). Then the driver takes the recommendation or a safe fallback, and the report lists it. Free text without a recommendation stays open. `runtime = never` turns this off. |
| SIMPLE path | The conductor plans with ralphex, explains the plan, asks whether to implement (60 min), runs the plan and publishes it: a pull request, a push only or nothing, as you choose. With `decide = 0` it skips the explanation and the question. |
| COMPLEX path | The design session asks its clarifying questions, saves the epic draft for review (60 min), writes the approved epic after you accept it, and the conductor asks the design-review question. Both questions hold the full explanation, with a link to the file. Your yes records that exact revision of the file; a later change needs a new yes. Then the stories run without an implement question: the approved epic is the consent. |
| Stories in parallel | A story starts only after all the stories it depends on are merged. At a time, at most 3 by default (`[epic] max_active_stories`) are active. Each story has its own worktree, branch and pull request into the integration branch `epic/<slug>`. |
| A story is finished | The driver merges it into `epic/<slug>` at once and pushes, so dependent stories do not wait for a person. Then it removes the story worktree and branches. The final pull request from `epic/<slug>` into the base branch is the review gate. Before the flow ends, the conductor merges the base into `epic/<slug>`, corrects a conflict and failed checks with its decision models, and pushes. When the flow ends, the request is ready to merge, or it is a draft that lists the open problems. You merge it, and you handle a conflict that comes later. |
| A decision is needed | The events are a failed run, a question of the plan runner, failed checks, a merge conflict and a change request. For each one, the driver starts a decision model (two exceptions: a change request for a story that has not started goes into the planning input, and a change request for an open design or plan draft that the user was not asked about goes to that session as the answer `revise`; neither starts a decision model): a short `claude -p` or `codex exec` session. agrouter routes each start when the repository has a router (a retry may reuse an earlier route). It is not a subagent. A question that it cannot settle comes to you through the queue. |
| A merge conflict | The story and every story that needs it become `blocked`. A decision model (`merge-conflict`) merges `epic/<slug>` into the story branch, resolves the conflict and publishes the new commit. The conductor waits for the checks of this commit and then merges the story. When the model cannot, you get a question with the options `Stop the flow` and `Try again`. With no reply, the story stays `blocked`, and its conflict is saved. The stories that do not need it go on. When you queue the story again, it goes on with its finished run. |
| The conductor waits | The conductor waits for its sessions, its questions and the CI checks of a pull request with no model call. A story is merged only when the checks of its commit permit it. A pull request whose host requires no check and shows none after `no_checks_wait` (5 minutes by default) is merged too. A missing `gh` or `glab`, or a pull request that the driver cannot read, merges nothing. The wait ends after `ci_wait` (4 hours). |
| The checks give no result that permits the merge | A required check got no runner, did not end or was skipped, or the driver could not read the checks. The driver blocks this story only and asks no question. The problem in the flow log names your action. The other stories go on. Before the final pull request, the driver reads the checks one more time and merges the story when they permit it. |
| The conductor is lost | The watchdog starts it again, and it continues at the step of `conductor.json`. If the watchdog is off or late, `AP flow recover` gives one `continue` item, `AP flow conduct --flow <flow>`: run it in the background. A live runner session continues, a lost one resumes, and a finished stage is not repeated. A run that you stopped with `AP stop` stays stopped: the conductor asks you, with no time limit. The options are `Stop the flow`, `I resumed the run` (after `AP resume`) and `Keep the flow paused`. After `conductor_retries` starts (5 by default) with no progress, the watchdog gives up and the chat tells you. The driver then ends the flow `incomplete`: it stops the sessions, keeps each branch and opens the final pull request when a story is merged. To continue before this end, read `conductor.log`, fix the cause and run `AP flow conduct --flow <flow>`. |
| The record of a decision is lost | The driver reads it again, then takes the copy of the state mirror, then starts one new decision model. The other stories go on. With no result, that one story becomes `blocked`, and its reason names the command that queues it again. A simple flow, the design stage and the final pull request of an epic have no story to block: there you get a question that recommends a new try. With no reply, the driver takes it one time, and then the flow ends `incomplete`. In a simple flow, a change request is refused with no question. When the driver has no access to the folder of the decision, the flow log names the folder: restore the access, and the flow goes on. |
| A session is lost | `flow next` reports it. The chat runs `AP flow recover`, which gives one action for each part that the chat must run, such as `AP resume <session>` for a lost decision model. A part that its conductor runs gets no item, with two exceptions: a lost conductor gives one `continue` item, and a lost session that waits for a step of yours gives a `blocked` item and a question. A side task with a result that no chat told the user gives a `side` item, and a stale `running` side task gives a `blocked` item. |
| The chat is lost | A new chat finds the flow with `AP flow list --active` and continues with `AP flow next`. The open question comes back with its old deadline. |
| The host has no background command | The chat runs `AP flow next --timeout 60` in short chunks in the foreground and never blocks on a question. The conductor does the work as in every host. |
| "Stop" | `AP flow stop` cancels the open questions, stops every runner of the flow and refuses new launches. "Stop after the current task" lets each runner reach its task boundary first: the commit of the task. A `done` flow refuses a stop. |
| "Pause" | `flow pause` starts no new runner, story or side task. Each runner finishes its current task, or stops at once when it waits. The questions, change requests and side tasks stay, and no time of a question runs. |
| "Continue" | `flow resume` continues a paused or stopped flow with the same epic, branches, worktrees, plans and sessions. It makes a removed worktree again and gives each open question a new time. It names each refused change request and stopped side task, and starts none of them again. |

```
 base ──► epic/<slug> ──┬── feature/<slug>-2-<story> ── PR into epic/<slug> ──┐ driver merges
                        ├── feature/<slug>-3-<story> ── PR into epic/<slug> ──┤ (local, no wait
                        ├── feature/<slug>-4-<story> ── PR into epic/<slug> ──┤  for a person)
                        │                                                     ▼
                        └─ after 2, 3, 4 merged ─► feature/<slug>-5-<story> ── PR ─► merge
 epic/<slug> ── one final PR ──► base
```
**Note:** each story branch starts from the current `epic/<slug>`, so a
dependent story starts from the merged work of the stories it needs. Only
the final pull request waits for your review.

### The Terminal Path

You can start and watch a flow in a terminal, with no chat:

```bash
autopilot flow start --watch --task "Add a dark mode"   # a new flow; --plan <file> skips the triage
autopilot flow watch --flow <flow>                      # a flow that exists, also one of a chat
autopilot status                                        # the stories of each flow that is not done (CLI 1.4.0)
autopilot report --flow <flow> --text                   # the final report (CLI 1.4.0)
```

The terminal asks the same questions, shows the progress and prints the final
report with the pull request. It uses no model for that. `Ctrl+C` ends the watch
only: the flow goes on, and `flow watch` shows it again. A flow has one watcher,
and the newer one wins. So `flow watch` takes the flow from a chat, and
`AP flow next` in a chat takes it back.

| Topic | In the terminal |
|---|---|
| Setup | Do the [Setup](#setup) of the repository first, with `autopilot setup` or in a chat. `flow start --watch` starts nothing while a required item is open, and it names each fix |
| One story or an epic | The terminal always recommends one story, because no model judges the task. For an epic, reply `2` or add `--kind complex`. After `Ctrl+C` before this answer, the flow waits for its kind |
| A typed line | It is only an answer. To change the work or to stop the flow, run `autopilot change add` or `autopilot flow stop` in a second terminal |
| An epic with a failed story | The flow ends `incomplete`. The terminal prints the report, names each story that is not done and gives the command that queues it again. The exit code is 1, as for each `incomplete` flow |
| Another account | Autopilot does not see an account change of a flow with no chat. Open the flow in a chat to move its runs |

See "The Terminal Flow" in [driver.md](skills/autopilot/references/driver.md).

## Clean Checkout and Clean-up

```
 your checkout ──design start──► epic/<slug> worktree ──► story worktrees ──merge──► removed
  (clean again)                    (flow files)
                                        │
                                        └── you merge the final pull request ──────► removed
```
**Note:** the files of the flow leave your checkout and go to the epic
branch. A story worktree lives only until its merge, and the epic worktree until
the merge of the final pull request.

| Situation | Behavior |
|---|---|
| An epic starts | The first `design start` moves every file that the flow changed into the epic worktree, in one commit. Your checkout gets those files back as committed, so a later `git pull` of the final merge is clean. |
| Files that do not move | A file that had changes before the flow is copied and kept. The repository configs stay. So does a file whose committed version differs between your checkout and `epic/<slug>`, and a file that another open flow recorded (CLI 1.5.0 or newer). The output lists the `moved`, `removed`, `kept` and `stayed` files. |
| A story branch of the same name exists | `design worktree` reuses only a branch of this flow. It refuses a branch of another epic and names it: rename or delete that branch. |
| A story is merged | `design merge` removes the story worktree, the remote branch and the local branch. It removes nothing that can hold work: changes, untracked files, a live session or an unmerged commit. It logs the reason. The driver tries again before the final pull request opens and at the end of the flow. |
| A flow ends | The driver removes the worktrees and branches of the merged stories, of the `done` side tasks and of the older runs (CLI 1.3.0 or newer). An `incomplete` flow keeps each story that is not merged, for a new try. |
| You merge the final pull request | The watchdog finds the merge and removes the last branch and worktree, also after a squash or rebase merge (CLI 1.3.0 or newer). To do it at once, tell the chat: it runs `AP flow cleanup --flow <flow>`. An older CLI does this only for a SIMPLE flow, and only with the command. For a run with no flow, use `git worktree remove <path>`. |
| You close the final pull request with no merge | The driver removes nothing. |
| A SIMPLE flow with "push only" or "keep it local" | The branch and the worktree are the result of the flow. They stay. |
| A branch or worktree stays | The final report gives the reason and your step. The driver keeps work that is not merged, files that are not committed, a folder that a session or another flow uses, and all that it did not make itself. |
| Tests of a plan | Each run adds a safety rules section to the plan. The runner gets a throwaway state folder, so a test cannot delete the live state by its variable. |
| Team chat rules in a plan | A new run also adds the section `## Team chat rules (autopilot)` above the first task, and the commit of the plan holds it (CLI 1.5.0 or newer). It is fixed text with no checkbox. A resumed run does not add it. |

## The End of a Flow

```
           the work is published
 active ──────────────────────────► done ──► final report, no watcher
   ▲                                  │
   └── new work (see the note) ───────┘
```
**Note:** the publish ends the flow, or a part that nobody can go on with. A `done`
flow has the result `complete` or `incomplete`. A new run, also after `AP resume`, opens it
again. A requeue and `AP flow conduct` open it too. A merged final pull request
keeps it closed. A paused or stopped flow opens only with `flow resume`.

| Situation | Behavior |
|---|---|
| An epic is published, and every story is merged | `design publish` moves the epic to `docs/designs/completed/` and corrects the links to it. This commit is in the final pull request. The conductor then merges the base into `epic/<slug>` and pushes it, and it corrects a conflict and failed checks. The flow is `complete` only when the request can merge: no conflict, and its checks permit the merge. A manual `design publish` only publishes in such a flow: the conductor ends it after its last look. A final request that you merged early, with each part of the epic, also gives `complete`. |
| An epic ends with an open problem: a blocked story, a conflict or failed final checks | The flow is `done` and `incomplete`. The final pull request is a draft that starts with `Do not merge yet` and lists each problem with your action. With no merged story, no request opens. The epic stays in `docs/designs/` while a story is not merged. |
| The run of a SIMPLE flow is done and published | The flow is `done`, also with "push only" and "keep it local". With a pull request, the flow is `done` only after the driver proves the request. |
| A run failed, a push failed or a question got no reply in a SIMPLE flow | The driver tries again, then it asks you. With no reply, the flow ends `incomplete`. A failed run is published as you chose: a draft, a pushed branch or nothing. |
| The flow is `done` | The chat shows the final report of the driver and stops its watcher. When more flows ran in the same time, it shows all their reports, and one command marks each one. The hooks ask for no watcher. Nothing restarts a run. When no chat watches, the watchdog sends one wake line with the command of the report. The report comes one time for each end, `complete` or `incomplete`. For `incomplete`, it names the open problems and your actions. For a `complete` epic, you merge the request. You also handle a conflict or a failed check that appears after `done`: the driver and the chat correct nothing then. |
| A flow with code changes ends | One Claude model writes the explanation of the report before the flow is `done` (CLI 1.4.0). It gets the task, the plans, the commits and the diffs in its prompt. It has no tools, so it reads no file and changes nothing. The driver removes each line that can hold a secret, from the prompt and from the text. You get an explanation only with the Claude Code executor and a `pro` or `max` login of claude.ai. The driver starts no model for the Codex executor, another login (Team, Enterprise or API key), WSL, or a computer with administrator settings for Claude Code. A stopped flow, a flow that you end by hand, a flow with no merged story and a flow that the driver ends with no conductor also get no explanation. |
| A flow is finished with no publish | Tell the chat. It runs `AP flow done --flow <flow>`. |

## Lost State

```
 state folder ──each write──► <git common dir>/autopilot-mirror/ ──restore──► state folder
                                      │ mirror lost too
                                      └──► AP flow rebuild (from the epic and story branches) ──► conductor
```
**Note:** the mirror in the Git folder protects the state. The Git branches
protect an epic when the mirror is gone too.

| Situation | Behavior |
|---|---|
| The state folder is deleted | The next command of the flow restores its records from the mirror. A live run restores them itself and continues. |
| The state folder and the mirror are deleted | `AP flow rebuild --flow <flow>` writes an epic flow again from its branches and starts its conductor, which continues each story (CLI 1.3.0 or newer). Claims, questions and runner sessions do not come back. A SIMPLE flow needs a new start. It needs `gh` or `glab`. When the base is not certain, name it with `--base`. |
| A worktree is removed under a live run | The run stops, reports the loss and does not restart. Committed work stays on the branch. |

"A Lost State Folder" in
[recovery.md](skills/autopilot/references/recovery.md) has the details.

## Docs Layout

Autopilot keeps its documents in fixed folders. `AP layout` shows them and
`AP layout --create` makes the missing ones.

| Folder | Holds |
|---|---|
| `docs/designs/` | Epics. Never inside the plans folder: the runner reads every file there as a plan. |
| `docs/designs/completed/` | Finished epics. `design publish` moves them there |
| `docs/plans/` (the runner's `plans_dir`) | Stories: one plan per story or SIMPLE task |
| `docs/plans/completed/` | Plans the runner finished |
| `docs/backlog/` | Backlog items and their `README.md` navigation |
| `docs/architecture/` | Optional notes that every planner reads first |

Each plan description gets a context line: read `CLAUDE.md`, `AGENTS.md`
and `docs/architecture/*.md` before planning, fix a small side finding in
scope now, and record any other real problem as a backlog item.
`--no-context` drops the line.

## Backlog Items

A real problem that the current work does not fix becomes one file:
`docs/backlog/<YYYYMMDD>-<slug>.md` with `worth`, `added`, `where`,
`finding_key` and `priority` in the frontmatter, then Evidence, Acceptance
criteria and Related work. `AP backlog add` writes the file and a link
line in `docs/backlog/README.md`, and refuses a second item with the same
`finding_key`, also across the worktrees of one flow. It never commits
while a runner works: `publish` commits a SIMPLE flow's items before the
push, and `design merge` brings a story's items into `epic/<slug>`. The
checkout where the flow started stays clean: before the epic or run
worktree exists, an item waits in the flow folder as `pending`, and
`design start` or the new run worktree takes it. The report lists every
item added, and names each one that is still pending. A later fix removes
the file with `git rm` in the fixing commit.

## How It Works

Agents run commands without a terminal and cannot keep a process open
between calls, while the runner asks questions in a terminal picker and runs
for hours. A small Python driver (the installed `autopilot` command,
standard library only) sits between them:

```
agent ──► autopilot plan|run ──► detached supervisor ──► runner CLI
  ▲                                │  stdin pipe, fzf/editor shims
  │                                ▼
  └──── autopilot next ◄──── state.json + output.log
  └──── autopilot answer ───► inbox ───► supervisor ───► runner stdin
```
**Note:** planning and the run both go through this path, so agrouter
picks the model for plan creation as well as for tasks and reviews (unless
`plan_model` pins it; `design_model` pins the design sessions). The supervisor keeps the runner alive between agent turns. The
agent keeps one `next` in flight (it returns on milestones: a task starts or
finishes, with the model agrouter picked, a review, a commit, a router
fallback, a problem, or a runner prompt it has not shown yet) and replies
with `answer`. Each milestone is one fixed chat line; nothing is posted on a
timer. `next` prints a few lines of plain text and returns only on news, so
a waiting chat costs no tokens. In a flow, the conductor starts the sessions
and reads them itself. The chat watches the whole flow with `flow next`,
which gives the update lines of every session tagged with the story
(`[Story 3: UserService · run]`), the head question, story state changes
and lost sessions. Routine lines (tasks, review rounds,
commits) come together: with the next important event, or after 30 minutes.

| Situation | Behavior |
|---|---|
| Planner asks a question | Shown to you with its options; your answer goes back as typed text. |
| Plan draft ready | In a flow, a decision model answers the review of a routine draft. For each other one, you get a question with the full explanation of the draft and a link to it. For a plan with no flow, the chat applies its recommendation for routine reviews, or it shows a summary with the link. A revision updates the same file. |
| Plan finished, you want changes | With `decide = 0` the run starts at once, so a change stops it first. Else ask any time before the run ("drop task 3", "use Redis instead"), as many rounds as you like. Small changes are edited in place, keeping checked boxes; bigger ones are re-planned. Each round shows a task-level diff and is checked against ralphex's format. A replaced plan is kept as a backup. Mid-run changes stop the run at a safe point, edit, and resume. |
| "Continue with implementation?" | Answered "no" by the plan step; implementation starts only after you choose it, or at once with `decide = 0`. |
| Run fails (crash, kill) | Restarted after 30 s, 60 s, 120 s … up to `run_retries` times (5 by default; a plan or a design session: 2); finished tasks are kept. |
| The network is lost, for example after a sleep of the laptop | The run waits and goes on at the same step, with no restart used. See "Sleep and Network Loss" below. |
| A driver command is killed (closed terminal, reboot, power loss) | Run the same command again. `run`, `resume`, `publish`, `design start`, `design worktree`, `design merge` and `question answer` continue at the first open step. They do not push, open a pull request, merge or send an answer twice (`resumed: true`). In a flow, `AP flow recover` names the command. |
| A session is lost (its supervisor was killed) | `AP resume <session>` starts it again, a run or a plan session: the same runner arguments, folder, flow and story. A runner that the dead supervisor left behind is stopped first, so two runners never work on one plan. The watchdog does it without you. See "After a Kill" and "The Watchdog" below. |
| Codex can't do the external code review (not installed, logged out, or its sandbox does not start) | Setup tells you up front and shows the fix commands when it knows them; runs skip the review automatically and say why. A failed sandbox check of the work also stops the switch from Claude to Codex. If Codex fails mid-review, the run restarts without it, keeping finished tasks. |
| You want to skip the external review | Say so: before the run it starts without it; during the run it ends the review at once (ralphex's manual break) or as soon as the review starts. |
| Plan review | ralphex reviews the plan itself after it writes it (ralphex.windows v1.7.0-windows.4 or newer). It asks which reviewer to use: External reviewer (Codex in the Claude setup), Same agent (read-only), or Skip review. Autopilot relays the question with a recommendation (External reviewer by default, Same agent when ralphex does not offer it) and takes it after 10 minutes without a reply. You see each finding with an assessment and pick which to apply (after 15 minutes: the critical and major ones). The ralphex planner then edits the plan. Drafts are not reviewed by another model, so planning stays one question at a time. The `autopilot-plan` skill with `--review <file>` reviews an existing plan the same way. |
| Where the implementation runs | Autopilot checks the checkout first. When you planned on the default branch, it recommends a new worktree in the shared workspaces folder (`~/Projects/workspaces/<repo>/<Summary>`, named after the plan title; an existing worktree for the branch is reused, whatever tool made it), so your checkout never switches branch and stays free for more planning. The plan, the repository configs and every file changed during the flow move there in one commit, and your checkout gets those files back as committed. Files you changed before the flow stay in your checkout, and so do the files that another open flow recorded (CLI 1.5.0 or newer). The runner folders `.ralphex/progress/` and `.ralphex/worktrees/` never move. When you are already in a worktree or on a feature branch, it recommends staying there, because ralphex makes worktrees only from the default branch. No reply in 60 minutes means the recommended place; `decide = 0` takes it at once. A plans folder in `.gitignore` stops the run with a message: plans are committed with the run. |
| Implement without asking | Set `decide = 0` (also `0s`, `now`) under `[timeouts]`, or choose "Implement without asking" in setup. The run starts right after the plan review, in the recommended place. The chat posts one line, `⏩ Implement <story or plan> → implement in <place> (decide = 0)`, and the report lists it with the decisions made without you. `autopilot-run` then asks no start question. The design-review question of an epic stays. The default asks. |
| Which model runs each step | Every task and review line names the model, the effort and who chose them: agrouter, a config key (for example `review_model = :high in .ralphex/config`), a run flag, or the CLI default. The model and effort come from agrouter's log (`.agrouter/logs/agrouter.log`) for every step; ralphex's output is only a fallback. agrouter v1.0.0 or newer says who set each field, and autopilot uses that before the config. The final report has the same data per step. |
| Which model runs a decision model | Each start of a decision model (a failed run, a question of the plan runner, a change request) asks agrouter, with one exception: a retry with the same job, brief and executor reuses an earlier answer that agrouter gave, with no new call. agrouter rates a brief that the driver builds from the real work: the event, the story section of the epic, the stage, what is done and your change requests. A failed route is never reused. If the route fails, the model starts with the host default and you get one `⚠` line with a fixed reason (`timeout`, `error`, `no-decision`, `config` or `secret`). The driver finds a secret in the brief before it calls agrouter: it sends nothing and gives the reason `secret`. A repository with "No router" makes no call and sends no line: it gets the model of the `[decision]` section of the autopilot config for the host that launches the decision (source `config`), else the host default (source `rule`). The final report lists the model, the effort and the source (`agrouter`, `default`, `config` or `rule`) of each start. The report model of the final report gets its model in the same way (route type `review`, or `[decision] claude_model` with no router). A failed route gives the host default and no `⚠` line. |
| A review round is retried | ralphex.windows v1.7.0-windows.5 or newer keeps one session per review round. After a rate-limit wait, a transient API error or a session timeout, the round continues that session and does not repeat its research. This works for `claude`, `agrouter exec claude` and plain `codex`. A Codex review through the router wrapper needs v1.7.0-windows.6, and so does a restarted ralphex ("The Session Resume" below). Setup shows which applies to your repository. |
| Branch, folder and pull request names | Autopilot follows a convention and never asks for a ticket. The branch is `{type}/{slug}`: `feature/user-service`, or `bugfix/login-timeout` when the plan names a fix. The pull request title is the plan title, for example `Add the user service`. The convention is fixed. To use one specific name for a run, say it in the chat. Autopilot shows the names in the decide question. |
| A long step | Every 30 minutes without news, a step gets a "still running" line with the time since the last output and since the agent last wrote its transcript. A run is stalled only when both are old. |
| Only Codex is available | Setup recommends Codex. Under the Codex executor, ralphex offers no External reviewer, so the plan review is a same-agent review. Claude availability includes login and router checks. A Claude-configured session can fall back to Codex when its sandbox and routing support execution; otherwise setup explains what to change. |
| You want to skip a plan review | Say "skip the Claude review", "skip the Codex review", or "skip the plan review". The plan is kept as written and the skip is logged. A missing or logged-out reviewer is skipped automatically. |
| Usage limit | ralphex retries the same step every 15 minutes (autopilot adds `--wait` when your config lacks `wait_on_limit`); if ralphex exits instead, autopilot waits until the reported reset time and restarts. You see which tool is limited and when it resets, never a false "hung" or error. A flow gets a wake-up for the reset, so the chat continues without a message from you ("The Watchdog" below). Nobody asks you while the run waits. From CLI 1.4.0, a Codex limit in the external review can end only the review: the run goes on with no external review when the reset comes after the end of the wait, or at once with `rule: skip-review`. The wait ends 24 hours after the first loss (`usage_wait` in `[limits]`). For each other limit, at that end, or at once for a reset after it, the run is `failed` and you get a question: wait for the reset, or stop the story. A planning or design session that fails gets its usual question instead: try again, or stop. With no flow, the chat also offers Codex (this costs the exact session resume), and with an older CLI a run with no external review. |
| An agent process hangs | Autopilot looks at the `claude` or `codex` process of the run. It ends a process that does not exit 10 minutes after its session, and one with no sign of work for 4 hours, also in a long command. The run goes on with its finished tasks. You get one line. Each end uses one restart. The keys are `agent_exit_wait` and `agent_wait` in `[limits]`. |
| A Claude or Codex login stops working | The run pauses at its step and no restart is used. You get one question with the login command, and a desktop notification. Log in and reply `done`; the run also continues by itself when the login status is good again. After 24 hours with no login (`login_wait` in `[limits]`), the run is `failed`: log in, then `AP resume <session>` continues it. |
| Same error three times with no progress | The driver stops. Then the next row applies. |
| Driver gives up (fatal error, restart limit) | In a flow, a decision model resumes the run or asks you, and the chat repairs nothing. For a run with no flow, the agent recovers on its own: known fixes (worktree instead of a dirty tree, a restart in the worktree that the run already has, config fixes, router bypass when the key fails) or a diagnosed code/plan fix committed on the run's branch, then starts again. Up to 3 rounds; never destructive git commands. |
| Trivial questions | Autopilot asks you only the critical questions: the decision to implement, the architecture, new dependencies, security, scope and real trade-offs. It answers trivial ones at once with its recommendation and posts one `⏩` line: the plan review questions, names, and choices the codebase already settles. When in doubt, it asks. In a flow, a decision model of the driver does this, and the chat judges nothing. For a run or a plan with no flow, the chat does it. The final report lists each trivial answer. |
| You don't answer | Each critical question has a recommended answer, chosen with a reason, and a response time that fits it: 10 min for planner questions, 15 min for triage, 30 min for the plan draft, 60 min for the epic draft, the design review and the decision to implement (each question is shown again once before it ends; say "wait" for more). Then the recommendation is taken and the work continues to the end. `decide = 0` means: do not ask about implementation. Set the response times (`[timeouts]`) and the models of the decision model of a repository with no router (`[decision]`) in the repository's `.autopilot/config` (committed) or your `~/.config/autopilot/config`. Installing software and credentials always wait for you. |
| You ask about or change the run mid-way | The chat that started it stays in charge: it answers from the log and the branch's commits while the run continues. Code, plan or model changes go through a safe point: "pause after this task", change, "resume". In a flow, the chat changes nothing itself: a change of the plan or the code is a change request for the driver, and an explanation is side work of a subagent. `resume` refuses while ticked work has no commit, and lists the files to commit or discard. |
| The chat hits its own usage limit, or you open a new chat | The run continues by itself. When no chat has watched for 10 minutes and there is news, the supervisor types a wake line into the chat's terminal tab (tmux, WezTerm, kitty, iTerm2 or an Orca tab), which works for Claude Code, Codex or any other agent CLI. For a flow in an Orca chat with no tab, it sends the line with `orca agent send`. Otherwise it shows a desktop notification. The chat then posts the updates you missed. For a flow, the wake line is `autopilot: reattach to flow <flow>`, one per flow, and the chat continues with `AP flow next`. |
| You change the account of the chat | Another `CLAUDE_CONFIG_DIR` or `CODEX_HOME`, or a new `/login`, at any stage and with or without a limit. Autopilot moves the runs of the old account to the new one at once and does not wait for the old reset. See "After an Account Change" below. |
| The host ends the chat | The supervisor does not belong to the chat. It starts as a user job with a clean environment: no `ORCA_*`, `CLAUDE_CODE_*` or other session variable, so the host has nothing to match when it ends the chat. The job is a LaunchAgent on macOS, `systemd-run --user` on Linux and a job breakaway on Windows (with no console window, so closing a window cannot stop the run), with a plain detached start as the last fallback. While a run is active, the supervisor also holds an idle-sleep assertion (`caffeinate` on macOS, `systemd-inhibit` on Linux, `SetThreadExecutionState` on Windows), so limit retries happen on time. A sleep that you start (lid close, sleep command) still stops the run until the machine wakes. `doctor --json` shows the launch method and the sleep guard of each active session, and `AP probe host-lifetime` checks what survives the end of a chat. |
| A Codex session is resumed | ralphex resumes a Codex session through `codex_command` as `exec <options> resume <id> -`, so the wrapper must pass every argument on. The generated wrapper does. `doctor` lists an older generated wrapper (`AP upgrade-wrapper` writes it again and keeps its doc lists) and warns about a hand-written wrapper that may drop arguments. `AP probe codex-resume` checks with the real `codex` and `agrouter` that a resume keeps the session; it needs a classifier key and Codex quota. |
| Run finished | Autopilot pushes the run branch and opens a pull request into the branch the run started from (for example `master` for a worktree run planned on `master`), or into the default branch when that branch is not on the remote. In a SIMPLE flow, a run on another branch than the base branch of the flow publishes into that base branch, which must be on the remote. A `done` run opens a ready pull request. So does a stopped run with all tasks committed, no changed tracked file and finished (or skipped) reviews. Every other run opens a draft with the reasons. An open pull request is reused; a reused draft of a single plan stays a draft, so mark it ready on the host. It needs `gh` or `glab`; without them it pushes only. No config changes this: tell the chat "push only", "keep it local" or "open a draft" during the flow. |
| Flow ends (any outcome) | The CLI prints the final report from its saved records, and the chat shows it as it is (CLI 1.4.0). The result and the actions that you must do come first. Then come the decisions made without you (with why and how to change it) and the problems with their tries and their state. Then come the goal and what was done: the explanation of the changes (when a model wrote one), the stories and tasks with their models, the draft state of the final pull request, the conflicts, the CI retries and the checks. The last parts are the decision models, the backlog items and the open items with the next steps. |

In hosts that notify on background commands (Claude Code) the monitor runs
in the background, so you can keep chatting during a run; elsewhere it runs
in the foreground with commentary updates (see the table under Install).
The conductor does the work of the flow in each host, so a host with no subagents needs
no other path for it. Side work differs: such a host does a side task in the chat, then
closes it with `AP side done --result-file` (see `references/hosts.md`, "Side Work").

### After a Kill

The state on disk survives a kill (a reboot, a power loss, a closed
terminal). A new chat or the watchdog continues from it:

```
kill ─► work of a flow? ─ yes ─► AP flow recover --flow <flow> ─► one action for each lost part
                        └ no ──► a lost session: AP resume <session>
                                 a stopped command: the same command again
```
**Note:** `flow recover` only reads the state, with three exceptions. A decision
model whose job names a gone plugin path gets a new `job.md` and starts again. A
flow whose conductor the watchdog gave up goes on to its end. Each `blocked` item
that needs a step of yours gets its question (CLI 1.4.0 or newer). It also posts the
missing facts to the message bus (CLI 1.5.0 or newer). The command finds
each lost session, conductor and command, and says what continues it. The
watchdog starts a lost conductor again, and `flow recover` gives one command that
starts it too.

A session is lost when its supervisor is dead but the session did not end.
`AP resume` then also restores the state of the lost supervisor:

| State | After the resume |
|---|---|
| A usage-limit wait | A retry time in the future stays: the supervisor waits only the rest. When the time has passed, the runner starts at once. A limit that ralphex handles restores only the record. |
| A queued "stop after this task" | It still stops the run at the next task end or review round end. |
| An open question | In a flow, it stays open with the same id and timer. An answer that you give in between is kept. It goes to the runner only when the runner asks the same question again. Outside a flow, the new runner asks again with a new id and a new timer. |
| A wait for the network | It goes on with its start time. When the network is on, the runner starts at once. |
| The restart counters | They go on. |

**Note:** a session that ended as `stopped` or `failed` restores nothing.
It resumes with new counters, no queued stop and no wait.

A resume changes no file of the run folder first: no commit, no rebase and
no plan edit. When a change must come first, autopilot says
`exact resume lost: <reason>`. For ticked work with no commit, it asks you
to commit or discard that work. One exception: `AP resume` puts the safety
rules into a plan of an earlier run that has none, and says so. The full
rules are in
[recovery.md](skills/autopilot/references/recovery.md).

### The Session Resume

With ralphex.windows v1.7.0-windows.6 or newer, a restarted run continues
the agent session of the step that stopped. The agent does not repeat its
research. An older runner repeats that step. Finished tasks stay finished in
each version.

| Path | How ralphex resumes the session |
|---|---|
| Claude | `claude ... --resume <id>`. With the router, `--resume` goes after the `--` of `agrouter exec claude ... --`. |
| Codex | `<codex_command> exec <options> resume <id> -`. A wrapper must pass every argument on, as the generated wrapper does. |

ralphex resumes only when its inputs are the same. Autopilot keeps them the
same: the plan path, the folder, the branch, the executor, the command,
HEAD, the plan content, the base ref and the base commit (the merge base of
the base ref and HEAD). So before a restart it makes no commit and no plan
edit, and it does no fetch, pull, rebase or merge of the base.

| What loses the resume | Note |
|---|---|
| Another executor or command, for example `-- --codex` at a limit | The run logs `session not resumable: executor changed`. |
| A plan edit | Ticked boxes do not count. `AP resume` adds the safety rules to an old plan that has none, and logs `exact resume lost: the plan got the safety rules`. |
| A new HEAD | For example a commit in the run folder. |
| Another base ref or base commit | |
| An account switch to another profile | Only when `AP resume` cannot copy the session files to the new profile ("After an Account Change"). |
| Another external review tool, for example `--external-review-tool=none` | ralphex does not reuse the finished external review and the phases after it. |

`AP doctor --json` shows `cli.session_resume` (`yes`, `no` or `unknown`) and
warns about each setting that breaks the resume.

### The Watchdog

A run can lose its supervisor while no chat is there to see it. The watchdog
then resumes the run. It is a small process on your machine. It calls no model
and spends no tokens. It works the same in Claude Code, in Codex and in every
other host: it needs no hook and no tool of the host.

```
you start work ─► the watchdog starts ─► one check each 2 minutes ─► lost run? ─► AP resume
                                                 │
                                                 └─ no work for 30 minutes ─► it ends
```
**Note:** you do not start it yourself. Each flow, run and planning session
starts the watchdog when none runs. A flow that waits for its clean-up is work,
so the watchdog stays for it.

| Situation | Behavior |
|---|---|
| A supervisor dies | The next check resumes the session: the same flow, the same step. The chat shows `↻ The watchdog restarted the lost session ...`. |
| The lost run waits for a usage limit | The watchdog waits until 2 minutes after the reset. It does not wait when the reset comes after the end of `usage_wait`, or when you dropped the limited Codex review (CLI 1.4.0). |
| You stopped the run or the flow, or the flow is `done` or finished | The watchdog leaves it alone. Three exceptions: it finishes a reopening that a kill stopped, and it does the two rows below. |
| The flow is `done` and merged work can still go | The watchdog looks for the merge of the final pull request and runs `flow cleanup`. It starts no run and wakes no chat. |
| The flow is `done` or stopped, and no chat watches it | The watchdog sends one wake line with the report command. When the line reaches nobody, it tries 3 more times, 30 minutes apart (CLI 1.4.0). |
| The folder or a branch of the run is gone, or the folder is on another branch | It starts nothing. You get one wake line or notification. |
| 3 restarts with no progress | The session becomes `failed`, and you get one wake line or notification. |
| A conductor makes no progress after 5 starts (`conductor_retries`) | The watchdog starts it no more, and you get one wake line or notification. The driver then ends the flow `incomplete`. To continue the flow before its end, run `AP flow conduct --flow <flow>`. |
| The CLI is updated | The next session start replaces the older watchdog, also one of the 2.2.1 plugin. The runs continue. |
| The watchdog does not have a login variable of the run, or has another value | It starts nothing. You get one wake line or notification. |

A user job does not have the variables of your shell. The driver records the
names and a short hash of each value, never a value, of the login and provider
variables of a run, for example `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` or
`CLAUDE_CODE_USE_BEDROCK`.
It records the kept `CLAUDE_CODE_*` settings too, for example
`CLAUDE_CODE_MAX_OUTPUT_TOKENS`. When the watchdog does not have one of them,
or has another value, it does not restart the run. Run `AP resume <session>` from your shell then.

A user job keeps the watchdog alive. It needs no admin right.

| System | Job | After a kill | After a reboot |
|---|---|---|---|
| macOS | a LaunchAgent `autopilot-watchdog-<hash>` in `~/Library/LaunchAgents` | starts again | starts at your login |
| Linux | a `systemd --user` unit with the same name | starts again | starts at your login |
| Windows | a task with the same name in the Task Scheduler, with no console window | starts again in 5 minutes | starts at your login |
| Other, or the system refuses the job | a detached process | stays off | stays off |

**Note:** where the watchdog stays off, the next session start or `flow next`
starts it. macOS
can tell you that a new background item was added.

| Command | Purpose |
|---|---|
| `AP watchdog status` | Does it run, when was its last check, which sessions does it look after |
| `AP watchdog stop` | End the watchdog and remove its job. Your runs continue. No wake line of the watchdog comes until the next session start, `flow start`, `flow next` or wake-up starts it again. |

Before you uninstall the plugin, run `AP watchdog stop`. Otherwise the job file
can stay on your machine.

The watchdog also wakes the chat of a flow that hit a usage limit:

```
limit with a known reset ─► reset + 2 minutes ─► wake line ─► again each 30 minutes, 3 times at most
```
**Note:** the lines stop when a chat takes the flow. Before the reset, only a
question or an end of the run sends you a line. A stalled run does too.

The chat arms its own wake-up too. `AP flow next` prints the exact
`AP flow wake ... --at <time>` command, and the chat then sets the wake tool of
its host (Claude Code: `CronCreate`). In Codex and in other hosts with no such
tool, the watchdog line above wakes the chat. At that time the chat runs
`AP flow wake --flow <flow> --fire`. It checks the account and the quota. It
then records the new reset or prints the plan of `flow recover`, and the chat
does each item of it. The conductor goes on by itself, and a run that waits starts
at the reset by itself. A far reset is no question: the chat does not ask you.

For the other wake lines, see "Sleep and Network Loss" below and "Waking the
Chat" in [control.md](skills/autopilot/references/control.md).

### Sleep and Network Loss

After a sleep of the laptop, the network can be off for a time. A run, the
conductor or the chat can then end with a network error. Autopilot waits for the network
and goes on by itself, with no model call.

```
network off ─┬─► the run ─────► the supervisor waits ─► same step, no restart used
             ├─► the CI wait ─► the conductor waits ──► next read
             └─► the chat ────► the watchdog waits ───► wake line ─► the chat goes on
```
**Note:** each line is one part that the loss can stop, and who waits for it.

| Situation | Behavior |
|---|---|
| A run cannot reach Claude or Codex | It waits and tries again: after 30 seconds, then with pauses of up to 5 minutes. You get one line at the start and one when the work goes on. After 24 hours with no progress (`network_wait` in `[limits]`), the run is `failed`: `AP resume <session>` continues it. |
| The CI checks of a pull request cannot be read | The conductor reads them again when the network is back. After `network_wait` (24 hours) with no network, the driver writes a problem. A story is then blocked, and the final pull request asks you. |
| The conductor cannot reach the network | A later pass tries the step again. The watchdog starts a dead conductor again. A publish or a merge with no network for `network_wait` ends with a problem and a question. |
| The chat ends, and nothing of the flow runs (the idle wake-up) | After 10 minutes the watchdog sends a wake line, then 3 more, 30 minutes apart. The time while the machine sleeps does not count, and the network must be on. The cause does not matter: a lost network, an API error or a closed window. |
| The flow gets no idle wake-up | It is stopped or `done` (then it gets the one line about its final report), it is reported, it had no activity for 24 hours, or it waits for you or for a usage limit. |

The network check opens one connection: to the API, for CI to the Git host, or to
your proxy. It sends no data. "Sleep and Network Loss" in
[recovery.md](skills/autopilot/references/recovery.md) has the details.

### After an Account Change

```
you change the account ─► AP flow next (or AP next) ─► stop each run on the old account
                                                        ─► resume it on the new account
                                                        ─► ACCOUNT CHANGED in the chat
```
**Note:** the watch call of the chat finds the change and moves the runs. When no
watch call runs, the watchdog moves a live run. Each run restarts with the same
runner command.

When the new account has another folder, `AP resume` first copies the
conversation files of the run folder to it. So the runner continues the same
conversation. This also copies your own chats of that folder that changed since
the run started. It copies conversation files only, and it never overwrites or
deletes a file. When it cannot, the report says `exact resume lost: session not
on the new account (<reason>)`. You need to do nothing: the runner goes on, in a
new conversation or in an older one. To check your two profiles by hand, use
`AP probe account-resume` ([recovery.md](skills/autopilot/references/recovery.md)).

| Run or question | After the change |
|---|---|
| A run, plan or review on the old account | It moves, also when it waits on a limit of the old account. |
| A run with ticked work and no commit | It moves after you commit that work. |
| A run that failed on a long limit | It does not move by itself: `AP resume <session>` starts it on the new account. |
| A run on a separate runner account | It stays there. |
| An open question | The chat shows it again (`REPLAY`) with the same id and deadline. |

Autopilot tells two logins in one folder apart by a short hash of the Claude
account id. It never stores the id, the email or a token. The report has one
line for each change. Autopilot does not detect a new Codex login in the same
`CODEX_HOME`, or a change of a token, an API key or a cloud provider. After such
a Codex login, run `AP stop <session>`, then `AP resume <session>`.

### How Questions Are Shown

Each critical question has a response time, so you may be away when it
comes. A blocking dialog would stop the chat and the timer, and you might
not see it. So autopilot shows every timed question as plain text and ends
the turn. The rule is in "Showing a Question" in
[hosts.md](skills/autopilot/references/hosts.md).

```
chat ──► AP question shown <qid> --nudge ──► timer starts, driver prints the text
chat ──► push notification (PushNotification, or AP notify)
chat ──► the text, as the last part of the last message ──► the turn ends
you  ──► reply in the chat ──► AP question answer <qid> --reply "2" ──► next question
```
**Note:** the driver starts the timer and gives the exact text. The chat sends
the push notification, writes the full text last and ends the turn. Nothing
follows the question. A reply goes back through `--reply`: the driver reads
a number, an option or a known word (`accept`, `yes`, `wait`, `never`). It
refuses any other reply to a choice and prints the form again.

| Situation | What you see |
|---|---|
| No reply by the reminder time | The whole question again (`REPOST`), with a new push notification. |
| No reply by the deadline | The recommended answer is taken and the closed line shows it. |
| The chat was idle | A typed wake line (or a desktop notice) wakes it at the reminder time and at the deadline. |
| The chat got a question but did not show it | `flow next` gives it again with the mark `NOT SHOWN`. The chat shows it, and the timer starts then. |
| No chat watches the flow | The conductor starts the timer of the head question and sends a desktop notice. At the deadline the flow takes the recommended answer. A question of the driver with no recommendation ends too, and the driver goes on with a problem. A chat that comes later shows the question with the time that is left. |
| A session or the conductor waits for your answer | `waiting for you: <qid>` in the flow line and on its update lines. |
| An agent answers a critical question you never saw | The driver warns and writes the reason in the decision log. |

The text of a queue question has all that you need for the answer (CLI 1.4.0):

| Part | What you read |
|---|---|
| Explanation | The full epic, plan or draft in plain words. For an epic, its draft and a finished plan, also what changed since the text that you saw last. Only before the start of the stories, before the implementation and for a draft |
| Context | What happened and why the question comes now, with the last error when there is one |
| Options | The effect of each option, the recommendation with its reason, and the effect of no reply |

When a plan or a draft changes while its question is open, you get the question again with
a new explanation. When an epic changes, the driver checks it and asks a new question.

An update line or a flow event never replaces a question: while one is
open, each reply of the chat ends with an "Open question" block.

### Hooks

The plugin ships `UserPromptSubmit`, `Stop`, `SessionStart` and `PostToolUse` hooks
(`hooks/hooks.json`, the schema Claude Code and Codex share). Each of the first three runs `hooks/hook.sh <event>`, which starts
`scripts/find_cli.py run hook <event>`: the finder runs `autopilot hook <event>` from the
installed CLI. With no CLI, or a CLI outside the range of `scripts/cli-versions.json`, a hook
prints nothing. The `SessionStart` hook (`session-start`) gives the same notice as the prompt
hook when a session starts, so a new chat hears about unwatched work before you write.
Claude Code and Codex both have this event, with the same input. The hooks print nothing unless a run in
the repository has no chat watching it, lost its supervisor and needs a
resume, or ended without a report. Then they
tell the chat, and keep the chat that started the run from ending its turn
without a watcher. The `Stop` hook also holds that chat back once in two cases. An
update line (with the model, effort and who chose them) that `AP next` gave
it is not in the last message of the turn: only that message stays in the
chat history. Or the line is present but outside the one `text` block that
`AP flow next` marks between two marker lines (see "Update Formats" in
[monitoring.md](skills/autopilot/references/monitoring.md)). For an active flow, both hooks direct the chat to `AP flow
next --flow <flow>`, also before any runner session exists (in triage or
at the epic), so a new chat can continue the flow. Hosts without hooks still get the typed
wake line. The prompt hook also records the account of the chat for each flow,
and each run with no flow, that the chat owns in any repository: the folders and
a short hash of the login, never a token. It writes only when the account
changes. Then it also tells the chat which command moves the runs
(`ACCOUNT CHANGED`). See
[control.md](skills/autopilot/references/control.md) and "Which Account Is
Limited" in [limits.md](skills/autopilot/references/limits.md).

The `PostToolUse` hook is for the agents of autopilot, not for your chat. It runs `hooks/bus.sh`
after each tool call. With no `AUTOPILOT_BUS_DIR`, which only an agent of a run or a decision
model has, it exits at once. Else `scripts/bus_hook.py` shows a new team chat message one time
and leaves a mark for its host. It calls no CLI, and a subagent gets nothing. `autopilot doctor`
reads the marks and says for Claude Code and for Codex if the hook ran.

**The Codex trust step.** Codex runs a plugin hook only after you trust it. Start `codex`, run
`/hooks` and trust the autopilot hooks. Do this again after each update of the plugin. Without
this step, no hook runs in Codex, and an agent sees a message only with `autopilot-bus read`.

Session state lives in `~/.local/state/autopilot/` (`%LOCALAPPDATA%\autopilot`
on Windows; `AUTOPILOT_STATE_DIR` overrides), outside the repository. Each
flow has a folder `flows/<flow>/` there with `flow.json`, the question queue,
the leases and the explanation of the report (`explanation.md`). All worktrees of a repository share one state root. A copy
of the flow and session records is in `<git common dir>/autopilot-mirror/`
(see "Lost State" above). The log of the message bus is in `bus/` of the state folder, or in
`[bus] dir` of your own config (CLI 1.5.0). The copy does not hold it: when you delete this
folder, the messages do not come back.
An unfinished multi-step command keeps a journal in an `ops/` folder
(`flows/<flow>/ops/`, `sessions/<id>/ops/` or `ops/`). Do not remove these
files: the same command reads them when you run it again.

### Driver Commands

`AP` is the installed `autopilot` command (the skills find it with `scripts/find_cli.py where`). Version 2 adds
these commands to the v1 set (`plan`, `run`, `next`, `answer`, `publish`,
`report`, ...); [driver.md](skills/autopilot/references/driver.md) has
every flag.

| Command | Purpose |
|---|---|
| `flow start`, `flow kind`, `flow status`, `flow list`, `flow stop` | Start a flow (in triage without `--kind`), record the triage result, show the state for a new chat, find the flows of a repository, stop a whole flow. `flow stop` also marks each open side task `stopped`; it does not stop the subagent |
| `status [--flow ID]...` | Print the status of flows with no model: a first line, the table of the stories, the side task lines, the diagram and its Note. With no `--flow`, each flow of this repository that is not `done`. It needs CLI 1.4.0 or newer |
| `report --flow ID --text`, `report --flow ID --group` | Print the final report of a flow, or of each flow that ran in the same time. The command starts no model: an explanation in the report is saved text. With none of the two options, the command prints the facts as JSON. The options need CLI 1.4.0 or newer |
| `flow pause`, `flow resume` | Hold a whole flow after the current task of each runner, and continue a paused or stopped flow with its branches, worktrees and sessions. Only the user resumes a flow |
| `flow publish-choice` | Record that the user wants a push only, no push or a draft pull request; `publish` applies it, also after a kill |
| `flow conduct` | The conductor of a flow: it runs each step of an epic and of a SIMPLE flow, and holds its own claim `driver`. `flow kind` and `flow start --kind` start it in the background, and the watchdog starts it again after a kill. Run it by hand only when `flow recover` says so |
| `flow next` | The chat's watch call for the whole flow |
| `flow watch`, `flow start --watch` | Watch a flow in a terminal, with no chat: its questions, its progress and its final report. See [The Terminal Path](#the-terminal-path) |
| `flow wake` | Record when the chat of a limited flow must wake (`--at`), or fire that wake-up: account check, quota probe, then the new reset or the `flow recover` plan (`--fire`) |
| `flow cleanup` | Remove the merged work that the flow made: the worktrees and branches of merged stories, `done` side tasks and older runs, and after the merge of the final pull request also the last branch and worktree. The driver does this itself too. It gives a reason for each part that stays. A CLI older than 1.3.0 cleans only a SIMPLE flow and side tasks |
| `flow done` | Make a flow `done` by hand, for example one that ended with no publish |
| `mark-reported --flow ID [--group]` | The final report was shown: the hooks ask for it no more, and its line does not come again. `--group` marks each flow that the last `report --group` showed, when it still has the same end. `--group` needs CLI 1.4.0 or newer |
| `flow rebuild` | Bring a lost flow back: from the state mirror, else an epic flow from its Git branches, with its conductor. With `--take-over`, a new flow continues the integration branch of a paused or stopped flow (CLI 1.3.0) |
| `flow recover` | What continues a flow after a kill: one action (`finish-op`, `watch`, `resume`, `continue` or `blocked`) for each lost part, which the chat runs itself. A part that its conductor runs gets no item, but a lost conductor, or an ended flow that must open again, gives one `continue` item (`AP flow conduct`), and a lost session that waits for a step of yours gives a `blocked` item. It changes nothing, with three exceptions: a decision model whose job names a gone plugin path gets a new `job.md` and starts again, a flow whose conductor the watchdog gave up goes on to its end, and each `blocked` item that needs a step of yours gets its question (CLI 1.4.0 or newer). It also posts the missing facts to the message bus (CLI 1.5.0 or newer) |
| `resume` | Start a stopped, failed or lost session again, a run or a plan session |
| `bus`, `bus who`, `bus say` | The message bus of all flows of this computer: read, follow and search the messages, show each live story, post a message (CLI 1.5.0). `bus say` works from a terminal only. The agents of a run use their own command, `autopilot-bus` |
| `watchdog status`, `watchdog stop` | Show the watchdog that resumes lost sessions, or end it and remove its user job |
| `question add`, `shown`, `answer`, `wait`, `extend`, `list` | The question queue of a flow: one question at a time, with a timer that starts when the question is shown. `shown` prints the text to show (`--notify` sends a notice, `--nudge` wakes an idle chat); `answer --reply` reads your free reply |
| `notify` | Send a desktop notification (`sent`, `no-tool` or `failed`; exit code 0 only when sent) |
| `probe account-resume` | A manual check that a session resumes under another account folder. It makes two model calls |
| `change add`, `change list`, `change show` | Record a change request for one story or for each story that is not merged, list the requests of a flow, show one request with its text. The conductor applies each request at the next safe point, or refuses it with a reason (for example `run-finished`). A change stays `recorded` (open) when the conductor ends first, for example for a failed or blocked story; `change show` gives the state |
| `side start`, `side show`, `side done`, `side list`, `side clean` | Record the side work of the user (a task for a background subagent) and its work place: a new worktree, a folder (`--dir`) or none. `side show` prints the checked, cut result, `side done` closes the task after the chat relayed it, and `side clean` removes the worktree and the branches of a `done` task only when its work is merged |
| `decide start`, `decide wait`, `decide show` | Debug commands of the decision model: start one for an event of a flow, wait for its end, show its record. The driver starts the decision models of a flow itself |
| `design create`, `design review`, `design check`, `design start`, `design worktree`, `design step`, `design merge`, `design publish` | Start the runner's design creation of a task or its review of an epic file, check an epic, make `epic/<slug>`, reserve a story and its worktree, change a story state, merge a finished story, open the final pull request and move the finished epic to `docs/designs/completed/` |
| `layout [--create]` | Show the docs folders, or make the missing ones |
| `tools`, `classifier`, `notifications`, `setup-check`, `config-changes` | The file work and the checks of [Setup](#setup): check the tools, write the classifier lines, set up ralphex notifications, check the setup by use, and handle the changed settings of a new version. They print no secret |
| `backlog add`, `backlog list` | Write a backlog item, list the items |
| `account`, `quota-probe` | Show the account of this environment (the Claude folder, the Codex home, the Orca profile and a short hash of the Claude login, never a token). Ask if that account is free or limited until a reset time: the probe reads the limit episode and the CLI's own record on disk first, and makes one cheap `claude -p` call (at most once in 10 minutes) only when nothing else answers |

A limit belongs to an account. Use a separate account for the chat and for
the runner, so a limit of one does not stop the other. In long runs, a runner
on the other agent does the same: Codex under a Claude chat, Claude under a
Codex chat. Setup shows this advice at its end and writes no config key for
it. See "Which Account Is Limited" in
[limits.md](skills/autopilot/references/limits.md).

### Code Layout

The entry file of the CLI is a thin file. The code lives in the package
`cli/autopilot_driver/` beside it, in modules of 600 lines or fewer
(a test checks the limit, Python 3.9 syntax and standard-library imports).
The launchers `autopilot` (POSIX) and `autopilot.cmd` (Windows) find
Python 3.9 or newer and run the entry file; `autopilot --version` prints the
version of the CLI (`data/VERSION`, now `1.5.0`), which is separate from the
version of the plugin. `autopilot guide` lists the long texts of the CLI;
`autopilot guide decision-model` and `autopilot guide design-format` print them.
The CLI runs from a copy of `cli/` alone.

| Modules | Concern |
|---|---|
| `common`, `resources`, `guide`, `readers`, `gitpath`, `mirror`, `procinfo`, `journal`, `patterns`, `timing`, `limits`, `ini` | constants, processes, Git, locks, durable writes; the data files of the CLI in `data/` (`resources`) and their print (`guide`); the readers of state files; the state mirror; process start tokens and command lines; step journals of multi-step operations (kill safety); runner output patterns; response times; usage limits; INI configs |
| `templates`, `configfile`, `docsconfig`, `updates`, `capabilities`, `doctor` | setup: config templates, atomic writes of config files, routing docs and the wrapper (`set-docs`, `upgrade-wrapper`), tool versions, host capabilities, `doctor` |
| `setupcli`, `setupcmd`, `setupdeps`, `setupmodels`, `setupwrite`, `userconfig`, `classifier`, `notify`, `findcli`, `toolcheck`, `tools`, `gate`, `setupcheck`, `routecheck` | the setup commands: the global configs, `autopilot setup`, its dependency check and its repository write, the two model choices and the table of the fixed models, the classifier key lines, ralphex notifications, the runner lookup, the tool checks, the gate for new work, the final check and its paid router decision |
| `templaterecord`, `configvalid`, `configchanges`, `configwrite` | the questions after a new version: the record of the config templates, the validity check, the open changes and the write of one change |
| `plancheck`, `sessions`, `sessionlaunch`, `launchlog`, `designsession`, `plancmd`, `runcmd`, `place`, `uncommitted`, `worktree`, `remotes`, `publish`, `publishrecord`, `prhost`, `readiness`, `control`, `sessionstop`, `resumematch` | plans and runs: `check-plan`, session start, the start of its supervisor and its log lines, `plan` (`--step`) and `plan-review`, `run` (`--step`, `--new-worktree`), design sessions, branch and worktree names, changed files, remote URLs and hosts, push and pull request, the requests on the host and their record, the reasons for a draft, stop and resume, the stop of an old session that must run no more (`sessionstop`), the checks of the session resume |
| `events`, `watch`, `updateblock`, `answers`, `delivery`, `wake`, `hooks`, `report`, `reportfacts`, `reportgit`, `reportwork`, `reportinput`, `reportlaunch`, `reportmodel`, `reportgroup`, `reportline`, `flowgroup`, `termreport`, `termhead`, `termtext`, `termwatch`, `termcmd`, `routerlog`, `statustext` | watching: the status of flows as Markdown, update lines, `next`, the update block that the chat posts and the check of it in the Stop hook, answers, the delivery of a queue answer, wake lines, hooks, the final report, its problems and checks, the model that writes its explanation (the input, the launch with no tools, the step before each end), its text for the command and for a terminal, the flows that ran in the same time, the line about the report at each end, the terminal watcher of a flow, its commands, agrouter log lines per session |
| `retry`, `retrykeys` | the retry rule and its key tables: the limits of `[limits]` in the autopilot config, their sources, the bad keys, the repository of the limits, the count of the tries and the problem records |
| `layout`, `backlog`, `otherflows`, `design`, `flows`, `flowcmd`, `flowlist`, `flowwatch`, `termlease`, `flowtext`, `flowdone`, `recover`, `recoverchat`, `recoverask`, `recovertext`, `questions`, `steps`, `designstart`, `epicmerge`, `openmerge`, `mergefiles`, `epicsync`, `epicdirty`, `epicready`, `epicstory`, `epicstage`, `designmove`, `creation`, `mergeproof`, `placeuse`, `removal`, `cleanup`, `flowclean`, `cleanwatch`, `cleanfacts`, `rebuild`, `takeover`, `gitlock`, `routing`, `conductrec`, `flowrules`, `conductrules`, `conductlease`, `epicexplain`, `conductanswer`, `promptkind`, `conductprompt`, `conductstart`, `conductstory`, `conductepic`, `conductepicend`, `conductepicpush`, `conductepicask`, `flowend`, `conductend`, `conductover`, `conductasks`, `conductci`, `conductpr`, `conductpush`, `publishretry`, `finalpr`, `conductfix`, `fixtries`, `conductprogress`, `conductfail`, `conductstop`, `conductgiveup`, `conductheal`, `conductlaunch`, `conductentry`, `conductor`, `conductsimple`, `simpleend`, `endpass`, `conductreview`, `simpledecide`, `simplestory`, `simpleexplain`, `qexplain`, `changes`, `changecli`, `changeapply`, `changerun`, `changeresume`, `changecheck`, `side`, `sideplace`, `sidecli`, `mergedrequest`, `publishwrites`, `flowresume`, `flowhalt`, `localpath` | version 2: docs layout, backlog items, the files of the other open flows in a checkout, epics, flow state, flow commands, `flow list`, `flow next`, the watcher lease of a terminal, the end of a flow, `flow recover`, the question of a blocked item, the start question of an epic, the question queue, a text with no local path, stories in Git, `design start`, `design merge`, the save of an open merge before its abort, the files of an open merge, the merge of the base into the epic branch, the read of the final pull request (ready, conflict, failed, wait or user), the draft state of that request and the list of open problems in its text, the move of a finished epic, the clean-up of merged work (the record of what the flow made, the merge proof, the users of a folder, the removal, the whole flow, the look for a later merge, its part of the report), `flow rebuild` and its takeover rules, the Git locks of a flow, the model of a decision model start, the record of the conductor that runs the design step, the rules of the user and their answers to the plan review prompts, the claim and the leases of the conductor, the explanation of an epic for its design-review question, the answers that the conductor posts with no model (a review prompt with no decision start left, a rule, a default), the prompts of the design session and of a story plan session that the conductor handles, the start of a story and the story stages of the conductor (worktree, plan, run), the end stages and the end rule of the stories, the CI wait of a story, the text of the epic pull request, the fix cycle of failed checks and of a merge conflict, the failed runs of the story stages, the stop of one story (a timer blocks that story only, and never stops the flow), the end of a part that nobody can go on with, the repairs of the story stages after a kill, the detached start of the conductor, the conductor process (`flow conduct`), its passes over a SIMPLE flow, the end of that flow with no reply, the end of a flow whose conductor the watchdog gave up, the implement question of that flow and its answers, the virtual story of that flow, its texts for the user (the plan explanation, the decide question, the pull request body), the record of the change requests, the commands `change add`, `change list` and `change show`, the router that gives each open change its path, the batch that stops a run and puts its changes into the plan, the resume of that run, the checks of the revised plan, the record of the side work and its work place (a worktree, a folder or none), the commands `side start`, `side show`, `side done`, `side list` and `side clean`, and the clean-up of a side worktree, flow pause and flow resume with the halt record of a flow, the record of a publish write and its finish after a kill, the read of a merged final request |
| `flowreopen` | the one function that opens an ended flow again, and the reasons that keep it closed |
| `account`, `chataccount`, `quota`, `quotadisk` | the account record of a session, a limit episode and the chat of a flow, and `quota-probe` (see "Which Account Is Limited" in [limits.md](skills/autopilot/references/limits.md)) |
| `acctswitch`, `switchreport`, `sessioncarry` | the account switch: move the sessions to the new account of the chat, the `ACCOUNT CHANGED` text, and the copy of the conversation files in `resume` |
| `hostenv`, `jobs`, `sleepguard`, `probe`, `proberesume`, `probeaccount` | the supervisor outside the chat: the clean environment, the user job and its fallback, the sleep assertion, and the checks `probe host-lifetime`, `probe codex-resume` and `probe account-resume` |
| `guard`, `watchdog`, `watchdogjob`, `conductwatch` | the watchdog: the guard record and the progress of a session, the checks and restarts, the user job on each system, the restart of a lost conductor |
| `wakeplan`, `wakecmd`, `waitcli`, `idlewake` | the wake-up at a limit reset: the wake record of a flow, `flow wake` and its parser; the wake-up of an idle flow |
| `grouped`, `cihost`, `ciwait`, `cicommit`, `loginwait`, `netwait`, `agentproc` | less model use and the waits: held updates, the checks of a request on GitHub and GitLab, the CI wait, the CI record of a commit with the runner tries of its jobs, the login status and its question, the network error of a CLI and the network check, what the agent process of a run does (it works, its session ended, or it gives no sign of work) |
| `decide`, `decidebudget`, `decideroute`, `decidebrief`, `decidecheck`, `decidejob`, `decidecommand`, `decidetries`, `decidestore`, `decidelost`, `decideask`, `decidelegacy`, `decidelaunch`, `decidecli` | the decision model: the start, the brief that routes a start (`decidebrief`), the route of each start (`decideroute`), the retry and the driver question, the count of the starts for each story (`decidebudget`), the tries and the problem record of one decision (`decidetries`), its stored record (`decidestore`), the wait for a record that cannot be read, its restore from the state mirror and the one new decision for a lost record (`decidelost`), the questions of a decision (`decideask`), the checks of each outcome against the real state, the event table, the limits, the job file and its secret check, the strict reader of the result file; the command of a start and its rights (`decidecommand`); the new job of a 2.2.1 decision whose old plugin is gone (`decidelegacy`); the launch and resume rules of a session of kind `decide`; the debug commands `decide start`, `decide wait` and `decide show` |
| `qshow`, `qsource`, `qcontext`, `qnudge`, `askdeadline`, `qextend`, `waiting` | showing a question: the plain-text form and the reply reader, the file and the revision of a question, its context (what happened, the effects, no reply), the notification and the nudge process, the last deadline of each open question, `extend` of a held prompt, the sessions that wait for you |
| `busstore`, `busoverlap`, `busfacts`, `busgit`, `busview`, `buscli` | the message bus of all flows: the log, the live board and the secret filter, the messages to two stories that change the same file, the facts that the driver posts, the Git reads of these facts, the safe text of a message and of a live story, the command `bus` |
| `busagent`, `outbox`, `busshim`, `busside`, `busrules`, `bushook` | the agents on the message bus: what an agent can read and post with its limits, the folder where a run and its supervisor exchange files, the command `autopilot-bus`, the same command for a side task, the fixed rules for a prompt, a plan, a job and a brief, the proof for `doctor` that the chat hook ran |
| `supervisor/` | the detached supervisor: `core`, `launch` (the command and the folder of the next attempt), `failure` (why an attempt failed, and a lost output reader), `bus` (the environment of the runner and the outbox of its agents), `scan`, `limits`, `prompts`, `progress`, `attention`, `survive`, `restore` (the state of a lost supervisor), `login` (the pause on an expired login), `network` (the wait for a lost network), `waits` (the end of a wait and its problem record), `hang` (the end of an agent process that hangs), `decision` (the one attempt of a decision model) |
| `cli` | the argparse parser and `main` |

The full module table and the import order are in "Code Layout" in
[driver.md](skills/autopilot/references/driver.md).

## Setup

You do not have to run setup first. Give Autopilot a task: it checks the
setup before each new task.

| Way | What to do | What happens |
|---|---|---|
| With the first task | `/autopilot:autopilot <task>` (Codex: `$autopilot <task>`) | When a required item is missing, the chat offers to run setup. After setup it continues with your task. When all is ready, the task starts |
| Separately | The setup skill, in the form of your host (below) | Setup only. Use it to prepare a repository before the first task, or to change the models, the executor or the notifications |
| In a terminal | `autopilot setup`, before the first task | `autopilot flow start` does not open setup. It starts nothing while a required item is open, and it names each fix |

**Note:** the design, plan and run skills check the setup in the same way. See
[The Gate for New Work](#the-gate-for-new-work).

To run setup separately, start it in the form of your host:

| Host | Start setup |
|---|---|
| Claude Code | `/autopilot:autopilot-setup` |
| Codex | `$autopilot-setup` |
| Other hosts | "use the autopilot-setup skill" |

Setup always checks first. Then it follows one of three paths:

```
check ─┬─ new ──────► classifier ─► tools ─► config ─► key ─► notifications ─┐
       ├─ ready ────► start (default), or update something ──────────────────┤
       └─ problems ─► fix them (recommended), or update something ───────────┤
                      original request ◄─ final check ◄─ anything else? ◄───┘
```
**Note:** setup changes nothing that works unless you pick it. It keeps your
first request and continues with it after the final check.

1. **Check** — installed and latest versions, configs, key and logins. The
   chat reads the repository and lists the tools that its build, tests and
   linters use, in any language, with the file where it found each need.
2. **Executor and model choice** — Claude Code or Codex, then one model
   choice: 1. Agrouter chooses the model for each step (recommended; it needs
   agrouter and a classifier key), or 2. fixed models (no agrouter and no key;
   the models come from one data table of the CLI). For choice 1 setup then asks
   for the classifier: TypeSafe (recommended) or OpenAI. A new repository must
   name its choice, and an existing repository keeps it unless you ask to change
   it. In a terminal, `autopilot setup` asks the same questions and writes the
   same files; `autopilot setup check|models|repo|user` are the parts.
3. **Tools** — one table of three groups: autopilot (`ralphex.windows`,
   `agrouter`, Git, Python), agents and publishing (`claude` or `codex`, `gh`
   or `glab`) and this repository. Setup asks before each install. When it
   cannot install a tool, it shows you the commands, waits for "done" and
   checks again. When Codex does reviews or the work, setup also checks that
   its sandbox starts.

   `ralphex.windows` and `agrouter` install the native way of the operating
   system: the Homebrew cask on macOS, the `.deb` or `.rpm` release package on
   Linux, the PowerShell installer on Windows (run with `pwsh` first, else
   `powershell.exe` without `PSModulePath`; the install script as a fallback).
   No Go is needed; an old `go install` copy is replaced.
4. **Repository config** — executor (Claude Code or Codex), model selection
   (choice 1: full routing, or a pinned model with routed effort; choice 2:
   fixed models, no router), project docs for routing, external review and limit waiting.
   The plan review and publishing are not settings: you steer them in the
   chat. Setup writes full configs, so a clone works for a user with no
   global config:

   ```
   .ralphex/config                     runner template, routed keys explained
   .ralphex/scripts/codex-agrouter.sh  Codex through agrouter
   .agrouter/config                    router template: classifier provider, Codex quota prefix,
                                       disabled CLIs, long-context limits (TypeSafe with docs)
   .autopilot/config                   autopilot template: response times, the decision model (no router),
                                       the limit of active stories of an epic and the retry limits
   ```
   **Note:** on Windows the wrapper is `codex-agrouter.cmd` plus
   `codex-agrouter.py`. With choice 2 (fixed models) there is no wrapper and no
   `.agrouter/config`. These files are safe to commit; the classifier key
   stays in your global config or environment, and setup refuses to write
   it into the repository. Setup recommends committing them, because
   teammates need them and ralphex will not start on the default branch
   with uncommitted config.

   For TypeSafe with routing docs, setup writes long-context keys into
   `.agrouter/config` (`long_context = true`, `request_tokens = 128000`,
   `bytes_per_token = 2.5`, `timeout = 120s`). Without them, long task
   prompts and plans fail with `request_too_long` and agrouter falls back to
   the CLI defaults. `doctor` and reconfigure mode flag a repository that
   lacks these keys. Your global config keeps the short context for manual
   console use.

   Then setup asks about the response times and offers the docs folders
   (`AP layout --create`, see "Docs Layout" above).
5. **Key** — setup gives the file, the line and the editor command, and waits
   for "done". The key goes into `~/.config/agrouter/config` with user-only
   permissions, never into the repository. Setup does not ask you to paste it
   into the chat. `AGROUTER_CLASSIFIER_API_KEY` is the other way.
6. **Notifications** (optional) — none (default), Telegram, Slack, email, a
   webhook or a custom script. The values go only into your global ralphex
   config. A test message goes out only after a yes.
7. **Final check** — setup uses each part one time, with the `PATH` that a run
   gets:

   | Part | Check |
   |---|---|
   | Tools | each required tool starts |
   | Logins | the agents, the Git remote (a push dry run), `gh` or `glab` |
   | Router | one paid router decision, only after a yes. The yes covers the retries of agrouter |
   | Build | the dependencies and the shortest build or check, one time |

   Setup says "Setup is complete" only when each required item is ready. A
   failure of your project's own code does not block.

On a repository that is already set up, **reconfigure mode** shows every
property with its current value and where it comes from (this repository, your
global config, or built in). It lists issues such as doc drift or missing
long-context keys, and changes only the properties you pick: executor, phase
models, routing docs, router on/off, external review, limits, long-context
routing, routable CLIs, classifier and key, response times (also whether to
ask before each implementation), the active stories of an epic (when
`AP config-summary` shows `max_active_stories`), tool versions and notifications. A missing
`.agrouter/config` or `.autopilot/config` is listed as an issue and offered
first. An older generated Codex wrapper is an issue too
(`AP upgrade-wrapper` fixes it). Then it shows the diff and offers to commit
or undo. Hand-written wrapper scripts are never overwritten without asking.

### The Gate for New Work

The other skills check the setup before new work. New work waits for each
required item:

```
new work ─► required items ready? ─ yes ─► offer the optional items ─► start
                      └─ no ──► setup ─► your steps ─► "done" ─► check again
existing flow, resume, runner restart, conductor, recovery ─► no gate
```
**Note:** only new work waits. Work that exists already never waits.

| Item | Effect on new work |
|---|---|
| `ralphex.windows`, Git, Python, a usable agent with a login; `agrouter` and the classifier key (not with choice 2, fixed models); a classifier `url`, `api_key` or unknown provider in the repository `.agrouter/config` (it belongs in your own config); the repository configs; the repository tools; a Git login with no prompt (with a remote); a removed or not valid setting; a notification setting that stops ralphex | Waits, with no time limit |
| A newer version, a push right, `gh` or `glab`, the second review model, notifications that are off, a new setting | Offered; you can skip it |
| `epic_runner`: a `ralphex.windows` older than v1.7.0-windows.7, which cannot write an epic | Refuses only an epic (`flow kind <flow> complex`, `flow start --kind complex`), with the upgrade fix, and waits with no time limit. A SIMPLE flow and `AP plan` never wait for it. `setup-check` lists it with `needed_for: "epic"`, and `doctor --json` lists it in `setup_gate.epic` |

The driver also refuses to start new work (`flow start`, or `plan`,
`plan-review`, `design create`, `design review` or `run` with no existing flow) while a quick local item is
open, and names the fix. A repository with a missing repository config now
waits for setup, also when its runs worked without it. A newer release of
`ralphex.windows`, `agrouter`, the autopilot CLI or the plugin gets an offer
to upgrade (setup `tools`), continue, or skip that version. The lookup runs at
most once a day.

### After a New Version

A new version of `ralphex.windows`, `agrouter` or autopilot can change its
settings. Setup, or the next start of new work, compares the new config
templates with the ones that you set up last. The same version costs nothing.

| Change | What happens |
|---|---|
| A new setting, a new choice, a changed built-in value | A timed offer, one question for each topic. Without a reply, no file changes |
| A removed or renamed setting, or a value that is not valid | Required: setup shows the fix and asks before it changes the file |

Setup shows the diff before it writes, keeps every other line and asks where a
value goes: this repository or only you. An answered change does not come
back.

### The `PATH` of a Run

New work starts the runner with the `PATH` of the chat, without the folders
that end with a chat session:

| Folder | Belongs to |
|---|---|
| `bin` beside a `session.json` | an older autopilot session |
| below `CODEX_HOME/tmp` (default `~/.codex/tmp`) | one Codex session |
| below `CLAUDE_CONFIG_DIR/plugins` (default `~/.claude/plugins`) | Claude Code plugins |

A tool that is only in such a folder is a problem of the final check, and the
fix names the folder. A flow or a session of an older version keeps its `PATH`
as it was.

## Requirements

| Need | For |
|---|---|
| Python 3.9+, git | the finder and the driver |
| the installed `autopilot` CLI, in the range that `scripts/cli-versions.json` names | the skills and the hooks call it; `scripts/find_cli.py` finds it and checks its version |
| `ralphex.windows` or `ralphex` (v1.7.0-windows.6 or newer recommended; an epic needs v1.7.0-windows.7 or newer) | planning and execution; v1.7.0-windows.4 adds the plan review, v1.7.0-windows.5 the review session resume, v1.7.0-windows.6 the session resume after a restart, v1.7.0-windows.7 the design step that an epic needs (an older runner refuses an epic) |
| `agrouter` (v1.0.0+ recommended) + classifier key | model choice 1, the recommended one: agrouter chooses the model for each step. Choice 2 (fixed models) needs neither; v1.0.0 names who set each model and effort |
| `claude` and/or `codex` CLI, logged in | the models doing the work |
| `gh` (GitHub) or `glab` (GitLab), logged in | the pull requests and their checks; an epic needs it. The right to cancel and to start CI jobs lets the driver start a job with no runner again |

## Install

**Status:** the plugin (2.31.0) installs from a marketplace, and it needs the
installed `autopilot` CLI (1.1.0 or a later 1.x). A marketplace install takes
only `plugin/`, so the plugin never holds the CLI. The CLI comes from its own
release (tag `v1.5.0`): the Homebrew cask and the install scripts. The commands
to install the CLI, the plugin and the dependencies are in the
[README of the repository](../README.md#install).

The driver and the plugin sit in one repository. The driver reads no file of
`plugin/`: its data files (the decision model, the design format, the wrapper
templates and the `VERSION` file) are in `cli/autopilot_driver/data/`, and the
module `resources` reads them. The plugin reads no file of `cli/`: it calls the
installed `autopilot` command, which `plugin/scripts/find_cli.py` finds and checks against
the range of `plugin/scripts/cli-versions.json`. It never runs a file of the checkout.

### The CLI That the Plugin Needs

The plugin accepts the CLI versions in the range of `plugin/scripts/cli-versions.json`
(now `>=1.1.0,<2.0.0`). The CLI and the plugin have separate versions. A skill runs
`python3 <skill-dir>/../../scripts/find_cli.py where` once (`py -3` on Windows). The
finder checks `autopilot --version` against the range and then prints the absolute path of
the CLI, which the skill uses as `AP`. For the update check, a skill also runs
`find_cli.py plugin`: it prints the version and the marketplace of the loaded plugin, and it
needs no CLI. When the CLI is not usable, the finder prints a message
and the skill shows it to you:

| State | Exit of `where` | Message |
|---|---|---|
| CLI found, in the range | 0 | none: the path is on stdout |
| no CLI | 3 | the install message: Homebrew cask on macOS, the install script on Linux and macOS, the PowerShell install script on Windows |
| CLI below the range | 4 | the upgrade message, with the installed and the accepted version |
| CLI above the range | 5 | the plugin needs a newer version: update the plugin (see [Update](#update)) |
| the CLI does not answer `--version` | 6 | run that command in a terminal to see the error |

A hook runs `find_cli.py run hook <event>` and fails open: with no CLI, or a CLI outside the
range, it prints nothing and exits 0, so a missing CLI never blocks the chat.

### Install from a checkout

Clone the repository, then load the plugin from the clone.

Claude Code:

```bash
git clone https://github.com/svtlv/autopilot
cd autopilot
claude --plugin-dir ./plugin
```

The skills and the hooks call the installed `autopilot` command, which the finder
(`plugin/scripts/find_cli.py`) finds. They need no file of `cli/`, so a checkout needs the
installed CLI too.

### Install from the marketplace

Install the CLI first (see "The CLI That the Plugin Needs"), then the plugin. Add only one
marketplace of autopilot. Two marketplaces give the same plugin, named `autopilot`:
`svtlv-cc-stuff` (the marketplace of `svtlv/cc-stuff`, for Claude Code and Codex) and
`svtlv-autopilot` (the marketplace of this repository).

Claude Code, from `svtlv-autopilot`:

```bash
claude plugin marketplace add svtlv/autopilot
claude plugin install autopilot@svtlv-autopilot
```

Codex, from `svtlv-autopilot`:

```bash
codex plugin marketplace add svtlv/autopilot
codex plugin add autopilot@svtlv-autopilot
```

From `svtlv-cc-stuff`, use its name and its repository:

```bash
claude plugin marketplace add svtlv/cc-stuff
claude plugin install autopilot@svtlv-cc-stuff

codex plugin marketplace add svtlv/cc-stuff
codex plugin add autopilot@svtlv-cc-stuff
```

### Update

In a checkout, update with `git pull`. A new plugin version can need a newer CLI: when
`find_cli.py where` exits with 4, upgrade the CLI. When it exits with 5, update the plugin.

The [setup gate](#the-gate-for-new-work) offers a newer CLI or plugin release before new
work. To update by hand, update the marketplace first, then the plugin.

Claude Code:

```bash
claude plugin marketplace update svtlv-autopilot
claude plugin update autopilot@svtlv-autopilot
```

Codex:

```bash
codex plugin marketplace upgrade svtlv-autopilot
codex plugin add autopilot@svtlv-autopilot
```

Codex has no `plugin update` command. The `add` command installs the new
version from the upgraded marketplace. After each update, run `/hooks` in `codex` and trust the
autopilot hooks again.

For the plugin from `svtlv-cc-stuff`, use the name of that marketplace:

```bash
claude plugin marketplace update svtlv-cc-stuff
claude plugin update autopilot@svtlv-cc-stuff

codex plugin marketplace upgrade svtlv-cc-stuff
codex plugin add autopilot@svtlv-cc-stuff
```

For `svtlv-cc-stuff`, `codex plugin marketplace upgrade` sees no change in the
marketplace repository. So run `codex plugin add` again to get the new version.

To update the CLI, run `brew update && brew upgrade --cask autopilot`, or run the install
script of your system again.

`brew upgrade` removes the old version folder of the CLI, and the Windows script
replaces its files. End or pause each flow before these two upgrades.

To start a flow after the install, use the commands of the [Skills](#skills)
table.

Local development: `claude --plugin-dir ./plugin`, in a checkout of the
repository.

Autopilot works in any terminal and in any agent host. Orca is optional: it
only adds one more way to wake an idle chat.

Any other agent host that loads `SKILL.md` skills (Gemini CLI, OpenCode,
Cursor, Copilot, ...): link the five directories in
`plugin/skills/` side by side into the host's skills directory (they
reference each other with `../`). Keep `plugin/scripts/` beside `plugin/skills/`: each skill
finds the installed `autopilot` command with `../../scripts/find_cli.py`. Describe the task to the host, for example,
"Use Autopilot to add caching." The host can use any installed skill that
explains and summarizes a file.

The skills adapt to what the host can do, not to its name:

| Host can... | Then |
|---|---|
| run shell commands (required) | the driver does all terminal work |
| notify when a background command ends (Claude Code) | monitoring runs in the background and you can chat during a run |
| poll an async process (Codex) | monitoring polls inside the turn |
| neither | monitoring loops in the foreground with short waits |
| load skills by name, start subagents | used when present; otherwise files are read directly and work is done inline |
| ask with a question tool | only for a question with no timer (a missing tool, an install, a key, a login), and only when you wrote in the last 5 minutes; every timed question is plain text, so it never blocks the chat (see "How questions are shown") |
| send a push notification (Claude Code: `PushNotification`) | one push for each shown question and each re-post; otherwise `AP notify` shows a desktop notice on macOS and Linux |

Sandboxed shells need full access (network and long-lived processes) for
autopilot commands; session state falls back to `.git/autopilot` (the main
checkout's `.git`, shared by all its worktrees) when the home directory is
not writable. The host and the executor are independent:
a Codex or Gemini host can drive runs executed by Claude Code, and the
other way round. To give another host its own tools, see "Add a New Host" in
[hosts.md](skills/autopilot/references/hosts.md).

## Limitations

- Nobody has tested the chat hook with a real Claude Code or Codex. A Codex internal subagent
  that is not a spawned thread has no agent id, so it can take the message. Another main agent of
  the same run, such as a reviewer, can take it too. `autopilot-bus read` still shows it.
- Native Windows scripts use Python (`py -3` or `python`) and the
  `codex-agrouter.cmd` + `.py` wrapper. See the
  [Windows guide](skills/autopilot/references/windows.md). CI runs the driver
  suite on Windows, Linux and macOS; real ralphex/model calls still need an
  integration run.
- A Codex session resume through the generated wrapper is checked with the real
  CLIs on macOS only (codex 0.174.0, agrouter v1.0.2). Run `AP probe
  codex-resume` on another system or after an update of either CLI.
- A resume under another account folder is not yet checked with the real CLIs.
  Run `AP probe account-resume` one time for each CLI.
- After a switch back to an earlier account, the runner resumes the older
  conversation of that account, without the work of the other one.
- Planning runs through the runner's numbered-answer fallback, so the
  planner's questions arrive as plain text, not a fuzzy picker.
- Waking by typing needs a terminal that can be typed into from outside
  (tmux, WezTerm, kitty, iTerm2 or Orca). A flow in an Orca chat gets the line with
  `orca agent send`. In every other terminal you get a desktop notification on macOS
  and Linux, none on Windows. A closed terminal leaves the run going; the
  hooks or the `autopilot-run` skill pick it up in the next chat in the repository.
- The wake-up at a limit reset needs a flow and the reset time of a runner
  limit. A run with no flow, a limit that gives its reset only as text (with no
  record of the CLI on disk), and a limit of the chat alone get no such wake-up.
  The idle wake-up does not know the reset time.
- The wait for a lost network knows fixed error texts of Claude and Codex, which
  are not yet checked with a real network loss. Another text gets the normal
  restarts.
- The check for a hung agent reads the process table and the transcripts of
  Claude and Codex. The forms of the end of a session are not yet checked with a
  real run. When the driver is not sure, it ends no process.
- The launch of the model that writes the explanation of the report is not yet
  checked with a real Claude Code: the tests use a fake one.
- Restarts rely on the runner resuming from the first unchecked task. A run
  in a new worktree restarts in place in its folder; the folder is kept
  after the run for review, until the clean-up removes it after the
  merge (a standalone run or a run with no pull request: `git worktree
  remove <path>`). With a runner older than v1.7.0-windows.6, a restart also
  repeats the interrupted step ("The Session Resume").

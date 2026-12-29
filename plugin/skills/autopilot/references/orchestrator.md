# The Orchestrator

The main chat is the orchestrator. It starts the flow and then only watches
it: it shows the queue questions and the update lines, takes the change
requests and writes the final report. The driver does the work of an epic
flow and of a SIMPLE flow. Its conductor (`AP flow conduct`) runs the design
session, each plan, run, publish, CI wait and merge, and the final pull
request. The chat starts no subagent for the flow.

```
 user ◄──► chat ◄── AP flow next ◄── <state>/flows/<flow>/
            │  flow start · flow kind · question answer · change add   ▲
            ▼                                                          │
      AP flow conduct ── ralphex sessions · decision models · publish · merge
            ▲
            └── the watchdog starts a dead conductor again
```
**Note:** the chat starts the flow, relays the questions and records the
changes. The conductor keeps each step in `conductor.json`, so a lost chat or
a killed conductor loses no work.

No chat restarts a worker: `flow recover` reports a lost session and a dead
conductor, and the watchdog starts the conductor again. `flow recover` also
gives the chat one command to start a dead conductor.

`AP` is the installed `autopilot` command: the absolute path that
`python3 <skill-dir>/../../scripts/find_cli.py where` prints once at the start (`py -3` on
Windows; `<skill-dir>` is the folder of the active `SKILL.md`). On any other exit code, show
the message of the finder and stop (`driver.md`). The terms: an epic is a design document, a story is one
step of the epic and one plan, and a task is one `### Task N:` section of
a plan (`docs-layout.md`).

## Start the Flow

1. Run `AP flow start --task "<task in one line>" -- <runner flags>` from
   the repository root, after the setup gate (`preflight.md`). The runner
   flags are those after `--` in the request; with none, leave out `--`.
   Without `--kind` the flow starts in triage: kind `pending`, stage
   `triage`. Keep `flow` and the `env` line
   (`AUTOPILOT_STATE_DIR=<absolute state root>`) of the result.
2. Ask the triage question through the queue, so it has a flow ID, a
   timer and a log entry:

   ```
   AP question add --flow <flow> --from orchestrator --question "One story or an epic?" \
     --option "One story: one plan, one run, one pull request" \
     --option "An epic: a design with stories, each with its own plan and pull request" \
     --recommend <N> --reason "<why>" --decision triage
   ```

   Recommend an epic when the task has two or more parts that can ship
   alone, needs an architecture decision before any plan, or is too large
   for one plan of about ten tasks. Recommend one story in all other
   cases.
3. Relay it ("Relay a Question" below). On the answer, run
   `AP flow kind --flow <flow> --kind simple|complex --reason "<answer>"`.
   The driver records the result once and starts the conductor. `plan`,
   `run` and `design start` refuse a `pending` flow. A refused `complex`
   leaves the flow `pending`: follow "An Epic Item" in `preflight.md`, then
   run `flow kind` again.

A plan file as the input skips triage: run `AP flow start --kind simple
--task "<plan title>" --plan <plan file> -- <runner flags>`. The conductor
checks the plan and continues from the explanation.

`flow start --kind simple|complex` and `flow kind` start the conductor. From
then on, the chat only watches the flow ("Watch the Flow").

The conductor reads the `decide` timeout itself. With `[timeouts] decide =
0`, a SIMPLE flow runs its plan with no implement question, and `flow next`
shows one `⏩` line. An epic always asks the design-review question.

## Keep the Base Checkout Clean

The base checkout is the folder where the flow started. No backlog item
and no README line of the flow stays there ("The Base Checkout" in
`backlog.md`). Add an item with `AP backlog add ... --flow <flow>` only.
Run it in the epic or run worktree when the flow has one. Before that, the
item waits in the flow folder as `pending`. Never write an item file by
hand in the base checkout. Name each item that is still pending in the
report.

The first `design start` of the conductor moves the files that the flow
changed there to the epic branch, and the base checkout gets them back as
committed. The flow log has one note with its `kept` and `stayed` files:
name them in the report. Do not copy, commit or delete them by hand.

## Safety

The chat runs no step of the flow. A test or smoke test that the chat runs
itself uses its own `mktemp -d` folder in a new variable, inside one shell
call. Never delete or write the live state folder, a flow file, the state
mirror or another story's worktree. Never `rm` the worktree, the state root
or the mirror.

## The Conductor

| Flow | The conductor | In `driver.md` |
|---|---|---|
| SIMPLE | Plan, explanation, implement question, run, publish. The flow ends at the publish: the user merges the request | "The SIMPLE Stages" |
| Epic | `ralphex --design` with its draft, the design check, the design-review question and `design start`. Then for each story: plan, run, publish, CI wait and merge. Then the gate of the epic: the base into `epic/<slug>`, the final pull request, and its conflict and checks, until the request can merge or an open problem is left | "The Conductor", "The Story Stages", "The End Stages", "The epic step" |

Each story starts only after all its dependencies are merged. The number of
active stories (planning, running or merging) is at most 3 by default
(`[epic] max_active_stories`). Failed
checks and a merge conflict start a decision model ("The Decision Model").
A story merges only with a proof that its checks permit it. With no proof, it is
`blocked` with a problem and no question, and the other stories go on.
A conflict that the model cannot fix comes to the user as a question. With no
reply, the driver goes on: it blocks that story, or it takes the option that lets
the flow go on. So each flow comes to its end ("End the Flow").

`design merge` removes the story worktree and branches. It keeps a worktree
that can hold work and logs a `recovery` decision with the reason.

### After the Merge of the Final Request

The branch and the worktree of the final request stay for review. When the
user says that the request is merged, run `AP --version` first. Then use the
row of the flow, from the base checkout:

| CLI version | Flow | Do |
|---|---|---|
| 1.3.0 or newer | SIMPLE or epic | Run `AP flow cleanup --flow <flow>`. With no command, the watchdog does the same work later |
| older | SIMPLE | Run `AP flow cleanup --flow <flow>` |
| older | Epic | Give the user the upgrade step of [install.md](../../autopilot-setup/references/install.md), "Autopilot CLI". Give no clean-up command: this CLI refuses an epic. After the upgrade, run the finder again and use the first row |

Do not run it before the merge: the final branch and worktree stay then. The
command removes only merged work that the flow made. Its output names what
stays and why (`kept`). Tell the user these reasons. Do not delete that work
yourself: the user decides.

When the user says how to publish a SIMPLE flow ("push only", "keep it
local", "open it as a draft"), record it at once with
`AP flow publish-choice --flow <flow>` and the matching `--mode` or
`--draft`. The publish of the conductor reads this record.

## Watch the Flow

Run `AP flow next --flow <flow>` in the background (Bash timeout
7200000 ms) and end the turn. Run it again after each return. It holds
the flow watcher lease and returns when the flow needs the chat. Do not run
it again after `FLOW done` or after a `FLOW ... → paused` line. Routine
updates (task, review and plan rounds, commits) come together: with the next
important event, or after 30 minutes ("Grouped Updates" in `driver.md`).

Post all update lines of one return exactly as written, in order, inside ONE
fenced `text` code block. Add 1 to 3 short plain sentences below the block:
what the lines mean, what comes next, and whether a question is open. Put
nothing above the block. A question still comes last. `flow next` prints the
update lines between two marker lines, with one instruction line, so the chat
copies the block as it is. The `Stop` hook checks the layout once for each
turn ("Hooks" in `control.md`). An action line stays outside the block, as
plain text: the head line, `FLOW ...`, `LOST`, `QUIET WORKER`, `LIMIT`,
`WAKE`, `NO NEWS`, `SIDE`, `!` and `next:`. The chat acts on these and may
name them in its sentences.

A last message with two update lines, two plain sentences and a question:

````markdown
```text
Story 3: UserService: planning → running
[Story 3: UserService · run] ▶ Task 1/5 started: Add the cache · claude-opus-5-5 (high) · chosen by agrouter · steps 0/40
```
Story 3 started its run, and its first task has begun.
One question is open.

<the question, as "Relay a Question" says>
````
**Note:** the update lines are in one `text` block, as written. The plain
sentences are below it. The question is the last part.

| Line | Action |
|---|---|
| `[Story 3: UserService · run] ...` or `[plan] ...` | Post the update line in the block, with the other update lines. |
| `QUESTION <qid> ...` | Relay it (below). The marks `REPLAY`, `REPOST` and `NOT SHOWN` also need the full text again. |
| `Story 3: UserService: planning → running` | Post it in the block, with the other update lines. |
| `• Change ...`, `✓ Change ...`, `✗ Change ...` | Post it in the block, with the other update lines ("Change Requests"). |
| `SIDE s1 started ...`, `SIDE s1 ended ...` | `started` ends no wait: the chat only runs `flow next` again. `ended` means a side task has a result: run `AP side show`, relay the result, then run `AP side done` ("Side Work"). The line is outside the block. |
| `⏱ <qid> no reply ...` | Post it in the block, with the other update lines. The queue took the recommendation. |
| `⏩ ... (decide = 0)` | Post it in the block, with the other update lines. The run starts without the implement question. |
| `waiting for you: <qid> (worker <label>)` in the flow line, or ` · waiting for you: <qid>` in an update tag | A session or the conductor waits for the answer of the user. Say so when the user asks what the flow does. The flow line is outside the block. |
| `ACCOUNT CHANGED: <old> → <new> ...` | Post it in the block, with the other update lines. Do not wait for the reset of the old account. See "After an Account Change". |
| `LOST`, `QUIET WORKER` | Run `AP flow recover --flow <flow>`, which the line names ("Recover the Flow"). `QUIET WORKER driver` is a dead conductor: `flow recover` gives one `run here` item that starts it again, and the watchdog may start it first. The line is outside the block. |
| `LIMIT (...)` | Arm the wake-up before the turn ends ("The Wake Path"). Ask nothing, also for a far reset: the driver waits and goes on at the reset. The line is outside the block. |
| `WAKE: the usage limit reset ...` | Run `AP flow wake --flow <flow> --fire` and do its plan ("The Wake Path"). The line is outside the block. |
| `⏸ The <tool> login does not work any more ...` | Post it in the block, with the other update lines. Relay the untimed question of `autopilot` ("Expired Login"). |
| `FLOW ... → paused` | The flow is paused, and the watch ends: do not run `flow next` again. Tell the user that "continue" resumes the flow. When the owner asks, run `AP --version` first. With CLI 1.3.0 or newer, run `AP flow resume --flow <flow>`, then start the watch again ("Pause and Resume a Flow" in `control.md`). With an older CLI, give the upgrade step of [install.md](../../autopilot-setup/references/install.md). A side task that still runs gives its result through the notification of its subagent. The line is outside the block. |
| `FLOW stopping → stopped` | The flow stopped. Write the final report, with the `owner_actions` and the `problems` of `AP report` ("End the Flow"). The line is outside the block. |
| `◆ <line>: <reason>` | Post it in the block, with the other update lines. It is the news of the epic gate (`final checks`, `base merged into the epic branch`, `conflict corrected`, `checks corrected`, `ready to merge`, `waiting for the host`). It is work of the conductor: no question and no open item. |
| `FLOW done ...` | The flow ended, `complete` or `incomplete`. Write the final report in both cases, with the `owner_actions` and the `problems` of `AP report`. Do not run `flow next` again ("End the Flow"). The line is outside the block. |
| `NO NEWS` | Post nothing. Run `flow next` again. The line is outside the block. |
| `a newer watch took over`, then `a terminal (...) watches it now` | Stop the loop: do not run `flow next` again. Say that a terminal watches the flow now. Say that `AP flow next --flow <flow>` takes it back, and that the user can ask you for that. See "A terminal takes over" below. |
| `a newer watch took over` with no second line | Do nothing. The newer `flow next` reports. |

**A terminal takes over.** The user can watch the flow in a terminal with
`autopilot flow watch --flow <flow>`. A flow has one watcher, and the newer one
wins. The terminal then asks the questions and prints the final report. So relay
no question, post no update line and write no report. The conductor goes on.
When the user asks for the flow in this chat, run `AP flow next --flow <flow>`
again: the terminal stops, and the open question comes with `REPLAY`. A wake line
of autopilot can come while a terminal watches: after the reset of a usage limit,
a stopped conductor or a lost run, the flow needs a chat. Do what the line says.
This chat then has the flow. In all other cases, leave the flow to the terminal.

## Relay a Question

The queue serves one question at a time. Only the head (the oldest open
question) has a running timer, and it starts at `question shown`. When no
chat watches the flow, the conductor starts it, so the flow goes on. Every
queue question is timed, so follow "Showing a Question" in `hosts.md`: plain
text, a push notification, the text as the last part, and the turn ends.

1. When the question has a `Draft:` file, read the full Markdown and the
   format problems in `Details:`, if present. A question from a decision
   model already needs the user's input. For a review from the driver that
   the user has yet to see, apply "Critical or Trivial" in `response-times.md`.

   If the review is trivial, use `AP question answer <qid> --by agent
   --reason "trivial: <why>"` and the applicable `--action`. For `revise`,
   include the feedback with `--text`. Post one `⏩` line with the answer,
   reason and link. Continue watching.

   For a critical review, explain and summarize the document. Include its
   link before the question. Follow "Reports for the User" in `report.md`.
   If the question has a `Details:` file, show its main points. If those
   details explain a plan or an epic, keep the link to that document.
2. Run `AP question shown <qid> --nudge`, with `--notify` when the host has
   no push tool. The timer starts now, and the driver prints the final
   `text`: the question, the numbered options, the recommendation with its
   reason, the clock time of the default, how to answer, and who waits
   ("Asking" in `response-times.md`).
3. Send the push notification (`PushNotification` or the host's equal).
4. Claude Code: start `AP flow next --flow <flow>` in the background.
5. Write the `text` as the last part of the last message. Nothing follows
   it. End the turn.
6. On the reply, run `AP question answer <qid> --reply "<reply>"`. The
   driver reads a number, an option text or a known word. `--by` is `user`.
   For a trivial reply ("you choose"), use `--by agent` with `--reason`.
   A reply that the driver cannot read returns `understood: false` and the
   form again: show it and ask once more.
   A result with `kept_answer` is not a failure: the session is lost, and
   the driver keeps the answer. Tell the user, do not ask again, and run
   `AP flow recover --flow <flow>`.
7. "wait" or "more time" gives `AP question extend <qid> --by 30m` (the
   `--reply` form does it too); "don't decide for me" gives `--never`.

`REPLAY` (the question was shown to an earlier chat), `REPOST` (no reply
yet at the reminder time) and `NOT SHOWN` (an earlier `flow next` gave it,
but the chat never ran `question shown`) each give the full text again.
Show the text again, run `question shown` again (the deadline stays), send
the push notification, and end the turn. Do not show a second question
before the head is answered.

While a head question is open, end every reply with the "Open question"
block. `AP question list --flow <flow>` gives it as `open_block`: the
question, the numbered options, the recommendation and the clock time of the
default. This includes the answer to an unrelated message of the user.

## The Design-Review Question

The design session (`ralphex --design`) first prepares its draft for review.
If the review needs user input, show the summary and link to the Markdown
file in `docs/designs/`. The driver updates the same file after `revise`.
After acceptance, the conductor checks the epic file and asks the
design-review question "Start the stories of this epic?".

The explanation comes before the question. The conductor writes
`<flow_dir>/epic-explain.md` with no model: the compact built-in report
("Reports for the User" in `report.md`). That file is the `--details-file`
of the question: the design-review details file. Read the file and show it
in short form, with a clickable link to the full epic, before the question.

A yes records the Git blob hash of the file as the accepted revision.
`design start` takes only that revision. A file changed after the yes
needs a new design-review question, and the conductor asks it. A no stops
the flow: write the final report.

After the start, a change of a story goes through a change request
("Change Requests"), not through an edit of the epic file.

## The Decision Model

A decision model handles one event of the flow with no chat. It is a
headless `claude -p` (Claude Code) or `codex exec` (Codex), not a subagent.
The `executor` of the effective config selects it. A host with no subagents
uses the same CLI of the executor. The driver starts it, never the chat. Its
events are `design-prompt`, `design-format`, `plan-prompt`, `review-choice`,
`run-failed`, `plan-change`, `ci-failed` and `merge-conflict` ("The Decision
Model" in `driver.md`).

The driver routes each start with agrouter: the model and the effort for
this event, with no cache between starts ("Routing of a Decision Model" in
`driver.md`). A repository with "No router" makes no agrouter call: the
model runs with the model of `[decision]` in the autopilot config (source `config`), else with the host default (source `rule`).

A route that fails sends one `⚠` line to the chat:

```
⚠ autopilot: flow <flow>: the decision model of <flow>.d<N> (<event>) starts with the host default model, because its route failed (<class>).
```

Post it as one line. The model still runs, so do nothing else. A model that
needs the user asks a queue question: relay it as each question. A lost
decision model gets a `run here` item with `AP resume <session>` ("Recover
the Flow"). The final report lists each start with its model, effort and
source (`report.md`).

## Change Requests

The user can ask for a change while the flow runs: "fix X", "change task
3", "skip task 4", "add a task". Record it at once:

```
AP change add --flow <flow> [--step <id>] --text "<the request of the user>"
```

```
user ─► chat: AP change add ─► recorded ─► conductor at the next safe point
                                                 │
                     ✓ applied · Task <n> ◄──────┴──────► ✗ refused: <reason class>
```
**Note:** the chat only records the change. The conductor applies it at the
next safe point of the story, with a decision model (`plan-change`).

- Use `--step <id>` for one story. With no `--step`, the change is for each
  story that is not merged. A SIMPLE flow has one story: leave out `--step`.
- The text holds no secret and no name of a secret key, and has at most 4000
  characters. Use `--text-file <file>` for a long text.
- `flow next` shows each state once. Post each line in the update block, as it is:

| Line | Meaning |
|---|---|
| `• Change <flow>.c<N> · Story <id> · recorded: the driver applies it at the next safe point` | The change waits for a safe point |
| `✓ Change <flow>.c<N> · Story <id> · applied · Task <n>` | The plan has the change |
| `✗ Change <flow>.c<N> · Story <id> · refused: <reason class>` | The change did not go in. `AP change show <flow>.c<N>` gives the text |

A line for the whole flow, and each line of a SIMPLE flow, has `flow` in
place of `Story <id>`. The reason classes and the safe points are in "Change
Requests" in `driver.md`. A request that is not a change of the plan (a
status, a stop, another model) follows "Mid-Run Requests" in `control.md`.

## Side Work

The user can ask for work that is not a step of the flow and not a change of
a plan: a fix in another repository, a search for the cause of a warning, a
change of a config file. The chat sends it to a background subagent and goes
on with the watch of the flow. The record, the work place and the route come
from the side commands of the driver ("Side Work" in `driver.md`).

```
message of the user during a flow
  ├─ reply, status, stop, a task with no file change and a few reads ─► the chat answers
  ├─ change of the plan of a story ──────────────────────────────────► AP change add
  └─ any other task ─► brief file ─► AP side start ─► background subagent
                         │                              │ writes the result file as its last act
                         ▼                              ▼
              AP flow next goes on          SIDE s1 ended ─► AP side show ─► relay ─► AP side done
```
**Note:** the chat works alone only when the task needs no file change and at
most a few reads. A change of a plan always goes to `AP change add`
("Change Requests"). The chat starts no subagent for the flow: only for side
work.

| Work place | Option | Use |
|---|---|---|
| none (default) | no option | A task that reads, searches or asks. The brief tells the subagent to change no file of the repository of the flow |
| worktree | `--worktree [--repo <path>] [--base <ref>]` | A task that changes files in the repository of the flow. Also use it for another repository (`--repo`) |
| folder | `--dir <path>` | A folder that exists, for example the folder of another repository |

**The brief.** Write it to a file in a new `mktemp -d` folder, outside each
repository and outside the state folder. It holds:

- the words of the user, as they wrote them;
- the work place: the `--dir` folder. A `--worktree` path exists only after
  `AP side start`, so step 2 passes it in the prompt of the subagent;
- the tools or agents that the user named (for example `hermes`);
- the limits: no merge, no push and no other outside action that the user did
  not ask for. The limits are a rule of the brief, not a barrier;
- the expected result, and the order to write the result file as the last act;
- no secret: the driver refuses one.

**The steps:**

1. Run `AP side start --flow <flow> --brief-file <file> --host <claude|codex>`
   with the work place option. `--host` is required: it takes only `claude` or
   `codex`. Pass the host that this chat runs on. The output holds the `id`,
   the work place and the route.
2. Start the subagent in the background, with the brief file, the result
   path and the work place that `start` printed. Pass the model of the route, and the effort when the host takes it
   ("Side Work" in `hosts.md`). A `null` model or effort, or the source
   `host-default`, means pass nothing for it.
3. Run `AP flow next --flow <flow>` again. The watch never stops for a side
   task.
4. On `SIDE <id> ended` (or the notification of the host), run
   `AP side show --flow <flow> --id <id>`, then relay the result in a few
   lines: what changed, the checks, the open decisions. A result with
   `secret: true` has no text: say so.
5. Run `AP side done --flow <flow> --id <id>`. When the subagent wrote no file,
   give its final message with `--result-file <file>`.

`side done` keeps a side worktree. Before the final request and at each end of the
flow, the driver removes it when its work is merged. `AP side clean --flow <flow>
--id <id>` does the same at once: run it only when the user has no more use for the
worktree. Both remove the local and the remote branch only with a merge proof.

**The question of a subagent.** A subagent cannot ask the user during its run.
The brief tells it to stop when it needs a decision, and to write one line
`QUESTION: <text>` as the first line of the result file. The chat never sends a
message into a running subagent. Do these steps in this order:

1. `AP side show` reads the `QUESTION:` line.
2. Ask the user as one question at a time, after any open question of the flow
   and never instead of it.
3. Run `AP side done` for the asking task. It is `ended`, so it closes.
4. Run a new `AP side start` for the follow-up, with the answer in its new
   brief.

A task with no work place, or with `--dir`, starts again with the same work
place. A task with `--worktree` made a worktree that `side done` keeps: the
follow-up uses `--dir <path of that worktree>` (the path that the first
`side start` printed), and its brief says that the folder holds the partial
work. Never use a second `--worktree` for it: it starts again from the base and
loses the partial work. Run `AP side clean` for the first task only after the
follow-up is `done`. Before the follow-up, make sure that the folder is there. When
it is gone, the driver removed it: it had no changes and no work that was not
merged. Then use `--worktree` again.

**A host with no subagent tool.** The chat still runs `AP side start ... --host
<its host>`, so the record, the work place, the route and the report stay. Then
it does the task itself in the work place that `start` printed, and runs
`AP side done --flow <flow> --id <id> --result-file <file>`. The chat goes on
with `flow next` between the steps of a long task.

The status of the flow names each side task ("The Status of All Stories" in
`monitoring.md`).

## Recover the Flow

`AP flow recover --flow <flow>` reads the state and says what continues the
flow, so it is always safe. It changes the flow in two cases only:

- A decision model whose job names a gone plugin path gets a new `job.md` and
  starts again.
- A flow whose conductor the watchdog gave up goes on to its end ("The end
  pass" in `driver.md`). To continue such a flow, run
  `AP flow conduct --flow <flow>` first.

A part of the flow that its conductor runs gets no item. A lost conductor gives
one item for the flow: the command that starts it again.

```
LOST · QUIET WORKER · a new chat ─► AP flow recover --flow <flow>
                                                       │
         ┌────────────────────────┬────────────────────┼──────────────────┐
         ▼                        ▼                    ▼                  ▼
  nothing to recover:      nothing to recover:     run here           BLOCKED
  its conductor runs it    its conductor stopped   the chat runs it   ask the user
                           no conductor runs it    (a lost conductor:
                                                   AP flow conduct)
```
**Note:** the driver finds the action from the flow state. The chat only
runs the command of an item or asks the user. A lost conductor gives a
`run here` item, and a live conductor gives none.

| The output says | Do |
|---|---|
| `nothing to recover: its conductor runs it` | Nothing. The conductor works. Run `flow next` again. |
| `nothing to recover: its conductor stopped (<reason>)` | The watchdog gave up after `conductor_retries` (default 5) starts with no progress. The driver now ends the flow `incomplete` ("The end pass" in `driver.md`). After a stop answer of the user, it stops the flow and writes nothing on the host. Run `flow next` again until `FLOW done` or `FLOW stopping → stopped`. To continue the flow before its end, read `conductor.log` (the line names it), fix the cause, then run `AP flow conduct --flow <flow>` in the background. |
| `run here` | Run the command in this chat: a stopped queue answer, a stopped wake-up, the move of an account change, or `AP resume <session>` of a lost decision model. The driver can refuse the resume of a decision model, for example when its record is lost or its decision ended. Then do nothing: the conductor follows the decision. When the reason names an open question, try again later. For a lost conductor, and for an ended flow that must open again (a queued story, or a reopening that a kill stopped), the command is `AP flow conduct --flow <flow>`: run it in the background, like the `refused` row. A second start is harmless (the process lock). |
| `BLOCKED` | The reason is `exact resume lost: <reason>`, a journal that cannot be read or a stopped session. Do the step below it. It needs the user ("Exact Resume Lost" in `recovery.md`). |
| `nothing to recover: no conductor runs it` | The flow has no conductor record: autopilot 2.1.0 started it, 2.2.1 started it with the steps of the driver off, or a CLI older than 1.3.0 rebuilt it. No conductor runs it, and no chat worker starts. With CLI 1.3.0 or newer (`AP --version`), run `AP flow rebuild --flow <flow>` first. For a rebuilt flow, it writes the record and starts the conductor (result key `conductor`): run `flow next` again. For each other flow, it changes nothing. Then tell the user. For a `simple` flow of 2.1.0 or 2.2.1 whose run did not start, run `AP flow conduct --flow <flow>` in the background. For any other flow, do not run `flow conduct`: for an epic it can start a second design. Run and publish each story that is not done by hand ("A CLI Older Than 1.3.0" in `recovery.md`). With an older CLI, also give the upgrade step of [install.md](../../autopilot-setup/references/install.md). |

On `nothing to recover` with another reason, run `flow next` again: it
reports a lost session after 3 minutes. Write no command by hand and add no
step: each item has the command.

## The Wake Path

**Never leave a limited flow without an armed wake-up** ("Wake the Chat at the
Reset" in `limits.md`).

```
LIMIT line ─► AP flow wake --at <time> ─► host wake tool ─► AP flow wake --fire ─► flow recover plan
                                                                                        │
                                     lost sessions resume, the conductor goes on ◄──────┘
```
**Note:** the fire checks the account and the quota first. Only then the chat
continues the work.

1. On `LIMIT`, run the command of the line, then arm the wake tool of the host
   for that time. Do both before the turn ends. Ask no question: the supervisor
   of each session waits up to `usage_wait` and goes on at the reset by itself.
2. At the time, on `WAKE`, or on the wake line `autopilot: wake flow <flow>
   ...`, run `AP flow wake --flow <flow> --fire`. A second fire writes nothing
   and prints the plan again.
3. When it says `still limited`, arm the wake tool for the new time.
4. Else do each item of the plan ("Recover the Flow"). Resume no session that
   waits. Only a session that is `failed` with the category `limit` needs
   `AP resume <session>` after the reset ("Long Limits" in `limits.md`). Its open
   question is then cancelled. Then run `flow next` again.

## Expired Login

A Claude or Codex login can stop working during a run. The driver pauses the
session, spends no restart and asks one question for each tool and account.
It also sends a notification, because the chat can have the same problem.

1. Relay the question of `autopilot` as each question ("Relay a Question").
   It has no recommendation and no timer: only `login_wait` ends it (step 4).
2. The user runs the login command of the question and replies `done`. Run
   `AP question answer <qid> --reply "<reply>"`. Never log in for the user.
3. The run continues at its step. The driver also continues by itself when the
   login status gets good, and then it cancels the question ("The Expired
   Login" in `driver.md`).
4. With no login for `login_wait` (24 h by default), the session is `failed` and
   its question is cancelled. After the login, run `AP resume <session>`. With no
   login, the flow goes on with no result of this session and ends `incomplete`.

## After an Account Change

The user can change the account of the chat at any stage, with or without a
limit: another `CLAUDE_CONFIG_DIR` or `CODEX_HOME`, or a new `/login`. The
driver finds the change. `flow next` stops each session on the old account and
resumes it on the new one with the same runner command. Then it prints the
block.

```
account changed ─► AP flow next: stop ─► resume on the new account ─► ACCOUNT CHANGED block
                                                                          │
        head question again (REPLAY) ◄── AP flow recover (items) ◄────────┘
```
**Note:** the driver moves the runner sessions. The chat runs the items of
`flow recover` and shows the open question again.

1. Post the lines of the block in the update block, with the other update lines. Do not wait for the reset of the old account.
2. Run `AP flow recover --flow <flow>` and do each item ("Recover the Flow").
3. Read the line of each session in the block:

| Session line | Do |
|---|---|
| `MOVED` | Nothing. The session continues under a new id, and the conductor follows it. |
| `BLOCKED` | Ticked work has no commit, so the session still runs on the old account. `flow recover` gives the step: ask the user ("Exact Resume Lost" in `recovery.md`). After the commit, the session moves by itself. |
| `HELD` | The same reason, but the session is stopped. Ask the user in the same way. After the commit, `flow recover` gives `AP resume`. |
| `FAILED` | The session did not start again. `flow recover` gives `AP resume` with the reason: fix the reason first. |
| `LONG-LIMIT` | The session failed on a long limit before the change, so it does not move by itself. When `AP quota-probe` does not say `limited`, run `AP resume <session>` in this chat. |
| `ENDED` | Nothing. The session has no work left to move. |

4. The first block of a change gives the open head question again with
   `REPLAY`. Its id, its answer and its deadline stay. Show it again.

Never stop or resume a session by hand while the driver moves it.

## Inline Mode

A host with no background command (the row "Neither" in `hosts.md`) watches
in the foreground. The chat has one role: the watcher. The conductor does the
work, as in each host.

```
AP flow next --flow <flow> --timeout 60 ─► update lines ─► post them ─► again
                    │ QUESTION <qid>
                    ▼
AP question shown <qid> --nudge ─► notify ─► text, last ─► end turn ─► reply ─► AP question answer <qid> --reply
```
**Note:** the chat runs `flow next` in short chunks and posts the lines
between them. A question ends the turn, and the reply starts the next one.

Run `AP flow next --flow <flow> --timeout 60` in short chunks. Post the
update lines between the chunks. The chat shows a question in the same order
as in "Relay a Question": the text is the last part and the turn ends. The
`--timeout 60` calls go on in the next turn, which the reply (or the nudge
wake line) starts. Never block in `question wait`: nobody else relays the
question.

## End the Flow

Each flow ends, also when a problem stays open. `flow next` then ends with
`FLOW done`. `AP flow status --flow <flow>` gives the `result`:

```
FLOW done ─┬─ `complete` ───► no problem is open ─────► report: ready for the user
           └─ `incomplete` ─► a problem is open ──────► report: the `problems`, and the
                                                        `owner_actions` under the result
```
**Note:** the chat writes the report at each end. The result decides what the report
says first.

A `complete` flow can have entries of the class `cleanup` in `problems`: work that
stays. They do not change the result. Put their actions in **Owner actions**. Do not
run these commands: the user decides.

When only the final request is left, the report has one "what is left" line
below **Owner actions** ("The Left Line" in `report.md`):

`**Left:** the final pull request <url> and its worktree <path>. Nothing else of the flow is left.`

Write it only when all of these are true:

- `result` is `complete`, `pull_request` is set and the request is not merged.
- No entry of `problems` has the class `cleanup`.
- Only one `cleanup` row is not `removed`. It is `epic` or `simple`, it has the
  branch of the final request, and `worktree` is in its `left`.

Write no line when `cleanup` is empty or absent.

| Flow | `complete` | `incomplete` |
|---|---|---|
| Epic | Each story is merged, and the final request can merge: the base is in `epic/<slug>`, no conflict, and its checks permit the merge. `flow next` shows `◆ ready to merge: <request>`. A line that ends in `: merged` means that the owner merged the request already: ask for no merge | The final request is a draft with the list of the open problems. No request when no story is merged, or when the request cannot open |
| SIMPLE | The run is `done` and published | The run failed or did not start. The publish choice decides if there is a draft, a pushed branch or nothing |

The conductor does this work ("The epic step" and "The Done State" in
`driver.md`). It never merges the final request. When `result` is null, an older
CLI ended the flow: use the state of the stories and `epic_stage`.

1. Write the final report ("Reports for the User" in `report.md`, then the
   parts below it) at each end, `complete` or `incomplete`. `AP report` gives
   `problems` and `owner_actions`. Put each entry of `owner_actions` under
   **Result** and each entry of `problems` in "Problems". Do not write them
   again in "Open items". A report with no `problems` field comes from an older
   CLI: follow the rule for it in "Gather" of `report.md`.
2. Run `AP mark-reported --flow <flow>`.
3. Stop the flow watcher when one still runs in the background. Do not start a
   new one.

Before step 1 of an epic, read the **Pull request** facts: `AP flow status
--flow <flow>` gives `epic.pr` and `epic_stage` (`ready`, `news`, `reason`).

**An `incomplete` epic.** Write the report at once. Correct nothing in its draft:
the driver already used its tries, and each open problem has its action for the
user. After the user did the action, a requeue opens the flow again.

**A `complete` epic.** The request can change between `done` and the report: for example, the base
moves. A conflict, a failed check or a push on the epic branch is then work to
do. It is not an open item of the report, and it is not a question. Correct it
first, then write the report:

- Merge the base into `epic/<slug>` in its worktree with a normal merge. Never
  rebase, never force a push and never write to the base branch.
- Correct the conflict or the failed check, and push `epic/<slug>`.
- Wait for the checks of the new commit. Then write the report.

The approval of the epic is the consent for this merge and these pushes: ask
no question for them. If the request needs an action that only the user can do
(a login, a missing right, a closed request), the **Pull request** line of the
report says so.

When a flow is `stopped`, or ends with no publish or with a failed run, run steps
1 to 3 too.
Run `AP flow done --flow <flow>` only when the user says that the flow is
finished. A new run or a requeue in a `done` flow opens it again: then watch it again.

## Stop the Flow

On "stop", run `AP flow stop --flow <flow>`. On "stop after the current
task", add `--after-task`. The conductor stops its sessions and ends. See
"Stop a Whole Flow" in `control.md`.

For "pause" or "continue" of the whole flow, run `AP --version` first. Both
need CLI 1.3.0 or newer:

| The user says | Do |
|---|---|
| "pause" | `AP flow pause --flow <flow>`, then watch until `FLOW ... → paused` |
| "continue", for a paused or stopped flow | `AP flow resume --flow <flow>`, then `AP flow next --flow <flow>` |

**Note:** with an older CLI, give the upgrade step of
[install.md](../../autopilot-setup/references/install.md), "Autopilot CLI",
and no other command. Start a new flow only when the owner asks. See "Pause
and Resume a Flow" in `control.md`.

## Reattach

A new chat finds the flows of the repository with `AP flow list --active`
and continues with `AP flow next --flow <flow>`. A flow that exists never
waits for the setup gate, also after a restart of its conductor. The head
question comes back with `REPLAY` and its deadline. The wake line
`autopilot: reattach to flow <flow> (...)` and the hook text name the same
command. The line `(no chat watches it)` comes from the watchdog, for example
after a lost network: run `AP flow recover --flow <flow>` first ("Sleep and
Network Loss" in `recovery.md`). The line `(its conductor stopped)` comes
after `conductor_retries` (5 by default) restarts of the conductor with no
progress. The driver then ends the flow ("Recover the Flow").

The `--active` list has no paused or stopped flow. `AP flow list` without
`--active` shows each flow with its `state`. Do nothing with a `paused` or
`stopped` flow until the owner says "continue". Then run `AP --version` first.
With CLI 1.3.0 or newer, run `AP flow resume --flow <flow>`, then
`AP flow next --flow <flow>`. With an older CLI, give the upgrade step of
[install.md](../../autopilot-setup/references/install.md).

When a flow that must exist is not in the list, its state can be lost.
Follow "A Lost State Folder" in `recovery.md`: a flow command with its ID
restores it from the state mirror. When the mirror is lost too, use
`AP flow rebuild` ("A Lost State Folder and Mirror" in `recovery.md`). With
CLI 1.3.0 or newer it also starts the conductor: continue with
`AP flow next --flow <flow>`.

After a limit, "Continue where you left off" or a wake-up, check the account
first, then the quota ("Check the Account First" in `limits.md`). Only then
wait or continue. `flow next` does the account check. After `ACCOUNT CHANGED`,
do not wait for the old reset.

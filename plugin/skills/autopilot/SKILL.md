---
name: autopilot
description: 'This skill should be used when the user runs "/autopilot" or "$autopilot", or asks to "autopilot this", "plan and implement this autonomously", "do the full autopilot run", "take this from idea to code", "plan it, explain it, then build it", "run the whole plan-and-execute flow" or "build this while I''m away", or when a message starts with "autopilot: wake flow" or "autopilot: report flow". The chat starts a flow on the autonomous plan runner and model router and then watches it: a triage question (one story or an epic), then the conductor of the driver does every step with no subagent. One story is planned, explained, run and published. An epic comes from the design step of the runner and a design review; its stories run in parallel worktrees, each planned, run, published and merged into the integration branch epic/<slug>, with one final pull request. The chat is only a relay: it shows the text of the driver, relays the questions one at a time and records change requests. The driver takes the recommended answers when the user is away, and each flow ends with a report: first the result and the actions of the user, then every decision made without the user, the problems, and the goal and what was done.'
argument-hint: "[task description | path to an existing plan file] [-- extra runner flags]"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, AskUserQuestion, Skill, Agent, CronCreate, CronDelete
metadata:
  version: "2.28.0"
---

# Autopilot

Take a task from description to implemented code with the autonomous plan
runner (ralphex) and model router (agrouter). The driver does the work: its
conductor runs each step of the flow with no subagent. This chat is the
orchestrator. It starts the flow, and then it is only a relay: it runs an `AP`
command, shows its text as it is, and relays a question or an answer. The driver
writes all text that the user reads.

```
 task ─► chat: triage, one story or an epic?
           ├─ SIMPLE ─► conductor: plan ─► explain ─► decide ─► run ─► publish ───────────┐
           └─ COMPLEX ─► conductor: ralphex --design ─► design review ─► design start      │
                           └─► stories (parallel): plan ─► run ─► publish ─► CI ─► merge   │
                                 └─► one pull request into the base ───────────────────────┤
 chat: AP flow next · questions · update lines · change requests              report ◄────┘
```
**Note:** the terms are epic (a design document), story (one step of the
epic, one plan) and task (one section of a plan). A SIMPLE flow is one
story without an epic. A plan file as the input goes straight to the SIMPLE
stages.

## References

Resolve paths from the directory holding this `SKILL.md`. Read each file
in full when its step begins:

| Step | Instructions |
|---|---|
| The CLI finder (`AP`) | `../../scripts/find_cli.py` |
| The orchestrator: start, watch, questions, change requests, recovery | `references/orchestrator.md` |
| The epic format and the design check | `AP guide design-format` (the text of the CLI) |
| Setup | [Autopilot Setup](../autopilot-setup/SKILL.md) |
| Driver and monitoring | `references/driver.md`, `references/monitoring.md` |
| Host capabilities | `references/hosts.md` |
| Docs folders and terms | `references/docs-layout.md` |
| Backlog items | `references/backlog.md` |
| Reviews by the other model | `references/reviews.md` |
| Plan check and redesign | `references/plan-check.md` |
| Changing a finished plan | `references/plan-revision.md` |
| Setup gate | `references/preflight.md` |
| Self-recovery | `references/recovery.md` |
| Stop, resume, wake and reattach | `references/control.md` |
| Reports for the user, final report | `references/report.md` |
| Rate limits | `references/limits.md` |
| Response times | `references/response-times.md` |

`AP` is the installed `autopilot` command. Before the first call, run
`python3 <skill-dir>/../../scripts/find_cli.py where` once, with `<skill-dir>` the folder of
this `SKILL.md` (`py -3` on Windows if `python3` is missing). On exit code 0, `AP` is the
absolute path that it prints (quote it): run that path directly, and do not run the finder
again. On any other exit code, show the message that the finder printed on stderr, and stop.
When the CLI fails with a Python error (for example a `SyntaxError` or a missing
standard-library name), tell the user to update Python to the latest stable version.

The finder has one more command: `python3 <skill-dir>/../../scripts/find_cli.py plugin`,
with the same `<skill-dir>`. The setup gate runs it
("Run the Check" in `preflight.md`). It needs no CLI and looks for none, so `where` stays the
only CLI lookup.

## Working Unattended

The flow keeps going when the user steps away:

- the driver answers the routine questions, and `flow next` shows one `⏩`
  line for each one. The chat relays each other question and judges none;
- every question for the user goes through the flow's question queue with a
  recommendation. The queue shows one question at a time. Its timer starts
  when the question is shown: 15 min for triage, 60 min for the epic and
  for the decision to implement. With no chat, the conductor starts it once
  triage has passed. The triage question has no conductor yet: show it
  before the chat leaves;
- the driver keeps the flow state on disk, so the watchdog starts a lost
  conductor again and a new chat continues with `AP flow next`
  (`references/control.md`);
- the driver recovers a failed run or asks the user, and the chat repairs nothing
  ("In a Flow" in `references/recovery.md`). The driver also waits out the rate
  limits (`references/limits.md`). Never leave a limited flow
  without an armed wake-up;
- every decision lands in the decision log, every story ends in a pull
  request, and the flow always ends with the full report (Step 6).

Only installing software, entering credentials and logging in wait for
the user without a time limit.

## Showing Questions

Show every question as "Showing a Question" in `references/hosts.md`
says: plain text, a push notification, and the text as the last part of
the last message. Nothing follows a question. The turn ends at once.
Never use a blocking dialog for a timed question. The `text` of `AP question
shown` is complete: show it in full and unchanged, and add no explanation
("Relay a Question" in `references/orchestrator.md`, also for an older CLI).

| Question | Kind |
|---|---|
| Triage (`triage`), the review of a draft (`draft` or `design`), approval to start stories (`design`), the decision to implement (`decide`), questions of the conductor or a decision model | Timed: plain text, then the notification |
| An optional item, an update or doc drift in the setup gate (`preflight`) | Timed: plain text, then the notification |
| The task description (Step 1), a required setup item (Step 0), the offer to continue an active flow, a plan to pick (`plan_pick`), free text without a default | Untimed: a dialog only when the user wrote in the last 5 minutes, else plain text |

**Note:** a timed question has a response time. The recommended answer is
taken when the time ends, so the user may be away. An untimed question
waits for the user.

## Step 0 — Setup Gate

First run `AP flow list`, with no `--active`. When a flow of this repository
has `"active": true` there, offer to continue it with `AP flow next --flow <flow>`.
A `paused` or `stopped` flow (`state`) continues only when the user says
"continue": run `AP --version` first, and with CLI 1.3.0 or newer run
`AP flow resume` (Step 5). With an older CLI, give the upgrade step of
[install.md](../autopilot-setup/references/install.md). Start a new flow only when
the owner asks. A continued flow has no gate, also after a wake line. For new work, follow
`references/preflight.md` before anything else, even before asking for a
task. A required item waits for setup with no time limit. After "Setup is
complete", continue with the original request and arguments.

## Step 1 — Route the Input

| Argument | Path |
|---|---|
| A path to an existing plan file | `AP flow start --kind simple --task "<plan title>" --plan <plan file>`. The conductor checks the file (`references/plan-check.md`) and continues from the explanation (with `decide = 0`: from the run). |
| Text | The task for Step 2. |
| Nothing | Ask the user to describe what to build or change, in one open question. |

Text after `--` goes to the runner: planning flags (such as
`--plan-model=...`) to the plan sessions, execution flags (such as
`--tasks-only`) to the runs. A `--worktree` flag means "new worktree" for a
SIMPLE run. `flow start` gets all of them, after `--`.

## Step 2 — Triage

Run `AP flow start --task "<task in one line>"`: the flow starts in
triage. Ask the critical question "One story or an epic?" through the
queue with `--decision triage` and a recommendation ("Start the Flow" in
`references/orchestrator.md`) and show it as "Showing Questions" says.
On the answer, run `AP flow kind --flow <flow> --kind simple|complex`. When
`complex` is refused with `epic_runner`, show the item as an untimed
required question ("An Epic Item" in `references/preflight.md`), run setup
and run `flow kind` again. A SIMPLE answer has no such gate. `flow kind`
starts the conductor. Then watch the flow with `AP flow next --flow <flow>`
in the background for the rest of the flow.

## Step 3 — SIMPLE Path

The conductor plans with ralphex, explains the plan, asks the
implement-or-stop question (`decide`, 60 min) with the full explanation in its
text, runs the plan and publishes the run ("The SIMPLE Stages" in
`references/driver.md`). The chosen implement option is the consent to run
and to open the pull request.

The exception is `[timeouts] decide = 0`. Then the conductor skips the
explanation and the question, and runs the plan right after the plan check.
The setting is the consent to run and to open the pull request.

## Step 4 — COMPLEX Path

1. The conductor runs the design session (`ralphex --design`). The
   session saves the draft in `docs/designs/` before review
   (`design`, 60 min). After acceptance, the runner writes the approved epic.
   The conductor checks the file and
   asks the design-review question ("The Design-Review Question" in
   `references/orchestrator.md`).
2. A yes records the approved revision. The conductor runs `design start`:
   the integration branch `epic/<slug>` and its worktree.
3. The conductor runs each ready story, at most 3 by default
   (`[epic] max_active_stories`) at a time: plan, run,
   publish, CI wait and merge ("The Conductor" in
   `references/orchestrator.md`). A story starts only after all its
   dependencies are merged. The approved epic is the consent: a story plan
   has no implement-or-stop question.
4. When every story is done, the conductor opens one pull request from
   `epic/<slug>` into the base branch. It merges the base into `epic/<slug>`
   and corrects a conflict and failed checks. The flow ends `complete` when that
   request can merge. The owner merges it and handles a later conflict. While a
   problem is open, such as a blocked story, it ends `incomplete` and the request
   is a draft ("The epic step" in
   `references/driver.md`).

## Step 5 — Watch and Relay

On each return of `AP flow next`: post all update lines of the return as
they are, in order, inside ONE fenced `text` block. Put nothing above the
block, and add no sentences below it. Action lines (`LOST`, `LIMIT`,
`NO NEWS`, `FLOW ...`) stay outside the block. Relay the head question as
"Showing Questions" says. The question stays last. A lost session or a dead
conductor gives `AP flow recover` ("Recover the Flow" there). The user can ask about the
flow or have it changed at any time: a change of the plan goes to
`AP change add` ("Change Requests" there), "stop" gives `AP flow stop`, and
each other request follows `references/control.md`. For a status request,
follow "The Status of All Stories" in `references/monitoring.md`.

For "pause" or "continue" of the whole flow, run `AP --version` first. With
CLI 1.3.0 or newer, "pause" gives `AP flow pause`, and "continue" of a paused
or stopped flow gives `AP flow resume`, then `flow next`. Else give the
upgrade step of [install.md](../autopilot-setup/references/install.md). A
`FLOW ... → paused` line ends the watch.

A task that is not a step and not a plan change (a fix in another repository, a
search for a cause) is side work: the chat sends it to a background subagent
with `AP side start` and goes on with `flow next` ("Side Work" in
`references/orchestrator.md`).

On `LIMIT`, `WAKE` or a message that starts with `autopilot:
wake flow`, follow "The Wake Path" in `references/orchestrator.md`. On the
login question of `autopilot`, follow "Expired Login" there.

A host with no background command watches in short chunks, and never blocks
in `question wait` ("Inline Mode" in `references/orchestrator.md`).

## Step 6 — Report

Each end of the flow gives one report: done, failed after recovery, or stopped, also
at triage or at the epic. The driver makes its text, and the chat shows it as it is.
On the `REPORT` line of `flow next`, or on a wake line that starts with `autopilot:
report flow`, follow "The Final Report" in `references/report.md`: run the command that
the line names, show all reports in full, then mark each flow that they show. Write no
report by hand. A `FLOW done` or a stopped flow with no `REPORT` line gets no new
report, but the user can ask for it.

Correct nothing after the end, for a `complete` and for an `incomplete` flow. The final
request belongs to the owner: the owner merges it and handles a later conflict or a
failed check. The report names each open problem with the action of the owner.

After the report, delete the chat wake cron job, when one exists. Stop the flow
watcher and do not start a new one.

## Rules

- Run no step of the flow in the chat, and start no subagent for it. The
  conductor does the work. Judge no question, explain nothing in place of the
  driver, and correct nothing. Side work of the user is the one
  exception that uses a subagent ("Side Work" in `references/orchestrator.md`).
- Only the orchestrator talks to the user. Show one question at a time,
  as the last part of the message ("Showing a Question" in
  `references/hosts.md`). Put nothing after it.
- Ask before starting implementation: the `decide` question of a SIMPLE
  flow, or the design-review question of an epic. Without a reply in
  time, the recommendation is taken. The one exception is `decide = 0`:
  a SIMPLE flow then starts its run with no question. The design-review
  question of an epic stays.
- Keep updates short: the driver's lines as they are, tables for
  summaries.

## Output Language

Write all text for the user in ASD-STE100 Simplified Technical English:
chat messages, questions, summaries, reports and the Note under each
diagram. Do not apply it to code, identifiers, file paths, commands, quotes,
error messages or the driver's update lines (`▶`, `✓`, `⚠`, `⏱` lines,
their `Plan:`/`Done:` lines and their `[Story ...]` tags). Keep them
exactly as they are.

- Use one word for one meaning. Use simple, common words and keep the
  same technical name for the same thing.
- Write sentences of 20 words or fewer for instructions and 25 words or
  fewer for descriptions. Write one instruction in each sentence.
- Use the active voice and simple tenses: present, simple past and simple
  future. Use the imperative for instructions.
- Keep paragraphs to six sentences or fewer. Use lists and tables for
  complex information.
- Use "the" and "a". Do not remove words to make text shorter. Do not use
  more than three nouns together.
- When the user writes in a different language, use that language with
  the same short, simple rules.

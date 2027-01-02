---
name: autopilot-design
description: This skill should be used when the user runs "/autopilot-design" or "$autopilot-design", or asks to "design this", "write an epic", "plan an epic", "write a design document for autopilot", "split this into stories", "design it before planning" or "convert this svtlv design into an epic". It starts an epic flow from a task. The conductor runs ralphex --design and takes the recommended answer for routine questions. It sends questions that need user input to the queue, and the question of a draft holds its full explanation and a link to it. The runner writes the epic in docs/designs/<YYYYMMDD>-<slug>.md. A design check verifies the format. The design-review question controls when the stories start. The skill also gives the epic format, the story rules and steps to convert an svtlv design into an epic.
argument-hint: "[task description | --convert <design file>]"
allowed-tools: Bash, Read, Write, Edit, Glob, Grep, Skill
metadata:
  version: "2.31.0"
---

# Autopilot Design

Start an epic: a design document that gives the overall design and a
high-level plan of stories. Each story later becomes one ralphex plan, one
run and one pull request. The design step of the plan runner writes the
epic. The conductor of the driver runs it with no subagent. The chat starts
the flow. Then it is only a relay: it runs an `AP` command, shows its text and
relays a question or an answer.

```
 task ─► AP flow start --kind complex ─► conductor ─► ralphex --design
                                                        ├─ clarifying question ─┐
                                                        └─ draft file ──────────┴─► decision model
                                                                                    ├─ routine ─► answer
                                                                                    └─ critical ─► queue
 epic file ─► design check ─► not ready: decision model (design-format) ─► ready
           ─► epic-explain.md ─► design-review question ─► yes: design start ─► stories
                                                         └─ no: the flow stops ─► report
```
**Note:** The driver saves the full draft before review. If the review needs
user input, the question holds the full explanation of the draft and a link to
it. The runner
writes the approved epic after acceptance. The supervisor then removes the
review copy if it has no local edits.

## Modes

| Mode | Who starts it | What it does |
|---|---|---|
| Standalone | the user runs this skill with a task | `AP flow start --kind complex --task "<task>"`. The conductor runs `ralphex --design`. The chat is the watcher of the flow |
| Convert | the user runs this skill with `--convert <file>` | The chat adds the missing story fields of an svtlv design and checks the file ("Convert an svtlv Design") |
| Decision model | the conductor (`AP flow conduct`), one headless model for an event of the design stage (`design-prompt`, `design-format`), of the story stages (`plan-prompt`, `review-choice`, `run-failed`, `plan-change`) or of the end of a story (`ci-failed`, `merge-conflict`) | `AP question add` with the line of its job, then `result.json`; never wait |

The decision-model mode follows the text that `AP guide decision-model` prints, not the
steps below. The `autopilot` skill starts an epic flow itself, with the
same conductor: it does not start this skill.

This skill has no dialog tool. The chat shows every question in plain
text, as "Showing a Question" in `../autopilot/references/hosts.md` says:
the text is the last part of the last message, with a push notification.
Nothing follows a question.

| Question | Kind |
|---|---|
| A clarifying question of the runner that needs the user (`question`), the review of the epic draft (`design`), the approval to start stories (`design`) | Timed: through the queue, then plain text with the notification |
| An optional setup item or update (Step 0) | Timed: plain text, then the notification |
| A required setup item (Step 0), the task description (Step 1), a question with no safe default (no recommendation) | Untimed: plain text, no timer |

## Paths

Resolve paths from the directory holding this `SKILL.md`:

| Item | Path |
|---|---|
| CLI finder | `../../scripts/find_cli.py` |
| Driver reference | `../autopilot/references/driver.md` |
| Watch, relay, design review, change requests | `../autopilot/references/orchestrator.md` |
| Response times | `../autopilot/references/response-times.md` |
| Docs folders and terms | `../autopilot/references/docs-layout.md` |
| Setup gate | `../autopilot/references/preflight.md` |
| Host capabilities | `../autopilot/references/hosts.md` |
| Reports for the user, final report | `../autopilot/references/report.md` |

The driver carries two long texts. `AP guide design-format` prints the epic format, the
story rules and the svtlv conversion. `AP guide decision-model` prints the rules of the
decision-model mode. Neither is a file of this plugin.

Below, `AP` means the installed `autopilot` command, with the `env` line of the flow
(`AUTOPILOT_STATE_DIR=<absolute state root>`) in front. Before the first call, run
`python3 <skill-dir>/../../scripts/find_cli.py where` once, with `<skill-dir>` the folder of
this `SKILL.md` (`py -3` on Windows if `python3` is missing). On exit code 0, `AP` is the
absolute path that it prints (quote it): run that path directly, and do not run the finder
again. On any other exit code, show the message that the finder printed on stderr, and stop.
If the `autopilot` directory is missing, stop and say that this skill needs the whole
`autopilot` plugin installed.
When the CLI fails with a Python error (for example a `SyntaxError`
or a missing standard-library name), tell the user to update Python to the
latest stable version.

The finder has one more command: `python3 <skill-dir>/../../scripts/find_cli.py plugin`,
with the same `<skill-dir>`. The setup gate runs it
("Run the Check" in `preflight.md`). It needs no CLI and looks for none, so `where` stays the
only CLI lookup.

## Step 0 — Setup Gate

Standalone new work only: follow `preflight.md` first. An existing flow
skips it. `--convert` skips it until the design review of its step 5.

## Step 1 — Start the Flow

1. With no task text, ask the user to describe what to build, in one open
   question in plain text (untimed), before the flow starts.
2. Run `AP flow start --kind complex --task "<task in one line>"` from the
   repository root. Keep `flow`, `flow_dir` and `env`. If it refuses with
   `epic_runner`, follow "An Epic Item" in `preflight.md`, then run it
   again: the refusal makes no flow.
3. The command starts the conductor (its output has `conductor`). The
   conductor starts the design session of the runner. Start no subagent and
   no session for the flow.

## Step 2 — Watch the Design Stage

From now on, follow `../autopilot/references/orchestrator.md` from "Watch
the Flow" to "End the Flow", as the `autopilot` skill does. The design
stage shows these parts:

| Part | What the chat does |
|---|---|
| A clarifying question of the runner that needs the user | Relay it ("Relay a Question" in `orchestrator.md`) |
| A routine clarifying question | Nothing: a decision model answers it, and `flow next` shows one `⏩` line |
| The review of the epic draft | Relay it. The text holds the full explanation, the link to the draft in `docs/designs/` and, when there are format problems, the link to their list. The user can reply `accept`, `revise: <text>`, `edited` (after a direct edit of the file) or `reject` |
| A format problem of the written epic | Nothing: a decision model fixes it (`design-format`), or the queue gets a question |
| The design-review question (`Start the stories of this epic?`) | Relay it. The text starts with the full explanation of the epic ("The Design-Review Question" in `orchestrator.md`) |

Before each question about the draft or the epic, the driver writes the full
explanation with no model: the goal, each story with its reason, the order, the open
questions, the decisions, the risks and what changed since the last text. `AP question
shown` prints it before the question. Show this text in full and unchanged. Read no file
for the user, write no summary and judge no review. With a CLI older than 1.4.0
(`AP --version`), follow "An older CLI" in "Relay a Question".

On a yes, the conductor runs `design start`: the integration branch
`epic/<slug>` and the stories. After that, a change of a story is a change
request (`AP change add`, "Change Requests" in `orchestrator.md`), not an
edit of the epic file.

## Step 3 — End the Flow

The flow ends `done`, or `stopped` after a no, a `reject` or a stop of the user.
Each end gives one final report, and the driver makes its text. Show it as "The Final
Report" in `report.md` says, then mark each flow that it shows. Correct nothing after the
end ("End the Flow" in `orchestrator.md`):

| End | What it means |
|---|---|
| `done`, `complete` | The epic pull request is ready to merge. The owner merges it and handles a later conflict or a failed check |
| `done`, `incomplete` | A problem is open: a story is blocked, the final checks failed, or the design stage had no result. The report names each problem with the action of the user. A draft lists them when a story is merged |
| `stopped` | After a no, the epic file stays in `docs/designs/`, and no story starts |

**Note:** `AP flow status --flow <flow>` gives `state` and `result`.

## Convert an svtlv Design

`--convert <file>`: the input is an existing design, for example an svtlv
design without `**Depends on:**` lines.

1. Run `AP design check <file>` and keep its problems.
2. Follow "Convert an svtlv Design" in the text of `AP guide design-format`. This is a
   format fix: the graph holds the dependencies already. Change no scope,
   no story and no dependency.
3. Run `AP design check <file>` again until the verdict is `ready`.
   Compare its `waves` with the graph.
4. Report the file, its stories and its waves. Do not commit the file.
5. The design review is new work: follow `preflight.md` first. Then run
   `AP design review <file>` with no `--flow`. If the driver refuses with
   an open setup item, follow `preflight.md` for it and run the command
   again. It starts a standalone review session and prints its id.
   Watch that id with `AP next <session>` and relay its questions as
   "The Loop" in `monitoring.md` says. Show the review result to the
   user. Do not use a flow of the user: a done flow would open again.

A converted epic starts no flow yet. The conductor of a flow starts its
own design session from the task, so it never starts the epic from this
file (backlog item `20261211-autopilot-converted-epic-has-no-flow`).

## Rules

- The runner drafts the design and writes the approved epic. The driver
  saves the draft for review. A decision model fixes the format.
- Never put the epic in the plans folder (`docs-layout.md`).
- The story format is in "Story Rules" of `AP guide design-format`. The driver
  writes the story table ("The Story Table").
- A change of a story after `design start` goes through a change request.

## Output Language

Write all text for the user in ASD-STE100 Simplified Technical English:
questions, reports and the explanation of the epic. Do not apply it to
code, identifiers, file paths, commands, quotes, error messages or the
driver's update lines.

- Use one word for one meaning. Use the terms epic, story and task
  (`docs-layout.md`).
- Write sentences of 20 words or fewer for instructions and 25 words or
  fewer for descriptions.
- Use the active voice, simple tenses and the imperative for
  instructions. Keep paragraphs to six sentences or fewer.
- When the user writes in a different language, use that language with
  the same short, simple rules.

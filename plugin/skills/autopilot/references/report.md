# Reports

"Reports for the User" has the style of each report. The other parts are for
the final report and the pull request description.

## Reports for the User

This part is the single source of the rule. Other files link to it.

Ask the host to explain and summarize the subject in plain language. See
"Choosing a Skill by Its Task" in `hosts.md`. Write in ASD-STE100 Simplified
Technical English ("Output Language" in `../SKILL.md`).

```
title, one or two sentences ─► Summary ─────────────► Explanation
                               short bullets,         diagrams, each with a Note,
                               each with a link       tables and links
```
**Note:** the reader gets the main points first. The Explanation then gives
the details of the same points.

| Report | Style | Made in |
|---|---|---|
| Explanation of an epic (design) or a plan | Explain and summarize. Link to the full Markdown file | `orchestrator.md`, `driver.md`, `../../autopilot-design/SKILL.md`, `../../autopilot-plan/SKILL.md`, `monitoring.md` |
| Final report | Explain and summarize in the parts of "Layout" below. "Decided without you" stays the first numbered part | `orchestrator.md`, `driver.md`, `../SKILL.md`, `../../autopilot-design/SKILL.md`, `../../autopilot-plan/SKILL.md`, `../../autopilot-run/SKILL.md` |
| Report of a setup | Explain and summarize | `preflight.md`, `../../autopilot-setup/SKILL.md`, `../../autopilot-setup/references/final-check.md` |
| Report of a failure or a recovery | Explain and summarize | `recovery.md` |
| Report of a limit | Explain and summarize | `limits.md` |
| Report of a plan check | Explain and summarize | `plan-check.md` |
| Report of a review | Explain and summarize | `reviews.md` |
| "What did it build?" | Explain and summarize | `control.md` |
| Status of all stories | Its own short layout | `monitoring.md` |
| Update lines, questions, short answers and the pull request description | Their own formats: they are not reports | Each file that has one |

- The rule changes only the style. The content of a report stays as its file
  says.
- The length follows the size of the subject. A small report has a few bullets
  and one short explanation.
- With `decide = 0`, skip the explanation before implementation. Show the
  draft summary if the review needs user input.
- A question after a report is still the last part of the message ("Showing a
  Question" in `hosts.md`).
- In a terminal, the driver prints the final report from a fixed template, with
  no model. The content rules are the same ("The Terminal Flow" in `driver.md`).

## The Final Report

Write the final report whenever a flow ends: done, failed after recovery,
stopped by the user, or rejected at the plan stage. The report starts with the
result and the actions of the user. Then it has these parts, in this order:

1. **Decided without you:** every decision that the user did not make.
2. **Problems:** each problem of the flow and its state.
3. **Goal and what was done:** the goal of the work and the result.
4. **Open items:** what still needs the user.

Keep all other content short. "Reports for the User" above has the style.

A flow gets its final report at `FLOW done`, `complete` or `incomplete` (`result`
of `AP flow status`). An `incomplete` flow has an open problem: each one is a row
of "Problems", and its action is a line of **Owner actions**. The final pull request of a `complete` epic is ready to merge. If a
conflict, a failed check or a necessary push on `epic/<slug>` then appears between
`done` and the report, it is work to do, not an open item of the report and not a
question: correct it first, then write the report ("End the Flow" in
`orchestrator.md`).

## Gather

```
AP report --flow <flow>
```

returns every session of the flow (plan, runs, recovery runs) with status,
`alive` (from CLI 1.4.0: true while its work goes on), duration, attempts,
restarts, errors, `task_log`, `router_fallbacks`,
`models_used` and `router_log` (every selection agrouter wrote to its log
during the session: time, `section`, `phase`, `task`, `model`, `how`,
`fallback`); the full decision log in time order; `without_user`, every
decision that the user did not make (by `auto`, `agent`, `autopilot`,
`agrouter` or `ralphex`; user answers, notes, account changes, wake-ups and
route lines are not in it);
`timeouts`, the subset taken on a timeout; `switches`, one entry for each
change of the chat account (`t`, `old`, `new`, `stage`, `story` and, in
`sessions`, the last `outcome` of each session that it touched);
`waits`, one entry for each wake-up that a usage limit armed (`reason`,
`armed`, `fired`, `waited_min`; `fired` and `waited_min` are null for one
that did not fire);
`decision_starts`, one entry for each start of a decision model, oldest first
(`time`, `decision`, `event`, `story`, `session`, `host`, `model`, `effort`,
`source`, `reason`, `reused`; a `model` or `effort` that agrouter did not
choose is the text `host default`, not null);
`limits`, one row for each retry limit that has an effect (`key`, `value` and
`source`: `default`, `shipped`, `user file` or `repository file`; "The Retry
Limits" in `driver.md`). The terminal report shows them in its limits section
("Limits", one line for each source). The layout below adds no section for them;
and, on the run's branch, the commits and a diffstat against the default
branch. Also read the final plan file (it may have moved to `<plans_dir>/completed/`).

The facts of the problems, of the final pull request and of its checks come from
saved records. The report reads no host. A story is a story ID, or `epic` for the
final pull request.

| Field | Holds |
|---|---|
| `result` | `complete` or `incomplete`; null for a flow that did not end with a result |
| `pull_request` | the final pull request: `url`, `draft` (true, false, or null when the driver does not know) and `reason`; null when there is none |
| `no_request` | for a SIMPLE flow with no request: `branch` (it has the work), `mode` (the publish choice), `reason` and `step` (what the user must do, or null); null else |
| `owner_actions` | one line for each thing that the user must do, with its command or link; no line two times |
| `problems` | one row for each problem: `id`, `class`, `subject`, `state` (`open` or `solved`), `what`, `names`, `tries` (the times), `count`, `skipped`, `action`, `solved_by`. The class `cleanup` is work that stays and needs the user; it changes no `result` and no draft state |
| `conflicts` | each story or epic that had a conflict: `story`, `resolved` |
| `ci_retries` | each CI job with more than one try: `story`, `commit`, `name`, `tries`, `count`, `result` (`passed`, `failed`, or null when no runner took it) |
| `checks` | one row for each CI check of the published commits: `story`, `pr`, `name`, `state` (`passed`, `failed`, `skipped`, `permitted`: it failed and its project permits that, `unavailable`: no runner took it or it was cancelled, or `unfinished`), `required` |
| `checks_unread` | true for a SIMPLE flow: the driver did not read its checks |
| `required_left` | each required check and approval that a request with no merge still needs: `story`, `pr`, `name`, `state` (a check state, or `approval`) |
| `no_external_review` | each run session with no external review, from CLI 1.4.0: `session`, `story` (null for a run of no story) and `reason`. An older CLI has no such field |
| `cleanup` | one row for each branch that the flow made or used, with its worktree: `subject`, `made_for` (why it was made), `branch`, `worktree`, `merged` (true, false, or null when no record says it), `state` (`removed`, `kept`, or `deliverable`: the result of a flow with the publish choice `push` or `off`), `left` (the parts that stay: `worktree`, `remote_branch`, `local_branch`) and `reason` (null for a removed one) |

A `subject` is a story ID, `epic`, `simple` (the run of a SIMPLE flow) or
`side-<id>` (a side task). A row of side work holds ids and fixed text only: never
add its brief or its result.

A `stopping` or `stopped` flow takes no command but `flow resume`. So the
`action` of each open problem is `when the flow is stopped, continue it: AP flow
resume --flow <flow>`, and `owner_actions` has this line one time. The facts of
the problems and the missing approvals stay. A flow that ended `incomplete`
keeps its requeue command.

Only a check with the state `passed` is passed. A choice of a timer is no
problem: it is in `without_user`. A report with no `problems` field comes from an
older CLI. It has no `owner_actions` either. Then write "The installed CLI is
older: it gives no problem list." in **Owner actions** and in "Problems". Never
write "None." there. When the flow has a draft final request with a marked list
of problems, take the problems and their actions from that list.

The route lines of the report include each side task (`role` `side-<id>`,
`type` `side`, a fixed `reason`). `side` has one row for each side task of the
flow (empty when there is none). A row holds fixed fields only, never the brief
or the result text:

| Field | Holds |
|---|---|
| `id`, `state` | the task id (`s1`) and its state (`running`, `ended`, `done` or `stopped`) |
| `work` | `kind` (`none`, `worktree` or `dir`), `path`, `repo`, `base`, `base_sha`, `branch` |
| `route` | `host`, `model`, `effort`, `source` |
| `started`, `ended`, `done` | times |
| `result_size`, `secret`, `result_file`, `stale` | size and path of the result, no text |
| `checkout_changed`, `warning` | `warning` is a fixed line, only when the checkout changed |
| `cleaned`, `worktree_removed` | the state of the kept worktree |

A flow adds these fields. `design` is null and `steps` is empty for a SIMPLE
flow:

| Field | Holds |
|---|---|
| `design` | the epic: `path`, `title`, `branch` (`epic/<slug>`), `worktree`, `base`, `pr` (the final pull request) |
| `steps` | one row per story: `id`, `title`, `state`, `depends_on`, `plan`, `branch`, `pr`, `worktree_removed`, `reason`, `sessions` |
| `backlog` | the backlog items of the flow: `finding_key`, `file`, `title`, `worth`, `priority`, `step`, `state` |
| `backlog_pending` | null, or the items that never reached a branch: `folder` (`<flow folder>/backlog/`) and `items` (`finding_key`, `title`, `path`) |
| `questions` | every relayed question: `qid`, `from`, the question, `answer`, `by` (`user`, `agent` or `auto`), `reason`, `waited_min` |

For a COMPLEX flow the Git summary is `epic/<slug>` against the base
branch. A removed run worktree gives `git.worktree_removed: true`; the
commits are empty when its branch is gone too. A flow that stopped before any runner started (at triage or at
the epic) has an empty `sessions` list; the report then comes from the
flow state, the decisions and the questions.

For "what was done", explain and summarize the branch changes. Put the
Summary and Explanation into part 3 of the
layout, without its title. A flow with no code changes uses its plan or its
epic as the target, in short form.

## Pull Request Description

`AP publish` takes it as `--body-file`. Write it before publishing, in the
same Simplified Technical English, short. For "What changed", ask the host
to summarize the branch changes. If there is no matching skill, read the
diff of the main files and summarize it.

```
## Goal
<the task in one or two sentences> · Plan: `<plan path>`

## What changed
<the summarize bullets for the branch>

## Tasks
| Task | Status | Commit |

## Decided without the user
<one line per without_user entry, or "None">

Made by an autopilot run (<session>), <executor> through <router or direct>.
```

Leave out the logs and the model table. A run that did not finish says
which task stopped and why, at the top.

## The Left Line

A complete flow can end with only its final request left. Then write one line
below **Owner actions**, with `pull_request.url` and the `worktree` of the row:

`**Left:** the final pull request <url> and its worktree <path>. Nothing else of the flow is left.`

Write it only when all of these are true:

- `result` is `complete`.
- `pull_request` is set.
- The request is not merged: `merged` of the row below is not true, and nothing
  said that the owner merged it.
- No entry of `problems` has the class `cleanup`.
- Only one `cleanup` row has a `state` that is not `removed`. Its `subject` is
  `epic` or `simple`. Its `branch` is the branch of the final request
  (`design.branch` of an epic, `git.branch` of a SIMPLE flow). Its `worktree` is
  set, and `worktree` is in its `left`.

Write no line when `cleanup` is empty or absent.

## Layout

```
# Autopilot report: <task in a few words>

**Result:** done | partly done | failed | stopped · <branch> · <N> commits · <duration> · `complete` or `incomplete` (`result`; omit when null)
**Owner actions:** one line for each entry of `owner_actions`, none skipped, with its full command or link; "None." when the list is empty
**Left:** only when "The Left Line" permits it
**Epic:** <title> · `<design path>` · `epic/<slug>`, only for a COMPLEX flow
**Pull request:** <link> into <base> (a draft or ready, with `pull_request.reason`) | pushed only: <reason> | not published: <reason>; for an epic: `ready to merge`, or the reason when only the user can act (the last line and the reason of `epic_stage`)
**Worktree:** <path> (kept for review), then what removes it. Only for a run in a new worktree:
  - a flow with a pull request, report with the field `cleanup`: "the driver removes it after the merge"
  - a flow with a pull request, report with no field `cleanup`: run `AP --version`, the CLI is older than 1.3.0.
    A SIMPLE flow gets `AP flow cleanup --flow <flow>` after the merge. An epic gets the upgrade step
    ("Autopilot CLI" in `../../autopilot-setup/references/install.md`) and no clean-up command
  - each other run: `git worktree remove <path>`
**Account change:** <time> · <old> → <new> · <stage>, <stories> · <N> sessions moved; one line for each entry of `switches`, none when the list is empty
**Limit wait:** <waited_min> min · <armed> → <fired> · <reason>; one line for each entry of `waits` ("did not fire" in place of the minutes and the fire time when `fired` is null), none when the list is empty
**Decided without you:** <N> decisions. Review them below.

## 1. Decided without you
| When | Decision | Made by | Why | How to change it |
Every entry of `without_user`, none skipped, oldest first. "Made by":
"autopilot, not asked" for `auto` with the reason `decide = 0`,
"autopilot, no reply in <N> min" for another `auto` (from `waited_min`), "agent,
trivial" for a prompt answered at once (its reason starts with `trivial:`),
"agent" for the agent's other choices and fixes, "autopilot" for supervisor
choices, "model router" for `agrouter` fallbacks, "plan runner" for
`ralphex` limit waits. "Why" is the reason from the entry. When
`recommended` is false, say so ("no recommendation was ready: took the
first option") and mark the row "⚠ review". "How to change it" is one
short action: revise the plan, run the task again, revert a commit.
When the list is empty, write "None. You made all decisions."
An account change can add two lines of "autopilot": `carried the session
files ...` and `exact resume lost: session not on the new account (...)`.
For both, "How to change it" is "nothing to do". Neither is an open item.

## 2. Problems
| Subject | What happened | Tries | Skipped work | State | Action |
One row for each entry of `problems`, none skipped. Subject is the story with
its title, "Epic", "Design", "Flow", or "Side task <id>" for `side-<id>`. "What happened" is `what` with `names`.
"Tries" is `count` and the times of `tries`. "State" is `open`, or `solved`
with `solved_by`. "Action" is `action` for an open problem, and "nothing to do"
for a solved one. When the list is empty, write "None.".

## 3. Goal and what was done
**Goal:** one or two sentences: the task as the user gave it, and the
plan file path.

**What was done:** explain and summarize the branch changes.

### Summary
Short bullets, each with a link to the code.

### Explanation
A diagram of the changes, with a **Note:** under it. Then the important parts,
with links and tables. A small change needs one short part.

Then the plan tasks as a table:
| Task | Status ✓/✗/– | What was done | Model and effort | Chosen by | Minutes | Commit |
Then the review steps as a second table (phases other than "implementing
tasks"):
| Step | Model and effort | Chosen by |

Take every model, effort and "Chosen by" only from `router_log.selections`:
agrouter's own log is the one complete record (the chat lines and `steps`
can miss a step). Match a task by `task`, a review step by `section`. A
step with more than one selection (a retry after a rate limit, a later
iteration) lists each distinct model in time order, for example
"claude-opus-5-5 (high), then claude-sonnet-5-5 (high) after the limit".
"Chosen by" is `how`: agrouter, the config key and file, a run flag, or the
CLI default; a selection with `fallback` says "router fallback" and why.
A step with no selection says "no agrouter selection logged"; never guess
a model. Only when `router_log.found` is false (no agrouter, or no log
file) take the models from `task_log` and `steps`, and say once
"models from the runner output: agrouter log not found".

Take Status, Minutes and Commit from each run session's `task_log`. "What
was done" is `did` and `changes` (shorten to one line), or `about` with
"not finished" for a task that did not end.

For a COMPLEX flow, first give the stories as a table from `steps`:
| Story | State | Plan | Pull request | Depends on |
Name each story with its ID and title (`Story 3: UserService`). Then give
the task table of each story under a line `**Story 3: UserService**`.

After the task tables, give these items. In each table, Story is the `story`
("Epic" for `epic`).

When `pull_request` is set, say if it is a draft or not, with its `reason`. For
`draft` null, say that the driver does not know the draft state.

When `no_request` is set, name its `branch` and give its `reason`. Its `step`, when
it is set, is also in `owner_actions`.

When `conflicts` is not empty, add this table. The second column is "resolved"
or "not resolved".
| Story | Conflict |

When `ci_retries` is not empty, add this table. A null `result` is "no runner
took it".
| Story | Job | Commit | Tries | Result |

When `checks` is not empty, add this table. State is the `state`; call only the
state `passed` passed.
| Story | Check | State | Required |
When `checks_unread` is true, say that the driver did not read the checks.

When `no_external_review` is not empty, name each of these runs with its story (or
its session when `story` is null) and its `reason`. Such a run had one check fewer.
An older CLI has no such field: then name each `review-skipped` line that you got.

When `required_left` is not empty, add this table. An entry with the state
`approval` is a missing approval.
| Story | Missing item | State |

When `cleanup` is not empty, add this short table, one row for each entry.
| Work | Made for | Removed | Merged | State |
Work is the subject, as in "Problems", with the `branch`. Made for is
`made_for`: why the flow made it. Merged is "yes", "no" or "not known"
(`merged` is null). State is "removed", "kept" or "the result of the flow".
Removed names the parts that are gone:
- a `removed` row: the worktree with its path (when the row has one) and the
  local branch
- a `kept` or `deliverable` row: the parts in `left` remain. Name the worktree
  only when the row has one and `left` does not name it. Name the local branch
  only when `left` does not name it. With no part to name, write "nothing"
Do not call a remote branch removed only because `left` does not name it. A row
can have only the remote branch left.

Each worktree or branch that stays is in "Problems", with its reason and the
step of the owner (for a `done` or stopped flow). The only exception is the
expected final work: the branch of the recorded final request that the request
still needs, before its merge. Give its `reason` in State.

## Decision models
One row for each entry of `decision_starts`, oldest first:
| Event | Story | Model | Effort | Chosen by |
Event is the `event`, and Story is the `story` ("flow" when it is null).
Model and Effort are the values of the entry (`host default` is already
text there). "Chosen by" depends on `source`: "agrouter" for `agrouter`
(a `reused` start says "agrouter, same route as the first start"); "host
default, because agrouter failed" and the `reason` for `default`; "rule (no
router in this repository)" for `rule`; "the `[decision]` model of the autopilot config" for `config`. A `default` start also sent one `⚠`
line to the chat, so it is no surprise to the user. When the list is empty,
write "None. No decision model started."

## Backlog items added
One line per item of `backlog`: `- [<title>](<file>) (<worth>, <priority>)`,
with the story when it has one. When the list is empty, write "None."
When `backlog_pending` is set, add one line for each of its `items`:
`- <title>: still pending, not in any branch`. Then give its `folder`
once. A pending item is in "Open items" too.

## 4. Open items
Only items that need the user: failed or skipped tasks, a missing key, tests
that do not pass, sessions that are still alive, sessions that an account
change left `blocked`, `held`, `failed` or `long-limit` (an entry of
`switches`). Do not repeat a row of "Problems" or a line of **Owner actions**.
Then one to three next steps (for example: review the branch and open a PR).
When nothing is open, write "None." and give the one next step.
```

Do not add other sections. A part of the Explanation that needs a heading gets
`####`. A problem that autopilot solved is a row of
"Problems" with the state `solved`. Routine restarts need only a count in the
**Result** line when there are any. Give the executor and models used
only in the task and step tables and in the "Decision models" section.

## Delivery

- Show the report in the chat.
- Save it as `report.md` in the run session directory (or the plan session
  when no run happened) and give the path. Offer once to copy it into the
  repository (for example next to the plan in `completed/`); do not commit
  it unasked.

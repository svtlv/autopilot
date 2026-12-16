# Story 10: The Terminal Flow

## Overview
Add `autopilot flow start --watch` and `autopilot flow watch --flow <id>`. A terminal watcher does what the chat does in the skill. It asks the triage and review questions, shows progress, and prints the final report with the pull request. It uses the same question queue, the same conductor and the same watcher lease as chat.

The watcher reuses `flowwatch.flow_next`, the code that `flow next` runs. It does not start a `flow next` subprocess. `flow next --json` and `question answer` stay unchanged.

Rules this plan settles (the answer to open question 10 and the lease rule of the story):

| Topic | Decision |
|---|---|
| How the watcher polls (open question 10) | A poll thread calls `flow_next` in a loop, in the same process. Each call blocks up to `TERM_POLL_S` and checks the queue each second (`flowwatch.POLL_S`, unchanged). A finding ends the call at once. The main thread reads terminal input at the same time, so the poll goes on while the prompt waits. The proposed default said "each few seconds". A longer block does the same work and starts the call less often. |
| The block time | `termwatch.py` reads `TERM_POLL_S` from the new variable `AUTOPILOT_TERM_POLL_S` (default 30 s), the way `flowwatch.py` reads `AUTOPILOT_FLOW_POLL_S`. Task 8 documents it in `driver.md` next to `AUTOPILOT_FLOW_POLL_S`. |
| Who holds the lease | The lease owner of a terminal watcher is `terminal:<pid>`. The lease (`watcher.json`) sets no tab and no agent, so no wake line is ever typed into the terminal. `chataccount.record_chat` is skipped for it. |
| `flow.json` owner and targets | A terminal attach does not call `take_over`: it never writes `owner`, `tab` or `agent` of `flow.json`. The chat that started the flow stays the owner, so `chataccount.flows_of_chat` and the Stop hook still find the flow. After `Ctrl+C` the lease ends and the idle watchdog wakes that chat, as it does for any flow with no watcher. A flow that started in a terminal has no owner and no target, so the watchdog wakes nobody. A chat that attaches later runs `flow next`, and `take_over` then rewrites the owner and the targets as today. |
| Attach (`flow start --watch`, `flow watch`) | It takes the lease from any holder at once, as `flow next` does today. A live holder gets a one-line notice. The older watcher stops at its next check (at most 1 s). Two terminals follow the same rule: the newer one wins. |
| Same lease | Two leases are the same only when the `pid` and the `owner` are equal. `watch.superseded` compares the `pid` only, so `flowwatch` also compares the owner (`termlease.same_lease`). Then a chat call and a terminal call in one process (the unit tests) still see each other. |
| Poll after attach | A poll never takes the lease. Before each call (`keep=True`) the watcher checks that the lease is still its own (`same_lease`). If not, it returns `taken`. So a chat call between two polls is not undone. |
| Stop a call | `flow_next` takes an optional `stop` (a `threading.Event`). The call checks it at the start of each loop turn (each second) and again under `watch_lock` before its final write. When it is set, the call returns `None` and writes nothing: no `watcher.json`, no report and no cursor move. The main thread sets `stop`, joins the poll thread, and only then ends the lease. |
| Takeover seen by the watcher | The terminal prints who took over (chat or another terminal) and `autopilot flow watch --flow <id>` to take it back. It stops polling, answers nothing, and ends with exit code 0. |
| Takeover seen by chat | `flow next` of the replaced chat prints the existing line "a newer watch took over; nothing to report" and, for a terminal holder only, a second line that names the terminal and says to run `flow next --flow <id>` to take it back. The orchestrator reference tells chat to stop the loop on this line. JSON output is unchanged. |
| Answer recorded once | The watcher checks the lease before it answers. The queue lock and `same_answer` make a late second answer a no-op or an "already answered" line. |
| `Ctrl+C` | It closes the watcher only. The main thread sets `stop` and joins the poll thread. Then, under `watch_lock`, it ends the lease (`pid` null, `ended` set) only when the lease is still its own. It prints how to reattach and exits 0. The flow continues. |
| Triage in the terminal | A flow with no kind gets the triage question from the watcher: same text, options, reason and `--decision triage` as in `orchestrator.md`. It recommends "One story", because no model judges the task here. The answer calls `flowcmd.set_kind`. A refused `complex` prints the refusal and leaves the flow pending. The queue is the source of truth (see "Triage rule" below). |
| Triage rule | `triage_step(flow)` reads the triage items of the queue (`decision == 'triage'`) before it asks. (1) An open item: show it, and do not add another. (2) A closed item with an answer: map the answer to `simple` or `complex` and call `set_kind` once, only while the flow kind is still `pending`. It covers an answer by the terminal, by chat, by a newer terminal, an expiry (`by: auto`, the recommended "One story") and a stop or `Ctrl+C` after the answer but before `set_kind`. (3) No item at all: add the question. A refused `complex` closes its item. A later `flow watch` reads that item, prints the refusal again and asks nothing new. The user repairs the cause, or runs `autopilot flow kind --flow <id> --kind simple`. |
| Typed input | A typed line goes to the `qid` that the watcher printed last, not to the head of the queue. With no question open, the line is dropped and the watcher prints "no question is open". If the head changed after the print, the reply meets the old `qid`: the queue says "already answered" or "stale", the watcher prints one line, and the new question prints at the next event. The reader thread is a daemon. A `done` or `stopped` end, `Ctrl+C` and a takeover never wait for it: they do not join it, and a blocked `readline` ends with the process. |
| `--watch` with `--plan` | It passes the kind `simple`. The flow starts at the plan step. `--plan` alone, without `--watch`, still enters triage. `--watch --plan` with `--kind complex` is an error. |
| Expiry | `questions.shown(qid)` runs when the watcher prints the question. This is the `question shown` event: the timer starts there. The watcher prints the deadline time and the recommended answer. When the queue takes the answer (a `closed` item with `by: auto`), the watcher clears the prompt line, prints the answer taken and goes on. |
| End | A report with `done`, or a stopped flow, prints the final report and ends the watcher. Exit code: 0 for done, 1 for stopped. `mark_flow` runs after the report. `flow watch` on a finished flow prints the report again. |
| Terminal report | The driver prints it from a fixed template (`termreport.render`), with no model call. So it is not an "explain and summarize" report of the host. It keeps the content rules of the "Final report" in `report.md`: "Decided without you" first, then the goal and what was done, in ASD-STE100. Task 8 adds it to the "Final report" row of "Reports for the User" and to `REPORTS` of the layout test. |

```
terminal            poll thread (flow_next, keep=True)      queue / conductor
  |                        |                                      |
  | typed line ──┐         |── question, updates, closed ◄────────|
  | (stdin thread)│        |                                      |
  v               v        v                                      |
 main thread: one event queue ── print, shown(qid), answer_reply ─►|
```
**Note:** two helper threads feed one event queue. The main thread prints and answers. So a typed line and a queue event never block each other.

## Context
- Files involved:
  - `cli/autopilot_driver/flowwatch.py` (`flow_next`, `watch_lock`, `take_over`, `cmd_flow_next`), `flows.py` (`watcher_state`, `QUIET_STATES`), `watch.py` (`superseded`, `lease_live`)
  - `cli/autopilot_driver/questions.py` (`add`, `shown`, `answer_reply`, `extend`, `poll`), `qshow.py` (`plain_form`, `parse_reply`)
  - `cli/autopilot_driver/flowcmd.py` (`cmd_flow_start`, `set_kind`), `flowdone.py` (`mark_flow`), `report.py` (`cmd_report`), `chataccount.py` (`record_chat`), `cli.py` (parsers)
  - `plugin/skills/autopilot/references/driver.md` (Code Layout), `orchestrator.md` ("Watch the Flow", "Start the Flow"), `plugin/README.md`, `README.md`, `AGENTS.md`
  - `tests/autopilot_endtoend.py` (`EndToEnd`: real Git, bare remote, fake runner and fake gh), `tests/test_autopilot_flowwatch.py`, `tests/test_autopilot_questions.py`, `tests/test_autopilot_layout.py`, `scripts/run_tests.py`
- New files: `cli/autopilot_driver/termlease.py`, `termreport.py`, `termwatch.py`, `termcmd.py`; `tests/test_autopilot_termlease.py`, `test_autopilot_termwatch.py`, `test_autopilot_termflow.py`
- Related patterns:
  - Keep to the standard library, Python 3.9 syntax, and no import cycles.
  - Write state only through the `common` helpers.
  - Add each module to the Code Layout of `driver.md` at its import level.
  - Add the integration test file to `INTEGRATION` in `scripts/run_tests.py`, with its reason.
  - A driver module names no host variable. Each module imports its names the way its neighbors do.
  - Tests patch a name in the module that looks it up.
- Dependencies: story 7 (standalone CLI) is merged. No new external dependency.
- Rule for every task: a test uses its own new folder from `mktemp -d` (Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. It imports `tests/autopilot_fence.py`, and uses `tests/autopilot_ready.py` and `tests/autopilot_route.py` where the AGENTS.md isolation list says so.
- Side issues: fix a small one inside the scope now. Record any other real issue as one file in `docs/backlog/` (format in `docs/backlog/README.md`) with one index line. Do not fix it.

## Development Approach
- **Testing approach**: Regular (code first, then tests), task by task.
- Complete each task fully before moving to the next.
- Unit tests of the watcher run in one process. They use a fake input source, a fake output stream and a fake clock. The clock moves through the way `tests/test_autopilot_questions.py` already moves the time of the queue. A test never replaces `time.sleep` itself.
- The end-to-end tests use `EndToEnd` with the fake runner. They set `AUTOPILOT_LAUNCH_METHOD=popen` and `AUTOPILOT_WAKE=off`, and unset the `ORCA_*` variables.
- The interrupt in the main test is a `KeyboardInterrupt` that the fake input source raises. This keeps the test portable to Windows. One extra POSIX-only test sends a real SIGINT to a `flow watch` process.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**
- After each task run only the test files of the changed modules (`python3 -m unittest tests.test_<module>`). Run the unit run once in the verify task.

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The lease rule and the terminal owner

**Files:**
- Create: `cli/autopilot_driver/termlease.py`
- Modify: `cli/autopilot_driver/flowwatch.py` (and `hooks.py` or the watchdog only when the check of the owner finds a fault)
- Create: `tests/test_autopilot_termlease.py`

- [x] `termlease.py` holds `owner_id()` (`terminal:<pid>`), `is_terminal(owner)`, `same_lease(held, me)` (equal `pid` and equal `owner`), `holder(flow)` (kind `chat` or `terminal`, owner, live) and `takeover_text(flow, who)` with the printed lines. It imports `common` and `flows` only.
- [x] Give `flow_next` the keyword arguments `owner=None`, `keep=False` and `stop=None` (a `threading.Event`). With an owner, it uses `(owner, None, None)` instead of the host session id, tab and agent. It skips `chataccount.record_chat` for a terminal owner (also in the `login.changed()` branch).
- [x] A terminal owner does not call `take_over`: it writes only the lease (`watcher.json`) and never `owner`, `tab` or `agent` of `flow.json` (see "`flow.json` owner and targets" in the Overview). Read the Stop hook (`hooks.py`) and the idle watchdog wake first. Check how they judge a lease with an owner that is not the chat. If the hook or the wake would act wrongly on a `terminal:<pid>` lease, fix it now inside this task. (Found and fixed: the Stop hook asked the chat for update lines that only the terminal showed, so a terminal writes no `to-post.json`. The desktop notice of a flow with no chat now names `autopilot flow watch`.)
- [x] Compare leases with `termlease.same_lease` (pid and owner) in `flow_next` and in `holds_watch`: the loop check, the final block and the `login.changed()` branch use one helper in `flowwatch.py` that calls `watch.superseded` and then the owner comparison. For two real processes the result is the same as before. `watch.py` stays unchanged.
- [x] With `keep=True`, under `watch_lock`, a lease that is not the own one (`same_lease` is false) and is held by a live process returns a `TAKEN` result and writes nothing. The defaults keep the exact behavior of `flow next` for chat. (Done also for a lease of another owner that ended: the watch of a chat ends with each report, and "Poll after attach" says that it is not undone.)
- [x] With `stop` set: the call checks it at the start of each loop turn and again under `watch_lock` before the final block. It returns `None` and writes nothing: no `watcher.json`, no report, no cursor move, no `record_chat`. A call that was not given `stop` behaves as before.
- [x] In `cmd_flow_next`, after the existing "a newer watch took over; nothing to report" line, print one more line only when `termlease.holder` says the new holder is a terminal. The JSON output and all other text stay as they are.
- [x] Tests (unit, temp state folder): attach takes the lease from a live chat; a poll with `keep=True` does not take it back; a chat `flow_next` between two polls makes the next poll return `TAKEN`; a replaced chat call returns `None` and prints the extra line only for a terminal holder; the chat path and `--json` output are byte-for-byte as before; a terminal owner writes no tab, no agent and no chat account record.
- [x] Tests for the same-process case: the chat call and the terminal call run in one test process, with the same pid and different owners (`terminal:<pid>` and a fake host session id). The blocked terminal call returns `None` or `TAKEN` after a chat `flow_next` took the lease. The blocked chat call returns `None` after the terminal attach. `holds_watch` is false for the replaced one.
- [x] Tests for `stop`: set it while a call blocks with a question not yet open; the call returns `None` within one poll turn, `watcher.json` is not rewritten (compare bytes before and after, with a lease that a second owner wrote after the stop), and the cursor files do not change. Set it while a report is ready: no report is shown and no cursor moves.
- [x] Tests for the owner and the targets: after a terminal attach, `owner`, `tab` and `agent` of `flow.json` are the same as before, and `chataccount.flows_of_chat` of the first chat still lists the flow. After the lease ends (as `Ctrl+C` does it), the idle watchdog wake goes to the targets of the first chat (a fake `wake.deliver`); for a flow with no owner it goes nowhere. A later chat `flow next` takes the lease and rewrites the owner and the targets.
- [x] Run `tests.test_autopilot_termlease` and `tests.test_autopilot_flowwatch` - must pass before task 2

### Task 2: The start refactor, the `--watch` flags and the report data

**Files:**
- Modify: `cli/autopilot_driver/flowcmd.py`, `cli/autopilot_driver/report.py`, `cli/autopilot_driver/cli.py`
- Modify: `tests/test_autopilot_flowcmd.py`, `tests/test_autopilot_report.py`

- [x] Split `cmd_flow_start` into `begin_flow(args)`, which returns the result dict, and the existing command, which emits it. The gate checks and their order stay the same. Move the plan-file check into `begin_flow`.
- [x] `begin_flow` and `report_data` raise `FlowError` where the old code called `die()` (the plan-file check, the empty task, the missing git repo, `no sessions for flow …`). `die` raises `SystemExit`, which must not end a watcher. The command wrappers `cmd_flow_start` and `cmd_report` convert the `FlowError` into the same `die(...)` call with the same text, so their output and exit code stay the same. (An open setup item still ends the command in `gate`, before a watcher or a flow exists. An unknown session id ends `report` in `session_dir`: `cmd_report` finds the folder and gives it to `report_data`.)
- [x] Add `--watch` to `flow start` and the `watch` subcommand (`--flow` required) to `flow` in `cli.py`. Both call `flowcmd.cmd_flow_watch` and the `--watch` branch of `cmd_flow_start`. In this task `cmd_flow_watch` is a stub in `flowcmd.py` that calls `die('flow watch is not ready yet')`, and the `--watch` branch of `cmd_flow_start` does the same, so the command list tests pass and no other file is needed. Task 5 creates `termcmd.py` and replaces both stubs. (The layout test needs each command in `driver.md` at once, so the `flow watch` row and the `--watch` text are there now.)
- [x] `--watch` rules in `begin_flow`: with `--plan` it sets the kind `simple`; with `--plan` and `--kind complex` it ends with an error; with no kind and no plan it leaves the flow in triage. Without `--watch`, nothing changes (`--plan` alone enters triage). (Also done: a start with `--watch` records no `owner`, `tab` or `agent`, see "`flow.json` owner and targets" in the Overview. Else the watchdog types a wake line into the shell of the user.)
- [x] Split `cmd_report` into `report_data(flow, session=None)`, which returns the dict, and a command that emits it. Output stays identical.
- [x] Tests: `begin_flow` result and `cmd_flow_start` output are unchanged for the old arguments; `--watch --plan` gives kind `simple` and stage `plan`; `--watch` alone gives kind `pending`; `--watch --plan --kind complex` is refused before any flow folder is made; `report_data` equals the old report output; a bad plan file, an empty task, a missing git repo and a flow with no sessions make `begin_flow` and `report_data` raise `FlowError` (no `SystemExit`), and the two commands print the old error text and exit code.
- [x] Run `tests.test_autopilot_flowcmd`, `tests.test_autopilot_report`, `tests.test_autopilot_cli` - must pass before task 3

### Task 3: The final report for the terminal

**Files:**
- Create: `cli/autopilot_driver/termreport.py`
- Create: `tests/test_autopilot_termwatch.py` (first test class)
- Modify: `cli/autopilot_driver/report.py` (the name `COMMITS_SHOWN`), and the Code Layout rows in `driver.md` and `plugin/README.md`

- [x] The terminal report is a fixed template that the driver prints, with no model call. It is not the "explain and summarize" report of the host (see "Terminal report" in the Overview). It keeps the content rules and the order of the "Final report" in `report.md`. Task 8 adds the link and the table entries.
- [x] `render(data)` turns `report.report_data` output into plain text. Order: "Decided without you" (from `without_user`) first; then the goal (task) and what was done (the git summary, the sessions, and for an epic the `design` line and the stories table); then the pull request link (`git.published`, `steps[].pr`, `design.pr`) and the pending backlog items. (The report data has no task and no flow state, and the output of `report` stays as it is. So `render(data, info=None)` also takes flow.json. One answer can be in the flow log and in the session log: it prints once.)
- [x] `render` has no chat-only instruction. Text is short plain English, one line per decision. (Also done: `plain` takes out each control character, as titles and reasons come from the repository and from models.)
- [x] Tests: a fixture report data with decisions taken by `auto` and `agent` lists them first; the pull request URL of a simple flow and of an epic is printed; a report with no decisions says so; nothing in the text tells a chat to do a step.
- [x] Run `tests.test_autopilot_termwatch` - must pass before task 4

### Task 4: The watcher core

**Files:**
- Create: `cli/autopilot_driver/termwatch.py`
- Modify: `cli/autopilot_driver/flowtext.py`, `flowwatch.py` (`end_watch`), `termlease.py` (`lost`), `termreport.py` (`safe`), `flowcmd.py` and `recover.py` (`answered_kind`), and the Code Layout rows in `driver.md` and `plugin/README.md`
- Modify: `tests/test_autopilot_termwatch.py`, `tests/test_autopilot_layout.py` (the standard module `queue`)

- [x] `Watcher(flow, source, out, poll_s)` has three parts: a poll thread that loops over `flow_next(flow, poll_s, owner=termlease.owner_id(), keep=True, stop=self.stop)`; a reader thread that turns each input line into an event (`source` is `sys.stdin` by default and a fake in tests); and a main loop that handles one event queue. The first call attaches (`keep=False`). Later calls keep. `TERM_POLL_S` is read in `termwatch.py` from `AUTOPILOT_TERM_POLL_S`. (The poll thread waits after each report until the main loop handled it. Else its next call finds the question not shown yet and reports it again. It holds no lock in that time.)
- [x] The reader thread is a daemon. The watcher never joins it. A typed line goes to the `qid` printed last; with no question open it is dropped with one line; a reply that meets a changed head prints the queue answer ("already answered" or "stale") in one line (see "Typed input" in the Overview). A `done` or `stopped` end, an interrupt and a takeover return at once, with the reader still blocked in `readline`.
- [x] The poll thread is not a daemon: the watcher sets `stop`, then joins it (it ends within one poll turn). The poll thread never writes after `stop` is set (see "Stop a call" in the Overview).
- [x] A report with a `question`: call `questions.shown(qid)` once (it is the `question shown` event), print its text, the deadline time and the recommended answer, and print a "reminder" line for a due reminder. A replayed question prints again and starts no new timer.
- [x] A typed line goes to `questions.answer_reply(qid, line, by='user')`. An unclear reply prints the reason and the form. `wait` extends the timer. Before it answers, the watcher checks the lease; a lost lease drops the line. A "question is answered" error prints one line and is no failure.
- [x] A `closed` item with `by: auto` clears the prompt (a carriage return and clear-line only on a TTY), prints the answer taken and the minutes waited, and goes on. A stale or cancelled question prints one line.
- [x] Updates, `steps_changed`, `lost` and `lapsed` print as lines, with the recovery command for a lost session or conductor. (The lines come from `flowtext.news_lines`, which `flow next` uses too. Also done: a switch of the account and a wake-up print, with `autopilot` in place of `AP`.) A `closed` question that the user answered prints nothing twice.
- [x] Triage: `triage_step(flow)` follows "Triage rule" of the Overview. It reads the triage items of the queue (`decision == 'triage'`). An open item is shown as it is. A closed item with an answer is mapped to `simple` or `complex` and passed to `flowcmd.set_kind` once, only while the flow kind is `pending` (the answer text is the reason). With no item, it adds the question with the same text, options, reason and `--decision triage` as `orchestrator.md`, recommending option 1. A refused `complex` prints the refusal and the commands to repair it (`flow kind --flow <id> simple`), and ends with the flow still pending and the item closed. (The watch ends with exit code 1. The command needs the flag: `flow kind --flow <id> --kind simple`. Also done: a stop between the kind and the start of the conductor is repaired by the next watch, with `flowcmd.interrupted_start`.)
- [x] Takeover: `TAKEN` or `None` from `flow_next` stops the poll thread and the watcher. It prints who took over and `autopilot flow watch --flow <id>`, and answers nothing after that. A call counter of the poll thread must stop growing. The `stop` event ends a call that is still blocked, so no late call writes `watcher.json`, the report or the cursors.
- [x] Interrupt: `KeyboardInterrupt` in the main loop sets `stop`, joins the poll thread, then ends the lease under `watch_lock` only when it is still the own one (`same_lease`), prints how to reattach, and returns 0. End of input prints one line and the watch goes on (the queue answers at the deadline).
- [x] Final state: when a report says `done` or the flow is stopped, print `termreport.render(report_data(flow), load_flow(flow))`, run `mark_flow`, stop the threads and return 0 or 1.
- [x] Tests (in-process, temp state folder, fake queue records and fake clock): the triage question is asked, answered and records the kind; the question text is printed and the timer starts at `shown`, not at `add`; an expiry with no input clears the prompt and prints the answer taken; a chat `flow_next` takes the lease with a question open (the fake chat has its own owner id, so the owner differs from `terminal:<pid>` although the pid is the same), the poll count stops and the watcher ends with the takeover text; the terminal takeover from a live chat call stops the chat call (`None`), in both directions, and the answer log holds the answer once; an interrupt ends the lease and the flow state is unchanged; an interrupt while the poll call blocks leaves a lease that a chat took just before untouched, and no report and no cursor change come from the stopped call; end of input keeps watching; a typed line with no question open is dropped with one line; a `done` end returns while the fake input still blocks.
- [x] Triage tests: a triage question that expires closes `by: auto`, and the watcher sets the kind `simple` once; a triage question answered by chat (or by a second terminal) is read from the queue and sets the kind once, with no second question; a stop after the answer and before `set_kind` (the item is closed, the kind is `pending`): the next watcher calls `set_kind` and adds no question; a refused `complex` leaves the flow pending, and the next `flow watch` prints the refusal and adds no question.
- [x] Run `tests.test_autopilot_termwatch`, `tests.test_autopilot_questions`, `tests.test_autopilot_flowwatch` - must pass before task 5

### Task 5: The commands

**Files:**
- Create: `cli/autopilot_driver/termcmd.py`
- Modify: `cli/autopilot_driver/cli.py`, `cli/autopilot_driver/flowcmd.py`, `termwatch.py` (the attach line, the first call), `termlease.py` (`attach_text`), and the Code Layout rows in `driver.md` and `plugin/README.md`
- Modify: `tests/test_autopilot_cli.py`, `tests/test_autopilot_termwatch.py`, `tests/test_autopilot_flowcmd.py` (the stub test is gone)

- [x] `cmd_flow_start` with `--watch` runs `begin_flow`, prints a short header (flow id, kind, state folder) instead of JSON, then starts the watcher. A pending flow gets the triage question first.
- [x] `cmd_flow_watch` loads the flow (`require_flow`), attaches (it prints one line when it took the lease from a live holder), runs `triage_step` when the flow is pending (it asks only when the queue has no triage item, see "Triage rule"), and starts the watcher. A finished flow prints the final report and returns 0. (A stopped flow returns 1, see "End" in the Overview. `Watcher.start` prints the attach line, as a finished flow and a refused epic take no lease. Also done: the first call of the poll thread returns at once. Else a flow with no news showed an empty screen for `TERM_POLL_S`.)
- [x] (Note from Task 4: `Watcher(flow).run()` gives the exit code. It prints the report of a finished flow and runs the triage step itself, so the commands add only the header and the takeover line. `termwatch` imports `flowcmd`, so `flowcmd` cannot import `termcmd`: the layout test refuses a cycle, also inside a function. Let `cli.py` call `termcmd`.) Replace the two stubs of Task 2 in `flowcmd.py` (`cmd_flow_watch` and the `--watch` branch) with calls to `termcmd`. (Done in `cli.py`: both parsers call `termcmd`, and `termcmd.cmd_flow_start` with no `--watch` calls the command of `flowcmd`.) Convert a `FlowError` or `LockTimeout` into `die(...)` as the neighbor commands do.
- [x] Tests: the parsers accept the new flags and subcommand; `flow watch` on an unknown flow ends with an error; `flow watch` on a finished flow prints the report; `flow watch` on a pending flow with no triage item asks the question, and with a closed triage item asks nothing; `flow start --watch` prints no JSON.
- [x] Run `tests.test_autopilot_cli`, `tests.test_autopilot_termwatch`, `tests.test_autopilot_flowcmd` - must pass before task 6

### Task 6: End-to-end tests with the fake runner

**Files:**
- Create: `tests/test_autopilot_termflow.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`, with the reason)
- Modify: `cli/autopilot_driver/conductlaunch.py` (a thread waits for a conductor that is a child process)

- [x] The watcher runs in the test process, with a fake input and a fake output. It gets the state folder, the fence variables, `AUTOPILOT_LAUNCH_METHOD=popen` and `AUTOPILOT_WAKE=off` through `mock.patch.dict(os.environ, self.env)` (the dict that `EndToEnd` passes to its subprocesses), and `tests/autopilot_fence.py` and `tests/temp_home.py` are imported first. The `ORCA_*` variables stay unset. The conductor and the fake runner run as subprocesses with `self.env`. A fake clock in the test process does not reach them. So only the queue sweep of the watcher takes the expiry. The test patches `time` in the module that looks it up (`questions`, or `flowwatch.time`), the way `tests/test_autopilot_flowwatch.py` does. It does not replace `time.sleep`.
- [x] On `EndToEnd` (real conductor through `popen`, fake runner, fake gh, bare remote): start a flow with `--watch` and no plan; the triage question shows; type the answer "1" in the terminal; the plan and implement questions appear and are answered the same way. Raise the interrupt; the watcher returns 0 and the flow state stays `active`. (The run then asks for free text, which has no default. So the flow waits for the user at the interrupt, and the test has no race with the end of the run. The cases use `ScenarioCase` of `test_autopilot_simple_scenario`, which is `EndToEnd` with the fake runner and model of a SIMPLE flow.)
- [x] Reattach with `flow watch`, wait for the end, and read the final report with the pull request URL of the fake gh. `mark_flow` has run.
- [x] A flow started with `--watch --plan <file>` shows no triage question, and its first stage is `plan`.
- [x] A question that expires with a fake clock, started at `question shown`, clears with no input and shows the answer taken.
- [x] With a question open, a chat `flow next` takes over: the terminal poll count stops and the watcher prints the takeover. The reverse: a terminal `flow watch` stops a live chat call. In both runs the decision log holds one answer line for the question.
- [x] One POSIX-only test (skipped on Windows) starts `flow watch` as a subprocess, sends SIGINT, and checks exit code 0, an ended lease and a running flow. Keep its input open (a pipe): the test then also covers a blocked reader thread at the end of the process.
- [x] (Found and fixed: with the plain start, the conductor is a child of the terminal. A dead child that nobody waits for still looks alive to the watchdog, so no new conductor starts while the terminal watches. `conductlaunch.start` now waits for it in a thread, and one test checks this.)
- [x] Run `tests.test_autopilot_termflow` and `tests.test_autopilot_layout` - must pass before task 7

### Task 7: Verify acceptance criteria

- [x] run the unit run: `python3 scripts/run_tests.py` (796 tests in 79 files, 0 failed, 3 skipped for their platform or environment.)
- [x] run the test files `test_autopilot_termflow` and `test_autopilot_flowwatch` alone (they are in `INTEGRATION` and test the changed code). Run `test_autopilot_conductor_simple` too: it is a unit-run file, not an integration file, and it tests the SIMPLE start that `begin_flow` now serves (6, 5 and 2 tests pass.)
- [x] run `python3 scripts/validate_plugins.py`
- [x] do not run `scripts/trace_home_reads.py`: it runs `--all`, and this story changes no config reader and no fence. The new test files import `tests/autopilot_fence.py`, and the unit run checks that they do (Not run. The check is `TestFence.test_each_autopilot_test_module_has_the_fence`.)
- [x] check each "Done when" line of the story against a named test (See the table below.)
- [x] check that `flow next --json` and `question answer` output did not change (the existing tests pass with no edit) (`test_autopilot_flowwatch.py`, `test_autopilot_questions.py`, `questions.py` and `qshow.py` have no change. Also, the driver of the base commit and this driver ran the same 17 commands on two copies of one state. The output and the exit codes are equal, apart from the time stamps.)

The "Done when" lines of the story and their tests (`TerminalFlow` in `tests/test_autopilot_termflow.py`):

| Done when | Test |
|---|---|
| Start with `--watch`, answer in the terminal, interrupt, reattach with `flow watch`, read the final report | `test_a_task_goes_to_its_request_also_after_an_interrupt_and_a_new_watch`; a real SIGINT: `test_ctrl_c_ends_the_watch_process_while_its_input_is_open` |
| `--watch --plan` shows no triage question | `test_a_plan_file_needs_no_triage_and_an_expired_question_goes_on` |
| A question expires on a fake clock from `question shown`, clears with no input and shows the answer taken | the same test; in one process: `Asking.test_a_question_with_no_reply_clears_the_prompt_and_shows_the_answer` in `test_autopilot_termwatch.py` |
| A chat takeover stops the polls of the terminal (a call count), with one answer | `test_a_chat_takes_the_flow_over_from_the_terminal` |
| A terminal takeover stops the chat, with one answer | `test_a_terminal_takes_the_flow_over_from_a_live_chat` |

### Task 8: Update documentation

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `plugin/skills/autopilot/references/orchestrator.md`, `plugin/skills/autopilot/references/report.md`, `plugin/README.md`, `README.md`, `AGENTS.md`, `tests/test_autopilot_layout.py`

- [x] `driver.md` (`termlease` is there since Task 1, `termreport` since Task 3 and `termwatch` since Task 4 and `termcmd` since Task 5, also in the module table of `plugin/README.md`; the layout test needs each module at once; the rows `flow start` and `flow watch` have a short text since Task 5: complete it): add `termlease`, `termreport`, `termwatch` and `termcmd` to the Code Layout diagram and table at their import level (the layout test checks them); describe `flow start --watch`, `flow watch`, the lease rule, the `stop` argument of `flow_next`, the triage rule and the exit codes. Document `AUTOPILOT_TERM_POLL_S` (default 30 s, read in `termwatch.py`) next to `AUTOPILOT_FLOW_POLL_S`. (`driver.md` had no row for `AUTOPILOT_FLOW_POLL_S`, so "Test-Only Hooks" now has both, and one test compares the defaults with the code.)
- [x] `driver.md`: add the part "### The Terminal Flow" with a link to "Reports for the User" in `report.md`. It says that the terminal report is a fixed template with no model call, and that it keeps the content rules of the "Final report".
- [x] `report.md`: add `driver.md` to the "Made in" cell of the "Final report" row of the table in "Reports for the User". In `tests/test_autopilot_layout.py`, add `('driver.md', '### The Terminal Flow')` to the "Final report" entry of `REPORTS`.
- [x] `orchestrator.md` ("Watch the Flow"): when `flow next` says a terminal took over, stop the loop and say how to take it back. Do not add a new guarded `.md` file. (One test compares the rule with the text of `termlease.takeover_text`.)
- [x] `plugin/README.md` and `README.md`: one short "terminal path" paragraph with the two commands.
- [x] `AGENTS.md`: one rule for `autopilot_driver/`: a terminal watcher holds the watcher lease with the owner `terminal:<pid>`, sets no tab and no agent, never writes the `owner`, `tab` or `agent` of `flow.json`, and a new path that reads the watcher owner must treat it as a watcher with nobody to wake.
- [x] Run `tests.test_autopilot_layout` and `tests.test_agents_md` - must pass (140 tests pass. The unit run passes too: 798 tests, 0 failed, 3 skipped.)

## Post-Completion
- The plugin text change in `orchestrator.md` names a command that exists only in the new CLI. Story 14 raises the minimum CLI version and bumps the plugin version; this story changes no version.
- Manual check by the owner: run `autopilot flow start --watch --task "..."` in a real terminal with a real runner, press `Ctrl+C`, and reattach with `autopilot flow watch`.

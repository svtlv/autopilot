# Story 1: Keep the bus log and post the driver facts

## Overview

**Goal.** The driver keeps one message log for all autopilot runs on one computer. It posts what each story does. The owner reads it and posts in it with `AP bus`.

**Non-goals.** These belong to later stories of the epic.

- No outbox, shim, agent command or agent rules (story 3).
- No `AUTOPILOT_AGENT` mark and no terminal check for `AP bus say` (story 3).
- No overlap message and no file refresh while a session works (story 2).
- No facts of decision models or side tasks (story 4). No hook (story 5).
- No delete, rotation or clean-up of messages.

**True today.** No command shows what the stories of different flows do. Autopilot has no shared log.

**True after the change.**

- `bus/` of the state root holds one JSON-lines file for each month, and a live board.
- The driver posts a start fact, each stage change and an end fact of each story, also of a SIMPLE flow.
- `AP bus` reads, follows, filters and searches the log. `who`, `say` and `say --to` work.
- `AP doctor` shows the folder, a write problem and damaged lines.
- The CLI version is 1.5.0.

```
conductor loop ──┐
AP commands ─────┼──▶ busfacts.sync ──▶ secret filter ──▶ bus/YYYY-MM.jsonl ◀──▶ AP bus
AP bus (catch-up)┘          │                             bus/live/*.json  ──▶ AP bus who
                            ▼
                  flows/<flow>/bus.json
```
**Note:** the driver compares the flow records with `bus.json`, which holds what it posted. It posts only the difference, so a restart posts no fact again.

**Risks.**

| Risk | Effect | What limits it |
|---|---|---|
| The filter misses a secret of an unknown form | The secret stays in the log | The owner edits the month file by hand |
| The filter refuses prose such as `token=abc` in an example | The post fails | The message names the reason class |
| `who` shows the files of the last stage change only | A long run shows old files | Story 2 adds the refresh |
| Until story 3, an agent can run `AP bus say` | It posts as the owner | Story 3 adds the mark and the terminal check |
| The bus adds Git reads at each stage change | A conductor pass takes a little longer | It reads Git only when a fact is due |
| A sandboxed host keeps the state root in `<git dir>/autopilot` (`common.state_root`) | Each repository there has its own bus | `doctor` shows the folder. `[bus] dir` can name one folder that the host can write |

## Answers to the open questions

| # | Question | Answer |
|---|---|---|
| 1 | Which text does the secret filter refuse? | A known secret value, a secret argument, a line that sets a secret key and a URL with a login. Also `secret_key=value` with `=` inside a line. A bare key name passes. |
| 2 | Which facts does `read` show to an agent? | Start and end facts. Stage facts show in `who` and `AP bus` only. Story 1 stores the field `fact`, so story 3 can filter. |
| 3 | How many file names does an end fact keep? | 500 names and the count of the rest. A shown message has 10 names, the matching ones first. |
| 4 | What does `AP bus` show with no option? | The last 30 messages of all repositories, oldest first. |

## Context

- Files involved:
  - New: `cli/autopilot_driver/busstore.py`, `busfacts.py`, `buscli.py`.
  - Changed: `common.py`, `conductrec.py`, `flowreopen.py`, `conductor.py`, `cli.py`, `doctor.py`, `mirror.py`, `templates.py`, `data/VERSION`.
- Two paths write `conductor.json`: `conductrec.edit` and `flowreopen._write_record`.
- Related patterns: `common.append_jsonl` and `file_lock`, `decidejob.secret_in` and `known_secrets`, `ini.global_autopilot_config`, `termtext.plain`, `endpass.look` in `statustext.cmd_status`, the test switches of `tests/autopilot_fence.py`, the scenario tests of `tests/test_autopilot_simple_scenario.py`.
- Line limit of a module is 600. `common.py` has 600 lines: it must not grow. `cli.py` has 597 lines: add 3 lines at most.
- State writes go only through `common` (`tests/test_autopilot_durable.py`).
- Each new module needs its row in "Code Layout" of `plugin/skills/autopilot/references/driver.md`, in the same task.
- Dependencies: none. Standard library only, Python 3.9.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next task.
- **Rule for every task:** a test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue inside this scope now. Record each other real issue as one item in `docs/backlog/`, with one index line. Do not fix it.
- A test file that starts real processes, or more than 200 processes, goes into `INTEGRATION` of `scripts/run_tests.py`.
- **CRITICAL: every task MUST include new/updated tests**
- **CRITICAL: all tests must pass before starting next task**

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: The bus store

**Files:**
- Create: `cli/autopilot_driver/busstore.py`
- Modify: `cli/autopilot_driver/common.py`, `cli/autopilot_driver/templates.py`, `plugin/skills/autopilot/references/driver.md`
- Create: `tests/test_autopilot_busstore.py`

- [x] `folder()`: `<state root>/bus`, or `[bus] dir` of the user config only (`ini.global_autopilot_config`). Expand `~`. Ignore a relative value and report it as a problem. Ignore a `[bus]` section of a repository config.
- [x] Make the folder and `live/` through `common.make_dirs`, with mode 0700 on POSIX for a folder that the driver makes.
- [x] Create each month file and each live record with mode 0600 on POSIX, also in a user `dir` that other users can read.
- [x] Add the parameter `cut=True` to `common.append_jsonl` and `_repair_tail`, with no new line in the file. With `cut=False`, a torn last line gets a line end and stays.
- [x] `post(message, key=None, repo=None)`: hold `bus.lock` (wait 5 s), skip a `key` that the current or the previous month holds, append with `cut=False` to `YYYY-MM.jsonl`. A message has `id`, `t`, `channel`, `author`, `kind`, `to`, `text` and, for a fact, `fact`, `flow`, `story`, `stage`, `result`, `branch`, `request`, `commit`, `files`, `more`, `key`.
- [x] `secret_class(text, repo)`: the rules of answer 1, with `decidejob.secret_in`, `decidejob.known_secrets`, `ini.LOGIN_RE` and `ini.ASSIGN_RE`. Inside a line, use only the `ASSIGN_RE` matches with `=`: prose such as `token: see docs` passes. `post` refuses an owner message and gives the reason class only. In a fact, it writes `[hidden]` for each field or file name with a secret.
- [x] `read()`: the messages of all month files in order. Skip a damaged line and count it for each file. Skip a path that is no regular file.
- [x] Live board: write, remove and list the records `live/<flow>.<story>.json`.
- [x] `health()`: the folder, a write problem and the damaged lines. It never raises and creates nothing. Do not use `common.writable`: it makes the folder with the default mode. Use `os.access` on the folder, else on its nearest parent that exists, and on the month file. A path that is no folder is a write problem.
- [x] Name `[bus] dir` in the header comment of `templates.autopilot_template` as a key of the user config only.
- [x] Add `busstore.py` to "Code Layout" of `driver.md`.
- [x] Tests: month files, user config folder against repository config, torn line kept and next lines shown, key posts one time, each secret class and a bare key name, a secret fact field, read-only folder (skip for root and Windows), a folder path that is a file, `health()` before the first post creates nothing, folder mode, file mode 0600 of a month file and a live record in an existing folder with mode 0755, `token: see docs` passes inside a line (as a line of its own, it sets a secret key, and `secret_in` refuses it).
- [x] Run `python3 scripts/run_tests.py`: it must pass before task 2.

### Task 2: Driver facts and the live board

**Files:**
- Create: `cli/autopilot_driver/busfacts.py`
- Modify: `cli/autopilot_driver/conductrec.py`, `flowreopen.py`, `conductor.py`, `cli.py`, `mirror.py`, `plugin/skills/autopilot/references/driver.md`
- Create: `tests/test_autopilot_busfacts.py`

- [x] Add `conductrec.add_trail(rec, story, stage)`, which adds the stage to `trail[<story>]` of the record.
- [x] `conductrec.edit`: when the stage of a story changes, call `add_trail` in the same write. No short stage gets lost.
- [x] `flowreopen._write_record` writes `conductor.json` with `common.write_json`, not through `edit`. When it sets the stage `run` for the new run of a SIMPLE flow, call `add_trail` in the same write, also when the stage was `run` before. A repeat after a kill adds the same stage again, which posts nothing.
- [x] A reopened story gets a new start fact with its stage, then a stage fact for each later change, and a new live record. The `sync` after the command, or after the first conductor pass, posts them. For a requeued epic story, the trail entry comes from the later stage write of the conductor.
- [x] `busfacts.result_of(info, record, story)`: `None` for a live story. Else `merged`, `failed`, `blocked` (step state), `stopped` (flow `stopped`, or `stopping` at once), `done` or `incomplete` (SIMPLE flow done) or `ended` (story stage). A paused story stays live.
- [x] `result_of` also treats a final conductor record (`conductrec.FINAL`) as ended. `flowdone.reopen` (a new question) sets `flow.json` to `active`, but the record stays `done`. Then the story gets no new start fact, and `who` does not show it. For a SIMPLE flow, take the result from the `result` of `flow.json`, else `done` (`stopped` for a `stopped` record).
- [x] `busfacts.sync(flow)`: under `flows/<flow>/bus.lock`, post for each story (not the virtual `epic`) the start, each new stage of the trail, and the end. A reopened story starts a new cycle. A `blocked` story that later merges posts a second end fact. A story that never started gets no fact.
- [x] A story is started when one of these records is true: its step has `worktree`; its story record has `plan_session` or `run_session`; or its trail has a stage that is not `ended`. A SIMPLE flow is started when `conductor.json` has a story record `simple`. A trail that holds only `ended` gives no start fact, no end fact and no live record (`conductover.mark_ended` writes it for a blocked story that never started).
- [x] Each fact has a key that depends only on the records: `<flow>/<story>/<cycle>/start`, `.../<cycle>/<trail index>/<stage>` and `.../<cycle>/end` (a second end adds its result). `bus.json` holds the cycle number, which goes up at each start. So a second cycle never repeats a key of the first one.
- [x] A kill between the post and the mark posts no fact again. Add the crash point `bus.posted` there. Save the mark in `bus.json` only after a successful post.
- [x] The channel is `git_dir` of `flow.json`. The author is `<flow>/<story>`.
- [x] Files of the live board: `git diff --name-only -z` of the work tree against the merge base of `HEAD` and the base, with the untracked files (`git ls-files --others --exclude-standard -z`), through `worktree.without_runner`. Use `-z` for each Git file list: without it, Git quotes a non-ASCII name, and `AP bus --search` does not find it. In the checkout of a SIMPLE flow, leave out the files that are the same as at the flow start. Keep the time when the driver first saw each file.
- [x] Files of the end fact: the files of the own commits (`git log --first-parent --no-merges --name-only -z <base>..<head>`, with `--no-show-signature`), with the files of the live record. Keep 500 names and the count of the rest.
- [x] Take branch, commit and request of an epic story from its step, else from the live record.
- [x] Take them of a SIMPLE flow from these sources, in this order:
  - Branch: `run.branch` (a worktree run only), `no_request.branch`, the branch of the run session, the live record.
  - Base: `run.base`, else the base of the run session.
  - Commit: `publish.proof.head`, else `git rev-parse <branch>` in the flow repository. This fallback covers a push-only run (`no_request`, no `publish`) and a `publish` with no proof.
  - Request: `publish.pr`, else none.
  - A checkout run has no `run` record. Read its branch and base from `session.json` of the run session with `place.run_work(meta)`, as the publish does.
- [x] Refresh the live record at each stage change. Remove it at the end of the story.
- [x] `sync` never raises and prints nothing on stdout. It writes one line on stderr for a new problem. After a failed post it waits 60 s before the next try.
- [x] Call `sync` after each pass in `Conductor.run`. Call `busfacts.after(args)` after the command in `cli.main`, so `flow stop`, `flow done`, a new run and a manual publish post their facts.
- [x] `after(args)` finds the flows in this order: each id of `args.flow` (a string, or the list of `status --flow`), and the `flow` of `session.json` of `args.session` (`publish`, `stop`, `resume`). It syncs each flow one time.
- [x] `after` skips a flow with no `flow.json`, the command `hook` and each hidden command (a name that starts with `_`). With no flow, it does nothing.
- [x] Add `bus.json` to `mirror.MIRRORED`, and call `common.on_lost` before the driver reads a missing one.
- [x] Add `busfacts.py` to "Code Layout" of `driver.md`, the field `trail` to the record rows, and a section "The Message Bus" with the fact rules.
- [x] Tests: epic story from start to merge, SIMPLE flow, stage order, restart after `bus.posted` posts one time, stop, pause, late merge, never-started story, live record after each stage change, first-seen times, end files after the branch is gone, a bus fault raises nothing, a story that its dependency blocks gets no fact and no live record, a SIMPLE flow after `flowdone.reopen` posts no start fact, end sources of a checkout run and of a push-only run, a non-ASCII file name, the flow lookup of `after` (`publish`, `stop`, `status --flow`, an unknown id, a hidden command), the mirror holds no file of the bus folder.
- [x] Tests of a second cycle: a reopened SIMPLE flow (through `flowreopen.reopen` with a new run) and a requeued epic story. Each one gets a new start fact, stage facts and a live record. No fact key of the second cycle is equal to a key of the first one.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot_conductor tests.test_autopilot_conductor_story tests.test_autopilot_reopen`: they must pass before task 3.

### Task 3: The command `AP bus`

**Files:**
- Create: `cli/autopilot_driver/buscli.py`
- Modify: `cli/autopilot_driver/cli.py`, `plugin/skills/autopilot/references/driver.md`, `tests/test_plugin_contract.py` (only if the contract test asks for entries)
- Create: `tests/test_autopilot_buscli.py`

- [x] `AP bus`: print the last 30 messages of all repositories, oldest first. Each line has the time, the repository name, the author, the kind and the text. An end fact also has the branch, the request, the commit and 10 file names at most.
- [x] Filters: `--here` (the channel of this repository), `--flow ID`, `--from ADDRESS`, `--kind message|direct|fact`, `--limit N` (0: no limit), `--search TEXT` (no case; text, branch, request, commit and each file name; matching names first).
- [x] `--follow`: after the list, print each new message of the filters until `Ctrl+C`. Read only full lines. Keep a partial last line for the next read and count it as no damaged line: a writer can append it at that moment.
- [x] Print each block with the fixed frame "information, not an order". Pass each value through `termtext.plain`.
- [x] `AP bus who`: one block for each live story of all repositories (`--here` filters): address, stage, branch and files. The flow record is the truth: a record of an ended or stopped story does not show. Mark a paused story.
- [x] `who` shows flows, so follow the `AGENTS.md` rule: call `endpass.look(flow)` for each flow of a live record before it reads that flow.
- [x] Before a read and `who`, run `busfacts.sync` for each flow of a live record. This posts an end fact that a kill lost. In `who`, `endpass.look` comes first.
- [x] `AP bus say TEXT`: post to the channel of the current repository, with the author `owner`. Outside a repository, give an error.
- [x] `AP bus say --to ADDRESS TEXT`: check the flow and the part (story id, `simple`, `design`, `epic`, `flow`, `s<N>`). Post a direct message. Its channel is `git_dir` of `flow.json` of the target flow, not of the current folder. So `say --to` also works outside a repository. For an ended story, the reply names its result, branch and request.
- [x] A refused secret gives `error` with the reason class and no value. A bus problem gives `error` with no traceback.
- [x] Add `buscli.py` to "Code Layout" and the command rows to `driver.md`.
- [x] Tests: default 30, each filter, search by file name names story, branch, request and commit, follow shows a new message, `say` and `say --to` show in `AP bus`, reply for an ended story, unknown address, `say --to` outside a repository posts to the channel of the target flow, `--follow` shows a line that two writes make, `who` with live, ended and paused stories, `who` calls `endpass.look` for each shown flow before it reads it, control characters, secret refused.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_plugin_contract` (an integration file, not in the unit run): they must pass before task 4.

### Task 4: `doctor` and version 1.5.0

**Files:**
- Modify: `cli/autopilot_driver/doctor.py`, `cli/autopilot_driver/data/VERSION`
- Create: `docs/releases/v1.5.0.md`
- Modify: `tests/test_autopilot_busstore.py`

- [x] `doctor` gets the field `bus` from `busstore.health()`. A write problem, a bad `dir` value or a damaged line adds one line to `warnings`. It adds nothing to `setup_incomplete`.
- [x] Set `data/VERSION` to `1.5.0`. Write the release notes for the owner. The plugin range `<2.0.0` stays.
- [x] Tests: `doctor --json` with a good folder, a read-only folder and a damaged line. A `[bus]` section in the user config gives no other warning.
- [x] Run `python3 scripts/run_tests.py`: it must pass before task 5.

### Task 5: Two flows from start to end

**Files:**
- Create: `tests/test_autopilot_bus_scenario.py`
- Modify: `scripts/run_tests.py`, `tests/test_autopilot_relay_scenario.py` (the helpers of more than one flow are in the base class `FlowsCase`)

- [x] Add an INTEGRATION test on `ScenarioCase` of the SIMPLE scenario, with a real conductor and fake tools. It ends two flows.
- [x] Good bus: `AP bus --search <file>` names the story, branch, request and commit of each flow. `say` and `say --to` show in `AP bus`.
- [x] While a flow waits on a question, `AP bus who` names its story with stage, branch and files. After the end, it names no story of the flow.
- [x] Read-only bus folder (`[bus] dir` points to a folder of the test with mode 0500; skip for root and Windows): two flows end `done`, and `doctor` reports the write problem. Give the folder its write mode back at the end of the test.
- [x] Bus that cannot be made (`[bus] dir` points to a file): two flows end `done`, and `doctor` reports the problem. This case also runs on Windows and as root.
- [x] Add a damaged line: the next lines show, and `doctor` reports it.
- [x] A test proves that the flow clean-up leaves the bus folder as it is.
- [x] Run `python3 -m unittest tests.test_autopilot_bus_scenario`: it must pass before task 6.

### Task 6: Verify acceptance criteria

- [x] Check each item of "Done when" of Story 1 against a test.
- [x] Run `python3 scripts/run_tests.py --all`. Fix each failure and run only its file again.
- [x] Run `python3 scripts/validate_plugins.py`.

| Item of "Done when" | Test |
|---|---|
| Two flows end, also with a read-only bus | `test_autopilot_bus_scenario`: `GoodBus`, `BusWithAProblem` |
| `--search <file>` names the story, branch, request and commit | `GoodBus`, `test_autopilot_buscli.Messages` |
| The posts of `say` and `say --to` show in `AP bus` | `GoodBus`, `test_autopilot_buscli.Say` |
| `who` names each live story with its stage, branch and files, and no ended story | `GoodBus`, `test_autopilot_buscli.Who` |
| The live board holds these values after each stage change | `test_autopilot_busfacts.Work.test_the_live_board_after_each_stage_change` (new in this task) |
| A damaged line is skipped, the next lines show, and `doctor` reports it | `GoodBus`, `test_autopilot_busstore`: `Log`, `Doctor` |

### Task 7: Update documentation

**Files:**
- Modify: `README.md`, `AGENTS.md`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, `plugin/skills/*/SKILL.md`

- [x] `README.md`: a short section for `AP bus` (CLI 1.5.0), the CLI version 1.5.0 and the plugin version.
- [x] `AGENTS.md`: each write of `conductor.json` adds a stage change to the trail with `conductrec.add_trail` (`edit` does it); only `busstore` writes the bus; a bus fault never stops a flow; `bus.json` holds what the driver posted.
- [x] Raise the plugin version to 2.28.0 in both manifests and in `metadata.version` of each `SKILL.md`, because `driver.md` changed.
- [x] Run `python3 scripts/run_tests.py` and `python3 scripts/validate_plugins.py`: they must pass.
- [x] Move this plan to `docs/plans/completed/`. The plan runner does this move at the end of its run (`move_plan_on_completion`), as for the earlier plans: its reviews still read the plan here.

## Post-Completion

- The owner pushes the tag `v1.5.0` as the epic says, after the merge of the final request.
- The owner tests `AP bus` on macOS and Windows.

# Let ralphex agents read and post (Story 3)

## Overview

**Goal.** Design, plan, run and review agents of ralphex read the team chat and post in it. They see what other agents do, ask each other and reply.

**Non-goals.**

- No bus for decision models or side tasks (Story 4).
- No overlap message (Story 2).
- No `PostToolUse` hook (Story 5). This story only writes the `new` file for it.
- No lock, no claim, and no driver action because of a message.
- No rules for `--plan-review` and `--design-review` sessions.

**Today and after the change.**

| Topic | Today | After the change |
|---|---|---|
| Agent view | An agent sees only its own run | It has `autopilot-bus who`, `read`, `read --search`, `say` and `say --to` |
| Agent post | An agent cannot post | It writes a request, and the supervisor posts it with the true author |
| Owner post | `AP bus say` works everywhere | It works only from a terminal with no agent mark |
| Prompts and plans | No chat rules | Planner, design and new run get fixed rules |
| Dead output reader | The session stays `running` | The supervisor stops the runner and starts it again |

```
 agent of a run                 temp folder of the run              supervisor
 ──────────────                 ──────────────────────              ──────────
 autopilot-bus say  ──────────▶ outbox/req/ID.json  ──────────────▶ author, limits, secret filter ──▶ bus log
 autopilot-bus read ◀────────── outbox/ans/ID.json  ◀────────────── answer, read mark             ◀── bus log
 read-only reviewer ◀────────── outbox/who.txt, read.txt ◀───────── digest
 hook (Story 5)     ◀────────── outbox/new          ◀────────────── direct and owner messages
```
**Note:** the agent writes only into the outbox. Only the supervisor writes the bus log.

**Risks.**

| Risk | Effect | What limits it |
|---|---|---|
| A login shell of an agent resets `PATH` | `autopilot-bus` is not found | The rules give the path beside the outbox |
| Git Bash in mintty shows no terminal to Python | The owner cannot post there | Post from cmd, PowerShell or Windows Terminal |
| Nobody tests with real Claude, Codex or Windows | The shim or the sandbox path can fail | A bus fault never stops a run |
| A message holds a bad instruction | An agent can follow it | Fixed frame, fixed rules, short text |
| Story 2 changes the same files at the same time | A merge conflict | The new code is in new modules |
| A run plan gets a new section | The plan commit holds the chat rules | The section is fixed text |

## Context

- Files involved:
  - Bus: `cli/autopilot_driver/busstore.py`, `busfacts.py`, `buscli.py`
  - Supervisor: `supervisor/core.py` (`runner_env`, `attempt`, `run`, `snapshot`), `supervisor/scan.py` (`reader`), `supervisor/survive.py` (`rewrite_shims`), `supervisor/__init__.py`
  - Shims: `sessions.write_shims`, `control.cmd_shim`
  - Prompts and plans: `plancmd.start_plan`, `designsession.start_create`, `layout.ensure_safety_rules`, `sessions.launch_session`
- Related patterns: the fixed frame of `buscli`, the outbox rules that follow `decidejob.read_plain`, the safety section of `layout`.
- Dependencies: Story 1 (merged). Standard library only.
- Epic: `docs/designs/completed/20261231-give-all-autopilot-agents-a-team-chat.md` ("Read rules", "Rules for an agent", "Security", "Story 3").
- Versions: CLI stays 1.5.0. The plugin goes from 2.28.0 to 2.29.0, because `driver.md` changes.

### Answers to the open questions

| # | Question | Answer |
|---|---|---|
| 8 | Where is the read mark? | `bus-read-<part>.json` in the flow folder, one for each story. It is not in the mirror. A lost mark shows old messages again. A session with no `flow.json` keeps the mark in memory. |
| 9 | How long does a command wait? | 10 seconds. For `say`, the request stays, and the command says that it waits. For `who`, `read` and search, the command removes its request. The read mark moves only after the command takes the answer, so no mark moves for text that no agent saw. |
| 10 | What happens when the reader thread ends? | The supervisor stops the runner and uses the normal restart path. One restart counts. |
| 11 | What can a read-only Codex reviewer do? | `who` and `read` from the digest. No search and no post. `read` moves no mark there. |

### Other decisions

| Decision | Why |
|---|---|
| `who` of an agent shows only its own repository | The epic lets only `read --all` and `say --to` cross repositories |
| The `new` file is a complete Claude Code `PostToolUse` answer | Story 5 then only prints it, and it checks Codex |
| A new run means no `restore_from` and no earlier unfinished run of the plan | A change of the plan can break the ralphex session resume |
| The limits are counted in the log, under `bus.lock` | A restart of the supervisor does not reset them |

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before you start the next one.
- A test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. This rule applies to every task.
- A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of `AGENTS.md`.
- Fix a small issue inside the scope of this plan now. Record each other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- Use the standard library only. Keep Python 3.9.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before you start the next task.**

## Validation Commands

- `python3 scripts/run_tests.py`

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Close the two supervisor faults

**Files:**
- Create: `cli/autopilot_driver/supervisor/failure.py`
- Modify: `cli/autopilot_driver/supervisor/core.py`, `scan.py`, `__init__.py`
- Modify: `tests/test_autopilot.py` (`SupervisorUnits`), `tests/test_autopilot_hang.py` (`Save`), `tests/test_autopilot_layout.py` (`SUPERVISOR_METHODS`)
- Modify: `docs/backlog/20261213-autopilot-epic-scenario-repeated-prompt.md`
- Delete: `docs/backlog/20261229-autopilot-output-reader-ends-on-a-state-write.md`, `docs/backlog/20261230-autopilot-supervisor-state-write-race.md`
- Modify: `docs/backlog/README.md`

- [x] `core.py` has 576 of 600 lines, so split it first. Move `classify` and `tries_used` to `FailureMixin` in `supervisor/failure.py`, with no change of behaviour.
- [x] Add `FailureMixin` to `Supervisor` and to the module list of `supervisor/__init__.py`. Update `SUPERVISOR_METHODS`.
- [x] Keep the reader thread of `spawn`. When `reader` of `scan.py` gets an exception or a read error, it records it with its attempt number.
- [x] In the loop of `attempt`, stop the runner with `kill_child` when the reader recorded an error. Do the same when the reader ended with no error and the runner lives 5 seconds more.
- [x] After the loop, wait 5 seconds at most for the reader thread, and check the record again. This finds an error of a runner that ended first.
- [x] With a lost reader, do not read exit code 0 as `done`. `classify` counts it as a `transient` failure with a fixed error text.
- [x] Check each writer of `state.json` in the supervisor. Make sure that each one writes a `snapshot` copy.
- [x] Test: a reader that raises gives a restart, and the session does not stay `running`.
- [x] Test: a reader that raises while the runner exits with code 0 gives a restart, not `done`.
- [x] Test: one thread adds keys, also to a nested dictionary, while another one saves. No save raises.
- [x] Remove the two backlog items and their index lines.
- [x] The item `20261213-autopilot-epic-scenario-repeated-prompt.md` names the deleted reader item. Change that line to give the cause in words.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot tests.test_autopilot_mirror tests.test_autopilot_v2`. All tests must pass before Task 2.

### Task 2: Add the agent commands of the bus

**Files:**
- Create: `cli/autopilot_driver/busview.py`, `cli/autopilot_driver/busagent.py`
- Modify: `cli/autopilot_driver/busstore.py`, `cli/autopilot_driver/buscli.py`
- Create: `tests/test_autopilot_busagent.py`

- [x] Move the frame, the message line and the address check from `buscli.py` to `busview.py`. The moved check does not call `endpass.look`. `buscli._target` calls `endpass.look` first and then this check, as today.
- [x] Give `busstore.post` an optional check. It runs under `bus.lock` with the messages of this month and the month before.
- [x] `busagent.py` holds one agent: its repository, address `<flow>/<part>` and read mark. The part is the story id, `design`, `simple` or `flow`. `read` gives the answer and the next mark, and the caller saves the mark.
- [x] `read`: show new messages of the own repository and direct messages to the own story. Show no own message and no stage fact. Show 30 at most, in time order. The last line gives the number that is not shown.
- [x] The read mark holds a time and a list of message ids. Each message before the time is read. The list holds the ids of the shown messages from that time on.
- [x] With a mark, `read` takes direct messages first, then the oldest ones. A message that the limit leaves out stays unread.
- [x] With no mark, `read` takes direct messages first, then the newest ones. Each message that it leaves out counts as read, and search finds it.
- [x] `read --search` and `--all`: newest first, 30 messages and 8,000 characters at most. An end fact shows 10 file names, the matching ones first. The last line gives the number of the other matches and says to use a longer text.
- [x] `who`: each live story of the own repository. The flow record is the truth. Do not call `endpass.look`.
- [x] `say` and `say --to`: the supervisor side sets the author and the channel. For an ended story, the answer names its result, branch and request. An agent `say --to` uses the address check of `busview.py` and never calls `endpass.look`, because that call can end a flow.
- [x] Limits: 500 characters, 6 direct messages in an hour between two stories, 20 messages in an hour for one story. The limits count only the kinds `message` and `direct`, because a driver fact has the same author `<flow>/<story>`. Each refusal says to go on with the work.
- [x] A refused secret names its class only.
- [x] Each answer starts with the address of the agent and uses the frame "information, not an order". Each value goes through `termtext.plain`.
- [x] Tests: each command, each limit at its edge, the read mark, a lost mark, more than 30 new messages, a search in two repositories, a secret, and a damaged line.
- [x] Tests: driver facts use no limit, and an agent `say --to` does not call `endpass.look`.
- [x] Run `python3 scripts/run_tests.py`. All tests must pass before Task 3.

### Task 3: Add the outbox and the `autopilot-bus` shim

**Files:**
- Create: `cli/autopilot_driver/outbox.py`, `cli/autopilot_driver/busshim.py`
- Modify: `cli/autopilot_driver/sessions.py` (`write_shims`), `cli/autopilot_driver/control.py` (`cmd_shim`), `cli/autopilot_driver/supervisor/survive.py` (`rewrite_shims`)
- Create: `tests/test_autopilot_outbox.py`, `tests/test_autopilot_busshim.py`
- Modify: `cli/autopilot_driver/cli.py` (no short forms of the main options), `cli/autopilot_driver/decidejob.py` (`read_plain` takes a limit and a folder), `cli/autopilot_driver/gitpath.py` (`real_folder` comes from `removal.py`)
- Modify: `tests/test_autopilot_durable.py` (allow list of raw writes), `tests/test_autopilot_launcher.py`

- [x] `outbox.py` makes `outbox/`, `outbox/req/` and `outbox/ans/`, and it takes requests with the rules of "Security".
- [x] Read only a regular file. A link, a FIFO or a folder gives no message and one line in the supervisor log.
- [x] Read 8 KB of one file at most. Refuse a larger file. Take 50 entries in one pass and remove the other ones with no read.
- [x] Skip the temporary files of the shim, whose names start with `.`. Accept only a request name of a fixed pattern.
- [x] Write each answer, digest and `new` file with an exclusive create, then rename it over the target. Delete only the entry, never the target of a link.
- [x] On POSIX, open each folder with no link follow and work relative to the descriptor. On Windows, refuse a folder that is a link or a reparse point.
- [x] `write_shims` adds `autopilot-bus` when it gets an outbox. The shim holds the outbox path and no session path.
- [x] Write the POSIX shim on each system, with LF line ends and forward slashes for Git Bash. Also write `autopilot-bus.cmd` on Windows.
- [x] The `.cmd` shim adds a flag that refuses a text argument.
- [x] `busshim.py` accepts only `who`, `read [--search [TEXT]] [--all]` and `say [--to ADDRESS] [TEXT]`.
- [x] With no text, `say` and `--search` read standard input. Refuse a terminal as input, and read 8 KB at most.
- [x] `cli.main` cuts the arguments at `--`, and `_shim` adds them back with no `--`. So `busshim.py` takes the next argument after `say [--to ADDRESS]` or `--search` as the text, also when it starts with `-`.
- [x] Write a request as a temporary file, then rename it. Wait 10 seconds for the answer, as the answer to question 9 says.
- [x] Remove the answer file only after you print the answer. This tells the supervisor that the agent got it. After a timeout, leave an answer file that comes later.
- [x] When the request cannot be written, `who` and `read` print the digest. `say` and search say that this agent is read-only.
- [x] Tests: a link to a file outside, a FIFO, a folder, a large file, 51 entries, a linked answer target and a swapped `req` folder. Nothing outside the outbox changes.
- [x] Tests: the POSIX shim text on each system, the Windows `.cmd` text, standard input, the timeout and the read-only path.
- [x] Tests: through `cli.main`, `say` and `--search` take a text that starts with `-`, with and without `--` before it.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot tests.test_autopilot_mirror tests.test_autopilot_v2`. All tests must pass before Task 4.

### Task 4: Let the supervisor serve the outbox

**Files:**
- Create: `cli/autopilot_driver/supervisor/bus.py`
- Modify: `cli/autopilot_driver/supervisor/core.py`, `__init__.py`
- Create: `tests/test_autopilot_bus_agents.py`
- Modify: `scripts/run_tests.py` (`INTEGRATION`), `tests/test_autopilot_layout.py` (`SUPERVISOR_METHODS`)
- Modify: `cli/autopilot_driver/busagent.py` (digest, hook text, secrets of the output filter), `busview.py` (a limit for a flow id), `outbox.py` (`remove`), `hostenv.py` (the two variable names)
- Modify: `tests/test_autopilot_outbox.py`, `tests/test_autopilot_busagent.py`

- [x] `supervisor/bus.py` holds `BusMixin`. Move `runner_env` and `remove_runner_folder` from `core.py` into it, so `core.py` stays below 600 lines.
- [x] Put all outbox work of the supervisor into `BusMixin`. Add it to `Supervisor` and to `supervisor/__init__.py`. List each moved and new method in `SUPERVISOR_METHODS`.
- [x] `runner_env` makes the outbox and sets `AUTOPILOT_BUS_DIR`. It always sets `AUTOPILOT_AGENT=1`, also with no outbox. With no outbox, it removes `AUTOPILOT_BUS_DIR`.
- [x] Serve the outbox in a separate thread, so that a slow bus never delays the run. The thread catches each error and writes one line to the supervisor log.
- [x] Also refuse a text that holds a secret of `self.secrets`, the list of the runner output filter.
- [x] Keep `who.txt` and `read.txt` current. `read.txt` holds the last 30 messages that the story can see.
- [x] Write `new` with the direct and owner messages that no `read` showed, as one `PostToolUse` answer. When the file is gone, its messages count as shown.
- [x] With no read mark, `new` takes only messages since the start of the story, 30 at most. The live record gives this time (`started`), else the start of the session.
- [x] Do not move the read mark when you write the answer. Keep the next mark, and save it only when the answer file is gone. An answer that stays moves no mark.
- [x] Check for gone answer files before each new request, and at the last read before you remove the folder.
- [x] `remove_runner_folder` stops the thread and reads the outbox a last time. A busy lock ends this pass.
- [x] Test (integration): two real supervisors with fake runners. Each one finds `autopilot-bus` and `AUTOPILOT_BUS_DIR` in its environment, and they read the messages of each other.
- [x] Test: a message with an instruction causes no driver action, and a secret does not reach the bus log or the supervisor log.
- [x] Test: the command times out after the supervisor took its `read`. The mark does not move, and the next `read` shows the direct message.
- [x] Test: a request that waits at the end of the run is posted. A bus folder that is a file changes no result of the run.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot tests.test_autopilot_mirror tests.test_autopilot_v2 tests.test_autopilot_bus_agents`. All tests must pass before Task 5.

### Task 5: Add the rules and protect the owner post

**Files:**
- Create: `cli/autopilot_driver/busrules.py`
- Modify: `cli/autopilot_driver/plancmd.py`, `designsession.py`, `layout.py`, `sessions.py`, `buscli.py`
- Modify: `tests/autopilot_fence.py`, `tests/test_autopilot_buscli.py`, `tests/test_autopilot_bus_scenario.py`
- Create: `tests/test_autopilot_busrules.py`

- [x] `busrules.py` holds only fixed text: the rules of the epic ("Rules for an agent") and the commands.
- [x] The text also says to go on when the command is missing or fails.
- [x] The shim is in the folder `bin` beside the outbox. The prompt line says this in words and names `AUTOPILOT_BUS_DIR`, with no path form.
- [x] The plan section gives one path form for each shell. POSIX and Git Bash: `"$AUTOPILOT_BUS_DIR/../bin/autopilot-bus"`. PowerShell: `& "$env:AUTOPILOT_BUS_DIR\..\bin\autopilot-bus.cmd"`. cmd: `"%AUTOPILOT_BUS_DIR%\..\bin\autopilot-bus.cmd"`.
- [x] The Windows text says to give the text on standard input in cmd and PowerShell.
- [x] The prompt text is one line with no `"`, `%`, `<`, `>`, `|` or `&`, because a batch runner passes it through `cmd.exe`.
- [x] `cmd.exe` takes 8,191 characters at most, and the prompt already holds the story brief. So the prompt line has 500 characters at most: the main rules and the command names. The plan section holds the full rules.
- [x] On Windows, leave the line out when the prompt with it is over 7,500 characters, so the bus never stops a run.
- [x] Add the prompt text to the planner prompt and to the design prompt, before `OWNER_PARTS`. Each prompt still ends with `OWNER_PARTS`. The session target stays the same.
- [x] Add the section `## Team chat rules (autopilot)` above the first task at the start of a new run only. Share the insert code with `ensure_safety_rules`. A resume adds nothing.
- [x] `AP bus say` refuses when `AUTOPILOT_AGENT` is set, or when its input or output is not a terminal.
- [x] The test fence removes `AUTOPILOT_AGENT` and `AUTOPILOT_BUS_DIR`, because an agent can run the tests. The terminal check is one function of `buscli.py`, and the tests replace it. Add no environment variable that skips the check.
- [x] `tests/test_autopilot_bus_scenario.py` runs `AP bus say` in a subprocess with no terminal. Change these calls to a `python -c` start that replaces the check and then calls `cli.main`. Keep the folder, the environment, the exit code and the JSON answer.
- [x] Tests: the prompts hold the rules one time, a resume keeps the same argv and plan, and review sessions get no rules.
- [x] Tests: the length of the prompt line, and no line in a too long prompt on Windows (fake `WINDOWS`).
- [x] Tests: `AP bus say` refuses with the mark and with no terminal.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot tests.test_autopilot_mirror tests.test_autopilot_v2 tests.test_autopilot_bus_scenario`. All tests must pass before Task 6.

### Task 6: Verify the acceptance criteria

**Files:**
- Modify: `tests/test_autopilot_bus_agents.py` (a link and a FIFO through the supervisor)

- [x] Two agents see each other through the outbox of `AUTOPILOT_BUS_DIR`.
- [x] A message with an instruction causes no driver action, and a secret does not reach the log.
- [x] A link and a FIFO in the outbox post nothing and write nothing outside it.
- [x] `AP bus say` refuses with `AUTOPILOT_AGENT` and with no terminal.
- [x] A session with a failed reader does not stay `running`, and a save during a state change does not fail.
- [x] Run `python3 scripts/run_tests.py --all`. When a test fails, fix it and run only its file again.

### Task 7: Update the documentation and the plugin version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`
- Modify: `AGENTS.md`, `README.md`, `plugin/README.md`, `docs/releases/v1.5.0.md`
- Modify: `tests/test_autopilot_layout.py` (the Code Layout diagram and table agree with the modules), layer notes of `busview.py` and `busshim.py`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md` (`metadata.version`)

- [x] `driver.md`: add the agent side to "The Message Bus" (outbox, commands, limits, rules, read mark, `new` file). Add the new modules to "Code Layout". Describe the reader restart and `AUTOPILOT_BUS_DIR`.
- [x] `AGENTS.md`: add the rules for the outbox, the rule text and `AUTOPILOT_AGENT`. Add the fence variables to "Autopilot Test Isolation".
- [x] `README.md`, `plugin/README.md` and the release notes: say what agents can do and that the owner posts from a terminal.
- [x] Set the plugin version to 2.29.0 in all places of "A later plugin release".
- [x] Run `python3 scripts/validate_plugins.py` and `python3 scripts/run_tests.py`. All tests must pass.

## Post-Completion

The owner does these checks by hand, because they cost money or need another system.

- Run one flow with Claude and one with Codex, and read `AP bus`.
- On Windows, check `autopilot-bus` in cmd, PowerShell and Git Bash.

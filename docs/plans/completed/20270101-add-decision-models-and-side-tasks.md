# Add decision models and side tasks (Story 4)

## Overview

**Goal.** Decision models and side tasks use the team chat. The owner sees them in `who` and in the chat. Then these agents do not do the same work a second time.

**Non-goals.**

- No `PostToolUse` hook (Story 5).
- No bus for the report model. It has no tools.
- No more rights for a Claude decision model with narrow rights.
- No supervisor and no outbox for a side task.
- No lock, no claim, and no driver action because of a message.

**Today and after the change.**

| Topic | Today | After the change |
|---|---|---|
| Decision model | It does not see the chat | It has `autopilot-bus` through an outbox, as a run agent has |
| Side task | It does not see the chat | It has its own `autopilot-bus`, which uses the bus directly |
| Side task facts | None | The driver posts the start and the end |
| `who` | Stories only | Stories and side tasks |
| Overlap | Stories only | A side task with a worktree counts too |

```
 run agent ──────┐
                 ├─ autopilot-bus ─▶ outbox ──▶ supervisor ──┐
 decision model ─┘                                           ▼
 side task ─────── autopilot-bus ──────────────────────▶ bus folder
 AP side start / done ───── facts ─────────────────────▶ (log, live board)
```
**Note:** a decision model uses the same path as a run agent. A side task has no supervisor, so its command uses the bus folder itself.

**Risks.**

| Risk | Effect | What limits it |
|---|---|---|
| A Claude decision model has narrow rights | It cannot run the command | The model goes on with no bus |
| A sandbox refuses a write | A message is not posted | The command says so, and the work goes on |
| A side task runs the command with no supervisor | It reads Git and the bus itself | It uses the same limits and secret filter |
| The chat never runs `side done` | The task stays in `who` | `flow stop` ends a `running` task. An `ended` task of a stopped or `done` flow counts as ended. A `running` task of a `done` flow stays until `side done` |
| Nobody tests with real Claude, Codex or Windows | A shim or a sandbox path can fail | A bus fault never stops a step |

## Context

- Files involved:
  - Supervisor: `cli/autopilot_driver/supervisor/bus.py`, `decision.py`, `survive.py`.
  - Bus: `busfacts.py`, `busview.py`, `busshim.py`, `busrules.py`, `busagent.py`.
  - Side work: `side.py`, `sidecli.py`, `control.py` (`cmd_shim`), `sessions.py` (`write_shims`).
  - Decision job: `decidejob.py` (`build_job`).
- Related patterns:
  - `BusMixin.runner_env` gives the environment of an agent.
  - `busagent.Agent` holds the limits, the filter and the read mark.
  - `busfacts.sync` posts only the facts that `bus.json` does not have.
- Dependencies: Stories 2 and 3 are merged. Standard library only.
- Epic: `docs/designs/completed/20261231-give-all-autopilot-agents-a-team-chat.md` ("Read rules", "Rules for an agent", "Security", "Story 4").
- Versions: CLI stays 1.5.0. The plugin goes from 2.29.0 to 2.30.0.
- Size limits (600 lines): `control.py` has 599 lines and `busfacts.py` has 598. Add no line to `control.py`. Split `busfacts.py` first.

### Answers to the open questions

| # | Question | Answer |
|---|---|---|
| 6 | Does a side task with a worktree count for an overlap? | Yes. The driver reads its files at `read`, `say` and `done`. A task with `--dir` or with no work place has no files. |
| 12 | Does a Claude decision model with narrow rights get more rights? | No. That model works with no bus. |

### Other decisions

| Decision | Why |
|---|---|
| A decision model has no own line in `who`. It shows as the story of its event | The epic says that the address is the story, not the process |
| A model of the whole flow (`<flow>/flow`) shows in the chat only | It has no story and changes no story worktree |
| A side task is live while it is `running` or `ended`. It ends at `done` or `stopped`. An `ended` task of a stopped or `done` flow also ends | The driver must read its files at `done`, and its work is open until then. A stopped or `done` flow has no more work for it |
| The channel of a worktree task is the repository of its worktree | `--repo` can name another repository. Files of two repositories must not compare |
| A side fact holds no title and no text of the brief | The brief is text of the user |
| `side start` adds the rules to `brief.md` after it routes the brief | The rules must not change the model choice |
| The side shim holds the task folder | The command then finds the same state root from each folder and in a sandbox |

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task before you start the next one.
- A test uses its own new folder from `mktemp -d` (`tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree. This rule applies to every task.
- A shell command that runs the driver also runs in a new `mktemp -d` folder, with the isolation variables of `AGENTS.md`.
- Fix a small issue inside the scope of this plan now. Record each other real issue as one file in `docs/backlog/`, with one index line. Do not fix it.
- Use the standard library only. Keep Python 3.9.
- A test that starts real processes goes into `INTEGRATION` of `scripts/run_tests.py`.
- **CRITICAL: every task MUST include new or updated tests.**
- **CRITICAL: all tests must pass before you start the next task.**

## Validation Commands

- `python3 scripts/run_tests.py`

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder from `mktemp -d`. Keep it in a variable with a new name and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or another worktree.
- Never run `rm` on this worktree, the state root, the mirror or a variable that the runner set.

## Implementation Steps

### Task 1: Give a decision model the chat

**Files:**
- Modify: `cli/autopilot_driver/supervisor/bus.py`, `decision.py`, `survive.py`
- Modify: `cli/autopilot_driver/busshim.py`, `sessions.py`, `busview.py`, `decidejob.py`
- Modify: `tests/test_autopilot_bus_agents.py`, `test_autopilot_busagent.py`, `test_autopilot_decision.py`, `test_autopilot_decision_job.py`, `test_autopilot_steps.py`, `test_autopilot_layout.py`, `test_autopilot_launcher.py`

- [x] Move the write of the bus shim from `sessions.write_shims` to one function of `busshim.py`. `write_shims` calls it.
- [x] The new function reads `common.SCRIPT`. Add its row to `SCRIPT_USES` of `tests/test_autopilot_launcher.py`.
- [x] Give `BusMixin` one method that adds the chat to an environment. It makes the temp folder and the outbox, writes the shim and sets `PATH`.
- [x] The method always sets `AUTOPILOT_AGENT=1`. It sets `AUTOPILOT_BUS_DIR` only with an outbox, else it removes it.
- [x] `runner_env` and `decide_env` use this method. A decision model gets the bus shim only, with no `fzf` and no editor shim.
- [x] An `OSError` in this method never stops a model. It gives one line in the supervisor log, and the model starts with no bus.
- [x] `rewrite_shims` writes only the bus shim again for a decision session.
- [x] `busview.part_of` gives a decision session the `story` of its meta, else `flow`.
- [x] `build_job` adds the section `## Team chat rules (autopilot)` with `busrules.RULES`. Put it after "The Commands".
- [x] The section says that the chat command is not a driver command. `parse_job` gives the same result as before.
- [x] The report model gets no outbox, no mark and no rules.
- [x] Test: the environment of `decide_env` with a good outbox, with no outbox and with a failed temp folder.
- [x] Test (integration): a real supervisor of a decision session with a fake model. The model finds its outbox through `AUTOPILOT_BUS_DIR`, reads a message and posts one.
- [x] Test: the address of a decision of a story, of the epic and of the flow.
- [x] Test: the job holds the rules one time, `parse_job` reads the job, and `safe_job` accepts it.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot_bus_agents tests.test_autopilot_steps tests.test_autopilot_decision tests.test_autopilot_decision_kill`. All tests must pass before Task 2.

### Task 2: Add side tasks to the facts, the live board and the overlap check

**Files:**
- Create: `cli/autopilot_driver/busgit.py`
- Modify: `cli/autopilot_driver/busfacts.py`
- Modify: `plugin/skills/autopilot/references/driver.md` ("Code Layout")
- Modify: `tests/test_autopilot_busfacts.py`, `test_autopilot_busoverlap.py`, `test_autopilot_buscli.py`, `test_autopilot_durable.py`
- Create: `docs/backlog/20270101-autopilot-side-follow-up-overlap.md`
- Modify: `docs/backlog/README.md`

- [x] First move the Git reads of `busfacts.py` to `busgit.py`, with no change of behaviour. Update the tests that patch them.
- [x] `_diff` keeps its name. In `ALLOWED_RAW_WRITES` of `tests/test_autopilot_durable.py`, change its entry from `busfacts.py` to `busgit.py`.
- [x] Add `busgit.py` to "Code Layout" of `driver.md`: the diagram at its import level and the table row.
- [x] `busfacts` imports `side` now. In the diagram of "Code Layout", move `busfacts` up above `side`.
- [x] `busfacts.stories` also gives each task of `side.tasks_of`, with the id `s<N>`. A `starting` task did not start.
- [x] A task is live while it is `running` or `ended`. Its result is `done` or `stopped`. It has no stage fact.
- [x] An `ended` task of a stopped or `done` flow counts as ended, with the result `stopped` or `done`. `side.mark_stopped` does not change it. Find a stopped or `done` flow as `busfacts.result_of` does.
- [x] In the live record and in `who`, the stage of a side task is the fixed word `working`.
- [x] The facts of a side task use fixed texts: "the side task starts" and "the side task ended: <result>".
- [x] The work of a `worktree` task is its folder, its branch and its `base_sha`. The own commits come from its repository.
- [x] A task with `--dir` or with no work place has no folder and no files.
- [x] The follow-up of a worktree task uses `--dir` on that worktree, so it gets no overlap message. Do not fix this. Record it in `docs/backlog/20270101-autopilot-side-follow-up-overlap.md`, with one index line.
- [x] The channel of a `worktree` task is the common Git folder of its repository. Each other task uses the channel of the flow.
- [x] The compare takes the plans folder from the repository of the work.
- [x] The baseline filter of a SIMPLE flow does not apply to a side task.
- [x] `config_files` also reads the configs of the side worktrees and of their repositories.
- [x] Test: the start and end facts of a task, one time each, also after `flow stop` and after a second `sync`.
- [x] Test: `who` shows a live side task with its stage word, branch and files, and no `done` task.
- [x] Test: an `ended` task of a stopped flow and of a `done` flow has its end fact. It is not in `who` and not in the overlap check.
- [x] Test: a side task and a story that change one file get one overlap message each.
- [x] Test: a `--dir` task gives no file, and a task in another repository uses the other channel.
- [x] Run `python3 scripts/run_tests.py`. All tests must pass before Task 3.

### Task 3: Give a side task its command and its rules

**Files:**
- Create: `cli/autopilot_driver/busside.py`
- Modify: `cli/autopilot_driver/side.py`, `sidecli.py`, `control.py`, `busshim.py`, `busrules.py`
- Modify: `plugin/skills/autopilot/references/driver.md` ("Code Layout")
- Create: `tests/test_autopilot_busside.py`
- Modify: `tests/test_autopilot_side.py`, `test_autopilot_side_route.py`, `test_autopilot_busrules.py`, `test_autopilot_bus_scenario.py`, `test_autopilot_launcher.py`

- [x] `side start` writes the shim into `side/<id>/bin/` after it routes the brief. The shim holds the task folder only.
- [x] The side shim call needs `common.SCRIPT`. Use the `busshim.py` function of Task 1 for it. Each new use of `common.SCRIPT` gets its row in `SCRIPT_USES` of `tests/test_autopilot_launcher.py`.
- [x] Then `side start` appends the rules to `brief.md`. An `OSError` here stops no task.
- [x] `busrules.py` splits the rules into the common items and the path items. The run and job text do not change.
- [x] The side rules give the full path of the shim, for each shell of the system. They forbid `autopilot bus say`.
- [x] `busside.py` reads the state root, the flow and the task from the task folder. It takes the commands of `busshim` (make the parser public).
- [x] Add `busside.py` to "Code Layout" of `driver.md`: the diagram at its import level and the table row.
- [x] It uses `busagent.Agent` with the address `<flow>/s<N>`. So the limits, the filter and the read mark are the same.
- [x] Give this agent the repository and the channel of the worktree, as in Task 2. A task with no worktree uses those of the flow.
- [x] Before `read` and `say`, it calls `busfacts.refresh` for the task. So a new overlap message is in the same `read`.
- [x] Save the read mark only after the print.
- [x] When a write is refused (`PermissionError` or a read-only file system), say it and say to go on. `who`, `read` and search still work.
- [x] Each other bus error gives the text "not available". The exit code is 2 for a wrong command line, else 0.
- [x] `cmd_shim` sends both bus shim names to `busside.py`. Add no line to `control.py`.
- [x] `sidecli.cmd_side_done` calls `busfacts.refresh` before `side.done`. `side.py` cannot import `busfacts`, because `busfacts` imports `side`.
- [x] Test: the shim text, the brief with the rules, and a route call that gets the brief with no rules.
- [x] Test: each command, each limit, a secret, and a read-only bus folder for `say` and `read`.
- [x] Test: `side done` reads the files and posts the overlap before the end fact.
- [x] Run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot_side tests.test_autopilot_side_scenario tests.test_autopilot_side_clean tests.test_autopilot_bus_scenario`. All tests must pass before Task 4.

### Task 4: Verify the acceptance criteria

**Files:**
- Modify: `tests/test_autopilot_bus_agents.py`

- [x] Test (integration): a story run, a decision model and a side task each read a message of the two others. The decision model is of another story.
- [x] In this test, the decision model finds its outbox through `AUTOPILOT_BUS_DIR` in its environment.
- [x] In this test, the side task uses the shim path of its brief.
- [x] Verify that a side task and a story that change one file get one overlap message each.
- [x] Run `python3 scripts/run_tests.py --all`. When a test fails, fix it and run only its file again.

### Task 5: Update the documentation and the plugin version

**Files:**
- Modify: `plugin/skills/autopilot/references/driver.md`, `orchestrator.md`, `hosts.md`
- Modify: `AGENTS.md`, `README.md`, `plugin/README.md`, `docs/releases/v1.5.0.md`
- Modify: `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md` (`metadata.version`)

- [x] `driver.md`: describe the chat of a decision model and of a side task, the side facts and the live state.
- [x] `orchestrator.md` and `hosts.md`: say that the `brief_file` that `side start` prints holds the chat rules. The subagent reads this file, not the temporary brief of the chat.
- [x] If a plugin document names a new CLI command, add its `CONTRACT` entry.
- [x] `AGENTS.md`: add the rules for `busside.py`, for side tasks as stories and for the environment of a decision model.
- [x] `README.md`, `plugin/README.md` and the release notes: say that decision models and side tasks use the chat.
- [x] Set the plugin version to 2.30.0 in all places of "A later plugin release".
- [x] Run `python3 scripts/validate_plugins.py` and `python3 scripts/run_tests.py`. All tests must pass.

## Post-Completion

The owner does these checks by hand, because they cost money or need another system.

- Run one flow with a side task on Claude and one on Codex. Then read `AP bus` and `AP bus who`.
- Check that a Codex decision model with `workspace-write` can post.
- On Windows, check the side shim in cmd, PowerShell and Git Bash.

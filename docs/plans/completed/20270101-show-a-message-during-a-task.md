# Show a message during a task

## Overview

This plan is Story 5 of `docs/designs/completed/20261231-give-all-autopilot-agents-a-team-chat.md`. The plugin gets a `PostToolUse` hook. The hook shows a new message to an agent during a task.

**Goal:** an agent sees a direct, overlap or owner message in the same task. `doctor` says when the hook does not run.

**Non-goals:**

- No hook option in the ralphex command.
- No CLI call in the hook.
- No hook for channel messages or driver facts.
- No change of the read mark. `autopilot-bus read` shows the message again.
- No setup item for the hook. The chat is help only.

**Today:**

- The supervisor writes the file `new` in the outbox of a run. Nothing reads it.
- An agent sees a message only when it calls `autopilot-bus read`.
- `doctor` says nothing about a hook for the chat.

**After the change:**

- After each tool call, the hook shows the `new` file one time.
- A subagent gets nothing.
- The hook leaves a mark for its host. The supervisor saves the mark in `state.json`.
- `doctor` says for Claude Code and for Codex if the hook ran.

```
new message ─► supervisor ─► outbox/new ─► hook (after a tool call) ─► context of the agent
                                              │
doctor ◄─ state.json ◄─ supervisor ◄─ outbox/hook-claude or hook-codex
```
**Note:** the supervisor writes the answer of the hook. The hook only moves the file, prints it and leaves a mark.

**Risks:**

| Risk | Effect | What limits it |
|---|---|---|
| Nobody tested the hook with a real Claude Code or Codex | The message does not show | `doctor`, `read` and one backlog item |
| Codex runs the hook only after the `/hooks` trust step, and again after a plugin update | No hook in a Codex run | `doctor` names the step |
| Another main agent of the run takes the file, for example a Codex reviewer | The task agent gets no hook message | `read` still shows it |
| A Codex internal subagent that is not a spawned thread has no agent id | It can take the file | `read` still shows it |
| The hook starts Python after each tool call of an autopilot agent | A small delay | Other chats exit in the shell |
| A `done` run with no tool call has no mark | A false warning in `doctor` | The next run corrects it |

**Open question 13 (How does the hook know a subagent?):** by the field `agent_id` of the hook input. The field is there only in a subagent.

- Claude Code: the hook documents say this.
- Codex 0.180.0: the source sets `agent_id` only for a spawned subagent thread (`thread_spawn_subagent_hook_context` in `core/src/hook_runtime.rs`).

## Context

- Files involved:
  - Create: `plugin/hooks/bus.sh`, `plugin/scripts/bus_hook.py`, `cli/autopilot_driver/bushook.py`
  - Modify: `plugin/hooks/hooks.json`, `scripts/validate_plugins.py`, `cli/autopilot_driver/supervisor/bus.py`, `cli/autopilot_driver/doctor.py`, `scripts/run_tests.py`
  - Tests: `tests/test_plugin_bus_hook.py` (new, unit), `tests/test_autopilot_bus_hook.py` (new, integration), `tests/test_plugin_contract.py`, `tests/test_autopilot_layout.py`
- Already there (Story 3): `Agent.hook` makes the complete hook answer (`cli/autopilot_driver/busagent.py`). `BusMixin.write_new` writes and takes back `new` (`cli/autopilot_driver/supervisor/bus.py`).
- Related patterns: `plugin/hooks/hook.sh` (find a Python, fail open, exit 0), `bus_lines` in `doctor.py`.
- Hook facts: Codex gives a hook the environment of the Codex process, so the hook gets `AUTOPILOT_BUS_DIR`. Codex input has the field `turn_id`. Claude Code input has no such field.
- Dependencies: none. Standard library only, Python 3.9.

## Development Approach

- **Testing approach**: Regular (code first, then tests).
- Complete each task fully before the next one.
- A test uses its own new folder from `mktemp -d` (in Python: `tempfile.mkdtemp`). It never deletes or writes the autopilot state folder, a flow file or another worktree.
- Fix a small issue inside this scope now. Record each other real issue as one file in `docs/backlog/` with one index line. Do not fix it.
- **CRITICAL: every task MUST include new or updated tests**
- **CRITICAL: all tests must pass before the next task starts**

## Validation Commands

- `python3 scripts/run_tests.py`
- `python3 scripts/validate_plugins.py`

## Safety rules for every task (autopilot)

- Run each test or smoke test with your own folder: make it with `mktemp -d`, keep it in a variable with a new name (for example `TMP_STATE`) and use it inside one shell call.
- Never delete or write the live autopilot state folder (`~/.local/state/autopilot`), a flow file, the state mirror or the worktree of another story.
- Never run `rm` on this worktree, the state root or the mirror, or on `AUTOPILOT_STATE_DIR` or another variable that the runner set.

## Implementation Steps

### Task 1: Add the PostToolUse hook to the plugin

**Files:**
- Create: `plugin/hooks/bus.sh`, `plugin/scripts/bus_hook.py`, `tests/test_plugin_bus_hook.py`
- Modify: `plugin/hooks/hooks.json`, `scripts/validate_plugins.py`, `tests/test_plugin_contract.py`, `tests/test_autopilot_layout.py`

**Test rule:** a test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] add `bus.sh`: exit 0 at once with no `AUTOPILOT_BUS_DIR`, before it looks for a Python. Else find a Python as `hook.sh` does and start `scripts/bus_hook.py`. Always exit 0. Keep LF line ends
- [x] add `bus_hook.py` with these steps in order:
  - stop when the outbox is no folder, or the input is no JSON object
  - set the host: `codex` when the input has `turn_id`, else `claude`
  - create the mark `hook-<host>` with an exclusive create
  - stop when the input has `agent_id`
  - rename `new` to a unique name that starts with `.`; stop when `new` is gone
  - print the content only of a regular file of 64 KB at most, then remove it
- [x] add `PostToolUse` to `hooks.json` with the matcher `*`, the command `bash "${CLAUDE_PLUGIN_ROOT}/hooks/bus.sh"` and a timeout of 10. Update its description
- [x] add `PostToolUse` to `HOOK_EVENTS` of `validate_plugins.py` and correct its comment
- [x] update `hook_events()` of `test_plugin_contract.py`: it reads only the groups that call `hook.sh`
- [x] parse `bus_hook.py` as Python 3.9 in `test_autopilot_layout.py`
- [x] write in-process tests of `bus_hook.py`: one show for two calls, the subagent, the two hosts, no outbox, bad input, a link, a FIFO and a large file
- [x] skip the FIFO case where `os.mkfifo` is not available, and the link case where symlinks are not available. The unit run also runs on Windows in CI
- [x] write a test that runs `bus.sh` with no `AUTOPILOT_BUS_DIR`. It expects exit code 0, no output and no Python start: a fake Python first on `PATH` leaves no file. Use the `BASH` guard of `tests/test_plugin_calls_cli.py`
- [x] run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_plugin_contract` - they must pass before task 2

### Task 2: Save the hook mark in the session state

**Files:**
- Modify: `cli/autopilot_driver/supervisor/bus.py`, `scripts/run_tests.py`
- Create: `tests/test_autopilot_bus_hook.py`

**Test rule:** a test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] set `state['hook_marks']` to an empty list when `open_bus` makes the outbox. Keep a list that is there
- [x] in each `bus_pass`, also the last one, look for `hook-claude` and `hook-codex` with `Outbox.has`. Add a new mark to `hook_marks` and save the state
- [x] do not read the content of a mark: the outbox is untrusted
- [x] update the diagram and the note of the module text
- [x] write the integration test. It runs the real `bus.sh` two times on one message, with the environment of `runner_env` and of `decide_env`. It gets the text one time
- [x] apply the `BASH` guard of `tests/test_plugin_calls_cli.py` to this test
- [x] in the same test, check that `hook_marks` holds the host, and that a hidden shown message does not come again in `new`
- [x] add the file to `INTEGRATION` of `run_tests.py` with its reason
- [x] run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot_bus_hook tests.test_autopilot_bus_agents tests.test_autopilot_bus_scenario` - they must pass before task 3

### Task 3: Report the hook in doctor

**Files:**
- Create: `cli/autopilot_driver/bushook.py`
- Modify: `cli/autopilot_driver/doctor.py`, `plugin/skills/autopilot/references/driver.md`
- Test: the test file of the doctor bus report (`tests/test_autopilot_busstore.py` or a new class beside it)

**Test rule:** a test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] put the logic in the new small module `bushook.py`, and only call it from `doctor.py`. `doctor.py` has 596 lines, and `test_every_package_module_is_small` permits 600 (`MAX_MODULE_LINES`)
- [x] add `bushook.py` to the Code Layout diagram and table of `driver.md`, on a line below `doctor` and above `common`
- [x] in `bushook.py`, add a function that reads the sessions of all repositories and gives, for `claude` and `codex`, the newest proof: `ran`, `no mark` or `no run`, with the session id and its time
- [x] a session counts as `ran` for each host in its `hook_marks`. It counts as `no mark` for its executor only when it has `hook_marks`, its status is `done` and the host is not in the list. Sessions from before this change do not count
- [x] show the result in `info['bus_hook']`
- [x] add one line to `warnings` for each host with `no mark`. Each line names the session id of the `no mark` proof
- [x] the Claude line says: install or update the autopilot plugin; only messages during a task need the plugin, and `autopilot-bus read` works without it. The Codex line says: update the plugin, start `codex`, run `/hooks` and trust the autopilot hooks, and do this again after each plugin update
- [x] keep it out of `setup_incomplete`. A read error gives no line and stops nothing
- [x] write tests: `doctor` names a Codex run with no hook mark, and the line holds the session id; a newer run with a mark removes the line; old sessions give no line; a run that did not end `done` gives no line
- [x] run `python3 scripts/run_tests.py` and `python3 -m unittest tests.test_autopilot_bus_scenario` - they must pass before task 4

### Task 4: Documents, plugin version and backlog

**Files:**
- Modify: `AGENTS.md`, `README.md`, `plugin/README.md`, `plugin/skills/autopilot/references/driver.md`, `plugin/.claude-plugin/plugin.json`, `plugin/.codex-plugin/plugin.json`, each `plugin/skills/*/SKILL.md`, `docs/releases/v1.5.0.md`, `docs/backlog/README.md`
- Delete: `docs/backlog/20261229-autopilot-message-bus-for-all-agents.md`
- Create: `docs/backlog/20270101-autopilot-bus-real-cli-checks.md`

**Test rule:** a test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] `AGENTS.md`: the hook rule now says that the `PostToolUse` hook runs `bus.sh` and `bus_hook.py`, calls no CLI and exits at once with no `AUTOPILOT_BUS_DIR`. The other hooks still run only the finder. Update the layout list too
- [x] `plugin/README.md`: the Hooks section, the Codex trust step and "What Is New"
- [x] `driver.md`: the hook marks, the `bus_hook` field and the warning of `doctor`
- [x] `driver.md`, "The Agents on the Bus": replace the sentence "No hook of the plugin reads `new` yet." and describe the hook there
- [x] `docs/releases/v1.5.0.md`, "A Check That Is Open": add that nobody has used the hook with the real Claude Code or Codex yet
- [x] raise the plugin version to 2.31.0 in the two manifests, each `SKILL.md`, `README.md`, `plugin/README.md` and `docs/releases/v1.5.0.md`. The release notes also describe the hook
- [x] remove the message bus backlog item and its index line
- [x] add the new backlog item with one index line. It lists the checks that nobody did: the hook with real Claude Code and Codex, also `codex exec` through ralphex; the Codex trust step; the fields `agent_id` and `turn_id`; Linux, macOS and Windows; the outbox with ralphex and Codex; `autopilot bus` by hand on macOS and Windows; `autopilot-bus` in a run, a decision model and a side task with the real Claude or Codex; and `autopilot-bus` in cmd, PowerShell and Git Bash
- [x] run `python3 scripts/run_tests.py` and `python3 scripts/validate_plugins.py` - they must pass before task 5

### Task 5: Verify acceptance criteria

**Test rule:** a test uses its own new folder from `mktemp -d`. It never deletes or writes the autopilot state folder, a flow file or another worktree.

- [x] check: the hook runs two times on one message with the environment of `runner_env` and `decide_env`, and the text comes one time
- [x] check: `doctor` names a Codex run with no hook mark
- [x] run `claude plugin validate ./plugin` when `claude` is there
- [x] run `python3 scripts/run_tests.py --all` one time. Fix each failure and run only its file again

## Post-Completion

The owner does these steps:

- Update the plugin in Claude Code and in Codex.
- In Codex, run `/hooks` and trust the autopilot hooks. Then check `autopilot doctor` after a run.
- Do the checks of the new backlog item with real CLIs. They cost money.

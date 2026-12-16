# autopilot
A CLI that takes a coding task from idea to pull request, and recovers from crashes and limits.

## Plugin

| Plugin | Description | Version |
|--------|-------------|---------|
| [autopilot](./plugin/) | Take a task from description to a pull request with a background driver that runs each step with no subagent: triage one story or an epic, plan with you, run supervised implementations with automatic restarts and live status, run the stories of an epic in parallel worktrees and record backlog items; includes guided setup of the plan runner and model router | 2.2.1 |

### [autopilot](./plugin/)

Takes a task from description to a pull request with the [ralphex](https://github.com/svtlv/ralphex) plan runner and the [agrouter](https://github.com/svtlv/agrouter) model router, with you in the loop. The chat starts a flow and watches it: the conductor of the driver runs each step in the background with no subagent. The driver is in [`cli/`](./cli/) and the plugin with its skills is in [`plugin/`](./plugin/).

The marketplace install is not yet available. Use a checkout: see [Install](./plugin/README.md#install).

**Claude Code:** `/autopilot:autopilot [task | plan file]`, `/autopilot:autopilot-design [task]`, `/autopilot:autopilot-plan [task]`, `/autopilot:autopilot-run <plan file>`, `/autopilot:autopilot-setup`

**Codex:** `$autopilot`, `$autopilot-design`, `$autopilot-plan`, `$autopilot-run`, `$autopilot-setup`

**Terminal:** after the setup of the repository (`autopilot-setup`, in a chat), you need no chat to run a flow. `autopilot flow start --watch --task "<task>"` starts a flow and asks its questions in the terminal. `autopilot flow watch --flow <id>` watches a flow that exists, also one that a chat started. `Ctrl+C` ends the watch only, and the flow goes on. In a checkout, `autopilot` is [`cli/autopilot`](./cli/autopilot). See [The Terminal Path](./plugin/README.md#the-terminal-path).

**Requires:** Python 3.9+, git, `ralphex.windows` (or `ralphex`; an epic needs v1.7.0-windows.7 or newer), and for routing `agrouter` with a classifier key; `autopilot-setup` installs the last two

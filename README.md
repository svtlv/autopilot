# autopilot
A CLI that takes a coding task from idea to pull request, and recovers from crashes and limits.

## Plugin

| Plugin | Description | Version |
|--------|-------------|---------|
| [autopilot](./plugin/) | Take a task from description to a pull request with a background driver that runs each step with no subagent: triage one story or an epic, plan with you, run supervised implementations with automatic restarts and live status, run the stories of an epic in parallel worktrees and record backlog items; includes guided setup of the plan runner and the two model choices (Agrouter, recommended, or fixed models) | 2.2.1 |

### [autopilot](./plugin/)

Takes a task from description to a pull request with the [ralphex](https://github.com/svtlv/ralphex) plan runner and the [agrouter](https://github.com/svtlv/agrouter) model router, with you in the loop. The chat starts a flow and watches it: the conductor of the driver runs each step in the background with no subagent. The driver is in [`cli/`](./cli/) and the plugin with its skills is in [`plugin/`](./plugin/).

**Install.** The plugin calls the installed `autopilot` command (CLI), so install the CLI first. The CLI release (Homebrew cask and install scripts) is not published yet. Then add the marketplace of this repository, for each host that you use:

```bash
claude plugin marketplace add svtlv/autopilot
claude plugin install autopilot@svtlv-autopilot

codex plugin marketplace add svtlv/autopilot
codex plugin add autopilot@svtlv-autopilot
```

**Update.** From the 2.2.1 plugin, follow [Upgrade From the 2.2.1 Plugin](./docs/upgrade-from-2.2.1.md): install the CLI first, and keep your active flows. Then update the marketplace and the plugin:

```bash
claude plugin marketplace update svtlv-autopilot
claude plugin update autopilot@svtlv-autopilot

codex plugin marketplace upgrade svtlv-autopilot
codex plugin add autopilot@svtlv-autopilot
```

The plugin accepts the CLI versions in `plugin/scripts/cli-versions.json` (now `>=1.0.0,<2.0.0`). `plugin/scripts/find_cli.py` finds the CLI and checks its version. With no CLI or a wrong version, a skill shows the install or upgrade message, and a hook stays silent. The plugin also has a `session-start` hook, so a new chat hears about unwatched work. More is in [Install](./plugin/README.md#install).

**Claude Code:** `/autopilot:autopilot [task | plan file]`, `/autopilot:autopilot-design [task]`, `/autopilot:autopilot-plan [task]`, `/autopilot:autopilot-run <plan file>`, `/autopilot:autopilot-setup`

**Codex:** `$autopilot`, `$autopilot-design`, `$autopilot-plan`, `$autopilot-run`, `$autopilot-setup`

**Terminal:** after the setup of the repository (`autopilot setup`, or `autopilot-setup` in a chat), you need no chat to run a flow. `autopilot flow start --watch --task "<task>"` starts a flow and asks its questions in the terminal. `autopilot flow watch --flow <id>` watches a flow that exists, also one that a chat started. `Ctrl+C` ends the watch only, and the flow goes on. In a checkout, `autopilot` is [`cli/autopilot`](./cli/autopilot). See [The Terminal Path](./plugin/README.md#the-terminal-path).

**Requires:** the installed `autopilot` CLI (1.x), Python 3.9+, git, `ralphex.windows` (or `ralphex`; an epic needs v1.7.0-windows.7 or newer), and, for the recommended model choice (Agrouter chooses the model for each step), `agrouter` with a classifier key; fixed models need neither. `autopilot setup` (terminal) and `autopilot-setup` (skill) check the tools, ask the executor and the model choice, and write the repository configs

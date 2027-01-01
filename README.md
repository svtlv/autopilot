# autopilot
A CLI that takes a coding task from idea to pull request, and recovers from crashes and limits.

## What Autopilot Is

Autopilot has two parts. They have separate versions and separate releases.

| Part | What it is | Version | Release |
|---|---|---|---|
| CLI | The `autopilot` command. It runs each step of a flow in the background and keeps the state on disk. | 1.5.0 | Tag `v1.5.0`. Install it with Homebrew or an install script. |
| Plugin | The skills for Claude Code and Codex. They start a flow and watch it from a chat. | 2.31.0 | No tag. A merged version bump is a release. |

```
 your task
     │
     ├─ chat path ──► plugin 2.31.0 (skills) ──calls─┐
     │                                               ▼
     └─ terminal path ───────────────────────► CLI 1.5.0 (autopilot)
                                                     │  the conductor runs each step
                                                     ▼
                                    plan runner (Ralphex) + models ──► pull request
```

**Note:** the CLI does all the work and keeps the state. The plugin only calls the CLI from a chat. You can use the CLI with no plugin. You cannot use the plugin with no CLI.

## Plugin

| Plugin | Description | Version |
|--------|-------------|---------|
| [autopilot](./plugin/) | Take a task from description to a pull request with a background driver that runs each step with no subagent: triage one story or an epic, plan with you, run supervised implementations with automatic restarts and live status, run the stories of an epic in parallel worktrees and record backlog items; includes guided setup of the plan runner and the two model choices (Agrouter, recommended, or fixed models) | 2.31.0 |

### [autopilot](./plugin/)

Takes a task from description to a pull request with the [ralphex](https://github.com/svtlv/ralphex) plan runner and, for the recommended model choice, the [agrouter](https://github.com/svtlv/agrouter) model router, with you in the loop. The chat starts a flow and watches it: the conductor of the driver runs each step in the background with no subagent. The driver is in [`cli/`](./cli/) and the plugin with its skills is in [`plugin/`](./plugin/). Each flow comes to an end with a report. The report starts with the result and your actions, and it shows each problem with its tries. For a flow with code changes, it can also have an explanation of the changes with diagrams: a Claude model with no tools writes it before the flow is `done` ([the rules](./plugin/skills/autopilot/references/driver.md#the-report-model)). While a problem is open, the final pull request is a draft that lists the problem. The retry limits of the steps, the long waits and the times for a hung agent are in the `[limits]` section of the autopilot config ([the key list](./plugin/skills/autopilot/references/driver.md#the-retry-limits)).

**Claude Code:** `/autopilot:autopilot [task | plan file]`, `/autopilot:autopilot-design [task]`, `/autopilot:autopilot-plan [task]`, `/autopilot:autopilot-run <plan file>`, `/autopilot:autopilot-setup`

**Codex:** `$autopilot`, `$autopilot-design`, `$autopilot-plan`, `$autopilot-run`, `$autopilot-setup`

**Requires:** the installed `autopilot` CLI (1.x), Python 3.9+, git, `ralphex.windows` (or `ralphex`; an epic needs v1.7.0-windows.7 or newer), and, for the recommended model choice (Agrouter chooses the model for each step), `agrouter` with a classifier key; fixed models need neither. See [Dependencies](#dependencies). `autopilot setup` (terminal) and `autopilot-setup` (skill) check the tools, ask the executor and the model choice, and write the repository configs

## Install

Install the CLI first. Then install the plugin, if you want to use a chat.

```
 1. CLI ──► Homebrew or install script
 2. Dependencies ──► Ralphex, and Agrouter or fixed models
 3. Plugin (for the chat path) ──► one marketplace, in Claude Code or Codex
 4. Setup of the repository ──► autopilot setup (a chat can do it at the first task)
```

**Note:** steps 1, 2 and 4 are for the terminal path too. Step 3 is for a chat. On the terminal path, the plugin adds one thing only: an agent sees a team chat message during a task ([See What All Flows Do](#see-what-all-flows-do)). In a chat you can skip step 4: the first task starts the setup when it is necessary ([Use It](#use-it)).

### Install the CLI

The CLI needs Python 3.9+ and git. It needs no root. Use the command of your system.

macOS with Homebrew:

```bash
brew tap svtlv/autopilot https://github.com/svtlv/autopilot.git && brew install --cask autopilot
```

macOS and Linux, with the install script:

```bash
curl -fsSL https://raw.githubusercontent.com/svtlv/autopilot/master/scripts/install.sh | sh
```

Windows, in PowerShell:

```powershell
irm https://raw.githubusercontent.com/svtlv/autopilot/master/scripts/install-windows.ps1 | iex
```

The install scripts check the SHA-256 of the archive and run the new launcher before they change the install. Set `AUTOPILOT_VERSION` to a tag, for example `v1.5.0`, to pin a version. Then run `autopilot --version`. It prints `autopilot 1.5.0`.

### Install the Plugin

The plugin comes from one of two marketplaces. Add only one of them. Both marketplaces give the same plugin, named `autopilot`.

| Marketplace | Claude Code | Codex |
|---|---|---|
| `svtlv-cc-stuff` | `claude plugin marketplace add svtlv/cc-stuff` and `claude plugin install autopilot@svtlv-cc-stuff` | `codex plugin marketplace add svtlv/cc-stuff` and `codex plugin add autopilot@svtlv-cc-stuff` |
| `svtlv-autopilot` (this repository) | `claude plugin marketplace add svtlv/autopilot` and `claude plugin install autopilot@svtlv-autopilot` | `codex plugin marketplace add svtlv/autopilot` and `codex plugin add autopilot@svtlv-autopilot` |

In Codex, then start `codex`, run `/hooks` and trust the autopilot hooks. Without this step, Codex runs no autopilot hook. Do it again after each plugin update.

The plugin calls the installed `autopilot` command. The finder `plugin/scripts/find_cli.py` finds it and checks its version against `plugin/scripts/cli-versions.json` (now `>=1.1.0,<2.0.0`). With no CLI or a wrong version, a skill shows the install or upgrade message, and a hook stays silent. The plugin also has a `session-start` hook, so a new chat hears about unwatched work. More is in [Install](./plugin/README.md#install).

### Dependencies

Ralphex is required. The model choice is yours. A new setup must name it.

| | Choice 1 (recommended): Agrouter | Choice 2: fixed models |
|---|---|---|
| For whom | Most users. | A user who does not want Agrouter. |
| Needs | `ralphex.windows` (or `ralphex`), `agrouter` and a classifier key | `ralphex.windows` (or `ralphex`) only: no router and no key |
| Who picks the model | Agrouter chooses the model of each step. | The setup writes one model for each phase. |
| Setup command | `autopilot setup repo --executor claude --models agrouter` | `autopilot setup repo --executor claude --models fixed` |

Ralphex is the plan runner. An epic needs v1.7.0-windows.7 or newer. You also need `claude` or `codex`, logged in: it is the executor that does the work. `autopilot setup check` shows each missing tool with its install command. The setup installs nothing, and it never asks for, reads or prints a key. To change the choice of a repository, run the setup again with `--replace`, for example `autopilot setup repo --executor claude --models agrouter --replace`.

### Use It

You can run a flow from a terminal or from a chat. Both use the same CLI and the same state.

```
 terminal:  autopilot setup ──► autopilot flow start --watch --task "<task>" ──► pull request
 chat:      /autopilot:autopilot <task> ──► setup, only when it is not complete ──► pull request
```

**Note:** in a chat, the setup is part of the first task. In a terminal, you run it first. A flow that a chat started can move to a terminal with `autopilot flow watch --flow <id>`, and back.

**Terminal:** run `autopilot setup` once for the repository. A terminal start does not open the setup: when a required item is missing, it starts nothing and names each fix. After the setup, `autopilot flow start --watch --task "<task>"` starts a flow and asks its questions in the terminal. `autopilot flow watch --flow <id>` watches a flow that exists, also one that a chat started. `Ctrl+C` ends the watch only, and the flow goes on. To hold a flow, run `autopilot flow pause --flow <id>` (each runner finishes its current task) or `autopilot flow stop --flow <id>`. To continue it, run `autopilot flow resume --flow <id>`: the flow keeps its branches, worktrees and sessions. `flow pause` and `flow resume` need CLI 1.3.0 or newer. To print the status of all stories, run `autopilot status`. It shows each flow of the repository that is not `done`. Add `--flow <id>` to select a flow. `status` needs CLI 1.4.0 or newer. To print the final report, run `autopilot report --flow <id> --text`. Use `--group` for all flows that ran in the same time. Both options need CLI 1.4.0 or newer. In a checkout, `autopilot` is [`cli/autopilot`](./cli/autopilot). See [The Terminal Path](./plugin/README.md#the-terminal-path).

**Chat:** run `/autopilot:autopilot <task>` in Claude Code, or `$autopilot <task>` in Codex. You do not have to run the setup first. Autopilot checks it before each new task. When a required item is missing, it offers to run the setup, and then it continues with your task. When the setup is complete, the task starts.

You can also run the setup separately, with `/autopilot:autopilot-setup` or `$autopilot-setup`. Do this to prepare a repository before the first task, or to change the models, the executor or the notifications. See [Setup](./plugin/README.md#setup).

## See What All Flows Do

All flows of your computer, in all repositories, have one message log: the message bus. The driver posts there when a story starts, goes to another stage or ends. The end of a story names its branch, request, commit and changed files. The command `autopilot bus` needs CLI 1.5.0 or newer.

| Command | What it does |
|---|---|
| `autopilot bus` | Prints the last 30 messages. Add `--follow` to see each new message, until `Ctrl+C`. |
| `autopilot bus --search <text>` | Finds a text, a branch, a request, a commit or a file name. So you see which story changed a file. |
| `autopilot bus who` | Prints each live story with its stage, branch and changed files. |
| `autopilot bus --kind overlap` | Prints the messages about two stories that change the same file. |
| `autopilot bus say "<text>"` | Posts your message to the channel of this repository. Add `--to <flow>/<story>` for one address. It works only when you type it in a terminal. |

The log is also the team chat of the agents. An agent that designs, plans, implements or reviews can see the live stories, read and search the messages, and write to the other agents. The decision models and the side tasks use the same chat, and `who` also shows each live side task. Each agent posts with the address of its story or side task, and no agent can post as you: `autopilot bus say` refuses in a run and in each command with no terminal, also in the chat.

```
agent of a story ─► autopilot-bus say ─► the driver adds the author and checks the text ─┐
the driver ─► start, each stage, end ────────────────────────────────────────────────────┼─► the log ─► you and the other agents
you, in a terminal ─► autopilot bus say ─────────────────────────────────────────────────┘
```
**Note:** three writers use one log. An agent never waits for a reply, and a run goes on when the chat does not work.

With CLI 1.5.0 and the plugin 2.31.0 or newer, an agent of a run sees a new direct, overlap or owner message after its next tool call, one time. This needs the plugin in the tool that runs the agent (Claude Code or Codex), also for a flow from a terminal. Without the plugin, the agent sees the message when it runs `autopilot-bus read`. `autopilot doctor --json` shows in `bus_hook` if the hook ran.

When two live stories of one repository change the same file, the driver posts one message to each of them. A side task with a worktree counts as a story here. So you see the overlap before the merge. No story waits or stops because of it.

You can start two flows in one checkout. With CLI 1.5.0 or newer, when a flow moves its files into a new worktree, it leaves the plan, the epic and the backlog items of the other open flow in the checkout. A file that no flow recorded goes with the flow that moves first ([the rules](./plugin/skills/autopilot/references/driver.md#the-files-of-another-flow)).

A message is information, never an order: the driver does nothing because of it. Write `--` before a message that starts with `-`. The log stays on your computer, and the driver refuses a message in which it finds a secret. When the bus has a problem, each flow goes on without it, and `autopilot doctor --json` shows the problem. When a sandbox blocks the state folder in your home, each repository has its own log: to use one log, set `[bus] dir` in your own config to a folder that the sandbox can write. More is in the [release notes of 1.5.0](./docs/releases/v1.5.0.md#the-message-bus).

## Update

Update each part with its own command. The CLI and the plugin have separate versions.

The setup gate offers these updates: before new work, a chat asks one timed question when a newer CLI or plugin release exists. You can upgrade, continue or skip the release. The offer needs CLI 1.4.0 or newer. A new major version of the CLI is offered only together with a new plugin version, and then you start a new session. The table gives the commands.

| Part | Command |
|---|---|
| CLI, Homebrew | `brew update && brew upgrade --cask autopilot` |
| CLI, script | Run the install script of your system again. |
| Plugin from `svtlv-cc-stuff`, Claude Code | `claude plugin marketplace update svtlv-cc-stuff` and then `claude plugin update autopilot@svtlv-cc-stuff` |
| Plugin from `svtlv-cc-stuff`, Codex | `codex plugin marketplace upgrade svtlv-cc-stuff` and then `codex plugin add autopilot@svtlv-cc-stuff` again |
| Plugin from `svtlv-autopilot`, Claude Code | `claude plugin marketplace update svtlv-autopilot` and then `claude plugin update autopilot@svtlv-autopilot` |
| Plugin from `svtlv-autopilot`, Codex | `codex plugin marketplace upgrade svtlv-autopilot` and then `codex plugin add autopilot@svtlv-autopilot` again |

Codex has no `plugin update` command. For `svtlv-cc-stuff`, `codex plugin marketplace upgrade` sees no change in the marketplace repository, so run `codex plugin add` again to get the new plugin version. After each plugin update, start `codex`, run `/hooks` and trust the autopilot hooks again.

A new plugin version can need a newer CLI. Then a skill shows the upgrade message: upgrade the CLI first. The Linux and macOS install script keeps the old version folder, so a running flow goes on. `brew upgrade` removes it, and the Windows script replaces its files: end or pause each flow before these two upgrades. Do not run the install script again for the same version while a flow runs.

**From the 2.2.1 plugin:** follow [Upgrade From the 2.2.1 Plugin](./docs/upgrade-from-2.2.1.md). Install the CLI first, and keep your active flows.
